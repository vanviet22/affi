"""Prompt builder for photorealistic garment try-on images and TikTok fashion videos."""

from __future__ import annotations

from .models import ColorAssignment, ProductRow, TemplateAsset
from .note_parser import strip_accents


def _garment_role_en(category: str, product_name: str) -> tuple[str, str]:
    """Return (target_garment_phrase, keep_other_garments_phrase) based on product category."""
    cat_low = strip_accents(category)
    name_low = strip_accents(product_name)

    if "quan" in cat_low or name_low.startswith("quan"):
        return (
            "trousers / pants",
            "upper-body shirt/top, shoes, accessories",
        )
    if "doi" in cat_low or "bo" in name_low or "set" in name_low:
        return (
            "matching outfit garments",
            "shoes, bags, accessories",
        )
    return (
        "top / shirt / sweater",
        "pants/trousers, shoes, bags, accessories",
    )


def build_image_prompt(
    product: ProductRow,
    color: ColorAssignment,
    template: TemplateAsset,
    costyle_product_name: str | None = None,
) -> str:
    """Build a crisp, photorealistic garment-swap prompt for Google Flow Nano Banana."""
    garment_target, keep_others = _garment_role_en(product.category, product.product_name)

    layout_intro = (
        "Keep the EXACT 2x2 four-panel photo collage layout, male model identity, facial features, "
        "all four poses, background architecture, lighting, and camera perspective from the first reference image."
        if template.is_collage
        else "Keep the EXACT model identity, face, hairstyle, pose, expression, background environment, "
        "natural lighting, and candid smartphone framing from the first reference image."
    )

    panel_scope = "In ALL 4 panels, replace" if template.is_collage else "Replace"

    if costyle_product_name:
        swap_instruction = (
            f"{panel_scope} the model's outfit so they wear BOTH: "
            f"(1) the exact {color.color_en} {garment_target} ({product.product_name}) from the second reference image, "
            f"faithfully matching its fabric texture, cut, stitching, collar/buttons/waistband, and true color; AND "
            f"(2) the exact companion garment ({costyle_product_name}) from the third reference image, "
            f"styled together naturally as a cohesive Korean street-style outfit. "
            f"Preserve realistic fabric folds, natural shadows, body proportions, and original shoes/accessories."
        )
    else:
        swap_instruction = (
            f"{panel_scope} ONLY the model's {garment_target} with the exact {color.color_en} "
            f"{garment_target} ({product.product_name}) shown in the second reference image. "
            f"Faithfully reproduce the exact color tone ({color.color_en}), knit/fabric texture, "
            f"collar/neckline, buttons/details, sleeve or leg drape, and natural Korean relaxed fit. "
            f"Keep the original {keep_others} unchanged unless slight natural styling adjustments are needed."
        )

    cleanup = (
        "Remove ALL overlay text labels (such as 'Outfit 1', 'Outfit 2', 'Set 1', 'Set 4', Vietnamese captions) "
        "and ALL TikTok/social-media watermarks completely. "
        "Output a clean, sharp, photorealistic vertical 9:16 candid fashion photograph with zero text."
    )

    return f"{layout_intro} {swap_instruction} {cleanup}"


def build_video_prompt(
    product: ProductRow,
    color: ColorAssignment,
    is_costyle: bool = False,
) -> str:
    """Build a natural vertical TikTok fashion lookbook motion prompt for Google Flow Video."""
    garment_target, _ = _garment_role_en(product.category, product.product_name)

    motion_detail = (
        "The model stands casually and shifts weight smoothly from one foot to the other, "
        "gently turning their torso slightly left and right to showcase the clean drape, silhouette, "
        "and fabric movement of the trousers and full outfit."
        if "trousers" in garment_target
        else "The model gently shifts posture, gives a relaxed subtle smile, slightly adjusts the collar "
        "or sleeve cuff with one hand, and turns slightly so the natural knit/fabric texture, fit, "
        "and drape of the top catch the soft ambient light."
    )

    outfit_note = (
        f"Keep the complete styled outfit featuring the {color.color_en} {product.product_name} "
        f"100% consistent in color, texture, pattern, and details throughout every frame."
        if is_costyle
        else f"Keep the {color.color_en} {product.product_name} 100% consistent in exact color, "
        f"fabric texture, collar, buttons, and fit throughout every frame with zero morphing."
    )

    return (
        f"Authentic candid vertical 9:16 TikTok fashion lookbook video starting seamlessly from the first frame. "
        f"{motion_detail} {outfit_note} "
        f"Subtle handheld smartphone camera motion with a gentle slow push-in, realistic natural lighting, "
        f"crisp fabric detail, realistic skin and hand movement, no text, no watermarks, no sudden cuts."
    )
