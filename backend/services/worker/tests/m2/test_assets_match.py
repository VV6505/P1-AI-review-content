"""Kiểm thử phân loại tư liệu crawl và khớp cảnh kịch bản M2 với đúng ảnh/clip."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from worker.m2.assets_match import (
    align_scene_assets,
    build_asset_catalog,
    classify_scene_topic,
    classify_section,
    format_asset_catalog_prompt,
    infer_asset_metadata,
)
from worker.runner.steps import HomepageCaptureStep

PRODUCT_ID = "11111111-1111-4111-8111-111111111111"


def test_classify_section_labels_footer_and_pricing() -> None:
    assert classify_section(url="https://demo.app/", position_hint="bottom")[0] == "footer"
    assert classify_section(url="https://demo.app/pricing", label="Pricing")[0] == "pricing"
    assert (
        classify_section(url="https://demo.app/", visible_text="Bảng giá gói Pro $9/month")[0]
        == "pricing"
    )
    assert classify_section(url="https://demo.app/features", label="Tính năng")[0] == "features"
    assert classify_section(url="https://demo.app/", position_hint="top")[0] == "hero"


def test_infer_metadata_handles_legacy_and_enriched_assets() -> None:
    legacy_footer = infer_asset_metadata(
        {"asset_id": "crawl:screenshot:bottom", "kind": "screenshot"}
    )
    assert legacy_footer["section_type"] == "footer"

    enriched = infer_asset_metadata(
        {
            "asset_id": "crawl:screen-recording:pricing",
            "kind": "screen_recording",
            "section_type": "pricing",
            "label": "Clip bảng giá & chi phí",
            "page_url": "https://demo.app/pricing",
            "visible_text": "Free $0 | Pro $4/month",
        }
    )
    assert enriched["section_type"] == "pricing"
    assert enriched["label"] == "Clip bảng giá & chi phí"
    assert "Free $0" in enriched["visible_text"]


def test_align_scene_assets_fixes_pricing_footer_mismatch_and_keeps_cta_footer() -> None:
    permitted = [
        {
            "asset_id": "crawl:screenshot:top",
            "product_id": PRODUCT_ID,
            "kind": "screenshot",
            "allowed_use": ["internal_demo"],
            "rights_basis": "owner",
        },
        {
            "asset_id": "crawl:screenshot:bottom",
            "product_id": PRODUCT_ID,
            "kind": "screenshot",
            "allowed_use": ["internal_demo"],
            "rights_basis": "owner",
        },
        {
            "asset_id": "crawl:screen-recording:pricing",
            "product_id": PRODUCT_ID,
            "kind": "screen_recording",
            "allowed_use": ["internal_demo"],
            "rights_basis": "owner",
        },
        {
            "asset_id": "crawl:screenshot:section-features",
            "product_id": PRODUCT_ID,
            "kind": "screenshot",
            "allowed_use": ["internal_demo"],
            "rights_basis": "owner",
        },
    ]
    crawl_assets = [
        {"asset_id": "crawl:screenshot:top", "kind": "screenshot", "section_type": "hero"},
        {"asset_id": "crawl:screenshot:bottom", "kind": "screenshot", "section_type": "footer"},
        {
            "asset_id": "crawl:screen-recording:pricing",
            "kind": "screen_recording",
            "section_type": "pricing",
            "label": "Clip bảng giá & chi phí",
        },
        {
            "asset_id": "crawl:screenshot:section-features",
            "kind": "screenshot",
            "section_type": "features",
        },
    ]
    catalog = build_asset_catalog(permitted, crawl_assets)
    prompt_block = format_asset_catalog_prompt(catalog)
    assert "crawl:screen-recording:pricing" in prompt_block
    assert "TUYỆT ĐỐI KHÔNG chọn tư liệu mục `footer`" in prompt_block

    script: dict[str, Any] = {
        "scenes": [
            {
                "scene_id": "s01",
                "role": "hook",
                "narration_segments": [
                    {"segment_id": "s01-u01", "text": "Quản lý công việc gọn gàng."}
                ],
                "claims": [],
                "visual_plan": {
                    "source_type": "existing_asset",
                    "asset_id": "crawl:screenshot:bottom",
                    "kind": "screenshot",
                },
            },
            {
                "scene_id": "s02",
                "role": "feature",
                "narration_segments": [
                    {
                        "segment_id": "s02-u01",
                        "text": "Chi phí minh bạch với gói miễn phí và gói Pro 4 USD mỗi tháng.",
                    }
                ],
                "claims": [{"fact_refs": [{"field_path": "pricing.plans[0]"}]}],
                "visual_plan": {
                    "source_type": "existing_asset",
                    "asset_id": "crawl:screenshot:bottom",
                    "kind": "screenshot",
                },
            },
            {
                "scene_id": "s03",
                "role": "cta",
                "narration_segments": [
                    {"segment_id": "s03-u01", "text": "Truy cập website để dùng thử ngay."}
                ],
                "claims": [],
                "visual_plan": {
                    "source_type": "existing_asset",
                    "asset_id": "crawl:screenshot:bottom",
                    "kind": "screenshot",
                },
            },
        ]
    }
    assert classify_scene_topic(script["scenes"][1]) == "pricing"
    aligned, warnings = align_scene_assets(
        script, {"product_id": PRODUCT_ID, "permitted_assets": permitted}, catalog
    )
    # Hook không bị gán footer nữa
    assert aligned["scenes"][0]["visual_plan"]["asset_id"] == "crawl:screenshot:top"
    # Cảnh chi phí được ghép đúng clip bảng giá + đúng kind screen_recording
    assert aligned["scenes"][1]["visual_plan"]["asset_id"] == "crawl:screen-recording:pricing"
    assert aligned["scenes"][1]["visual_plan"]["kind"] == "screen_recording"
    # Cảnh CTA vẫn được giữ footer như người dùng yêu cầu
    assert aligned["scenes"][2]["visual_plan"]["asset_id"] == "crawl:screenshot:bottom"
    assert len(warnings) == 2


def test_homepage_capture_assets_preserves_metadata_and_tuple_compat(tmp_path: Path) -> None:
    p1 = tmp_path / "top.png"
    p2 = tmp_path / "pricing.webm"
    p1.write_bytes(b"png")
    p2.write_bytes(b"webm")
    out = HomepageCaptureStep._assets(
        [("top", p1)],
        [
            (
                "pricing",
                p2,
                {
                    "section_type": "pricing",
                    "label": "Clip bảng giá & chi phí",
                    "page_url": "https://demo.app/pricing",
                    "visible_text": "Starter Free | Pro $5",
                },
            )
        ],
    )
    assert out[0]["asset_id"] == "crawl:screenshot:top"
    assert out[1]["asset_id"] == "crawl:screen-recording:pricing"
    assert out[1]["section_type"] == "pricing"
    assert out[1]["label"] == "Clip bảng giá & chi phí"


def test_media_rhythm_uses_video_on_intro_images_next_and_text_cards_for_social_and_offset(
    tmp_path: Path,
) -> None:
    from worker.render.canvas import build_offset_shadow_layers
    from worker.render.ffmpeg import _apply_template_media_rhythm
    from worker.render.social_canvas import build_social_media_layers

    clip = tmp_path / "guided.webm"
    img_feat = tmp_path / "features.png"
    img_top = tmp_path / "top.png"
    for f in (clip, img_feat, img_top):
        f.write_bytes(b"data")

    assets = {
        "crawl:screen-recording:guided": str(clip),
        "crawl:screenshot:section-features": str(img_feat),
        "crawl:screenshot:top": str(img_top),
    }

    for tpl in ("social-media", "offset-shadow"):
        prepared: list[dict[str, Any]] = [
            {
                "id": "s01",
                "role": "hook",
                "scene": {"role": "hook", "narration_segments": [{"text": "Mở đầu giới thiệu"}]},
                "asset_id": "crawl:screenshot:top",
                "asset": img_top,
            },
            {
                "id": "s02",
                "role": "feature",
                "scene": {"role": "feature", "narration_segments": [{"text": "Tính năng tự động"}]},
                "asset_id": "crawl:screen-recording:guided",
                "asset": clip,
            },
            {
                "id": "s03",
                "role": "feature",
                "scene": {
                    "role": "feature",
                    "narration_segments": [{"text": "Chi phí minh bạch gói miễn phí"}],
                    "claims": [{"fact_refs": [{"field_path": "pricing.plans[0]"}]}],
                },
                "asset_id": "crawl:screenshot:top",
                "asset": img_top,
            },
            {
                "id": "s04",
                "role": "cta",
                "scene": {"role": "cta", "narration_segments": [{"text": "Trải nghiệm ngay"}]},
                "asset_id": "crawl:screenshot:top",
                "asset": img_top,
            },
        ]
        _apply_template_media_rhythm(prepared, assets, tmp_path, tpl)
        # Cảnh 1 mở đầu dùng clip quay màn hình
        assert prepared[0]["asset"] == clip
        # Cảnh 2 dùng ảnh tính năng (không lặp clip quay)
        assert prepared[1]["asset"] == img_feat
        # Cảnh 3 (chi phí không có ảnh bảng giá) trở thành thẻ chữ/icon thuần
        assert prepared[2]["asset"] is None
        # Cảnh 4 (CTA) trở thành thẻ CTA thuần
        assert prepared[3]["asset"] is None

    # Kiểm tra canvas không media ở giữa video KHÔNG gắn nút CTA "Khám phá"
    sm_mid = build_social_media_layers(
        output_dir=tmp_path / "sm_mid",
        scene_id="s03",
        width=1080,
        height=1920,
        scene={"role": "feature"},
        override={},
        headline="Chi phí minh bạch",
        badge="CHI PHÍ",
        narration="Gói miễn phí và Pro linh hoạt.",
        scene_index=3,
        scene_total=4,
        product_name="Todoist",
        website_url="https://todoist.com",
        bg_hex="#FFFFFF",
        accent_hex="#E1306C",
        card_hex="#FFFFFF",
        media_size=None,
        is_video_media=False,
    )
    assert sm_mid.card_path is not None and sm_mid.card_path.is_file()
    assert sm_mid.cta_btn_path is None
    assert sm_mid.float_a_path.is_file() and sm_mid.float_b_path.is_file()

    os_mid = build_offset_shadow_layers(
        output_dir=tmp_path / "os_mid",
        scene_id="s03",
        width=1080,
        height=1920,
        scene={"role": "feature"},
        override={},
        headline="Chi phí minh bạch",
        badge="CHI PHÍ",
        narration="Gói miễn phí và Pro linh hoạt.",
        scene_index=3,
        scene_total=4,
        product_name="Todoist",
        website_url="https://todoist.com",
        bg_hex="#FAF3EC",
        accent_hex="#E44332",
        card_hex="#FFFFFF",
        media_size=None,
        is_video_media=False,
    )
    assert os_mid.info_path is not None and os_mid.info_path.is_file()
    assert os_mid.cta_btn_path is None


def test_sfx_track_synthesizes_clean_wav_and_respects_none_preset(tmp_path: Path) -> None:
    import wave

    from worker.render.sfx import build_sfx_track, normalize_sfx_preset, plan_sfx_events

    assert normalize_sfx_preset("off") == "none"
    assert normalize_sfx_preset("energetic") == "energetic"
    assert normalize_sfx_preset(None, default="subtle") == "subtle"

    assert plan_sfx_events([0.0, 3.0], ["hook", "cta"], preset="none") == []

    events = plan_sfx_events([0.0, 3.0, 6.2, 9.5], ["hook", "feature", "feature", "cta"])
    kinds = [ev.kind for ev in events]
    assert "intro_chime" in kinds
    assert "whoosh" in kinds
    assert "pop" in kinds
    assert "cta_chime" in kinds

    wav_path = build_sfx_track(tmp_path / "sfx.wav", 12.0, events)
    assert wav_path is not None and wav_path.is_file()
    with wave.open(str(wav_path), "rb") as wf:
        assert wf.getframerate() == 48_000
        assert wf.getnchannels() == 1
        assert abs((wf.getnframes() / wf.getframerate()) - 12.0) < 0.02
