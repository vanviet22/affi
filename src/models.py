"""Data models for the Affiliate automation pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ProductRow:
    """One row from the Quan_Ly_Affiliate spreadsheet."""

    row_index: int                    # 1-indexed sheet row (e.g., 5 for AFF_1)
    code: str                         # e.g., "AFF_1"
    date_str: str                     # Column B (NGÀY)
    category: str                     # Column C (Áo nam, Quần nam, Đồ đôi...)
    product_name: str                 # Column D
    source_link: str                  # Column E
    note: str                         # Column F
    template_folder_id: str | None    # Column G Drive folder ID (Mẫu hình)
    input_folder_id: str | None       # Column H Drive folder ID (Input)
    ai_status: str                    # Column I (Trạng thái AI)
    output_folder_id: str | None      # Column J Drive folder ID (Output)
    feedback: str                     # Column K (Feedback / Sửa đổi)

    @property
    def is_actionable(self) -> bool:
        """True when row has a folder code, product name, and an Input folder link."""
        return bool(self.code and self.product_name.strip() and self.input_folder_id)


@dataclass
class ParsedNote:
    """Structured instructions parsed from the NOTE column."""

    colors: list[str]                 # Normalized Vietnamese color names, e.g. ["Mơ", "Xám", "Nâu"]
    wants_costyle_image: bool = False
    wants_costyle_video: bool = False
    costyle_target: str | None = None  # "Áo nam" or "Quần nam" when phối đồ is requested
    raw_note: str = ""


@dataclass
class DriveFile:
    """Minimal Drive file metadata."""

    id: str
    name: str
    mime_type: str
    size: int = 0

    @property
    def is_folder(self) -> bool:
        return self.mime_type == "application/vnd.google-apps.folder"

    @property
    def is_image(self) -> bool:
        if self.mime_type.startswith("image/"):
            return True
        return Path(self.name).suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".heic", ".bmp"}

    @property
    def is_video(self) -> bool:
        if self.mime_type.startswith("video/"):
            return True
        return Path(self.name).suffix.lower() in {".mp4", ".mov", ".webm", ".mkv", ".avi"}


@dataclass
class TemplateAsset:
    """Local normalized template image with layout metadata."""

    path: Path
    source_name: str
    is_collage: bool = False
    width: int = 0
    height: int = 0


@dataclass
class ColorAssignment:
    """Maps a requested color name to a local product image."""

    color_vn: str                     # e.g., "Mơ"
    color_slug: str                   # e.g., "Mo"
    color_en: str                     # e.g., "cream apricot"
    product_image: Path
    source_name: str
    confidence: float = 1.0


@dataclass
class GenerationJob:
    """Single image or video job tracked in the checkpoint state."""

    job_id: str
    kind: str                         # "image" | "video"
    color_vn: str
    color_slug: str
    prompt: str
    reference_images: list[Path] = field(default_factory=list)
    output_path: Path | None = None
    is_costyle: bool = False
    template_name: str = ""
