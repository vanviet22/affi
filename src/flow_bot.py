"""Playwright automation engine for Google Flow using real local Chrome."""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import BrowserContext, Page, Playwright, TimeoutError as PwTimeoutError, sync_playwright

from .config import FlowConfig

logger = logging.getLogger(__name__)


class FlowCreditLimitError(RuntimeError):
    """Raised when an operation would violate configured credit safety guards."""


class FlowAuthRequiredError(RuntimeError):
    """Raised when Chrome profile is not signed into Google Flow."""


class GoogleFlowBot:
    """Controls local Chrome + persistent profile on https://flow.google.com/."""

    def __init__(self, cfg: FlowConfig, debug_dir: Path, minimized: bool = False) -> None:
        self.cfg = cfg
        self.debug_dir = debug_dir
        self.minimized = minimized
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        self._pw: Playwright | None = None
        self._ctx: BrowserContext | None = None
        self._page: Page | None = None
        self.credits_spent_this_run: int = 0

    def __enter__(self) -> GoogleFlowBot:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    @property
    def context(self) -> BrowserContext:
        if self._ctx is None:
            raise RuntimeError("Trình duyệt Chrome chưa được khởi động.")
        return self._ctx

    @property
    def page(self) -> Page:
        if self._page is None:
            raise RuntimeError("Trình duyệt Chrome chưa được khởi động.")
        return self._page

    def start(self) -> None:
        """Launch real local Google Chrome with persistent user profile."""
        self.cfg.chrome_profile_dir.mkdir(parents=True, exist_ok=True)
        chrome_args = [
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if self.minimized and not self.cfg.headless:
            chrome_args.append("--start-minimized")

        self._pw = sync_playwright().start()
        self._ctx = self._pw.chromium.launch_persistent_context(
            user_data_dir=str(self.cfg.chrome_profile_dir),
            channel="chrome",
            headless=self.cfg.headless,
            accept_downloads=True,
            ignore_default_args=["--enable-automation"],
            viewport={
                "width": self.cfg.viewport_width,
                "height": self.cfg.viewport_height,
            },
            args=chrome_args,
        )
        self._page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        self._page.set_default_timeout(20000)

    def close(self) -> None:
        try:
            if self._ctx:
                self._ctx.close()
        finally:
            self._ctx = None
            self._page = None
            if self._pw:
                self._pw.stop()
                self._pw = None

    def _save_debug_screenshot(self, label: str) -> Path:
        ts = time.strftime("%Y%m%d_%H%M%S")
        out = self.debug_dir / f"{ts}_{label}.png"
        try:
            self.page.screenshot(path=str(out))
            logger.info("Đã lưu ảnh chụp lỗi tại: %s", out)
        except Exception:
            pass
        return out

    def _dismiss_walkthrough(self) -> None:
        """Dismiss Flow onboarding dialog if present."""
        for label in ("Skip", "Bỏ qua", "Got it", "Đã hiểu"):
            btn = self.page.get_by_role("button", name=re.compile(rf"^{label}$", re.IGNORECASE))
            try:
                if btn.first.is_visible(timeout=1200):
                    btn.first.click()
                    self.page.wait_for_timeout(400)
            except Exception:
                pass

    def ensure_logged_in(self, interactive: bool = False, wait_timeout_sec: int = 300) -> None:
        """Open Google Flow and verify session is signed in."""
        logger.info("Đang mở Google Flow: %s", self.cfg.url)
        self.page.goto(self.cfg.url, wait_until="domcontentloaded")
        self.page.wait_for_timeout(2500)

        def is_signed_in() -> bool:
            url = self.page.url
            if "accounts.google.com" in url:
                return False
            if "flow.google.com" not in url:
                return False
            # Look for signed-in indicators observed on Flow home / project pages
            for selector in (
                'button:has-text("Dự án mới")',
                'button:has-text("New project")',
                'button[aria-label*="Tài khoản Google"]',
                'button[aria-label*="Google Account"]',
                'button[aria-label*="Thông tin về tài khoản"]',
                '[role="tab"]:has-text("Dự án")',
                '[role="tab"]:has-text("Projects")',
                'textarea, [role="textbox"]',
            ):
                try:
                    if self.page.locator(selector).first.is_visible(timeout=500):
                        return True
                except Exception:
                    continue
            return False

        self._dismiss_walkthrough()
        if is_signed_in():
            logger.info("Đã đăng nhập sẵn Google Flow.")
            return

        if not interactive:
            self._save_debug_screenshot("auth_required")
            raise FlowAuthRequiredError(
                "Chrome chưa đăng nhập Google Flow. Hãy chạy 1_CAI_DAT.bat (hoặc --login) để đăng nhập 1 lần."
            )

        logger.warning(
            "Vui lòng đăng nhập tài khoản Google Flow trong cửa sổ Chrome đang mở (tự đợi tối đa %ds)...",
            wait_timeout_sec,
        )
        deadline = time.time() + wait_timeout_sec
        while time.time() < deadline:
            self.page.wait_for_timeout(2000)
            self._dismiss_walkthrough()
            if is_signed_in():
                logger.info("Đăng nhập Google Flow thành công và đã lưu phiên Chrome!")
                return

        raise FlowAuthRequiredError("Hết thời gian chờ đăng nhập Google Flow.")

    def open_or_create_project(self, project_title: str, existing_url: str = "") -> str:
        """Open an existing Flow project URL or create a new project and name it."""
        if existing_url and "/project/" in existing_url:
            logger.info("Mở lại dự án Flow đã lưu: %s", existing_url)
            self.page.goto(existing_url, wait_until="domcontentloaded")
            self.page.wait_for_timeout(2500)
            if "/project/" in self.page.url:
                return self.page.url

        if "flow.google.com" not in self.page.url or "/project/" in self.page.url:
            self.page.goto(self.cfg.url, wait_until="domcontentloaded")
            self.page.wait_for_timeout(2000)

        self._dismiss_walkthrough()

        # Switch to "Dự án" / "Projects" tab if visible
        for tab_name in ("Dự án", "Projects"):
            tab = self.page.get_by_role("tab", name=re.compile(rf"^{tab_name}$", re.IGNORECASE))
            try:
                if tab.first.is_visible(timeout=2000):
                    tab.first.click()
                    self.page.wait_for_timeout(800)
                    break
            except Exception:
                pass

        # Click "Dự án mới" / "New project"
        clicked = False
        for btn_text in ("Dự án mới", "New project"):
            loc = self.page.locator(f'button:has-text("{btn_text}")')
            try:
                if loc.first.is_visible(timeout=3000):
                    loc.first.click()
                    clicked = True
                    break
            except Exception:
                pass

        if not clicked:
            self._save_debug_screenshot("new_project_not_found")
            raise RuntimeError("Không tìm thấy nút 'Dự án mới' trên trang chủ Google Flow.")

        self.page.wait_for_url(re.compile(r"/project/"), timeout=20000)
        self.page.wait_for_timeout(2000)

        # Rename project title cleanly
        try:
            title_box = self.page.get_by_role(
                "textbox",
                name=re.compile(r"Văn bản có thể chỉnh sửa|Editable text|Project title", re.IGNORECASE),
            )
            if title_box.first.is_visible(timeout=2000):
                title_box.first.click()
                title_box.first.fill(project_title[:60])
                self.page.keyboard.press("Enter")
                self.page.wait_for_timeout(500)
        except Exception:
            pass

        logger.info("Đã tạo dự án Google Flow: %s (%s)", project_title, self.page.url)
        return self.page.url

    def _open_settings_popover(self) -> None:
        """Open Flow's bottom settings popover ('Điều kiện kích hoạt cài đặt')."""
        self._close_popovers()
        trigger = self.page.get_by_role(
            "button",
            name=re.compile(r"Điều kiện kích hoạt cài đặt|Settings trigger|Model settings", re.IGNORECASE),
        )
        try:
            trigger.first.wait_for(state="visible", timeout=5000)
            trigger.first.click(timeout=5000)
        except Exception:
            fallback = self.page.locator('button.settings-trigger-button, button:has-text("Nano Banana"), button:has-text("Video ·")')
            fallback.first.click(timeout=5000)
        self.page.wait_for_timeout(450)

    def _close_popovers(self) -> None:
        """Reliably dismiss any open Angular CDK overlay / dialog backdrop."""
        for _ in range(3):
            backdrop = self.page.locator(".cdk-overlay-backdrop-showing")
            if backdrop.count() == 0:
                break
            close_btn = self.page.locator(
                '.cdk-overlay-pane button[aria-label="Đóng"], .cdk-overlay-pane button[aria-label="Close"]'
            )
            try:
                if close_btn.count() > 0 and close_btn.first.is_visible():
                    close_btn.first.click(timeout=1500)
                    self.page.wait_for_timeout(300)
                    continue
            except Exception:
                pass
            self.page.keyboard.press("Escape")
            self.page.wait_for_timeout(300)
            if backdrop.count() > 0:
                try:
                    backdrop.last.click(position={"x": 10, "y": 10}, force=True, timeout=1500)
                    self.page.wait_for_timeout(300)
                except Exception:
                    pass

    def _read_displayed_credits(self) -> int | None:
        """Read displayed credit cost (e.g. '0 tín dụng' or '24 tín dụng') from open settings popover."""
        texts = self.page.locator(".cdk-overlay-pane").all_inner_texts()
        text = "\n".join(texts) if texts else self.page.locator("body").inner_text()
        m = re.search(r"(\d+)\s*(?:tín dụng|credits?)", text, flags=re.IGNORECASE)
        return int(m.group(1)) if m else None

    def _select_radio_option(self, labels: list[str]) -> bool:
        for lbl in labels:
            for loc in (
                self.page.locator(f'.cdk-overlay-pane [role="radio"]:has-text("{lbl}")'),
                self.page.get_by_role("radio", name=re.compile(rf"^{re.escape(lbl)}$", re.IGNORECASE)),
                self.page.locator(f'[role="radio"]:has-text("{lbl}")'),
            ):
                try:
                    if loc.count() > 0 and loc.first.is_visible():
                        loc.first.click(timeout=2500)
                        self.page.wait_for_timeout(250)
                        return True
                except Exception:
                    continue
        return False

    def configure_image_mode(self) -> None:
        """Switch Google Flow to Image mode and verify 0-credit safety guard."""
        self._open_settings_popover()
        self._select_radio_option(["Hình ảnh", "Image", "Images"])
        self.page.wait_for_timeout(400)

        # Aspect ratio 9:16 (dropdown button in Image mode -> menuitemradio options)
        ratio_btn = self.page.locator(
            '.cdk-overlay-pane button[aria-label*="Tỷ lệ khung hình"], '
            '.cdk-overlay-pane button[aria-label*="Aspect ratio"], '
            '.cdk-overlay-pane button:has-text("16:9"), '
            '.cdk-overlay-pane button:has-text("9:16"), '
            '.cdk-overlay-pane button:has-text("4:3"), '
            '.cdk-overlay-pane button:has-text("3:4"), '
            '.cdk-overlay-pane button:has-text("1:1")'
        ).first
        try:
            if ratio_btn.count() > 0 and ratio_btn.is_visible():
                cur = ratio_btn.inner_text(timeout=2000)
                if self.cfg.image.aspect_ratio not in cur:
                    ratio_btn.click(timeout=2500)
                    self.page.wait_for_timeout(350)
                    opt = self.page.locator(
                        f'.cdk-overlay-pane [role="menuitemradio"]:has-text("{self.cfg.image.aspect_ratio}"), '
                        f'.cdk-overlay-pane [role="menuitem"]:has-text("{self.cfg.image.aspect_ratio}"), '
                        f'.cdk-overlay-pane [role="option"]:has-text("{self.cfg.image.aspect_ratio}")'
                    ).first
                    if opt.count() > 0 and opt.is_visible():
                        opt.click(timeout=2500)
                        self.page.wait_for_timeout(300)
        except Exception:
            self._select_radio_option([self.cfg.image.aspect_ratio])

        # Model selection (e.g., Nano Banana 2.1)
        try:
            model_btn = self.page.get_by_role(
                "button",
                name=re.compile(r"Chọn nhóm mô hình|Select model", re.IGNORECASE),
            )
            if model_btn.count() > 0 and model_btn.first.is_visible():
                if self.cfg.image.model.lower() not in model_btn.first.inner_text(timeout=2000).lower():
                    model_btn.first.click(timeout=2500)
                    self.page.wait_for_timeout(300)
                    item = self.page.get_by_role("menuitem", name=re.compile(re.escape(self.cfg.image.model), re.IGNORECASE))
                    if item.count() > 0 and item.first.is_visible():
                        item.first.click(timeout=2500)
                        self.page.wait_for_timeout(300)
                    else:
                        self.page.keyboard.press("Escape")
        except Exception:
            pass

        # Reasoning level ("Cao" / "High")
        self._select_radio_option([self.cfg.image.reasoning_level, "High"])

        # Output count ("x1")
        self._select_radio_option([f"x{self.cfg.image.count}"])
        self.page.wait_for_timeout(400)

        credits_cost = self._read_displayed_credits()
        logger.info("Cấu hình chế độ Hình ảnh: %s | %s | x%d | Chi phí: %s tín dụng",
                    self.cfg.image.model, self.cfg.image.aspect_ratio, self.cfg.image.count, credits_cost)

        if self.cfg.image.require_zero_credit and credits_cost is not None and credits_cost > 0:
            self._close_popovers()
            raise FlowCreditLimitError(
                f"Chặn an toàn: chế độ tạo ảnh đang hiển thị {credits_cost} tín dụng (> 0). "
                "Tắt require_zero_credit trong config.yaml nếu bạn vẫn muốn tiếp tục."
            )

        self._close_popovers()

    def configure_video_mode(self) -> int:
        """Switch Google Flow to Video mode and check credit budget. Returns credit cost per video."""
        self._open_settings_popover()
        self._select_radio_option(["Video", "Videos"])
        self.page.wait_for_timeout(400)

        # Video type: Khung hình (Frames) vs Thành phần (Ingredients)
        mode_aliases = [self.cfg.video.mode]
        if "khung" in self.cfg.video.mode.lower():
            mode_aliases.append("Frames")
        else:
            mode_aliases.append("Ingredients")
        self._select_radio_option(mode_aliases)

        # Aspect ratio 9:16
        self._select_radio_option([self.cfg.video.aspect_ratio])

        # Model (Veo 3.1 - Lite or Omni 1.2 Flash)
        try:
            model_btn = self.page.get_by_role(
                "button",
                name=re.compile(r"Chọn nhóm mô hình|Select model", re.IGNORECASE),
            )
            if model_btn.count() > 0 and model_btn.first.is_visible():
                if self.cfg.video.model.lower() not in model_btn.first.inner_text(timeout=2000).lower():
                    model_btn.first.click(timeout=2500)
                    self.page.wait_for_timeout(350)
                    item = self.page.get_by_role("menuitem", name=re.compile(re.escape(self.cfg.video.model), re.IGNORECASE))
                    if item.count() > 0 and item.first.is_visible():
                        item.first.click(timeout=2500)
                        self.page.wait_for_timeout(350)
                    else:
                        self.page.keyboard.press("Escape")
        except Exception:
            pass

        # Resolution (720p / 360p)
        self._select_radio_option([self.cfg.video.resolution])

        # Output count (x1)
        self._select_radio_option([f"x{self.cfg.video.count}"])
        self.page.wait_for_timeout(400)

        cost = self._read_displayed_credits() or 0
        logger.info("Cấu hình chế độ Video: %s | %s | %s | x%d | Chi phí: %d tín dụng/video",
                    self.cfg.video.model, self.cfg.video.aspect_ratio, self.cfg.video.resolution,
                    self.cfg.video.count, cost)

        limit = self.cfg.video.max_credits_per_run
        if limit > 0 and (self.credits_spent_this_run + cost) > limit:
            self._close_popovers()
            raise FlowCreditLimitError(
                f"Đã chạm giới hạn tín dụng/lượt chạy ({self.credits_spent_this_run} + {cost} > {limit}). "
                "Tăng flow.video.max_credits_per_run trong config.yaml nếu muốn chạy tiếp."
            )

        self._close_popovers()
        return cost

    def _clear_prompt_attachments(self) -> None:
        """Remove any previously attached reference chips from the prompt bar."""
        for _ in range(8):
            remove_btn = self.page.locator(
                'button[aria-label*="Xóa thành phần"], button[aria-label*="Gỡ"], '
                'button[aria-label*="Remove ingredient"], button[aria-label*="Remove attachment"], '
                'button[aria-label*="Xóa tệp"]'
            )
            try:
                if remove_btn.count() > 0 and remove_btn.first.is_visible():
                    remove_btn.first.click(timeout=1500)
                    self.page.wait_for_timeout(250)
                else:
                    break
            except Exception:
                break

    def _upload_and_attach_in_dialog(self, file_path: Path) -> None:
        """
        Inside Flow's open ingredient picker overlay:
        1) Reuse existing uploaded file by filename if already in this project library,
           otherwise upload it via filechooser / hidden <input type='file'> and wait until done.
        2) Select the file row so its preview loads, then click the primary attach button
           ('Thêm vào câu lệnh' / 'Add to prompt' / 'Thêm vào khung hình').
        """
        upload_btn = self.page.locator(
            '.cdk-overlay-pane button:has-text("Tải nội dung nghe nhìn lên"), '
            '.cdk-overlay-pane button:has-text("Upload media"), '
            '.cdk-overlay-pane button[aria-label*="Tải nội dung nghe nhìn lên"], '
            '.cdk-overlay-pane button[aria-label*="Upload media"], '
            '.cdk-overlay-pane button:has-text("Tải lên")'
        ).first
        upload_btn.wait_for(state="visible", timeout=10000)

        overlay = self.page.locator(".cdk-overlay-pane").filter(has=upload_btn).first
        self.page.wait_for_timeout(300)

        # Match short prefix of filename (long filenames get truncated with '...' in Flow's list)
        match_key = file_path.stem[:12]

        def find_ready_item():
            return overlay.locator("button, [role='option'], [role='listitem']").filter(has_text=match_key).filter(
                has_not_text=re.compile(r"Đang tải lên|Uploading", re.IGNORECASE)
            )

        attach_btn_selector = (
            'button:has-text("Thêm vào câu lệnh"), '
            'button:has-text("Add to prompt"), '
            'button:has-text("Thêm vào khung hình"), '
            'button:has-text("Add to frame"), '
            'button:has-text("Đặt làm khung hình"), '
            'button:has-text("Set as"), '
            'button:has-text("Chọn")'
        )

        ready_items = find_ready_item()
        uploaded_fresh = False
        if ready_items.count() == 0:
            # Upload file into this Flow project
            try:
                with self.page.expect_file_chooser(timeout=4500) as fc_info:
                    upload_btn.click(timeout=5000)
                fc_info.value.set_files(str(file_path))
            except PwTimeoutError:
                self.page.wait_for_timeout(600)
                file_inputs = self.page.locator('input[type="file"]')
                if file_inputs.count() == 0:
                    upload_btn.click(timeout=5000)
                    self.page.wait_for_timeout(800)
                    file_inputs = self.page.locator('input[type="file"]')
                if file_inputs.count() == 0:
                    self._save_debug_screenshot(f"no_file_input_{file_path.stem}")
                    raise RuntimeError("Không tìm thấy input[type='file'] sau khi bấm nút tải lên trong Google Flow.")
                file_inputs.last.set_input_files(str(file_path))

            uploaded_fresh = True
            logger.info("Đã tải file lên thư viện Flow: %s — đang chờ xử lý...", file_path.name)

            # Wait until uploading indicator clears AND either the ready row or the confirm button is ready
            deadline = time.time() + 60
            while time.time() < deadline:
                if not upload_btn.is_visible():
                    # Dialog closed automatically after attaching
                    return
                uploading = overlay.locator("button, [role='progressbar'], mat-spinner").filter(
                    has_text=re.compile(r"Đang tải lên|Uploading", re.IGNORECASE)
                )
                ready_items = find_ready_item()
                attach_now = overlay.locator(attach_btn_selector).first
                preview_ready = overlay.locator('img[alt*="Bản xem trước"], img[alt*="Preview"]').count() > 0
                if uploading.count() == 0 and (
                    ready_items.count() > 0
                    or (preview_ready and attach_now.count() > 0 and attach_now.is_visible())
                ):
                    break
                self.page.wait_for_timeout(500)
            else:
                self._save_debug_screenshot(f"upload_timeout_{file_path.stem}")
                raise TimeoutError(f"Quá thời gian chờ Flow tải xong file {file_path.name}")
        else:
            logger.info("Tái sử dụng ảnh đã có trong thư viện Flow: %s", file_path.name)

        # Click the list row to select it in the preview pane (if not already auto-selected on fresh upload)
        ready_items = find_ready_item()
        if ready_items.count() > 0 and upload_btn.is_visible():
            if not uploaded_fresh or overlay.locator(attach_btn_selector).count() == 0:
                ready_items.first.click(timeout=5000)
                self.page.wait_for_timeout(500)

        # Click the white confirm button ('Thêm vào câu lệnh' / 'Add to prompt' / frame confirm)
        if upload_btn.is_visible():
            attach_btn = overlay.locator(attach_btn_selector).first
            try:
                attach_btn.wait_for(state="visible", timeout=5000)
                attach_btn.click(timeout=5000)
                self.page.wait_for_timeout(500)
                logger.info("Đã gắn ảnh tham chiếu vào prompt: %s", file_path.name)
            except Exception as exc:
                self._save_debug_screenshot(f"attach_btn_missing_{file_path.stem}")
                raise RuntimeError(f"Không bấm được nút 'Thêm vào câu lệnh' cho {file_path.name}: {exc}") from exc

    def _snapshot_gallery_media(self) -> set[str]:
        """Collect all current generated image & video URLs in the project gallery."""
        return set(
            self.page.evaluate(
                """() => {
                    const urls = [];
                    document.querySelectorAll('main img[src], main video[src], main video source[src]').forEach(el => {
                        const s = el.getAttribute('src') || '';
                        if (s && !s.startsWith('data:image/svg') && s.length > 20) urls.push(s);
                    });
                    return urls;
                }"""
            )
        )

    def _download_latest_media(self, new_url: str, dest_path: Path, is_video: bool) -> Path:
        """Download a generated image or video via Flow's Download button or authenticated HTTP fetch."""
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        # Method 1: Try clicking the generated item & clicking its Download button
        try:
            selector = f'main video[src="{new_url}"]' if is_video else f'main img[src="{new_url}"]'
            card = self.page.locator(selector).first
            if card.is_visible(timeout=2000):
                card.hover()
                self.page.wait_for_timeout(400)
                dl_btn = self.page.get_by_role(
                    "button",
                    name=re.compile(r"Tải xuống|Download", re.IGNORECASE),
                )
                if not dl_btn.first.is_visible(timeout=1500):
                    card.click()
                    self.page.wait_for_timeout(800)
                if dl_btn.first.is_visible(timeout=2500):
                    with self.page.expect_download(timeout=30000) as dl_info:
                        dl_btn.first.click()
                    dl_info.value.save_as(str(dest_path))
                    self._close_popovers()
                    if dest_path.exists() and dest_path.stat().st_size > 2048:
                        return dest_path
        except Exception as exc:
            logger.debug("Fallback tải trực tiếp URL do nút Download thay đổi (%s)", exc)
            self._close_popovers()

        # Method 2: Authenticated fetch via Playwright context request (shares Chrome cookies)
        if new_url.startswith("http"):
            resp = self.page.context.request.get(new_url, timeout=60000)
            if resp.ok:
                data = resp.body()
                if len(data) > 2048:
                    dest_path.write_bytes(data)
                    return dest_path

        # Method 3: Fetch blob: URL inside page context
        if new_url.startswith("blob:"):
            b64 = self.page.evaluate(
                """async (u) => {
                    const r = await fetch(u);
                    const buf = await r.arrayBuffer();
                    let bin = '';
                    const bytes = new Uint8Array(buf);
                    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
                    return btoa(bin);
                }""",
                new_url,
            )
            import base64
            dest_path.write_bytes(base64.b64decode(b64))
            return dest_path

        raise RuntimeError(f"Không tải được file kết quả từ URL: {new_url[:80]}")

    def generate_image(
        self,
        reference_images: list[Path],
        prompt: str,
        dest_path: Path,
    ) -> Path:
        """Attach reference images, run Nano Banana image generation, and download the output."""
        self.configure_image_mode()
        self._clear_prompt_attachments()

        # Attach each reference image (template first, then product color, then optional co-style)
        for img_path in reference_images:
            add_btn = self.page.get_by_role(
                "button",
                name=re.compile(r"Thêm thành phần vào ô nhập câu lệnh|Add ingredients|Add media", re.IGNORECASE),
            )
            add_btn.first.click()
            self.page.wait_for_timeout(500)
            self._upload_and_attach_in_dialog(img_path)
            self._close_popovers()
            self.page.wait_for_timeout(400)

        before_urls = self._snapshot_gallery_media()

        # Fill prompt & click Generate
        prompt_box = self.page.get_by_role(
            "textbox",
            name=re.compile(r"Bạn muốn tạo những gì|What do you want to create", re.IGNORECASE),
        )
        prompt_box.first.click()
        prompt_box.first.fill(prompt)
        self.page.wait_for_timeout(400)

        gen_btn = self.page.get_by_role(
            "button",
            name=re.compile(r"Bắt đầu tạo|Create|Generate", re.IGNORECASE),
        )
        gen_btn.first.click()
        logger.info("Đã gửi yêu cầu tạo ảnh -> %s", dest_path.name)

        # Wait for a new completed image in the project gallery
        deadline = time.time() + self.cfg.image.timeout_sec
        new_url: str | None = None
        while time.time() < deadline:
            self.page.wait_for_timeout(2500)
            cur_urls = self._snapshot_gallery_media()
            diff = [u for u in cur_urls if u not in before_urls]
            if diff:
                # Give 2 seconds for full-resolution image to finish settling
                self.page.wait_for_timeout(2000)
                new_url = diff[0]
                break

        if not new_url:
            self._save_debug_screenshot(f"img_timeout_{dest_path.stem}")
            raise TimeoutError(f"Quá thời gian ({self.cfg.image.timeout_sec}s) chờ Google Flow tạo ảnh {dest_path.name}")

        saved = self._download_latest_media(new_url, dest_path, is_video=False)
        logger.info("Đã tải xong ảnh: %s (%.1f KB)", saved.name, saved.stat().st_size / 1024)
        return saved

    def generate_video(
        self,
        start_frame_image: Path,
        prompt: str,
        dest_path: Path,
    ) -> tuple[Path, int]:
        """Attach start frame, generate a 9:16 video on Google Flow, and download the MP4."""
        cost = self.configure_video_mode()

        # Click "Bắt đầu" (Start frame slot)
        start_slot = self.page.get_by_role(
            "button",
            name=re.compile(r"^Bắt đầu$|^Start$|^First frame$", re.IGNORECASE),
        )
        start_slot.first.click()
        self.page.wait_for_timeout(600)
        self._upload_and_attach_in_dialog(start_frame_image)
        self._close_popovers()
        self.page.wait_for_timeout(500)

        before_urls = self._snapshot_gallery_media()

        # Enter motion prompt & submit
        prompt_box = self.page.get_by_role(
            "textbox",
            name=re.compile(r"Bạn muốn tạo những gì|What do you want to create", re.IGNORECASE),
        )
        prompt_box.first.click()
        prompt_box.first.fill(prompt)
        self.page.wait_for_timeout(400)

        gen_btn = self.page.get_by_role(
            "button",
            name=re.compile(r"Bắt đầu tạo|Create|Generate", re.IGNORECASE),
        )
        gen_btn.first.click()
        self.credits_spent_this_run += cost
        logger.info("Đã gửi yêu cầu tạo video (~%d tín dụng) -> %s", cost, dest_path.name)

        # Wait for a new <video> element with playable src
        deadline = time.time() + self.cfg.video.timeout_sec
        new_video_url: str | None = None
        while time.time() < deadline:
            self.page.wait_for_timeout(4000)
            video_urls = self.page.evaluate(
                """() => {
                    const out = [];
                    document.querySelectorAll('main video').forEach(v => {
                        const s = v.currentSrc || v.getAttribute('src') || (v.querySelector('source') && v.querySelector('source').src) || '';
                        if (s && s.length > 20) out.push(s);
                    });
                    return out;
                }"""
            )
            diff = [u for u in video_urls if u not in before_urls]
            if diff:
                self.page.wait_for_timeout(2000)
                new_video_url = diff[0]
                break

        if not new_video_url:
            self._save_debug_screenshot(f"vid_timeout_{dest_path.stem}")
            raise TimeoutError(f"Quá thời gian ({self.cfg.video.timeout_sec}s) chờ Google Flow tạo video {dest_path.name}")

        saved = self._download_latest_media(new_video_url, dest_path, is_video=True)
        logger.info("Đã tải xong video: %s (%.2f MB)", saved.name, saved.stat().st_size / (1024 * 1024))
        return saved, cost
