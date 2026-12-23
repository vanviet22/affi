"""Google Drive client handling both INPUT/OUTPUT and flat AFF_X folder structures."""

from __future__ import annotations

import io
import mimetypes
from pathlib import Path
from typing import Any

from PIL import Image

from .models import DriveFile
from .note_parser import strip_accents


FOLDER_MIME = "application/vnd.google-apps.folder"


def normalize_image_to_jpg(src_path: Path, dest_jpg: Path, max_side: int = 2048) -> Path:
    """Convert any image (.webp, .png, .jpg) to a clean RGB JPEG for Google Flow."""
    dest_jpg.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src_path) as im:
        im = im.convert("RGB")
        w, h = im.size
        if max(w, h) > max_side:
            scale = max_side / float(max(w, h))
            im = im.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        im.save(dest_jpg, format="JPEG", quality=95)
    return dest_jpg


class AffiliateDriveClient:
    """Lists, resolves, downloads, and uploads affiliate assets in Google Drive."""

    def __init__(self, creds: Any) -> None:
        from googleapiclient.discovery import build

        self.service = build("drive", "v3", credentials=creds, cache_discovery=False)

    def list_children(self, folder_id: str) -> list[DriveFile]:
        """List all non-trashed direct children of a Drive folder."""
        items: list[DriveFile] = []
        page_token: str | None = None
        query = f"'{folder_id}' in parents and trashed = false"

        while True:
            resp = (
                self.service.files()
                .list(
                    q=query,
                    spaces="drive",
                    fields="nextPageToken, files(id, name, mimeType, size)",
                    pageSize=200,
                    pageToken=page_token,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                )
                .execute()
            )
            for f in resp.get("files", []):
                items.append(
                    DriveFile(
                        id=f["id"],
                        name=f["name"],
                        mime_type=f.get("mimeType", ""),
                        size=int(f.get("size") or 0),
                    )
                )
            page_token = resp.get("nextPageToken")
            if not page_token:
                break

        items.sort(key=lambda x: x.name.lower())
        return items

    def find_or_create_folder(self, parent_id: str, folder_name: str) -> str:
        """Find a subfolder case-insensitively or create it."""
        target_norm = strip_accents(folder_name)
        for child in self.list_children(parent_id):
            if child.is_folder and strip_accents(child.name) == target_norm:
                return child.id

        meta = {
            "name": folder_name,
            "mimeType": FOLDER_MIME,
            "parents": [parent_id],
        }
        created = (
            self.service.files()
            .create(body=meta, fields="id", supportsAllDrives=True)
            .execute()
        )
        return str(created["id"])

    def resolve_product_folders(
        self,
        root_folder_id: str,
        sheet_template_folder_id: str | None = None,
    ) -> dict[str, Any]:
        """
        Inspect an AFF_X folder and return resolved Drive sources:
        - product_images: list[DriveFile]
        - template_images: list[DriveFile]
        - template_videos: list[DriveFile]
        - output_parent_id: str (existing OUTPUT folder or root_folder_id to create OUTPUT in)
        - has_output_folder: bool
        """
        root_children = self.list_children(root_folder_id)

        input_sub = next(
            (c for c in root_children if c.is_folder and strip_accents(c.name) == "input"),
            None,
        )
        output_sub = next(
            (c for c in root_children if c.is_folder and strip_accents(c.name) == "output"),
            None,
        )

        # Product images live either in AFF_X/INPUT/ (Layout A) or directly in AFF_X/ (Layout B)
        input_children = self.list_children(input_sub.id) if input_sub else root_children
        product_images = [f for f in input_children if not f.is_folder and f.is_image]

        # Collect template candidate folders from:
        # 1) Any subfolder inside INPUT/ or AFF_X/ containing "mau" (e.g. "ÁO NAM - MẪU", "video mẫu")
        # 2) The Sheet's "Mẫu hình" column folder ID
        template_folder_ids: list[str] = []
        for child in input_children:
            if child.is_folder and "mau" in strip_accents(child.name):
                template_folder_ids.append(child.id)
        if sheet_template_folder_id and sheet_template_folder_id not in template_folder_ids:
            template_folder_ids.append(sheet_template_folder_id)

        template_images: list[DriveFile] = []
        template_videos: list[DriveFile] = []
        seen_img_ids: set[str] = set()
        seen_vid_ids: set[str] = set()

        for tf_id in template_folder_ids:
            tf_children = self.list_children(tf_id)
            for item in tf_children:
                if item.is_folder:
                    norm = strip_accents(item.name)
                    sub_items = self.list_children(item.id)
                    if "hinh" in norm or "anh" in norm or "image" in norm:
                        for si in sub_items:
                            if not si.is_folder and si.is_image and si.id not in seen_img_ids:
                                seen_img_ids.add(si.id)
                                template_images.append(si)
                    elif "video" in norm:
                        for si in sub_items:
                            if not si.is_folder and si.is_video and si.id not in seen_vid_ids:
                                seen_vid_ids.add(si.id)
                                template_videos.append(si)
                    else:
                        for si in sub_items:
                            if not si.is_folder and si.is_image and si.id not in seen_img_ids:
                                seen_img_ids.add(si.id)
                                template_images.append(si)
                            elif not si.is_folder and si.is_video and si.id not in seen_vid_ids:
                                seen_vid_ids.add(si.id)
                                template_videos.append(si)
                else:
                    if item.is_image and item.id not in seen_img_ids:
                        seen_img_ids.add(item.id)
                        template_images.append(item)
                    elif item.is_video and item.id not in seen_vid_ids:
                        seen_vid_ids.add(item.id)
                        template_videos.append(item)

        return {
            "product_images": product_images,
            "template_images": template_images,
            "template_videos": template_videos,
            "output_folder_id": output_sub.id if output_sub else None,
            "root_folder_id": root_folder_id,
        }

    def download_file(self, file_id: str, dest_path: Path) -> Path:
        """Download a Drive file to local disk."""
        from googleapiclient.http import MediaIoBaseDownload

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        request = self.service.files().get_media(fileId=file_id, supportsAllDrives=True)
        with io.FileIO(dest_path, "wb") as fh:
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            while not done:
                _, done = downloader.next_chunk()
        return dest_path

    def upload_file(self, local_path: Path, parent_folder_id: str, overwrite_same_name: bool = True) -> str:
        """Upload a local file to Drive (updates in place if a file with the same name exists)."""
        from googleapiclient.http import MediaFileUpload

        mime_type, _ = mimetypes.guess_type(str(local_path))
        mime_type = mime_type or "application/octet-stream"
        media = MediaFileUpload(str(local_path), mimetype=mime_type, resumable=True)

        existing = next(
            (
                c
                for c in self.list_children(parent_folder_id)
                if not c.is_folder and c.name.lower() == local_path.name.lower()
            ),
            None,
        )

        if existing and overwrite_same_name:
            updated = (
                self.service.files()
                .update(fileId=existing.id, media_body=media, fields="id", supportsAllDrives=True)
                .execute()
            )
            return str(updated["id"])

        meta = {"name": local_path.name, "parents": [parent_folder_id]}
        created = (
            self.service.files()
            .create(body=meta, media_body=media, fields="id", supportsAllDrives=True)
            .execute()
        )
        return str(created["id"])
