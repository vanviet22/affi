"""Matches product images to colors and classifies template images (single vs collage)."""

from __future__ import annotations

import colorsys
import json
import logging
import re
from pathlib import Path
from typing import Any

from PIL import Image

from .models import ColorAssignment, TemplateAsset
from .note_parser import color_to_english, slugify_color, strip_accents

logger = logging.getLogger(__name__)


# Approximate RGB prototypes for local fallback color matching
COLOR_RGB_PROTOTYPES: dict[str, tuple[int, int, int]] = {
    "mo": (222, 211, 194),
    "kem": (235, 228, 214),
    "be": (205, 190, 165),
    "trang": (240, 240, 238),
    "xam": (140, 143, 147),
    "ghi": (165, 168, 172),
    "xam dam": (80, 82, 86),
    "xam nhat": (185, 188, 192),
    "nau": (82, 58, 46),
    "nau dam": (58, 40, 32),
    "nau nhat": (152, 114, 82),
    "den": (32, 32, 36),
    "navy": (34, 48, 78),
    "xanh navy": (34, 48, 78),
    "xanh than": (32, 44, 72),
    "xanh": (52, 92, 148),
    "xanh duong": (62, 110, 175),
    "xanh la": (58, 108, 68),
    "reu": (88, 98, 68),
    "xanh reu": (88, 98, 68),
    "do": (152, 42, 46),
    "do do": (110, 32, 40),
    "hong": (205, 148, 158),
    "vang": (208, 174, 84),
    "tim": (118, 86, 138),
    "cam": (202, 112, 62),
}


def _is_promo_collage_sheet(img_path: Path) -> bool:
    """
    Detect promo/catalog graphic cards like IMG_8930.JPG that have a large pure-white
    sidebar (e.g., flat-lay color list next to a rounded portrait frame).
    """
    try:
        with Image.open(img_path) as im:
            im = im.convert("RGB").resize((120, 160))
            pixels = list(im.getdata())
            w, h = im.size
            # Check right 25% strip for near-pure-white background
            right_strip = [
                pixels[y * w + x]
                for y in range(h)
                for x in range(int(w * 0.78), w)
            ]
            white_ratio = sum(1 for r, g, b in right_strip if r > 245 and g > 245 and b > 245) / max(1, len(right_strip))
            return white_ratio > 0.52
    except Exception:
        return False


def _estimate_garment_rgb(img_path: Path, category: str = "") -> tuple[float, float, float]:
    """
    Estimate median RGB of the garment region (upper-center torso for tops,
    lower-center region for trousers), ignoring pure white background & skin tones.
    """
    with Image.open(img_path) as im:
        im = im.convert("RGB").resize((120, 160))
        w, h = im.size
        cat_low = strip_accents(category)
        if "quan" in cat_low:
            x0, x1, y0, y1 = int(w * 0.25), int(w * 0.75), int(h * 0.45), int(h * 0.88)
        else:
            x0, x1, y0, y1 = int(w * 0.22), int(w * 0.78), int(h * 0.28), int(h * 0.68)

        samples: list[tuple[int, int, int]] = []
        for y in range(y0, y1):
            for x in range(x0, x1):
                r, g, b = im.getpixel((x, y))
                # Skip bright white background pixels
                if r > 248 and g > 248 and b > 248:
                    continue
                samples.append((r, g, b))

        if not samples:
            return (128.0, 128.0, 128.0)

        rs = sorted(p[0] for p in samples)
        gs = sorted(p[1] for p in samples)
        bs = sorted(p[2] for p in samples)
        mid = len(samples) // 2
        return (float(rs[mid]), float(gs[mid]), float(bs[mid]))


def _color_distance(rgb1: tuple[float, float, float], rgb2: tuple[int, int, int]) -> float:
    """Weighted RGB + HSV perceptual color distance."""
    dr = rgb1[0] - rgb2[0]
    dg = rgb1[1] - rgb2[1]
    db = rgb1[2] - rgb2[2]
    rgb_dist = (0.30 * dr * dr + 0.59 * dg * dg + 0.11 * db * db) ** 0.5

    h1, s1, v1 = colorsys.rgb_to_hsv(rgb1[0] / 255.0, rgb1[1] / 255.0, rgb1[2] / 255.0)
    h2, s2, v2 = colorsys.rgb_to_hsv(rgb2[0] / 255.0, rgb2[1] / 255.0, rgb2[2] / 255.0)
    dh = min(abs(h1 - h2), 1.0 - abs(h1 - h2)) * 255.0
    hsv_dist = (dh * dh * min(s1, s2) * 2.0 + ((s1 - s2) * 180.0) ** 2 + ((v1 - v2) * 180.0) ** 2) ** 0.5
    return rgb_dist + 0.4 * hsv_dist


