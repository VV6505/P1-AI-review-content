"""Optional art direction is bounded and cannot introduce statistics."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from worker.render import design


def suggest(scenes: list[dict]) -> dict:
    return asyncio.run(
        design.suggest_template_design(
            product={"name": "Sản phẩm", "website_url": "https://example.test"},
            pkb={},
            script={"scenes": scenes},
            template="offset-shadow",
            asset_paths=[],
        )
    )


def scene(sid: str, words: str) -> dict:
    return {
        "scene_id": sid,
        "role": "feature",
        "claims": [{"text": words}],
        "narration_segments": [{"text": words}],
    }


def test_slow_optional_design_is_cancelled_and_returns_usable_fallback(monkeypatch) -> None:
    cancelled = []

    async def slow(**kwargs):
        try:
            await asyncio.sleep(60)
        finally:
            cancelled.append(True)

    monkeypatch.setattr(design, "DESIGN_AI_BUDGET_S", 0.01)
    monkeypatch.setattr(design, "make_llm", lambda: SimpleNamespace(generate_json=slow))
    result = suggest([scene("s01", "Đọc nội dung bài viết")])
    assert cancelled == [True]
    assert result["scenes"][0]["headline"]
    assert len(result["palettes"]) >= 2


@pytest.mark.parametrize(
    "stat,words,expected",
    [
        ("50%", "Giảm 50% thao tác", "50%"),
        ("50", "Có 500 mẫu", ""),
        ("1 triệu", "Giới thiệu tính năng", ""),
        ("", "Không có số liệu", ""),
    ],
)
def test_statistics_must_be_grounded_in_same_scene(monkeypatch, stat, words, expected) -> None:
    data = {"scenes": [{"scene_id": "s02", "layout": "stat-callout", "stat_value": stat}]}
    llm = SimpleNamespace(generate_json=AsyncMock(return_value=SimpleNamespace(data=data)))
    monkeypatch.setattr(design, "make_llm", lambda: llm)
    result = suggest([scene("s01", "Có 1 triệu mẫu"), scene("s02", words)])
    actual = result["scenes"][1]
    assert actual["stat_value"] == expected
    if not expected:
        assert actual["layout"] != "stat-callout"
    assert result["scenes"][0]["layout"] != actual["layout"]
