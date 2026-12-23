"""Google OAuth2 Desktop authentication helper for Sheets & Drive APIs."""

from __future__ import annotations

from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def get_google_credentials(credentials_file: Path, token_file: Path, interactive: bool = True) -> Credentials:
    """Load, refresh, or interactively authorize Google OAuth2 credentials."""
    creds: Credentials | None = None

    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        token_file.write_text(creds.to_json(), encoding="utf-8")
        return creds

    if not interactive:
        raise RuntimeError(
            "Chưa có phiên đăng nhập Google API (token.json đã hết hạn hoặc chưa tạo). "
            "Hãy chạy 1_CAI_DAT.bat để đăng nhập 1 lần."
        )

    if not credentials_file.exists():
        raise FileNotFoundError(
            f"Không tìm thấy file OAuth credentials tại: {credentials_file}\n"
            "Hướng dẫn tạo file credentials.json (chỉ làm 1 lần, mất ~2 phút) có trong README.md."
        )

    flow = InstalledAppFlow.from_client_secrets_file(str(credentials_file), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    token_file.write_text(creds.to_json(), encoding="utf-8")
    return creds
