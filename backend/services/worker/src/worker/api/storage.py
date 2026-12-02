"""Client Supabase Storage (stdlib urllib, không thêm thư viện ngoài).

Chỉ lưu các file cần giữ lâu dài:
- Bucket `crawl-assets`: ảnh chụp màn hình (.png/.jpg/.webp) và clip quay màn hình (.webm/.mp4)
- Bucket `rendered-videos`: file `video.mp4` hoàn chỉnh sau khi pass QA

KHÔNG upload file tạm (.raw.md, .wav, .ass, frame/scene trung gian).
"""

from __future__ import annotations

import logging
import mimetypes
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

from worker.settings import Settings

log = logging.getLogger("worker.storage")

CRAWL_ASSETS_BUCKET = "crawl-assets"
RENDERED_VIDEOS_BUCKET = "rendered-videos"
MUSIC_UPLOADS_BUCKET = "music-uploads"

MEDIA_TYPES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".webm": "video/webm",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
}


class StorageError(RuntimeError):
    def __init__(self, status: int, message: str) -> None:
        self.status = status
        super().__init__(message)


@dataclass(frozen=True)
class StreamResult:
    status: int
    body: bytes
    content_type: str
    content_length: str | None = None
    content_range: str | None = None
    accept_ranges: str | None = None


class Storage(Protocol):
    def upload_file(
        self, bucket: str, object_path: str, local_path: Path, content_type: str | None = None
    ) -> str: ...

    def download_file(self, bucket: str, object_path: str, dest_path: Path) -> Path: ...

    def fetch_object(
        self, bucket: str, object_path: str, *, range_header: str | None = None
    ) -> StreamResult: ...

    def delete_objects(self, bucket: str, object_paths: list[str]) -> None: ...


def guess_content_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in MEDIA_TYPES:
        return MEDIA_TYPES[ext]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def _encode_object_path(object_path: str) -> str:
    return "/".join(
        quote(segment, safe="") for segment in object_path.strip("/").split("/") if segment
    )


class SupabaseStorage:
    """Adapter gọi Supabase Storage REST API bằng service_role key."""

    def __init__(self, settings: Settings) -> None:
        self._base = settings.supabase_url.rstrip("/")
        self._service = settings.supabase_service_role_key.get_secret_value()
        self._timeout = max(60.0, float(settings.http_timeout_s))

    @property
    def enabled(self) -> bool:
        return bool(self._base and self._service)

    def _auth_headers(self) -> dict[str, str]:
        return {
            "apikey": self._service,
            "Authorization": f"Bearer {self._service}",
        }

    def upload_file(
        self, bucket: str, object_path: str, local_path: Path, content_type: str | None = None
    ) -> str:
        if not self.enabled:
            raise StorageError(503, "chưa cấu hình SUPABASE_URL hoặc SUPABASE_SERVICE_ROLE_KEY")
        if not local_path.is_file():
            raise StorageError(404, f"không thấy file cần upload: {local_path}")
        clean_path = object_path.strip("/")
        encoded = _encode_object_path(clean_path)
        url = f"{self._base}/storage/v1/object/{quote(bucket, safe='')}/{encoded}"
        data = local_path.read_bytes()
        headers = {
            **self._auth_headers(),
            "Content-Type": content_type or guess_content_type(local_path),
            "x-upsert": "true",
        }
        req = urllib.request.Request(url, data=data, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise StorageError(exc.code, f"upload Storage lỗi ({exc.code}): {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise StorageError(503, f"không kết nối được Storage: {exc}") from exc
        return clean_path

    def download_file(self, bucket: str, object_path: str, dest_path: Path) -> Path:
        result = self.fetch_object(bucket, object_path)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(result.body)
        return dest_path

    def fetch_object(
        self, bucket: str, object_path: str, *, range_header: str | None = None
    ) -> StreamResult:
        if not self.enabled:
            raise StorageError(503, "chưa cấu hình Storage")
        encoded = _encode_object_path(object_path)
        url = f"{self._base}/storage/v1/object/{quote(bucket, safe='')}/{encoded}"
        headers = self._auth_headers()
        if range_header:
            headers["Range"] = range_header
        req = urllib.request.Request(url, method="GET", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                return StreamResult(
                    status=resp.status,
                    body=resp.read(),
                    content_type=resp.headers.get("Content-Type") or "application/octet-stream",
                    content_length=resp.headers.get("Content-Length"),
                    content_range=resp.headers.get("Content-Range"),
                    accept_ranges=resp.headers.get("Accept-Ranges"),
                )
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise StorageError(exc.code, f"đọc Storage lỗi ({exc.code}): {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise StorageError(503, f"không kết nối được Storage: {exc}") from exc

    def delete_objects(self, bucket: str, object_paths: list[str]) -> None:
        if not self.enabled or not object_paths:
            return
        import json

        url = f"{self._base}/storage/v1/object/{quote(bucket, safe='')}"
        payload = json.dumps(
            {"prefixes": [p.strip("/") for p in object_paths if p.strip("/")]}
        ).encode()
        headers = {**self._auth_headers(), "Content-Type": "application/json"}
        req = urllib.request.Request(url, data=payload, method="DELETE", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                resp.read()
        except Exception as exc:  # noqa: BLE001 - dọn rác Storage không làm hỏng xoá dự án
            log.warning("không xoá được object trên bucket %s: %s", bucket, exc)


def make_storage(settings: Settings) -> SupabaseStorage | None:
    """Trả `SupabaseStorage` khi có cấu hình Supabase và không bật `LOCAL_P1_MODE`."""
    if settings.local_p1_mode:
        return None
    client = SupabaseStorage(settings)
    return client if client.enabled else None
