"""Persistent checkpoint store so interrupted runs resume cleanly without wasting credits."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


class StateStore:
    """Stores per-product and per-job completion status in work/state.json."""

    def __init__(self, state_file: Path) -> None:
        self.state_file = state_file
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        if not self.state_file.exists():
            return {"products": {}, "daily_credits": {}}
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except Exception:
            return {"products": {}, "daily_credits": {}}

    def save(self) -> None:
        self.state_file.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def get_product(self, code: str) -> dict[str, Any]:
        return self._data.setdefault("products", {}).setdefault(
            code,
            {
                "flow_project_url": "",
                "completed_jobs": {},
                "uploaded_files": [],
                "status": "pending",
                "updated_at": "",
            },
        )

    def set_flow_project(self, code: str, project_url: str) -> None:
        prod = self.get_product(code)
        prod["flow_project_url"] = project_url
        prod["updated_at"] = datetime.now().isoformat(timespec="seconds")
        self.save()

    def is_job_done(self, code: str, job_id: str) -> Path | None:
        prod = self.get_product(code)
        saved = prod.get("completed_jobs", {}).get(job_id)
        if saved:
            p = Path(saved)
            if p.exists() and p.stat().st_size > 1024:
                return p
        return None

    def mark_job_done(self, code: str, job_id: str, output_path: Path) -> None:
        prod = self.get_product(code)
        prod.setdefault("completed_jobs", {})[job_id] = str(output_path)
        prod["updated_at"] = datetime.now().isoformat(timespec="seconds")
        self.save()

    def mark_uploaded(self, code: str, filename: str) -> None:
        prod = self.get_product(code)
        uploaded: list[str] = prod.setdefault("uploaded_files", [])
        if filename not in uploaded:
            uploaded.append(filename)
        prod["updated_at"] = datetime.now().isoformat(timespec="seconds")
        self.save()

    def mark_product_status(self, code: str, status: str) -> None:
        prod = self.get_product(code)
        prod["status"] = status
        prod["updated_at"] = datetime.now().isoformat(timespec="seconds")
        self.save()

    def record_credits(self, credits: int) -> int:
        today = datetime.now().strftime("%Y-%m-%d")
        daily = self._data.setdefault("daily_credits", {})
        daily[today] = int(daily.get(today, 0)) + int(credits)
        self.save()
        return daily[today]

    def reset_product(self, code: str) -> None:
        self._data.setdefault("products", {}).pop(code, None)
        self.save()
