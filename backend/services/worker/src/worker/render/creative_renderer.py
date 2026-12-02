"""Creative storyboards compiled to the existing Modular Composer pipeline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from worker.render.asset_paths import resolve_page_asset_path
from worker.render.creative_registry import get_creative
from worker.render.modular_composer import _collect_media_assets, render_modular_composer
from worker.render.scene_registry import resolve_composer_theme
from worker.render.tts import Synthesizer
from worker.settings import Settings


def _short(value: Any, limit: int = 100) -> str:
    if isinstance(value, dict):
        return _short(
            value.get("value")
            or value.get("name")
            or value.get("title")
            or value.get("description")
            or "",
            limit,
        )
    return " ".join(str(value or "").split())[:limit]


def build_creative_storyboard(options: dict[str, Any], settings: Settings) -> dict[str, Any]:
    template = get_creative(str(options.get("template")))
    if options.get("aspect_ratio", "9:16") not in template.ratios:
        raise ValueError("Unsupported creative aspect ratio")
    pkb = options.get("pkb")
    if not isinstance(pkb, dict) or not pkb:
        raise ValueError("Creative template cần PKB sản phẩm đã duyệt")
    inputs = options.get("creative_inputs") or {}
    if not isinstance(inputs, dict):
        raise ValueError("creative_inputs phải là object")
    for required in template.required_inputs:
        if not isinstance(inputs.get(required), str) or not inputs[required].strip():
            raise ValueError(f"Template cần creative_inputs.{required}")
    paths = options.get("asset_paths") or {}

    def selected(key: str) -> str:
        path = resolve_page_asset_path(
            paths.get(inputs.get(key)), Path(settings.page_store_dir).resolve()
        )
        if path is None or path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            raise ValueError(f"Ảnh được chọn không hợp lệ: {key}")
        return path.as_uri()

    media, _ = _collect_media_assets(options, settings)
    if not media:
        raise ValueError("Creative template cần ít nhất một ảnh sản phẩm thật")
    before = after = ""
    if template.id == "before-after":
        before, after = selected("before_asset_id"), selected("after_asset_id")
        if before == after:
            raise ValueError("Trước / Sau cần hai ảnh khác nhau do bạn xác nhận")
    result = selected("result_asset_id") if template.id == "prompt-to-result" else ""
    raw_identity = pkb.get("identity")
    product: dict[str, Any] = raw_identity if isinstance(raw_identity, dict) else {}
    name = (
        _short(product.get("name") or pkb.get("name") or options.get("product_name"), 60)
        or "Sản phẩm"
    )
    tagline = _short(
        product.get("tagline")
        or pkb.get("tagline")
        or product.get("description")
        or pkb.get("description"),
        115,
    )
    features = [_short(f, 64) for f in pkb.get("features", []) if _short(f)]
    if not features:
        features = [tagline or name]
    domain = urlparse(str(options.get("website_url") or "")).hostname or name
    total = float(options.get("target_duration_s") or template.default_duration)
    if not 8 <= total <= 60:
        raise ValueError("Creative duration must be between 8 and 60 seconds")
    scenes = []
    for index, (tid, weight) in enumerate(
        zip(template.scene_sequence, template.weights, strict=True)
    ):
        headline = name if index == 0 else features[(index - 1) % len(features)]
        data = {
            "brand": name,
            "kicker": name,
            "headline": headline,
            "subtitle": tagline,
            "domain": domain,
            "cta_label": "Khám phá sản phẩm",
            "step": f"{index + 1:02d} / {len(template.scene_sequence):02d}",
            "items": [{"title": f, "body": ""} for f in features[:3]],
            "image_url": result or media[index % len(media)].as_uri(),
            "before_image_url": before,
            "after_image_url": after,
            "prompt_text": _short(inputs.get("creative_prompt"), 240),
        }
        if index == len(template.scene_sequence) - 1:
            data["headline"] = name
            data["subtitle"] = "Khám phá sản phẩm"
        scenes.append(
            {
                "scene_id": f"creative_{index + 1:02d}",
                "template_id": tid,
                "duration_s": total * weight / sum(template.weights),
                "narration": headline + ". " + tagline,
                "data": data,
            }
        )
    return {
        "theme": resolve_composer_theme(
            template.accent, theme_mode=template.theme_mode, texture=template.texture
        ),
        "motion_profile": template.motion,
        "scenes": scenes,
        "variation": {"template": template.id, "registry_version": 1},
    }


def render_creative(
    script: dict[str, Any],
    options: dict[str, Any],
    output_dir: Path,
    settings: Settings,
    tts: Synthesizer,
) -> tuple[Path, dict[str, Any]]:
    template = get_creative(str(options.get("template")))
    storyboard = build_creative_storyboard(options, settings)
    # Never accept caller-supplied HTML/media URLs/composer scripts for these templates.
    compiled = {
        **options,
        "composer_script": storyboard,
        "scene_overrides": {},
        "transition": template.transition,
    }
    video, manifest = render_modular_composer(script, compiled, output_dir, settings, tts)
    manifest.update(
        template=template.id,
        registry_version=1,
        storyboard=storyboard,
        caption_style=template.caption,
    )
    (output_dir / "result_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return video, manifest
