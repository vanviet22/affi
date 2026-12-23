"""Unit tests verifying NOTE parsing, color matching, collage detection, prompts, and state store."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from src.browser_workspace import parse_products_from_xlsx
from src.color_matcher import detect_is_collage, match_colors_to_images, select_templates
from src.config import load_config
from src.models import ColorAssignment, ProductRow, TemplateAsset
from src.note_parser import parse_note, slugify_color
from src.prompt_builder import build_image_prompt, build_video_prompt
from src.sheets_client import extract_cell_link, extract_drive_id
from src.state_store import StateStore


class TestNoteParser(unittest.TestCase):
    def test_aff1_three_colors(self) -> None:
        parsed = parse_note("Làm 3 màu (mơ, xám, nâu)", "Áo nam")
        self.assertEqual(parsed.colors, ["Mơ", "Xám", "Nâu"])
        self.assertFalse(parsed.wants_costyle_image)
        self.assertEqual([slugify_color(c) for c in parsed.colors], ["Mo", "Xam", "Nau"])

    def test_aff2_pants_with_costyle_top(self) -> None:
        parsed = parse_note("2 màu (đen, trắng)\nthêm hình phối với áo của mình", "Quần nam")
        self.assertEqual(parsed.colors, ["Đen", "Trắng"])
        self.assertTrue(parsed.wants_costyle_image)
        self.assertEqual(parsed.costyle_target, "Áo nam")

    def test_aff4_three_colors_costyle_cart(self) -> None:
        parsed = parse_note("3 màu (đen, be, trắng)\nPhối chung với áo trong giỏ hàng của mình", "Quần nam")
        self.assertEqual(parsed.colors, ["Đen", "Be", "Trắng"])
        self.assertTrue(parsed.wants_costyle_image)
        self.assertEqual(parsed.costyle_target, "Áo nam")

    def test_aff5_four_colors_costyle_pants(self) -> None:
        parsed = parse_note("4 màu (mơ, xám, xanh, đen)\nthêm hình phối với quần của mình", "Áo nam")
        self.assertEqual(parsed.colors, ["Mơ", "Xám", "Xanh", "Đen"])
        self.assertTrue(parsed.wants_costyle_image)
        self.assertEqual(parsed.costyle_target, "Quần nam")

    def test_aff11_single_color_video_costyle(self) -> None:
        parsed = parse_note("1 màu, thêm ảnh/video phối với quần", "Áo nam")
        self.assertEqual(parsed.colors, ["Mặc định"])
        self.assertTrue(parsed.wants_costyle_image)
        self.assertTrue(parsed.wants_costyle_video)
        self.assertEqual(parsed.costyle_target, "Quần nam")

    def test_aff7_empty_note(self) -> None:
        parsed = parse_note("", "Áo nam")
        self.assertEqual(parsed.colors, [])
        self.assertFalse(parsed.wants_costyle_image)


class TestSmartChipExtraction(unittest.TestCase):
    def test_extract_smart_chip_drive_id(self) -> None:
        cell = {
            "formattedValue": "AFF_1",
            "chipRuns": [
                {
                    "chip": {
                        "richLinkProperties": {
                            "mimeType": "application/vnd.google-apps.folder",
                            "uri": "https://drive.google.com/drive/folders/1WmoxiiS32kuOcvR8PfZhlp7NcIsQnjVb?usp=drive_link",
                        }
                    }
                }
            ],
        }
        uri = extract_cell_link(cell)
        self.assertEqual(extract_drive_id(uri), "1WmoxiiS32kuOcvR8PfZhlp7NcIsQnjVb")

    def test_xlsx_export_preserves_smart_chips(self) -> None:
        sample_xlsx = Path(r"d:\Affi\work\test_export.xlsx")
        if not sample_xlsx.exists():
            return
        cfg = load_config()
        rows = parse_products_from_xlsx(sample_xlsx, cfg.sheet)
        by_code = {r.code: r for r in rows}
        self.assertIn("AFF_1", by_code)
        self.assertEqual(by_code["AFF_1"].input_folder_id, "1WmoxiiS32kuOcvR8PfZhlp7NcIsQnjVb")
        self.assertEqual(by_code["AFF_1"].template_folder_id, "1g98XZadFdAcPzQRPepNJxs87MLKSYBi2")
        self.assertEqual(by_code["AFF_2"].input_folder_id, "1x-0SPU3o-eYAqr719vEkMUcZ5bWCC_ui")


class TestColorMatcherAndTemplates(unittest.TestCase):
    def test_real_aff1_images_if_present(self) -> None:
        """If AFF_1 sample inputs exist locally from earlier inspection, verify exact color mapping!"""
        inp = Path(r"d:\Affi\AFF_1\input")
        if not inp.exists():
            return
        imgs = sorted(inp.glob("*.JPG"))
        if len(imgs) < 4:
            return

        matches = match_colors_to_images(
            requested_colors=["Mơ", "Xám", "Nâu"],
            image_paths=imgs,
            product_name="Áo Polo len dệt kim Hàn Quốc",
            category="Áo nam",
        )
        mapped = {m.color_vn: m.source_name for m in matches}
        # IMG_8930.JPG is the promo collage sheet; must be skipped!
        self.assertNotIn("IMG_8930.JPG", mapped.values())
        self.assertEqual(mapped["Mơ"], "IMG_8933.JPG")
        self.assertEqual(mapped["Xám"], "IMG_8931.JPG")
        self.assertEqual(mapped["Nâu"], "IMG_8932.JPG")

    def test_synthetic_color_and_collage_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            # Create synthetic solid-color product images
            p_black = td / "p1.jpg"
            p_white = td / "p2.jpg"
            p_brown = td / "p3.jpg"
            Image.new("RGB", (200, 300), (25, 25, 28)).save(p_black)
            Image.new("RGB", (200, 300), (236, 236, 234)).save(p_white)
            Image.new("RGB", (200, 300), (80, 54, 42)).save(p_brown)

            assigned = match_colors_to_images(["Đen", "Trắng", "Nâu"], [p_black, p_white, p_brown])
            mapping = {a.color_vn: a.product_image.name for a in assigned}
            self.assertEqual(mapping, {"Đen": "p1.jpg", "Trắng": "p2.jpg", "Nâu": "p3.jpg"})

            # Create single smooth image vs 2x2 collage with high-contrast seam
            single = td / "single.jpg"
            Image.new("RGB", (300, 500), (140, 140, 140)).save(single)
            collage = td / "collage.jpg"
            im_c = Image.new("RGB", (300, 500), (20, 20, 20))
            draw = ImageDraw.Draw(im_c)
            draw.rectangle([0, 0, 149, 249], fill=(230, 230, 230))
            draw.rectangle([150, 250, 299, 499], fill=(220, 220, 220))
            im_c.save(collage)

            self.assertFalse(detect_is_collage(single)[0])
            self.assertTrue(detect_is_collage(collage)[0])

            picked = select_templates([collage, single], count=2, prefer_single_frame=True)
            self.assertEqual(picked[0].source_name, "single.jpg")


class TestPromptsAndState(unittest.TestCase):
    def test_prompts_and_checkpoint_store(self) -> None:
        cfg = load_config()
        self.assertEqual(cfg.sheet.spreadsheet_id, "1e2KLPPR8aHC0Z3iMLk3FFEvI8QS22hGDQGmhnE87ng4")

        prod = ProductRow(
            row_index=5,
            code="AFF_1",
            date_str="",
            category="Áo nam",
            product_name="Áo Polo len dệt kim Hàn Quốc",
            source_link="",
            note="Làm 3 màu (mơ, xám, nâu)",
            template_folder_id="tpl",
            input_folder_id="inp",
            ai_status="Chờ làm",
            output_folder_id="inp",
            feedback="",
        )
        color = ColorAssignment("Mơ", "Mo", "warm cream apricot beige", Path("mo.jpg"), "mo.jpg")
        tpl = TemplateAsset(Path("tpl.jpg"), "tpl.jpg", is_collage=False)

        img_prompt = build_image_prompt(prod, color, tpl)
        self.assertIn("warm cream apricot beige", img_prompt)
        self.assertIn("Remove ALL overlay text", img_prompt)

        vid_prompt = build_video_prompt(prod, color)
        self.assertIn("9:16", vid_prompt)

        with tempfile.TemporaryDirectory() as tmp:
            st = StateStore(Path(tmp) / "state.json")
            out_file = Path(tmp) / "sample.png"
            out_file.write_bytes(b"x" * 2048)
            st.mark_job_done("AFF_1", "Mo_img_1", out_file)
            self.assertEqual(st.is_job_done("AFF_1", "Mo_img_1"), out_file)
            self.assertEqual(st.record_credits(24), 24)
            st.reset_product("AFF_1")
            self.assertIsNone(st.is_job_done("AFF_1", "Mo_img_1"))


if __name__ == "__main__":
    unittest.main()
