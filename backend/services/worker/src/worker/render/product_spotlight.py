"""Product → up to three verified features → CTA, using shared scene components."""

import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from worker.render.composer_script_gen import _compact_pkb, _sanitize_scene_data
from worker.render.modular_composer import _collect_media_assets, render_modular_composer
from worker.render.scene_registry import resolve_composer_theme
from worker.render.tts import Synthesizer
from worker.settings import Settings


def build_spotlight_script(options: dict[str, Any]) -> dict[str, Any]:
    pkb = options.get("pkb")
    compact = _compact_pkb(pkb if isinstance(pkb, dict) else {})
    name = str(compact.get("name") or options.get("product_name") or "Sản phẩm").strip()
    host = urlparse(str(options.get("website_url") or "")).hostname or ""
    features = [f for f in compact.get("features", []) if str(f.get("name") or "").strip()][:3]
    if not features:
        raise ValueError("Product Spotlight cần ít nhất một tính năng trong PKB đã duyệt.")
    ratio = str(options.get("aspect_ratio") or "9:16")
    tagline = str(compact.get("tagline") or "").strip()
    scenes: list[dict[str, Any]] = []

    def add(tid: str, data: dict[str, Any], narration: str) -> None:
        scenes.append(
            {
                "scene_id": f"spotlight_{len(scenes) + 1:02d}",
                "template_id": tid,
                "duration_s": 4.0,
                "narration": narration,
                "data": _sanitize_scene_data(
                    tid, data, aspect_ratio=ratio, product_name=name, host=host
                ),
            }
        )

    add(
        "split_reveal",
        {"headline": name, "subtitle": tagline, "kicker": "Sản phẩm"},
        f"{name}. {tagline}".strip(),
    )
    for index, feature in enumerate(features):
        title, body = str(feature["name"]), str(feature.get("description") or "")
        add(
            ("ui_showcase", "bento_grid", "typing_box")[index],
            {
                "headline": title,
                "subtitle": body,
                "kicker": f"{index + 1:02d}",
                "items": [{"title": title, "body": body}],
                "prompt_text": body or title,
            },
            f"{title}. {body}".strip(),
        )
    add(
        "minimal_domain_outro",
        {"headline": "Tìm hiểu thêm", "subtitle": host or name, "cta_label": host or name},
        f"Tìm hiểu thêm về {name}" + (f" tại {host}." if host else "."),
    )
    return {
        "scenes": scenes,
        "motion_profile": "smooth",
        "theme": resolve_composer_theme(
            str(options.get("accent_color") or "#2563eb"), theme_mode="brand-light", texture="clean"
        ),
    }


def render_product_spotlight(
    script: dict[str, Any],
    options: dict[str, Any],
    output_dir: Path,
    settings: Settings,
    tts: Synthesizer,
) -> tuple[Path, dict[str, Any]]:
    images, videos = _collect_media_assets(options, settings)
    if not images and not videos:
        raise ValueError(
            "Product Spotlight cần ảnh hoặc clip sản phẩm. Hãy thu thập hoặc bổ sung tư liệu."
        )
    storyboard = build_spotlight_script(options)
    if not images:
        storyboard["scenes"][0]["template_id"] = "clip_hero_overlay"
        storyboard["scenes"][1]["template_id"] = "clip_demo_overlay"
    video, manifest = render_modular_composer(
        script,
        {
            **options,
            "composer_script": storyboard,
            "scene_overrides": {},
            "audio_mode": "voiceover",
        },
        output_dir,
        settings,
        tts,
    )
    manifest["template"] = "product-spotlight"
    manifest["storyboard"] = storyboard
    manifest["content_source"] = "approved_pkb"
    (output_dir / "result_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return video, manifest