def _match_with_gemini_vision(
    colors_vn: list[str],
    image_paths: list[Path],
    product_name: str,
    category: str,
    api_key: str,
    model_name: str,
) -> dict[str, int] | None:
    """Use Gemini Vision (when GEMINI_API_KEY is configured) to map colors -> image index."""
    if not api_key or not image_paths:
        return None
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        parts: list[Any] = [
            f"You are analyzing product photos for an e-commerce fashion item.\n"
            f"Product: {product_name} (Category: {category})\n"
            f"Requested colors (in Vietnamese): {colors_vn}\n\n"
            f"Below are {len(image_paths)} candidate images numbered 0 to {len(image_paths) - 1}.\n"
            f"Pick the BEST SINGLE clean product/model image index for EACH requested color.\n"
            f"Strongly avoid multi-color promo catalog collages or size-chart graphics when a clean single-garment photo exists.\n"
            f'Return ONLY valid JSON mapping each exact Vietnamese color string to an integer index, e.g. {{"Mơ": 3, "Xám": 1, "Nâu": 2}}.'
        ]
        for idx, img_path in enumerate(image_paths):
            parts.append(f"Image index {idx} ({img_path.name}):")
            parts.append(
                types.Part.from_bytes(data=img_path.read_bytes(), mime_type="image/jpeg")
            )

        resp = client.models.generate_content(model=model_name, contents=parts)
        text = (resp.text or "").strip()
        m = re.search(r"\{[\s\S]*\}", text)
        if not m:
            return None
        parsed = json.loads(m.group(0))
        mapping: dict[str, int] = {}
        for color in colors_vn:
            idx = parsed.get(color)
            if isinstance(idx, int) and 0 <= idx < len(image_paths):
                mapping[color] = idx
        if len(mapping) == len(colors_vn):
            logger.info("Gemini Vision phân loại màu thành công: %s", mapping)
            return mapping
    except Exception as exc:
        logger.warning("Gemini Vision phân loại màu không khả dụng (%s), chuyển sang thuật toán cục bộ.", exc)
    return None


def match_colors_to_images(
    requested_colors: list[str],
    image_paths: list[Path],
    product_name: str = "",
    category: str = "",
    gemini_api_key: str = "",
    gemini_model: str = "gemini-2.5-flash",
) -> list[ColorAssignment]:
    """
    Assign each requested Vietnamese color to its best matching local product image.
    If requested_colors is empty, creates one color slot per non-promo product image.
    """
    if not image_paths:
        return []

    # Filter out promo catalog cards when enough clean single photos remain
    non_promo = [p for p in image_paths if not _is_promo_collage_sheet(p)]
    pool = non_promo if len(non_promo) >= max(1, len(requested_colors)) else list(image_paths)

    if not requested_colors:
        # Auto-mode when NOTE is empty (e.g., AFF_7)
        assignments: list[ColorAssignment] = []
        for idx, p in enumerate(pool[:4], start=1):
            label = f"Mau_{idx}" if len(pool) > 1 else "Mặc định"
            assignments.append(
                ColorAssignment(
                    color_vn=label,
                    color_slug=slugify_color(label),
                    color_en="exact garment color shown in the reference product image",
                    product_image=p,
                    source_name=p.name,
                    confidence=0.8,
                )
            )
        return assignments

    # 1. Try Gemini Vision first if user provided an API key
    vision_map = _match_with_gemini_vision(
        requested_colors, pool, product_name, category, gemini_api_key, gemini_model
    )
    if vision_map:
        return [
            ColorAssignment(
                color_vn=c,
                color_slug=slugify_color(c),
                color_en=color_to_english(c),
                product_image=pool[vision_map[c]],
                source_name=pool[vision_map[c]].name,
                confidence=0.98,
            )
            for c in requested_colors
        ]

    # 2. Local smart matching: filename match + HSV/RGB garment color distance (greedy bipartite)
    garment_rgbs = {p: _estimate_garment_rgb(p, category=category) for p in pool}
    used: set[Path] = set()
    assignments = []

    for color_vn in requested_colors:
        key = strip_accents(color_vn)
        chosen: Path | None = None
        conf = 0.75

        # 2a. Filename direct hint (e.g. "ao_nau.jpg", "mo.jpg")
        for p in pool:
            if p in used:
                continue
            name_norm = strip_accents(p.stem)
            if re.search(rf"(^|[^a-z]){re.escape(key)}([^a-z]|$)", name_norm):
                chosen = p
                conf = 0.95
                break

        # 2b. Perceptual color distance against garment crop
        if chosen is None:
            proto = COLOR_RGB_PROTOTYPES.get(key)
            candidates = [p for p in pool if p not in used] or list(pool)
            if proto is not None:
                chosen = min(candidates, key=lambda p: _color_distance(garment_rgbs[p], proto))
                conf = 0.80
            else:
                chosen = candidates[0]
                conf = 0.60

        used.add(chosen)
        assignments.append(
            ColorAssignment(
                color_vn=color_vn,
                color_slug=slugify_color(color_vn),
                color_en=color_to_english(color_vn),
                product_image=chosen,
                source_name=chosen.name,
                confidence=conf,
            )
        )

    return assignments


