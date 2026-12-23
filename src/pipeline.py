"""Main orchestrator & CLI for automated Affiliate image/video production."""

from __future__ import annotations

import argparse
import logging
import socket
import sys
import time
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table

from .browser_workspace import BrowserDriveClient, BrowserSheetsClient
from .color_matcher import match_colors_to_images, select_templates
from .config import AppConfig, load_config
from .drive_client import AffiliateDriveClient, normalize_image_to_jpg
from .flow_bot import FlowAuthRequiredError, FlowCreditLimitError, GoogleFlowBot
from .google_auth import get_google_credentials
from .models import ColorAssignment, ProductRow, TemplateAsset
from .note_parser import parse_note, strip_accents
from .prompt_builder import build_image_prompt, build_video_prompt
from .sheets_client import AffiliateSheetsClient
from .state_store import StateStore

console = Console()
logger = logging.getLogger("affi")


def setup_logging(logs_dir: Path) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / f"run_{datetime.now().strftime('%Y%m%d')}.log"

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))

    rich_handler = RichHandler(console=console, show_path=False, markup=False)
    rich_handler.setFormatter(logging.Formatter("%(message)s"))

    root.addHandler(file_handler)
    root.addHandler(rich_handler)


def wait_for_internet(timeout_sec: int = 120) -> bool:
    """Wait until internet connectivity is available (useful right after Windows boot)."""
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            socket.create_connection(("8.8.8.8", 53), timeout=3).close()
            return True
        except OSError:
            time.sleep(3)
    return False


def pick_costyle_companion(
    current: ProductRow,
    all_products: list[ProductRow],
    target_category: str,
    drive: AffiliateDriveClient,
    cache_dir: Path,
) -> tuple[ProductRow, Path] | None:
    """Find a complementary product (e.g., Áo nam for Quần nam) from the same Sheet and download 1 clean image."""
    target_norm = strip_accents(target_category)
    candidates = [
        p
        for p in all_products
        if p.code != current.code
        and p.is_actionable
        and strip_accents(p.category) == target_norm
    ]
    for cand in candidates:
        resolved = drive.resolve_product_folders(cand.input_folder_id or "", cand.template_folder_id)
        imgs = resolved["product_images"]
        if not imgs:
            continue
        raw_path = cache_dir / "costyle_cache" / cand.code / imgs[0].name
        jpg_path = cache_dir / "costyle_cache" / cand.code / f"{Path(imgs[0].name).stem}.jpg"
        if not jpg_path.exists():
            drive.download_file(imgs[0].id, raw_path)
            normalize_image_to_jpg(raw_path, jpg_path)
        return cand, jpg_path
    return None


def prepare_product_assets(
    product: ProductRow,
    drive: AffiliateDriveClient,
    cfg: AppConfig,
) -> tuple[list[ColorAssignment], list[TemplateAsset], dict]:
    """Download & normalize INPUT product images and sample templates for one AFF_X row."""
    resolved = drive.resolve_product_folders(product.input_folder_id or "", product.template_folder_id)
    prod_work = cfg.paths.work_dir / product.code
    raw_in_dir = prod_work / "input_raw"
    norm_in_dir = prod_work / "input_jpg"
    raw_tpl_dir = prod_work / "templates_raw"
    norm_tpl_dir = prod_work / "templates_jpg"

    # 1. Download & normalize all product color photos
    product_jpgs: list[Path] = []
    for df in resolved["product_images"]:
        raw_p = raw_in_dir / df.name
        jpg_p = norm_in_dir / f"{Path(df.name).stem}.jpg"
        if not jpg_p.exists():
            drive.download_file(df.id, raw_p)
            normalize_image_to_jpg(raw_p, jpg_p)
        product_jpgs.append(jpg_p)

    # 2. Download & normalize enough template candidates to pick diverse single + collage templates
    candidate_limit = max(12, cfg.generation.images_per_color * 4)
    template_jpgs: list[Path] = []
    for df in resolved["template_images"][:candidate_limit]:
        raw_p = raw_tpl_dir / df.name
        jpg_p = norm_tpl_dir / f"{Path(df.name).stem}.jpg"
        if not jpg_p.exists():
            drive.download_file(df.id, raw_p)
            normalize_image_to_jpg(raw_p, jpg_p)
        template_jpgs.append(jpg_p)

    parsed = parse_note(product.note, product.category)
    color_assignments = match_colors_to_images(
        requested_colors=parsed.colors,
        image_paths=product_jpgs,
        product_name=product.product_name,
        category=product.category,
        gemini_api_key=cfg.gemini_api_key,
        gemini_model=cfg.gemini_vision_model,
    )

    templates = select_templates(
        template_paths=template_jpgs,
        count=cfg.generation.images_per_color,
        prefer_single_frame=cfg.generation.prefer_single_frame_templates,
        mix_collage=cfg.generation.mix_collage_templates,
    )

    return color_assignments, templates, resolved


