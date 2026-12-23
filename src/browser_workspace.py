"""Zero-config Google Sheets & Drive clients backed by the signed-in Chrome profile."""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import openpyxl

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, Page

from .config import SheetConfig
from .models import DriveFile, ProductRow
from .note_parser import strip_accents
from .sheets_client import extract_drive_id

logger = logging.getLogger(__name__)


def parse_products_from_xlsx(xlsx_path: Path, cfg: SheetConfig) -> list[ProductRow]:
    """Parse Quan_Ly_Affiliate rows and Smart Chip Drive hyperlinks from an exported .xlsx file."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    ws = wb[cfg.sheet_name] if cfg.sheet_name in wb.sheetnames else wb.active

    products: list[ProductRow] = []
    for row_idx in range(cfg.data_start_row, ws.max_row + 1):
        code_val = ws.cell(row_idx, 1).value
        code = str(code_val).strip() if code_val is not None else ""
        if not code:
            continue

        def txt(col: int) -> str:
            v = ws.cell(row_idx, col).value
            return str(v).strip() if v is not None else ""

        def link_of(col: int) -> str | None:
            cell = ws.cell(row_idx, col)
            if cell.hyperlink and cell.hyperlink.target:
                return str(cell.hyperlink.target)
            val = txt(col)
            if val.startswith("http://") or val.startswith("https://"):
                return val
            return None

        input_id = extract_drive_id(link_of(8))
        output_id = extract_drive_id(link_of(10)) or input_id

        products.append(
            ProductRow(
                row_index=row_idx,
                code=code,
                date_str=txt(2),
                category=txt(3),
                product_name=txt(4),
                source_link=link_of(5) or txt(5),
                note=txt(6),
                template_folder_id=extract_drive_id(link_of(7)),
                input_folder_id=input_id,
                ai_status=txt(9),
                output_folder_id=output_id,
                feedback=txt(11),
            )
        )
    wb.close()
    return products


class BrowserSheetsClient:
    """Reads live Google Sheet via authenticated XLSX export and updates cells via Chrome."""

    def __init__(self, context: BrowserContext, cfg: SheetConfig, work_dir: Path) -> None:
        self.context = context
        self.cfg = cfg
        self.work_dir = work_dir
        self._page: Page | None = None

    def _sheet_url(self) -> str:
        return (
            f"https://docs.google.com/spreadsheets/d/{self.cfg.spreadsheet_id}"
            f"/edit?gid={self.cfg.sheet_gid}#gid={self.cfg.sheet_gid}"
        )

    def _ensure_sheet_page(self) -> Page:
        if self._page is None or self._page.is_closed():
            self._page = self.context.new_page()
            self._page.set_default_timeout(25000)
        if self.cfg.spreadsheet_id not in self._page.url:
            self._page.goto(self._sheet_url(), wait_until="domcontentloaded")
            self._page.locator("#t-name-box").wait_for(state="visible", timeout=30000)
            self._page.wait_for_timeout(1200)
        return self._page

    def fetch_products(self, max_rows: int = 200) -> list[ProductRow]:
        """Download live XLSX using the signed-in Chrome cookies and parse Smart Chip URLs."""
        export_url = (
            f"https://docs.google.com/spreadsheets/d/{self.cfg.spreadsheet_id}/export?format=xlsx"
        )
        resp = self.context.request.get(export_url, timeout=60000)
        if not resp.ok:
            raise RuntimeError(
                f"Không tải được Google Sheet (HTTP {resp.status}). Kiểm tra tài khoản Chrome đã đăng nhập và có quyền truy cập Sheet."
            )
        body = resp.body()
        if not body.startswith(b"PK"):
            raise RuntimeError(
                "Phiên Chrome chưa đăng nhập Google hoặc không có quyền đọc Google Sheet."
            )
        xlsx_path = self.work_dir / "_live_sheet.xlsx"
        xlsx_path.parent.mkdir(parents=True, exist_ok=True)
        xlsx_path.write_bytes(body)
        return parse_products_from_xlsx(xlsx_path, self.cfg)[:max_rows]

    def _write_cell(self, a1_ref: str, value: str) -> None:
        page = self._ensure_sheet_page()
        name_box = page.locator("#t-name-box")
        name_box.click()
        page.keyboard.press("Control+A")
        name_box.fill(a1_ref)
        page.keyboard.press("Enter")
        page.wait_for_timeout(500)

        # Edit via Formula Bar so dropdown chip cells update cleanly without UI interference
        formula_bar = page.locator("#t-formula-bar-input .cell-input").first
        if formula_bar.is_visible(timeout=3000):
            formula_bar.click()
            page.keyboard.press("Control+A")
            page.keyboard.type(value, delay=20)
            page.keyboard.press("Enter")
        else:
            page.keyboard.press("Enter")
            page.keyboard.press("Control+A")
            page.keyboard.type(value, delay=20)
            page.keyboard.press("Enter")

        page.wait_for_timeout(1800)

    def update_status(self, row_index: int, new_status: str) -> None:
        self._write_cell(f"I{row_index}", new_status)
        logger.info("Đã cập nhật Google Sheet I%d -> '%s' qua Chrome.", row_index, new_status)

    def fill_date_if_empty(self, product: ProductRow) -> None:
        if not self.cfg.fill_date_on_done or product.date_str.strip():
            return
        today = datetime.now().strftime("%d/%m/%Y")
        self._write_cell(f"B{product.row_index}", today)


class BrowserDriveClient:
    """Lists, downloads, creates folders, and uploads files on Google Drive via signed-in Chrome."""

    def __init__(self, context: BrowserContext, work_dir: Path) -> None:
        self.context = context
        self.work_dir = work_dir
        self._page: Page | None = None

    def _ensure_page(self) -> Page:
        if self._page is None or self._page.is_closed():
            self._page = self.context.new_page()
            self._page.set_default_timeout(25000)
        return self._page

    def _open_folder(self, folder_id: str) -> Page:
        page = self._ensure_page()
        target = f"https://drive.google.com/drive/folders/{folder_id}"
        if f"/folders/{folder_id}" not in page.url:
            page.goto(target, wait_until="domcontentloaded")
        else:
            page.reload(wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        # Wait for Drive workspace main area
        try:
            page.locator('[role="main"]').first.wait_for(state="visible", timeout=15000)
        except Exception:
            pass
        page.wait_for_timeout(1000)
        return page

    def list_children(self, folder_id: str) -> list[DriveFile]:
        """List direct child files & folders from Google Drive web UI."""
        page = self._open_folder(folder_id)

        # Scroll gently inside Drive grid/list to trigger lazy-loaded items
        for _ in range(4):
            page.mouse.wheel(0, 1200)
            page.wait_for_timeout(350)

        raw_items: list[dict[str, Any]] = page.evaluate(
            r"""(currentFolderId) => {
                const main = document.querySelector('[role="main"]') || document.body;
                const seen = new Set();
                const out = [];
                let nodes = [...main.querySelectorAll('tr[role="row"][data-id]')];
                if (nodes.length === 0) {
                    nodes = [...main.querySelectorAll('[role="gridcell"][data-id], [data-target="doc"][data-id], [data-target="folder"][data-id]')];
                }
                for (const el of nodes) {
                    const id = el.getAttribute('data-id') || '';
                    if (!id || id === currentFolderId || id.length < 10 || seen.has(id)) continue;

                    const tooltipEl = el.querySelector('[data-tooltip]');
                    const firstTooltip = tooltipEl ? (tooltipEl.getAttribute('data-tooltip') || '').trim() : '';
                    const firstLine = (el.innerText || '').split(/\r?\n/)[0].trim();

                    let name = firstLine || firstTooltip;
                    name = name
                        .replace(/\s*(Thư mục Google Drive|Google Drive Folder|Thư mục dùng chung|Shared folder|Thư mục).*$/i, '')
                        .replace(/\s*(Hình ảnh|Image|Video)\s*$/i, '')
                        .trim();

                    const metaLower = (firstTooltip + ' ' + (el.getAttribute('aria-label') || '')).toLowerCase();
                    const isFolder = (el.getAttribute('data-target') || '').toLowerCase() === 'folder'
                        || metaLower.includes('thư mục')
                        || metaLower.includes('folder');

                    if (!name || name.length > 220) continue;
                    seen.add(id);
                    out.push({ id, name, isFolder });
                }
                return out;
            }""",
            folder_id,
        )

        items: list[DriveFile] = []
        for item in raw_items:
            mime = "application/vnd.google-apps.folder" if item["isFolder"] else ""
            items.append(DriveFile(id=item["id"], name=item["name"], mime_type=mime))

        items.sort(key=lambda x: x.name.lower())
        return items

    def find_or_create_folder(self, parent_id: str, folder_name: str) -> str:
        """Find subfolder case/accent-insensitively or create it via Drive web UI."""
        target_norm = strip_accents(folder_name)
        for child in self.list_children(parent_id):
            if child.is_folder and strip_accents(child.name) == target_norm:
                return child.id

        page = self._open_folder(parent_id)
        # Click "Mới" / "New" button in Drive sidebar
        new_btn = page.locator(
            'button[guidedhelpid="new_menu_button"], button:has-text("Mới"), button:has-text("New")'
        ).first
        new_btn.click()
        page.wait_for_timeout(600)

        new_folder_item = page.locator(
            '[role="menuitem"]:has-text("Thư mục mới"), [role="menuitem"]:has-text("New folder")'
        ).first
        new_folder_item.click()
        page.wait_for_timeout(600)

        dialog = page.get_by_role("dialog").last
        inp = dialog.locator('input[type="text"]').first
        inp.click()
        page.keyboard.press("Control+A")
        inp.fill(folder_name)
        page.keyboard.press("Enter")
        page.wait_for_timeout(2500)

        for child in self.list_children(parent_id):
            if child.is_folder and strip_accents(child.name) == target_norm:
                return child.id

        raise RuntimeError(f"Không tìm thấy thư mục vừa tạo '{folder_name}' trong Drive folder {parent_id}.")

    def resolve_product_folders(
        self,
        root_folder_id: str,
        sheet_template_folder_id: str | None = None,
    ) -> dict[str, Any]:
        """Same resolution contract as AffiliateDriveClient (supports INPUT/OUTPUT and flat layouts)."""
        root_children = self.list_children(root_folder_id)

        input_sub = next(
            (c for c in root_children if c.is_folder and strip_accents(c.name) == "input"),
            None,
        )
        output_sub = next(
            (c for c in root_children if c.is_folder and strip_accents(c.name) == "output"),
            None,
        )

        input_children = self.list_children(input_sub.id) if input_sub else root_children
        product_images = [f for f in input_children if not f.is_folder and f.is_image]

        template_folder_ids: list[str] = []
        for child in input_children:
            if child.is_folder and "mau" in strip_accents(child.name):
                template_folder_ids.append(child.id)
        if sheet_template_folder_id and sheet_template_folder_id not in template_folder_ids:
            template_folder_ids.append(sheet_template_folder_id)

        template_images: list[DriveFile] = []
        template_videos: list[DriveFile] = []
        seen_img_ids: set[str] = set()
        seen_vid_ids: set[str] = set()

        for tf_id in template_folder_ids:
            tf_children = self.list_children(tf_id)
            for item in tf_children:
                if item.is_folder:
                    norm = strip_accents(item.name)
                    sub_items = self.list_children(item.id)
                    if "hinh" in norm or "anh" in norm or "image" in norm:
                        for si in sub_items:
                            if not si.is_folder and si.is_image and si.id not in seen_img_ids:
                                seen_img_ids.add(si.id)
                                template_images.append(si)
                    elif "video" in norm:
                        for si in sub_items:
                            if not si.is_folder and si.is_video and si.id not in seen_vid_ids:
                                seen_vid_ids.add(si.id)
                                template_videos.append(si)
                    else:
                        for si in sub_items:
                            if not si.is_folder and si.is_image and si.id not in seen_img_ids:
                                seen_img_ids.add(si.id)
                                template_images.append(si)
                            elif not si.is_folder and si.is_video and si.id not in seen_vid_ids:
                                seen_vid_ids.add(si.id)
                                template_videos.append(si)
                else:
                    if item.is_image and item.id not in seen_img_ids:
                        seen_img_ids.add(item.id)
                        template_images.append(item)
                    elif item.is_video and item.id not in seen_vid_ids:
                        seen_vid_ids.add(item.id)
                        template_videos.append(item)

        return {
            "product_images": product_images,
            "template_images": template_images,
            "template_videos": template_videos,
            "output_folder_id": output_sub.id if output_sub else None,
            "root_folder_id": root_folder_id,
        }

    def download_file(self, file_id: str, dest_path: Path) -> Path:
        """Download a Drive file directly via authenticated Chrome cookies."""
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        urls = [
            f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t",
            f"https://drive.google.com/uc?export=download&confirm=t&id={file_id}",
        ]
        for url in urls:
            resp = self.context.request.get(url, timeout=90000)
            if not resp.ok:
                continue
            ctype = (resp.headers.get("content-type") or "").lower()
            data = resp.body()
            if "text/html" not in ctype and len(data) > 512:
                dest_path.write_bytes(data)
                return dest_path

        raise RuntimeError(f"Không tải được file Drive ID={file_id} (kiểm tra quyền truy cập của tài khoản Chrome).")

    def upload_file(self, local_path: Path, parent_folder_id: str, overwrite_same_name: bool = True) -> str:
        """Upload a local file to a Google Drive folder using Chrome's native upload."""
        from playwright.sync_api import TimeoutError as PwTimeoutError

        page = self._open_folder(parent_folder_id)

        new_btn = page.locator(
            'button[guidedhelpid="new_menu_button"], button:has-text("Mới"), button:has-text("New")'
        ).first
        new_btn.click()
        page.wait_for_timeout(600)

        upload_item = page.locator(
            '[role="menuitem"]:has-text("Tải tệp lên"), [role="menuitem"]:has-text("File upload")'
        ).first
        try:
            with page.expect_file_chooser(timeout=4000) as fc_info:
                upload_item.click()
            fc_info.value.set_files(str(local_path))
        except PwTimeoutError:
            file_in = page.locator('input[type="file"]').last
            file_in.set_input_files(str(local_path))

        # Wait until Drive finishes uploading (look for completion indicator or file name in folder)
        deadline = time.time() + 120
        while time.time() < deadline:
            page.wait_for_timeout(2000)
            body_text = page.locator("body").inner_text()
            if re.search(r"Đã hoàn tất tải lên|1 upload complete|uploads complete|Đã tải lên xong", body_text, re.IGNORECASE):
                return local_path.name
            if local_path.name in body_text and not re.search(r"Đang tải lên|Uploading", body_text, re.IGNORECASE):
                return local_path.name

        logger.warning("Tải file %s lên Drive quá thời gian chờ xác nhận, nhưng file có thể đã được tải lên.", local_path.name)
        return local_path.name