def detect_is_collage(img_path: Path) -> tuple[bool, int, int]:
    """
    Heuristic to distinguish 2x2 TikTok collage templates (like tpl_04) from clean
    single-frame portrait photos (like tpl_08, tpl_10).
    Checks sharp brightness/color seam along the exact vertical & horizontal midlines.
    """
    with Image.open(img_path) as im:
        w, h = im.size
        small = im.convert("RGB").resize((120, 200))
        sw, sh = small.size

        def avg_diff_vertical(x_col: int) -> float:
            total = 0.0
            for y in range(10, sh - 10):
                p1 = small.getpixel((x_col - 1, y))
                p2 = small.getpixel((x_col + 1, y))
                total += abs(p1[0] - p2[0]) + abs(p1[1] - p2[1]) + abs(p1[2] - p2[2])
            return total / (sh - 20)

        def avg_diff_horizontal(y_row: int) -> float:
            total = 0.0
            for x in range(10, sw - 10):
                p1 = small.getpixel((x, y_row - 1))
                p2 = small.getpixel((x, y_row + 1))
                total += abs(p1[0] - p2[0]) + abs(p1[1] - p2[1]) + abs(p1[2] - p2[2])
            return total / (sw - 20)

        mid_v = avg_diff_vertical(sw // 2)
        ref_v = (avg_diff_vertical(sw // 3) + avg_diff_vertical((2 * sw) // 3)) / 2.0 + 1.0
        mid_h = avg_diff_horizontal(sh // 2)
        ref_h = (avg_diff_horizontal(sh // 3) + avg_diff_horizontal((2 * sh) // 3)) / 2.0 + 1.0

        # A 2x2 collage has a strong discontinuity along BOTH the horizontal and vertical midlines
        both_strong_seams = (mid_h >= 85.0 and mid_v >= 70.0)
        both_sharp_ratios = (mid_v / ref_v > 2.0 and mid_h / ref_h > 2.0 and mid_h >= 65.0)
        is_collage = both_strong_seams or both_sharp_ratios
        return is_collage, w, h


def select_templates(
    template_paths: list[Path],
    count: int,
    prefer_single_frame: bool = True,
    mix_collage: bool = True,
) -> list[TemplateAsset]:
    """Classify and pick a diverse set of templates (single-frame first for best video results)."""
    assets: list[TemplateAsset] = []
    for p in template_paths:
        try:
            is_col, w, h = detect_is_collage(p)
            assets.append(TemplateAsset(path=p, source_name=p.name, is_collage=is_col, width=w, height=h))
        except Exception:
            continue

    singles = [a for a in assets if not a.is_collage]
    collages = [a for a in assets if a.is_collage]

    selected: list[TemplateAsset] = []
    if prefer_single_frame and singles:
        if mix_collage and collages and count >= 3:
            # e.g., for count=3: 2 single-frame + 1 collage lookbook
            selected.extend(singles[: count - 1])
            selected.append(collages[0])
        else:
            selected.extend(singles[:count])
        if len(selected) < count:
            for c in collages:
                if c not in selected:
                    selected.append(c)
                if len(selected) >= count:
                    break
    else:
        selected = assets[:count]

    return selected[:count]
