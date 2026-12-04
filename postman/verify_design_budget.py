"""Run with the worker venv while video-design.sim.yaml serves on port 57439.

Uses only a localhost fault fixture; does not call FreeModel or start Azure jobs.
"""

import asyncio
import time

from worker.m1.llm import LLMSettings, make_llm
from worker.render import design


async def main() -> None:
    settings = LLMSettings(
        provider="freemodel",
        model="fixture-only",
        api_key="local-placeholder",
        base_url="http://127.0.0.1:57439/design/v1",
        retry_delays_s=(),
        timeout_s=5,
    )
    llm = make_llm(settings)
    original_factory = design.make_llm
    original_budget = design.DESIGN_AI_BUDGET_S
    design.make_llm = lambda: llm
    design.DESIGN_AI_BUDGET_S = 0.2
    try:
        start = time.monotonic()
        result = await design.suggest_template_design(
            product={"name": "Demo"},
            pkb={},
            script={
                "scenes": [
                    {
                        "scene_id": "s01",
                        "narration_segments": [
                            {"text": "Giới thiệu sản phẩm"},
                        ],
                    }
                ]
            },
            template="offset-shadow",
            asset_paths=[],
        )
        elapsed = time.monotonic() - start
        assert elapsed < 0.9, (
            elapsed
        )  # Mock replies after 1s; fallback must precede it.
        assert len(result["palettes"]) >= 2 and result["scenes"][0]["headline"]
        print(
            f"PASS slow HTTP dependency cancelled; fallback returned in {elapsed:.3f}s"
        )
    finally:
        design.make_llm = original_factory
        design.DESIGN_AI_BUDGET_S = original_budget
        await llm.transport._client.aclose()


asyncio.run(main())
