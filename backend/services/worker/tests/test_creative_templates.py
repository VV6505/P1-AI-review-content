from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from worker.render.creative_registry import CreativeRegistry, registry
from worker.render.creative_renderer import build_creative_storyboard
from worker.render.scene_registry import pick_non_repeating_scenes
from worker.settings import Settings


def test_manifest_valid_and_old_scene_picker_unchanged() -> None:
    assert len(registry().templates) == 6
    assert len({t.scene_sequence[0] for t in registry().templates}) == 6
    for seed in range(1, 25):
        assert not any(
            s.startswith("creative_")
            for s in pick_non_repeating_scenes(variation_seed=seed).scene_sequence
        )
    bad = registry().model_dump()
    bad["templates"][0]["scene_sequence"][0] = "missing"
    with pytest.raises(ValidationError):
        CreativeRegistry.model_validate(bad)


def test_storyboards_grounded_and_inputs_sandboxed(tmp_path: Path) -> None:
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    a.write_bytes(b"image-a")
    b.write_bytes(b"image-b")
    settings = Settings(page_store_dir=str(tmp_path))
    options = {
        "pkb": {
            "identity": {"name": "Demo", "tagline": "Verified"},
            "features": [{"name": "Real feature"}],
        },
        "asset_paths": {"a": str(a), "b": str(b)},
        "creative_inputs": {
            "before_asset_id": "a",
            "after_asset_id": "b",
            "creative_prompt": "My verified prompt",
            "result_asset_id": "b",
        },
    }
    for template in registry().templates:
        for ratio in template.ratios:
            story = build_creative_storyboard(
                {**options, "template": template.id, "aspect_ratio": ratio}, settings
            )
            assert story["scenes"][0]["data"]["headline"] == "Demo"
            assert [s["template_id"] for s in story["scenes"]] == template.scene_sequence
            assert "free" not in str(story).lower()
    with pytest.raises(ValueError, match="creative_inputs"):
        build_creative_storyboard(
            {**options, "template": "before-after", "creative_inputs": {}}, settings
        )
    with pytest.raises(ValueError, match="khác nhau"):
        build_creative_storyboard(
            {
                **options,
                "template": "before-after",
                "creative_inputs": {"before_asset_id": "a", "after_asset_id": "a"},
            },
            settings,
        )


def test_recommendation_fallback_is_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from worker.render.creative_registry import recommend_templates

    def offline() -> None:
        raise RuntimeError("offline")

    monkeypatch.setattr("worker.m1.llm.make_llm", offline)
    result = asyncio.run(recommend_templates({"identity": {"name": "SaaS dashboard workspace"}}))
    assert result["source"] == "rules"
    assert result["recommendations"][0]["id"] == "bento-saas-showcase"
