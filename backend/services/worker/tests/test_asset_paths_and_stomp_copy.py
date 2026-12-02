"""Tests cho chuẩn hóa đường dẫn tư liệu đa workspace và lọc meta-text của stomp_script_gen."""

from __future__ import annotations

from pathlib import Path

from worker.render.asset_paths import resolve_page_asset_path
from worker.render.stomp_script_gen import _assemble_stomp_scenes, _sanitize_demo_label
from worker.render.stomp_typo import _collect_image_assets
from worker.settings import Settings


def test_resolve_page_asset_path_remaps_relocated_workspace(tmp_path: Path) -> None:
    asset_root = tmp_path / "CodeCast AI" / "services" / "worker" / "data" / "pages"
    target = asset_root / "job-123" / "media" / "homepage-top.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"png")

    legacy_raw = (
        r"D:\old-workspace\AI-review-BE\services\worker"
        r"\data\pages\job-123\media\homepage-top.png"
    )
    resolved = resolve_page_asset_path(legacy_raw, asset_root)
    assert resolved == target.resolve()


def test_resolve_page_asset_path_blocks_traversal_and_outside_files(tmp_path: Path) -> None:
    asset_root = tmp_path / "data" / "pages"
    asset_root.mkdir(parents=True, exist_ok=True)
    secret = tmp_path / "secret.png"
    secret.write_bytes(b"secret")

    assert resolve_page_asset_path(str(secret), asset_root) is None
    assert (
        resolve_page_asset_path(
            r"D:\old\data\pages\..\..\secret.png",
            asset_root,
        )
        is None
    )


def test_stomp_collect_image_assets_resolves_legacy_paths(tmp_path: Path) -> None:
    asset_root = tmp_path / "data" / "pages"
    img = asset_root / "aa087fad" / "media" / "homepage-top.png"
    img.parent.mkdir(parents=True, exist_ok=True)
    img.write_bytes(b"png")

    settings = Settings(page_store_dir=str(asset_root))
    legacy_img = (
        r"D:\1.HKDN\AI-review-BE\services\worker"
        r"\data\pages\aa087fad\media\homepage-top.png"
    )
    found = _collect_image_assets(
        {
            "asset_paths": {"crawl:screenshot:top": legacy_img},
            "media_asset_ids": ["crawl:screenshot:top"],
        },
        settings,
    )
    assert found == [img.resolve()]


def test_stomp_demo_label_blocks_meta_placeholders() -> None:
    assert _sanitize_demo_label("NHÁ ẢNH", "TÍNH NĂNG") == "TÍNH NĂNG"
    assert _sanitize_demo_label("screenshot", "LIVE VIEW") == "LIVE VIEW"
    assert _sanitize_demo_label("LỊCH TUẦN", "TÍNH NĂNG") == "LỊCH TUẦN"

    scenes = _assemble_stomp_scenes(
        {
            "hook_words": ["NGỘP VIỆC", "RỐI LỊCH", "TODOIST"],
            "slash_before": "QUÁ TẢI",
            "slash_after": "GỌN GÀNG",
            "micro_word": "LỊCH TUẦN",
            "echo_word": "TODOIST",
            "demo_label_1": "NHÁ ẢNH",
            "demo_label_2": "DEMO",
            "offer_before": "0Đ FREE",
            "offer_after": "PRO $5",
            "extra_word_1": "50M+ DÙNG",
            "extra_word_2": "50K NHÓM",
            "hashtag": "#TODOIST",
        },
        product_name="Todoist",
        host="todoist.com",
        format_length="showcase",
        language="vi",
    )
    labels = [
        str((sc.get("data") or {}).get("label") or "")
        for sc in scenes
        if sc.get("type") in {"media_stomp", "frame_split_media"}
    ]
    assert labels == ["TÍNH NĂNG", "TRỰC QUAN"]
