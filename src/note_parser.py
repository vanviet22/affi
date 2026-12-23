"""Vietnamese NOTE column parser and color dictionary."""

from __future__ import annotations

import re
import unicodedata

from .models import ParsedNote


# Canonical Vietnamese color -> (folder slug, English prompt description)
COLOR_CATALOG: dict[str, tuple[str, str]] = {
    "mo": ("Mo", "warm cream apricot beige"),
    "kem": ("Kem", "soft cream off-white"),
    "be": ("Be", "warm beige sand"),
    "xam": ("Xam", "heather medium grey"),
    "ghi": ("Ghi", "cool light heather grey"),
    "xam dam": ("Xam_Dam", "dark charcoal grey"),
    "xam nhat": ("Xam_Nhat", "light heather grey"),
    "nau": ("Nau", "dark chocolate brown"),
    "nau dam": ("Nau_Dam", "deep espresso dark brown"),
    "nau nhat": ("Nau_Nhat", "warm camel light brown"),
    "den": ("Den", "jet black"),
    "trang": ("Trang", "crisp off-white"),
    "navy": ("Navy", "deep navy blue"),
    "xanh navy": ("Navy", "deep navy blue"),
    "xanh than": ("Xanh_Than", "dark navy blue"),
    "xanh": ("Xanh", "rich classic blue"),
    "xanh duong": ("Xanh_Duong", "medium classic blue"),
    "xanh la": ("Xanh_La", "forest green"),
    "reu": ("Reu", "olive moss green"),
    "xanh reu": ("Xanh_Reu", "olive moss green"),
    "do": ("Do", "rich crimson burgundy red"),
    "do do": ("Do_Do", "deep wine burgundy red"),
    "hong": ("Hong", "muted dusty rose pink"),
    "vang": ("Vang", "warm mustard butter yellow"),
    "tim": ("Tim", "muted plum purple"),
    "cam": ("Cam", "warm terracotta orange"),
    "mac dinh": ("Mac_Dinh", "exact original color"),
}

# Title-cased Vietnamese display names for normalized keys
COLOR_DISPLAY_VN: dict[str, str] = {
    "mo": "Mơ",
    "kem": "Kem",
    "be": "Be",
    "xam": "Xám",
    "ghi": "Ghi",
    "xam dam": "Xám đậm",
    "xam nhat": "Xám nhạt",
    "nau": "Nâu",
    "nau dam": "Nâu đậm",
    "nau nhat": "Nâu nhạt",
    "den": "Đen",
    "trang": "Trắng",
    "navy": "Navy",
    "xanh navy": "Xanh Navy",
    "xanh than": "Xanh than",
    "xanh": "Xanh",
    "xanh duong": "Xanh dương",
    "xanh la": "Xanh lá",
    "reu": "Rêu",
    "xanh reu": "Xanh rêu",
    "do": "Đỏ",
    "do do": "Đỏ đô",
    "hong": "Hồng",
    "vang": "Vàng",
    "tim": "Tím",
    "cam": "Cam",
    "mac dinh": "Mặc định",
}


def strip_accents(text: str) -> str:
    """Convert Vietnamese text to ASCII lowercase without accents."""
    text = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", text)
    ascii_str = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", ascii_str).strip().lower()


def slugify_color(color_vn: str) -> str:
    """Return a clean ASCII folder/file slug for a Vietnamese color name."""
    key = strip_accents(color_vn)
    if key in COLOR_CATALOG:
        return COLOR_CATALOG[key][0]
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", key).strip("_")
    return "_".join(part.capitalize() for part in cleaned.split("_")) or "Mau"


def color_to_english(color_vn: str) -> str:
    """Map a Vietnamese color name to a precise English description for prompts."""
    key = strip_accents(color_vn)
    if key in COLOR_CATALOG:
        return COLOR_CATALOG[key][1]
    return f"{color_vn} color (matching the reference product image)"


def canonical_color_vn(raw_color: str) -> str:
    """Normalize raw Vietnamese color token."""
    key = strip_accents(raw_color)
    if key in COLOR_DISPLAY_VN:
        return COLOR_DISPLAY_VN[key]
    cleaned = raw_color.strip(" .;-/()[]")
    return cleaned[:1].upper() + cleaned[1:] if cleaned else "Mặc định"


def parse_note(note: str, category: str = "") -> ParsedNote:
    """Parse colors and mix-and-match instructions from the NOTE column."""
    raw = (note or "").strip()
    low = strip_accents(raw)

    colors: list[str] = []

    # 1. Extract explicit parenthesized color lists: "(mơ, xám, nâu)" or "(đen, be, trắng)"
    paren_matches = re.findall(r"\(([^)]+)\)", raw)
    for group in paren_matches:
        # Ignore non-color parentheticals like "(k có shopee)"
        group_low = strip_accents(group)
        if any(skip in group_low for skip in ("shopee", "tiktok", "link", "gio hang")):
            continue
        tokens = [t.strip() for t in re.split(r"[,;/+&]|(?:\bvà\b)", group, flags=re.IGNORECASE) if t.strip()]
        # Accept if tokens look like colors (at least one known color or multiple short tokens)
        if any(strip_accents(t) in COLOR_CATALOG for t in tokens) or (len(tokens) >= 2 and all(len(t) <= 18 for t in tokens)):
            for token in tokens:
                c = canonical_color_vn(token)
                if c not in colors:
                    colors.append(c)

    # 2. If no parenthesized colors, check for "màu: X, Y, Z" or standalone color mentions
    if not colors and raw:
        colon_match = re.search(r"m[aà]u\s*[:\-]\s*([^\n]+)", raw, flags=re.IGNORECASE)
        if colon_match:
            segment = colon_match.group(1)
            tokens = [t.strip() for t in re.split(r"[,;/+]", segment) if t.strip()]
            for token in tokens:
                if strip_accents(token) in COLOR_CATALOG:
                    c = canonical_color_vn(token)
                    if c not in colors:
                        colors.append(c)

    # 3. Check for "1 màu" without color name
    if not colors and re.search(r"\b1\s*mau\b", low):
        colors = ["Mặc định"]

    # 4. Detect mix-and-match ("phối") requirements
    wants_costyle = "phoi" in low
    wants_costyle_video = bool(wants_costyle and ("video" in low))
    wants_costyle_image = bool(wants_costyle and ("hinh" in low or "anh" in low or "phoi chung" in low or not wants_costyle_video))

    costyle_target: str | None = None
    if wants_costyle:
        cat_low = strip_accents(category)
        if "phoi" in low and ("voi ao" in low or "chung voi ao" in low):
            costyle_target = "Áo nam"
        elif "phoi" in low and ("voi quan" in low or "chung voi quan" in low):
            costyle_target = "Quần nam"
        elif "quan" in cat_low:
            costyle_target = "Áo nam"
        elif "ao" in cat_low:
            costyle_target = "Quần nam"

    return ParsedNote(
        colors=colors,
        wants_costyle_image=wants_costyle_image,
        wants_costyle_video=wants_costyle_video,
        costyle_target=costyle_target,
        raw_note=raw,
    )