def upload_product_outputs(
    product: ProductRow,
    resolved: dict,
    local_outputs: list[tuple[str, str, Path]],
    drive: AffiliateDriveClient,
    cfg: AppConfig,
    state: StateStore,
) -> int:
    """Upload generated images and videos to AFF_X/OUTPUT/ according to configured layout."""
    output_folder_id = resolved.get("output_folder_id")
    if not output_folder_id:
        # Layout B (flat AFF_X folder): create OUTPUT/ automatically
        parent_root = product.output_folder_id or resolved["root_folder_id"]
        output_folder_id = drive.find_or_create_folder(parent_root, "OUTPUT")

    subfolder_cache: dict[str, str] = {}
    uploaded_count = 0

    for color_slug, kind, local_path in local_outputs:
        if not local_path.exists():
            continue

        if cfg.generation.output_layout == "by_color":
            target_key = color_slug
            if target_key not in subfolder_cache:
                subfolder_cache[target_key] = drive.find_or_create_folder(output_folder_id, color_slug)
            dest_folder_id = subfolder_cache[target_key]
        elif cfg.generation.output_layout == "by_type":
            target_key = "Hinh_anh" if kind == "image" else "Video"
            if target_key not in subfolder_cache:
                subfolder_cache[target_key] = drive.find_or_create_folder(output_folder_id, target_key)
            dest_folder_id = subfolder_cache[target_key]
        else:
            dest_folder_id = output_folder_id

        drive.upload_file(local_path, dest_folder_id, overwrite_same_name=True)
        state.mark_uploaded(product.code, local_path.name)
        uploaded_count += 1
        logger.info("Đã tải lên Drive [%s/%s]: %s", product.code, target_key if cfg.generation.output_layout != "flat" else "OUTPUT", local_path.name)

    return uploaded_count


