"""Tests cho template `music-mv` (script gen, alignment, upload sandbox, Playwright E2E render)."""

from __future__ import annotations

import asyncio
import math
import struct
import wave
from pathlib import Path
from typing import Any

import pytest

from worker.render.asset_paths import resolve_music_upload_path
from worker.render.music_mv import (
    MUSIC_UPLOAD_SUBDIR,
    _align_section_karaoke,
    _extract_wav_duration_and_rms,
    render_music_mv,
)
from worker.render.music_mv_script_gen import (
    _assemble_music_mv_sections,
    _fallback_music_mv_fields,
    build_composition_plan,
    generate_music_mv_script,
)
from worker.settings import Settings


def _make_test_wav(path: Path, duration_s: float = 3.2, sample_rate: int = 48_000) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    n_frames = int(duration_s * sample_rate)
    samples = bytearray()
    for i in range(n_frames):
        t = i / float(sample_rate)
        # Nhịp 2Hz có độ lớn thay đổi để kiểm tra RMS envelope
        amp = 0.25 + 0.55 * abs(math.sin(math.pi * 2.0 * t))
        val = int(max(-32767, min(32767, amp * 18000.0 * math.sin(2.0 * math.pi * 220.0 * t))))
        samples.extend(struct.pack("<hh", val, val))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(samples))
    return path


def test_music_mv_fallback_script_and_composition_plan() -> None:
    compact = {
        "name": "Todoist",
        "tagline": "Organize your work and life",
        "features": [
            {"name": "Natural language capture", "description": "Type tasks fast"},
            {"name": "Calendar view", "description": "Plan your week"},
            {"name": "Shared team space", "description": "Collaborate easily"},
        ],
        "pricing_plans": [
            {"name": "Beginner", "price": 0, "currency": "USD"},
            {"name": "Pro", "price": 5, "currency": "USD"},
        ],
        "usp": ["50+ million professionals"],
    }
    for fmt, expected_secs in (("short", 3), ("full", 5)):
        fb = _fallback_music_mv_fields(
            compact,
            product_name="Todoist",
            host="todoist.com",
            format_length=fmt,
            language="bilingual",
        )
        secs = _assemble_music_mv_sections(fb, fallback_fields=fb, format_length=fmt)
        assert len(secs) == expected_secs
        plan = build_composition_plan(
            secs, music_genre="street-pop-rap", custom_music_prompt="bright dan tranh riff"
        )
        assert len(plan["sections"]) == expected_secs
        assert plan["positive_global_styles"][0] == "bright dan tranh riff"


def test_generate_music_mv_script_fallback_without_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("offline")

    monkeypatch.setattr("worker.render.music_mv_script_gen.make_llm", _boom)
    res = asyncio.run(
        generate_music_mv_script(
            product={"name": "Todoist", "website_url": "https://todoist.com"},
            pkb={"features": [{"name": "Calendar View", "description": "Plan week"}]},
            music_genre="lofi-chill-rap",
            format_length="short",
            language="vi",
            detected_brand_color="#E85848",
        )
    )
    assert res["source"] == "pkb_fallback"
    assert res["music_genre"] == "lofi-chill-rap"
    assert res["bpm"] == 96
    assert res["detected_brand_color"] == "#E85848"
    assert len(res["sections"]) == 3
    assert len(res["recap_items"]) == 3


def test_resolve_music_upload_path_sandbox(tmp_path: Path) -> None:
    upload_root = tmp_path / "videos" / MUSIC_UPLOAD_SUBDIR
    ok_file = upload_root / "prod-1" / "track.mp3"
    ok_file.parent.mkdir(parents=True, exist_ok=True)
    ok_file.write_bytes(b"mp3")
    outside = tmp_path / "outside.mp3"
    outside.write_bytes(b"secret")

    assert resolve_music_upload_path(str(ok_file), upload_root) == ok_file.resolve()
    assert resolve_music_upload_path(str(outside), upload_root) is None


