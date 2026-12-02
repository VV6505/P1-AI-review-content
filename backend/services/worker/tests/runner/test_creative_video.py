from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.runner.fakes import PRODUCT, JobsDb, job
from worker.render.ffmpeg import RenderResult
from worker.runner.video import VideoJobRunner
from worker.settings import Settings


def test_creative_job_pins_pkb_and_product_media_without_tts_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    video_job = job(
        "video",
        job_type="video",
        script_revision=1,
        pkb_version=2,
        input_snapshot={
            "options": {
                "template": "bento-saas-showcase",
                "audio_mode": "music-sfx",
                "pkb": {"name": "Injected"},
                "asset_paths": {"wrong": "elsewhere.png"},
            }
        },
    )
    crawl = job(
        "crawl",
        status="completed",
        result_manifest={"assets": [{"asset_id": "real", "path": str(tmp_path / "real.png")}]},
    )
    db = JobsDb(video_job, crawl)
    db.tables["products"] = [{"id": PRODUCT, "website_url": "https://example.com"}]
    db.tables["script_revisions"] = [
        {"product_id": PRODUCT, "revision": 1, "status": "approved", "content": {}}
    ]
    db.tables["product_knowledge"] = [
        {
            "product_id": PRODUCT,
            "version": 2,
            "status": "approved",
            "data": {"identity": {"name": "Pinned"}},
        }
    ]
    captured: list[dict[str, Any]] = []

    def fake_render(
        script: dict[str, Any], options: dict[str, Any], output: Path, *args: Any
    ) -> RenderResult:
        captured.append(options)
        output.mkdir(parents=True)
        target = output / "video.mp4"
        target.write_bytes(b"fixture")
        return RenderResult(video=target, manifest={"qa": {"passed": True}})

    monkeypatch.setattr("worker.runner.video.render_video", fake_render)
    runner = VideoJobRunner(
        db, Settings(video_output_dir=str(tmp_path / "out"), tts_provider="elevenlabs")
    )
    assert runner.run_once()
    assert db.by_id("video")["status"] == "completed"
    assert captured[0]["pkb"]["identity"]["name"] == "Pinned"
    assert set(captured[0]["asset_paths"]) == {"real"}


def test_creative_job_rejects_unapproved_pkb(tmp_path: Path) -> None:
    db = JobsDb(
        job(
            "video",
            job_type="video",
            script_revision=1,
            pkb_version=2,
            input_snapshot={"options": {"template": "premium-minimal"}},
        )
    )
    db.tables["products"] = [{"id": PRODUCT, "website_url": "https://example.com"}]
    db.tables["script_revisions"] = [
        {"product_id": PRODUCT, "revision": 1, "status": "approved", "content": {}}
    ]
    db.tables["product_knowledge"] = [
        {"product_id": PRODUCT, "version": 2, "status": "draft", "data": {}}
    ]
    assert VideoJobRunner(db, Settings(video_output_dir=str(tmp_path))).run_once()
    assert db.by_id("video")["status"] == "failed"
    assert "PKB version" in db.by_id("video")["error"]