def process_single_product(
    product: ProductRow,
    all_products: list[ProductRow],
    sheets: AffiliateSheetsClient,
    drive: AffiliateDriveClient,
    flow_bot: GoogleFlowBot | None,
    cfg: AppConfig,
    state: StateStore,
    dry_run: bool = False,
    images_only: bool = False,
    videos_only: bool = False,
) -> bool:
    """Run full pipeline for one AFF_X product row."""
    logger.info("============================================================")
    logger.info("BẮT ĐẦU XỬ LÝ %s — %s (%s)", product.code, product.product_name, product.category)
    logger.info("NOTE: %s", product.note or "(trống)")

    color_assignments, templates, resolved = prepare_product_assets(product, drive, cfg)
    parsed = parse_note(product.note, product.category)

    if not color_assignments:
        logger.warning("[%s] Không có ảnh sản phẩm trong thư mục Input -> bỏ qua.", product.code)
        return False
    if not templates:
        logger.warning("[%s] Không tìm thấy ảnh mẫu trong thư mục Mẫu -> bỏ qua.", product.code)
        return False

    # Optional co-style companion item from another AFF_* row
    costyle_companion: tuple[ProductRow, Path] | None = None
    if parsed.wants_costyle_image and parsed.costyle_target:
        costyle_companion = pick_costyle_companion(
            product, all_products, parsed.costyle_target, drive, cfg.paths.work_dir
        )
        if costyle_companion:
            logger.info("[%s] Tự động chọn đồ phối kèm: %s (%s)",
                        product.code, costyle_companion[0].code, costyle_companion[0].product_name)

    # Print dry-run / execution plan table
    table = Table(title=f"Kế hoạch tạo nội dung — {product.code}")
    table.add_column("Màu", style="cyan")
    table.add_column("Ảnh SP gốc", style="green")
    table.add_column("Số ảnh", justify="right")
    table.add_column("Số video", justify="right")
    for c in color_assignments:
        img_n = len(templates) + (cfg.generation.costyle_images_per_color if costyle_companion else 0)
        vid_n = 0 if images_only or not cfg.flow.video.enabled else cfg.generation.videos_per_color
        table.add_row(f"{c.color_vn} ({c.color_slug})", c.source_name, str(0 if videos_only else img_n), str(vid_n))
    console.print(table)

    if dry_run:
        return True

    assert flow_bot is not None

    # Mark row "Đang ghép AI" on Google Sheets
    sheets.update_status(product.row_index, cfg.sheet.status_in_progress)
    state.mark_product_status(product.code, "in_progress")

    saved_url = state.get_product(product.code).get("flow_project_url", "")
    project_url = flow_bot.open_or_create_project(
        f"{product.code} - {product.product_name}",
        existing_url=saved_url,
    )
    state.set_flow_project(product.code, project_url)

    out_root = cfg.paths.work_dir / product.code / "output"
    local_outputs: list[tuple[str, str, Path]] = []

    for color in color_assignments:
        color_out_dir = out_root / color.color_slug
        color_out_dir.mkdir(parents=True, exist_ok=True)
        generated_single_images: list[Path] = []

        # --- PHASE 1: IMAGES ---
        if cfg.flow.image.enabled and not videos_only:
            for idx, tpl in enumerate(templates, start=1):
                job_id = f"{color.color_slug}_img_{idx}"
                dest_img = color_out_dir / f"{product.code}_{color.color_slug}_anh_{idx}.png"

                existing = state.is_job_done(product.code, job_id)
                if existing:
                    logger.info("[%s] Đã có sẵn checkpoint %s -> bỏ qua tạo lại.", product.code, job_id)
                    saved_img = existing
                else:
                    prompt = build_image_prompt(product, color, tpl)
                    saved_img = _retry_call(
                        lambda: flow_bot.generate_image([tpl.path, color.product_image], prompt, dest_img),
                        retries=cfg.daemon.max_retries,
                        label=job_id,
                    )
                    state.mark_job_done(product.code, job_id, saved_img)

                local_outputs.append((color.color_slug, "image", saved_img))
                if not tpl.is_collage:
                    generated_single_images.append(saved_img)

            # Optional co-style image ("phối với áo/quần của mình")
            if costyle_companion and cfg.generation.costyle_images_per_color > 0:
                comp_row, comp_img = costyle_companion
                tpl = templates[0]
                job_id = f"{color.color_slug}_costyle_1"
                dest_img = color_out_dir / f"{product.code}_{color.color_slug}_phoi_{comp_row.code}.png"
                existing = state.is_job_done(product.code, job_id)
                if existing:
                    saved_img = existing
                else:
                    prompt = build_image_prompt(
                        product, color, tpl, costyle_product_name=comp_row.product_name
                    )
                    saved_img = _retry_call(
                        lambda: flow_bot.generate_image(
                            [tpl.path, color.product_image, comp_img], prompt, dest_img
                        ),
                        retries=cfg.daemon.max_retries,
                        label=job_id,
                    )
                    state.mark_job_done(product.code, job_id, saved_img)
                local_outputs.append((color.color_slug, "image", saved_img))

        # --- PHASE 2: VIDEOS ---
        if cfg.flow.video.enabled and not images_only:
            # Prefer a single-frame generated image for best video continuity; fallback to product image
            frame_source = generated_single_images[0] if generated_single_images else color.product_image
            for v_idx in range(1, cfg.generation.videos_per_color + 1):
                job_id = f"{color.color_slug}_vid_{v_idx}"
                dest_vid = color_out_dir / f"{product.code}_{color.color_slug}_video_{v_idx}.mp4"

                existing = state.is_job_done(product.code, job_id)
                if existing:
                    logger.info("[%s] Đã có sẵn checkpoint %s -> không tốn thêm tín dụng.", product.code, job_id)
                    saved_vid = existing
                else:
                    vid_prompt = build_video_prompt(product, color, is_costyle=bool(costyle_companion))
                    saved_vid, cost = _retry_call(
                        lambda: flow_bot.generate_video(frame_source, vid_prompt, dest_vid),
                        retries=cfg.daemon.max_retries,
                        label=job_id,
                    )
                    state.record_credits(cost)
                    state.mark_job_done(product.code, job_id, saved_vid)

                local_outputs.append((color.color_slug, "video", saved_vid))

    # --- PHASE 3: UPLOAD TO DRIVE & UPDATE SHEET ---
    uploaded = upload_product_outputs(product, resolved, local_outputs, drive, cfg, state)
    sheets.update_status(product.row_index, cfg.sheet.status_done)
    sheets.fill_date_if_empty(product)
    state.mark_product_status(product.code, "done")
    logger.info("HOÀN TẤT %s: đã tải lên %d file vào OUTPUT/ và đổi Sheet sang '%s'.",
                product.code, uploaded, cfg.sheet.status_done)
    return True


