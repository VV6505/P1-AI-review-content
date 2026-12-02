"""Chuẩn hóa & kiểm tra đường dẫn tư liệu nằm trong kho `page_store_dir` của worker.

Khi workspace/repo được di chuyển (ví dụ từ `D:\\1.HKDN\\AI-review-BE` sang
`D:\\1.HKDN\\CodeCast AI\\AI-review-BE`), các job crawl cũ trong DB vẫn có thể lưu
đường dẫn tuyệt đối cũ trỏ tới `.../data/pages/<job_id>/media/<file>`.
Hàm `resolve_page_asset_path()` vẫn khóa chặt sandbox `is_relative_to(asset_root)`
nhưng tự ánh xạ lại phần đuôi sau `data/pages/` sang `asset_root` hiện tại nếu file
tương ứng tồn tại trong kho mới.
"""

from __future__ import annotations

import re
from pathlib import Path

_PAGES_SUFFIX_RE = re.compile(r"(?:^|[\\/])data[\\/]pages[\\/](.+)$", flags=re.IGNORECASE)


def resolve_page_asset_path(raw_path: str | Path | None, asset_root: Path) -> Path | None:
    """Trả về `Path` hợp lệ nằm trong `asset_root` (và là file tồn tại), hoặc `None`."""
    if raw_path is None:
        return None
    raw_str = str(raw_path).strip()
    if not raw_str:
        return None
    root = asset_root.resolve()
    try:
        direct = Path(raw_str).resolve()
    except OSError:
        direct = None
    if direct is not None and direct.is_relative_to(root) and direct.is_file():
        return direct

    match = _PAGES_SUFFIX_RE.search(raw_str)
    if match:
        rel_parts = [p for p in re.split(r"[\\/]+", match.group(1)) if p]
        if rel_parts and all(p not in {".", ".."} for p in rel_parts):
            try:
                remapped = root.joinpath(*rel_parts).resolve()
            except OSError:
                return None
            if remapped.is_relative_to(root) and remapped.is_file():
                return remapped
    return None


def resolve_music_upload_path(raw_path: str | Path | None, upload_root: Path) -> Path | None:
    """Trả về `Path` tệp nhạc người dùng upload nằm an toàn trong `upload_root`, hoặc `None`."""
    if raw_path is None:
        return None
    raw_str = str(raw_path).strip()
    if not raw_str:
        return None
    root = upload_root.resolve()
    try:
        target = Path(raw_str).resolve()
    except OSError:
        return None
    if target.is_relative_to(root) and target.is_file():
        return target
    return None