def test_rms_envelope_and_karaoke_alignment(tmp_path: Path) -> None:
    wav = _make_test_wav(tmp_path / "beat.wav", duration_s=2.0)
    dur, env = _extract_wav_duration_and_rms(wav, fps=30)
    assert 1.9 <= dur <= 2.1
    assert len(env) >= 55
    assert max(env) <= 1.0 and min(env) >= 0.0

    sec = {"id": "mv01", "start": 0.0, "end": 4.0, "lines": ["Hello Todoist!", "Gọn gàng ngay!"]}
    scribe = [
        {"text": "Hello", "start": 0.6, "end": 1.0},
        {"text": "Todoist", "start": 1.1, "end": 1.6},
        {"text": "gon", "start": 2.0, "end": 3.4},
    ]
    aligned = _align_section_karaoke(sec, scribe, prefer_scribe_text=False)
    assert len(aligned) == 2
    assert aligned[0]["start"] >= 0.6
    assert aligned[1]["words"][-1]["text"] == "ngay!"

    direct = _align_section_karaoke(sec, scribe, prefer_scribe_text=True)
    assert len(direct) == 1
    assert [w["text"] for w in direct[0]["words"]] == ["Hello", "Todoist", "gon"]


def test_render_music_mv_e2e_with_uploaded_audio(tmp_path: Path) -> None:
    video_root = tmp_path / "videos"
    upload_file = video_root / MUSIC_UPLOAD_SUBDIR / "p1" / "custom.wav"
    _make_test_wav(upload_file, duration_s=3.0)

    pages_root = tmp_path / "pages"
    shot = pages_root / "job1" / "media" / "home.png"
    shot.parent.mkdir(parents=True, exist_ok=True)
    # 1x1 PNG hợp lệ
    shot.write_bytes(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
        b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
    )

    settings = Settings(
        page_store_dir=str(pages_root),
        video_output_dir=str(video_root),
        render_scene_workers=2,
        render_scene_cache_enabled=False,
    )
    out_dir = video_root / "job-mv-test"
    mp4, manifest = render_music_mv(
        script={},
        options={
            "aspect_ratio": "9:16",
            "resolution": "720p",
            "product_name": "Todoist",
            "website_url": "https://todoist.com",
            "music_source": "upload",
            "custom_audio_path": str(upload_file),
            "enable_scribe_sync": False,
            "use_elevenlabs_audio": False,
            "brand_accent": "#E85848",
            "asset_paths": {"crawl:screenshot:top": str(shot)},
            "music_mv_script": {
                "song_title": "Todoist Anthem",
                "music_genre": "street-pop-rap",
                "bpm": 120,
                "format_length": "short",
                "language": "bilingual",
                "sections": [
                    {
                        "id": "mv01_intro",
                        "section_name": "Intro",
                        "duration_ms": 3000,
                        "bg_scene": "cafe-street",
                        "character_mode": "crowd-party",
                        "lines": ["Yo! Todoist review!", "Gọn gàng ngay!"],
                        "flashcard": {
                            "title": "Calendar View",
                            "subtitle": "50M+ professionals",
                            "highlight": "PRO $5",
                            "show_product_image": True,
                        },
                        "speech_bubbles": [{"speaker": "left", "text": "Free $0?"}],
                    }
                ],
                "recap_items": [
                    {"label": "50M+ Users", "detail": "Trusted worldwide"},
                    {"label": "Natural Capture", "detail": "Type fast"},
                    {"label": "Free & Pro $5", "detail": "todoist.com"},
                ],
            },
        },
        output_dir=out_dir,
        settings=settings,
    )
    assert mp4.is_file() and mp4.stat().st_size > 10_000
    assert manifest["template"] == "music-mv"
    assert manifest["audio_source"] == "custom_upload"
    assert manifest["qa"]["passed"] is True
    assert manifest["qa"]["product_media_present"] is True
