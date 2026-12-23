"""Configuration loader for the Affiliate automation pipeline."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass
class SheetConfig:
    spreadsheet_id: str
    sheet_name: str = "Quan_Ly_Affiliate"
    sheet_gid: int = 2092000682
    workspace_mode: str = "auto"
    header_row: int = 4
    data_start_row: int = 5
    status_pending: str = "Chờ làm"
    status_in_progress: str = "Đang ghép AI"
    status_done: str = "Đã xong"
    status_needs_fix: str = "Cần sửa lại"
    process_statuses: list[str] = field(default_factory=lambda: ["Chờ làm"])
    fill_date_on_done: bool = True


@dataclass
class GenerationConfig:
    images_per_color: int = 3
    videos_per_color: int = 1
    costyle_images_per_color: int = 1
    max_products_per_run: int = 0
    output_layout: str = "by_color"
    prefer_single_frame_templates: bool = True
    mix_collage_templates: bool = True


@dataclass
class FlowImageConfig:
    enabled: bool = True
    aspect_ratio: str = "9:16"
    model: str = "Nano Banana 2.1"
    reasoning_level: str = "Cao"
    count: int = 1
    require_zero_credit: bool = True
    timeout_sec: int = 180


@dataclass
class FlowVideoConfig:
    enabled: bool = True
    mode: str = "Khung hình"
    aspect_ratio: str = "9:16"
    model: str = "Veo 3.1 - Lite"
    resolution: str = "720p"
    duration_sec: int = 8
    count: int = 1
    timeout_sec: int = 360
    max_credits_per_run: int = 240


@dataclass
class FlowConfig:
    url: str = "https://flow.google.com/"
    chrome_profile_dir: Path = BASE_DIR / "chrome_profile"
    headless: bool = False
    start_minimized_in_watch: bool = True
    viewport_width: int = 1280
    viewport_height: int = 860
    image: FlowImageConfig = field(default_factory=FlowImageConfig)
    video: FlowVideoConfig = field(default_factory=FlowVideoConfig)


@dataclass
class DaemonConfig:
    poll_interval_minutes: int = 30
    startup_delay_sec: int = 20
    max_retries: int = 2


@dataclass
class PathsConfig:
    work_dir: Path = BASE_DIR / "work"
    logs_dir: Path = BASE_DIR / "logs"
    credentials_file: Path = BASE_DIR / "credentials.json"
    token_file: Path = BASE_DIR / "token.json"


@dataclass
class AppConfig:
    base_dir: Path
    sheet: SheetConfig
    generation: GenerationConfig
    flow: FlowConfig
    daemon: DaemonConfig
    paths: PathsConfig
    gemini_api_key: str = ""
    gemini_vision_model: str = "gemini-2.5-flash"


def _resolve_path(raw: str | Path, base_dir: Path) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (base_dir / p)


def load_config(config_path: str | Path | None = None) -> AppConfig:
    """Load configuration from config.yaml and .env."""
    base_dir = BASE_DIR
    env_path = base_dir / ".env"
    if env_path.exists():
        load_dotenv(env_path)

    cfg_file = Path(config_path) if config_path else (base_dir / "config.yaml")
    if not cfg_file.exists():
        raise FileNotFoundError(f"Không tìm thấy file cấu hình: {cfg_file}")

    with cfg_file.open("r", encoding="utf-8") as f:
        raw: dict[str, Any] = yaml.safe_load(f) or {}

    sheet_raw = raw.get("google_sheet", {})
    gen_raw = raw.get("generation", {})
    flow_raw = raw.get("flow", {})
    img_raw = flow_raw.get("image", {})
    vid_raw = flow_raw.get("video", {})
    daemon_raw = raw.get("daemon", {})
    paths_raw = raw.get("paths", {})

    sheet = SheetConfig(
        spreadsheet_id=sheet_raw["spreadsheet_id"],
        sheet_name=sheet_raw.get("sheet_name", "Quan_Ly_Affiliate"),
        sheet_gid=int(sheet_raw.get("sheet_gid", 2092000682)),
        workspace_mode=str(sheet_raw.get("workspace_mode", "auto")),
        header_row=int(sheet_raw.get("header_row", 4)),
        data_start_row=int(sheet_raw.get("data_start_row", 5)),
        status_pending=sheet_raw.get("status_pending", "Chờ làm"),
        status_in_progress=sheet_raw.get("status_in_progress", "Đang ghép AI"),
        status_done=sheet_raw.get("status_done", "Đã xong"),
        status_needs_fix=sheet_raw.get("status_needs_fix", "Cần sửa lại"),
        process_statuses=list(sheet_raw.get("process_statuses", ["Chờ làm"])),
        fill_date_on_done=bool(sheet_raw.get("fill_date_on_done", True)),
    )

    generation = GenerationConfig(
        images_per_color=int(gen_raw.get("images_per_color", 3)),
        videos_per_color=int(gen_raw.get("videos_per_color", 1)),
        costyle_images_per_color=int(gen_raw.get("costyle_images_per_color", 1)),
        max_products_per_run=int(gen_raw.get("max_products_per_run", 0)),
        output_layout=str(gen_raw.get("output_layout", "by_color")),
        prefer_single_frame_templates=bool(gen_raw.get("prefer_single_frame_templates", True)),
        mix_collage_templates=bool(gen_raw.get("mix_collage_templates", True)),
    )

    flow = FlowConfig(
        url=str(flow_raw.get("url", "https://flow.google.com/")),
        chrome_profile_dir=_resolve_path(flow_raw.get("chrome_profile_dir", "chrome_profile"), base_dir),
        headless=bool(flow_raw.get("headless", False)),
        start_minimized_in_watch=bool(flow_raw.get("start_minimized_in_watch", True)),
        viewport_width=int(flow_raw.get("viewport_width", 1280)),
        viewport_height=int(flow_raw.get("viewport_height", 860)),
        image=FlowImageConfig(
            enabled=bool(img_raw.get("enabled", True)),
            aspect_ratio=str(img_raw.get("aspect_ratio", "9:16")),
            model=str(img_raw.get("model", "Nano Banana 2.1")),
            reasoning_level=str(img_raw.get("reasoning_level", "Cao")),
            count=int(img_raw.get("count", 1)),
            require_zero_credit=bool(img_raw.get("require_zero_credit", True)),
            timeout_sec=int(img_raw.get("timeout_sec", 180)),
        ),
        video=FlowVideoConfig(
            enabled=bool(vid_raw.get("enabled", True)),
            mode=str(vid_raw.get("mode", "Khung hình")),
            aspect_ratio=str(vid_raw.get("aspect_ratio", "9:16")),
            model=str(vid_raw.get("model", "Veo 3.1 - Lite")),
            resolution=str(vid_raw.get("resolution", "720p")),
            duration_sec=int(vid_raw.get("duration_sec", 8)),
            count=int(vid_raw.get("count", 1)),
            timeout_sec=int(vid_raw.get("timeout_sec", 360)),
            max_credits_per_run=int(vid_raw.get("max_credits_per_run", 240)),
        ),
    )

    daemon = DaemonConfig(
        poll_interval_minutes=int(daemon_raw.get("poll_interval_minutes", 30)),
        startup_delay_sec=int(daemon_raw.get("startup_delay_sec", 20)),
        max_retries=int(daemon_raw.get("max_retries", 2)),
    )

    paths = PathsConfig(
        work_dir=_resolve_path(paths_raw.get("work_dir", "work"), base_dir),
        logs_dir=_resolve_path(paths_raw.get("logs_dir", "logs"), base_dir),
        credentials_file=_resolve_path(paths_raw.get("credentials_file", "credentials.json"), base_dir),
        token_file=_resolve_path(paths_raw.get("token_file", "token.json"), base_dir),
    )

    paths.work_dir.mkdir(parents=True, exist_ok=True)
    paths.logs_dir.mkdir(parents=True, exist_ok=True)
    flow.chrome_profile_dir.mkdir(parents=True, exist_ok=True)

    return AppConfig(
        base_dir=base_dir,
        sheet=sheet,
        generation=generation,
        flow=flow,
        daemon=daemon,
        paths=paths,
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_vision_model=os.getenv("GEMINI_VISION_MODEL", "gemini-2.5-flash").strip(),
    )