def _retry_call(fn, retries: int, label: str):
    last_err: Exception | None = None
    for attempt in range(1, retries + 2):
        try:
            return fn()
        except (FlowCreditLimitError, FlowAuthRequiredError):
            raise
        except Exception as exc:
            last_err = exc
            logger.warning("[%s] Lần thử %d thất bại: %s", label, attempt, exc)
            if attempt <= retries:
                time.sleep(5)
    assert last_err is not None
    raise last_err


def _use_api_workspace(cfg: AppConfig) -> bool:
    mode = cfg.sheet.workspace_mode.lower()
    if mode == "api":
        return True
    if mode == "browser":
        return False
    return cfg.paths.credentials_file.exists()


def _execute_queue(
    cfg: AppConfig,
    sheets,
    drive,
    flow_bot: GoogleFlowBot | None,
    target_code: str | None,
    dry_run: bool,
    images_only: bool,
    videos_only: bool,
) -> int:
    state = StateStore(cfg.paths.work_dir / "state.json")
    all_products = sheets.fetch_products()
    allowed_statuses = {strip_accents(s) for s in cfg.sheet.process_statuses}

    if target_code:
        queue = [p for p in all_products if p.code.upper() == target_code.upper() and p.is_actionable]
    else:
        queue = [
            p
            for p in all_products
            if p.is_actionable and strip_accents(p.ai_status) in allowed_statuses
        ]

    if cfg.generation.max_products_per_run > 0:
        queue = queue[: cfg.generation.max_products_per_run]

    if not queue:
        logger.info("Không có sản phẩm nào đang ở trạng thái %s cần xử lý.", cfg.sheet.process_statuses)
        return 0

    logger.info("Tìm thấy %d sản phẩm cần xử lý: %s", len(queue), [p.code for p in queue])

    processed = 0
    for product in queue:
        try:
            ok = process_single_product(
                product, all_products, sheets, drive, flow_bot, cfg, state,
                dry_run=dry_run, images_only=images_only, videos_only=videos_only,
            )
            if ok:
                processed += 1
        except FlowCreditLimitError as exc:
            logger.warning("Dừng vòng chạy do chạm ngưỡng bảo vệ tín dụng: %s", exc)
            break
        except Exception as exc:
            logger.exception("Lỗi khi xử lý %s: %s", product.code, exc)
            continue

    return processed


def run_cycle(
    cfg: AppConfig,
    target_code: str | None = None,
    dry_run: bool = False,
    images_only: bool = False,
    videos_only: bool = False,
    interactive_auth: bool = False,
    minimized: bool = False,
) -> int:
    """Execute one full scan-and-process cycle over the Google Sheet."""
    if _use_api_workspace(cfg):
        logger.info("Chế độ Google Workspace: API chính thức (credentials.json).")
        creds = get_google_credentials(
            cfg.paths.credentials_file, cfg.paths.token_file, interactive=interactive_auth
        )
        sheets = AffiliateSheetsClient(creds, cfg.sheet)
        drive = AffiliateDriveClient(creds)
        if dry_run:
            return _execute_queue(cfg, sheets, drive, None, target_code, True, images_only, videos_only)
        with GoogleFlowBot(cfg.flow, debug_dir=cfg.paths.logs_dir / "debug", minimized=minimized) as bot:
            bot.ensure_logged_in(interactive=interactive_auth)
            return _execute_queue(cfg, sheets, drive, bot, target_code, False, images_only, videos_only)

    # Zero-config mode: reuse the exact same signed-in Chrome profile for Flow + Sheets + Drive!
    logger.info("Chế độ Google Workspace: trực tiếp qua phiên Chrome đã đăng nhập (không cần credentials.json).")
    with GoogleFlowBot(cfg.flow, debug_dir=cfg.paths.logs_dir / "debug", minimized=minimized) as bot:
        bot.ensure_logged_in(interactive=interactive_auth)
        sheets = BrowserSheetsClient(bot.context, cfg.sheet, cfg.paths.work_dir)
        drive = BrowserDriveClient(bot.context, cfg.paths.work_dir)
        return _execute_queue(cfg, sheets, drive, bot, target_code, dry_run, images_only, videos_only)


