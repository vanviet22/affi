"""Google Sheets client with full support for Drive Smart Chips (chipRuns)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from .config import SheetConfig
from .models import ProductRow

DRIVE_FOLDER_RE = re.compile(r"/folders/([a-zA-Z0-9_-]+)")
DRIVE_FILE_RE = re.compile(r"(?:/d/|id=)([a-zA-Z0-9_-]+)")


def extract_drive_id(uri: str | None) -> str | None:
    """Extract a Google Drive folder/file ID from a Drive URL."""
    if not uri:
        return None
    m = DRIVE_FOLDER_RE.search(uri)
    if m:
        return m.group(1)
    m = DRIVE_FILE_RE.search(uri)
    if m:
        return m.group(1)
    return None


def extract_cell_link(cell: dict[str, Any]) -> str | None:
    """Extract URL from Google Sheets Smart Chips, hyperlinks, or rich-text runs."""
    # 1. Google Drive Smart Chip (chipRuns)
    for chip_run in cell.get("chipRuns", []) or []:
        rich = (chip_run.get("chip") or {}).get("richLinkProperties") or {}
        if rich.get("uri"):
            return str(rich["uri"])

    # 2. Direct cell hyperlink
    if cell.get("hyperlink"):
        return str(cell["hyperlink"])

    # 3. Rich text run link
    for text_run in cell.get("textFormatRuns", []) or []:
        link = (text_run.get("format") or {}).get("link") or {}
        if link.get("uri"):
            return str(link["uri"])

    # 4. Raw formatted URL text
    val = str(cell.get("formattedValue") or "").strip()
    if val.startswith("http://") or val.startswith("https://"):
        return val

    return None


def _cell_text(row_cells: list[dict[str, Any]], idx: int) -> str:
    if idx >= len(row_cells):
        return ""
    return str(row_cells[idx].get("formattedValue") or "").strip()


def _cell_drive_id(row_cells: list[dict[str, Any]], idx: int) -> str | None:
    if idx >= len(row_cells):
        return None
    return extract_drive_id(extract_cell_link(row_cells[idx]))


class AffiliateSheetsClient:
    """Reads product rows (including Smart Chips) and updates AI status."""

    def __init__(self, creds: Any, cfg: SheetConfig) -> None:
        from googleapiclient.discovery import build

        self.cfg = cfg
        self.service = build("sheets", "v4", credentials=creds, cache_discovery=False)

    def fetch_products(self, max_rows: int = 200) -> list[ProductRow]:
        """Read all rows from Quan_Ly_Affiliate with Smart Chip Drive links intact."""
        end_row = self.cfg.data_start_row + max_rows
        range_a1 = f"'{self.cfg.sheet_name}'!A{self.cfg.data_start_row}:K{end_row}"

        resp = (
            self.service.spreadsheets()
            .get(
                spreadsheetId=self.cfg.spreadsheet_id,
                ranges=[range_a1],
                includeGridData=True,
                fields="sheets.data.rowData.values(formattedValue,hyperlink,chipRuns,textFormatRuns)",
            )
            .execute()
        )

        sheets = resp.get("sheets") or []
        if not sheets:
            return []
        data_blocks = sheets[0].get("data") or []
        if not data_blocks:
            return []
        row_data = data_blocks[0].get("rowData") or []

        products: list[ProductRow] = []
        for offset, row_obj in enumerate(row_data):
            cells = row_obj.get("values") or []
            code = _cell_text(cells, 0)
            if not code:
                continue

            input_id = _cell_drive_id(cells, 7)
            output_id = _cell_drive_id(cells, 9) or input_id

            products.append(
                ProductRow(
                    row_index=self.cfg.data_start_row + offset,
                    code=code,
                    date_str=_cell_text(cells, 1),
                    category=_cell_text(cells, 2),
                    product_name=_cell_text(cells, 3),
                    source_link=extract_cell_link(cells[4]) if len(cells) > 4 else _cell_text(cells, 4),
                    note=_cell_text(cells, 5),
                    template_folder_id=_cell_drive_id(cells, 6),
                    input_folder_id=input_id,
                    ai_status=_cell_text(cells, 8),
                    output_folder_id=output_id,
                    feedback=_cell_text(cells, 10),
                )
            )
        return products

    def update_status(self, row_index: int, new_status: str) -> None:
        """Update column I (Trạng thái AI) for a specific row."""
        cell_range = f"'{self.cfg.sheet_name}'!I{row_index}"
        self.service.spreadsheets().values().update(
            spreadsheetId=self.cfg.spreadsheet_id,
            range=cell_range,
            valueInputOption="USER_ENTERED",
            body={"values": [[new_status]]},
        ).execute()

    def fill_date_if_empty(self, product: ProductRow) -> None:
        """Fill column B (NGÀY) with today's dd/MM/yyyy if currently blank."""
        if not self.cfg.fill_date_on_done or product.date_str.strip():
            return
        today = datetime.now().strftime("%d/%m/%Y")
        cell_range = f"'{self.cfg.sheet_name}'!B{product.row_index}"
        self.service.spreadsheets().values().update(
            spreadsheetId=self.cfg.spreadsheet_id,
            range=cell_range,
            valueInputOption="USER_ENTERED",
            body={"values": [[today]]},
        ).execute()