def run_login_setup(cfg: AppConfig) -> None:
    """Interactive 1-time login wizard for Chrome (Google Flow + Sheets + Drive)."""
    if cfg.paths.credentials_file.exists():
        console.rule("[bold green]BƯỚC 1/2: Đăng nhập Google Sheets & Drive API")
        get_google_credentials(cfg.paths.credentials_file, cfg.paths.token_file, interactive=True)
        console.print("[green]✓ Đã lưu phiên Google Sheets & Drive API (token.json)![/green]")

    console.rule("[bold green]Đăng nhập tài khoản Gmail Pro trên Google Chrome (Google Flow + Sheet + Drive)")
    with GoogleFlowBot(cfg.flow, debug_dir=cfg.paths.logs_dir / "debug", minimized=False) as bot:
        bot.ensure_logged_in(interactive=True, wait_timeout_sec=600)
        try:
            sheets = BrowserSheetsClient(bot.context, cfg.sheet, cfg.paths.work_dir)
            rows = sheets.fetch_products()
            console.print(f"[green]✓ Đọc được Google Sheet thành công ({len(rows)} dòng)! Phiên Chrome đã sẵn sàng chạy ngầm.[/green]")
        except Exception as exc:
            console.print(
                f"[yellow]! Đã đăng nhập Google Flow, nhưng tài khoản này chưa mở được Sheet ({exc}). "
                "Hãy đảm bảo Sheet và thư mục Drive đã chia sẻ quyền Sửa cho nick Gmail Pro này![/yellow]"
            )


def main() -> int:
    parser = argparse.ArgumentParser(description="Tự động tạo ảnh & video Affiliate trên Google Flow.")
    parser.add_argument("--config", help="Đường dẫn tới file config.yaml")
    parser.add_argument("--login", action="store_true", help="Chạy trình cài đặt đăng nhập 1 lần (Google API + Flow)")
    parser.add_argument("--once", action="store_true", help="Chạy 1 lượt rồi thoát (mặc định)")
    parser.add_argument("--watch", action="store_true", help="Chế độ chạy nền khi bật máy (tự kiểm tra Sheet định kỳ)")
    parser.add_argument("--code", help="Chỉ chạy duy nhất 1 mã sản phẩm (ví dụ: AFF_1)")
    parser.add_argument("--dry-run", action="store_true", help="Chỉ kiểm tra Sheet, Drive và kế hoạch màu, không mở Flow")
    parser.add_argument("--images-only", action="store_true", help="Chỉ tạo ảnh (0 tín dụng), bỏ qua video")
    parser.add_argument("--videos-only", action="store_true", help="Chỉ tạo video từ ảnh đã ghép")
    parser.add_argument("--reset", help="Xóa checkpoint nội bộ của 1 mã (ví dụ: --reset AFF_1)")
    args = parser.parse_args()

    cfg = load_config(args.config)
    setup_logging(cfg.paths.logs_dir)

    if args.reset:
        StateStore(cfg.paths.work_dir / "state.json").reset_product(args.reset.upper())
        logger.info("Đã xóa checkpoint cục bộ của %s.", args.reset.upper())
        return 0

    if args.login:
        run_login_setup(cfg)
        return 0

    if args.watch:
        logger.info("Chế độ TỰ ĐỘNG CHẠY NGẦM KHI BẬT MÁY đang khởi động (đợi mạng ổn định %ds)...", cfg.daemon.startup_delay_sec)
        time.sleep(cfg.daemon.startup_delay_sec)
        if not wait_for_internet(120):
            logger.error("Không có kết nối Internet sau 120s -> tạm dừng vòng đầu.")
        while True:
            try:
                run_cycle(
                    cfg,
                    target_code=args.code,
                    dry_run=args.dry_run,
                    images_only=args.images_only,
                    videos_only=args.videos_only,
                    interactive_auth=False,
                    minimized=cfg.flow.start_minimized_in_watch,
                )
            except FlowAuthRequiredError as exc:
                logger.error("%s", exc)
            except Exception as exc:
                logger.exception("Lỗi trong vòng lặp tự động: %s", exc)

            wait_min = max(1, cfg.daemon.poll_interval_minutes)
            logger.info("Đang nghỉ %d phút trước khi kiểm tra Sheet lần tiếp theo...", wait_min)
            time.sleep(wait_min * 60)
    else:
        run_cycle(
            cfg,
            target_code=args.code,
            dry_run=args.dry_run,
            images_only=args.images_only,
            videos_only=args.videos_only,
            interactive_auth=True,
        )
        return 0


if __name__ == "__main__":
    sys.exit(main())
