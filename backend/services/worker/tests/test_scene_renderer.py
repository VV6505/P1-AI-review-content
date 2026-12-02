"""Tests cho Modular / Scene-based Rendering, Fit-Text, Text Budget, Alpha Compositing & Cache."""

from __future__ import annotations

import json
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

import pytest

from worker.render.composer_script_gen import (
    _compact_pkb,
    build_fallback_composer_scenes,
)
from worker.render.ffmpeg import PRO_TEMPLATES, SUPPORTED_TEMPLATES, TEMPLATE_DEFAULT_BGM_PRESET
from worker.render.modular_composer import (
    MODULAR_SHELL_HTML,
    _assemble_composer_audio,
    render_modular_composer,
)
from worker.render.scene_registry import (
    SCENE_CATALOG,
    pick_non_repeating_scenes,
    resolve_composer_theme,
)
from worker.render.scene_renderer import (
    STAGE_UTILS_PATH,
    SceneJob,
    SceneRenderStats,
    _build_scene_ffmpeg_cmd,
    _render_scene_on_context,
    compute_safe_xfade,
    compute_scene_cache_key,
    compute_scene_frame_ranges,
    render_scenes_parallel,
    resolve_xfade_name,
    stitch_scenes_and_mix_audio,
)
from worker.render.text_budget import (
    apply_schema_max_lengths,
    enforce_text_budget,
    prompt_budget_rules,
)
from worker.settings import Settings


def test_text_budget_enforces_word_char_and_no_dangling_tail() -> None:
    # Khung 9:16 khóa tối đa 4 từ / 26 ký tự cho headline
    clipped = enforce_text_budget(
        "Công cụ tự động hóa quy trình làm việc cực kỳ nhanh chóng và tiện lợi",
        "headline",
        aspect_ratio="9:16",
    )
    assert len(clipped) <= 26
    assert len(clipped.split()) <= 4

    # Không để từ treo 'và' ở cuối
    no_dangle = enforce_text_budget(
        "Nhanh gọn và",
        "headline",
        max_words=3,
        max_chars=20,
    )
    assert not no_dangle.lower().endswith("và")

    rules = prompt_budget_rules("9:16")
    assert "9:16" in rules and "headline" in rules

    schema = {
        "type": "object",
        "properties": {
            "headline": {"type": "string"},
            "tags": {"type": "array", "items": {"type": "string"}},
        },
    }
    apply_schema_max_lengths(schema, {"headline": "headline", "tags": "badge"}, aspect_ratio="9:16")
    assert schema["properties"]["headline"]["maxLength"] == 26
    assert schema["properties"]["tags"]["items"]["maxLength"] == 18


def test_compute_scene_frame_ranges_global_and_local_modes() -> None:
    # Global contiguous timeline: zero frame drop or overlap
    global_ranges = compute_scene_frame_ranges([(0.0, 2.5), (2.5, 5.1), (5.1, 8.0)], fps=30)
    assert global_ranges == [(0, 75), (75, 153), (153, 240)]

    # Local independent per-scene timeline: each starts at frame 0
    local_ranges = compute_scene_frame_ranges([(0.0, 2.0), (0.0, 3.0), (0.0, 1.5)], fps=30)
    assert local_ranges == [(0, 60), (0, 90), (0, 45)]


def test_non_repeating_scene_picker_intra_and_cross_video() -> None:
    history: list[dict[str, object]] = []
    fingerprints: list[str] = []

    for seed in range(1, 11):
        plan = pick_non_repeating_scenes(
            format_length="standard",
            variation_seed=seed,
            has_video_clip=True,
            has_images=True,
            recent_history=history,
        )
        seq = plan.scene_sequence
        assert len(seq) == 5
        # Không trùng template_id trong cùng 1 video
        assert len(set(seq)) == len(seq)
        # Không trùng visual_family giữa 2 cảnh kề nhau
        for i in range(len(seq) - 1):
            assert SCENE_CATALOG[seq[i]].visual_family != SCENE_CATALOG[seq[i + 1]].visual_family

        fingerprints.append(plan.fingerprint)
        history.insert(0, plan.to_dict())

    # 10 video liên tiếp tạo ra tối thiểu 6 biến thể khác nhau rõ rệt
    assert len(set(fingerprints)) >= 6


def test_modular_composer_registration_and_fallback_scenes() -> None:
    assert "modular-composer" in PRO_TEMPLATES
    assert "modular-composer" in SUPPORTED_TEMPLATES
    assert TEMPLATE_DEFAULT_BGM_PRESET["modular-composer"] == "upbeat-social"
    assert MODULAR_SHELL_HTML.is_file()
    assert STAGE_UTILS_PATH.is_file()

    theme = resolve_composer_theme("#2563EB", theme_mode="brand-dark", texture="mesh")
    assert theme["accent_color"] == "#2563EB"
    assert theme["mode"] == "brand-dark"

    pkb = {
        "identity": {"name": {"value": "AcmeAI"}, "tagline": {"value": "Tự động hóa quy trình"}},
        "features": [
            {"name": "Lập lịch AI", "description": "Tự động xếp việc thông minh"},
            {"name": "Báo cáo nhanh", "description": "Biểu đồ trực quan theo tuần"},
        ],
        "pricing": {
            "plans": [
                {"name": "Free", "list_price": 0, "currency": "USD"},
                {"name": "Pro", "list_price": 9, "currency": "USD"},
            ]
        },
    }
    plan = pick_non_repeating_scenes(format_length="short", variation_seed=2)
    scenes = build_fallback_composer_scenes(
        _compact_pkb(pkb),
        plan,
        product_name="AcmeAI",
        host="acme.ai",
        aspect_ratio="9:16",
    )
    assert len(scenes) == 4
    for sc in scenes:
        assert sc["template_id"] in SCENE_CATALOG
        assert len(sc["data"]["headline"]) <= 26


def test_scene_cache_key_changes_only_when_scene_content_changes(tmp_path: Path) -> None:
    job_a = SceneJob(
        index=0,
        scene_id="c01",
        stage_html=MODULAR_SHELL_HTML,
        payload={"scene": {"template_id": "text_punch", "data": {"headline": "Xin Chào"}}},
        start_s=0.0,
        end_s=1.0,
        width=720,
        height=1280,
        fps=30,
    )
    job_b = SceneJob(
        index=0,
        scene_id="c01",
        stage_html=MODULAR_SHELL_HTML,
        payload={"scene": {"template_id": "text_punch", "data": {"headline": "Khác Rồi"}}},
        start_s=0.0,
        end_s=1.0,
        width=720,
        height=1280,
        fps=30,
    )
    k1 = compute_scene_cache_key(job_a, 0, 30)
    k2 = compute_scene_cache_key(job_a, 0, 30)
    k3 = compute_scene_cache_key(job_b, 0, 30)
    assert k1 == k2
    assert k1 != k3


def test_playwright_fit_text_parallel_render_alpha_overlay_and_cache(tmp_path: Path) -> None:
    """E2E thật với Playwright + FFmpeg: kiểm chứng fitText, overlay nền clip, concat và cache."""
    settings = Settings(
        video_output_dir=str(tmp_path / "videos"),
        render_scene_workers=2,
        render_scene_cache_enabled=True,
    )

    # 1. Tạo clip nền giả lập 1 giây và file audio 2 giây bằng FFmpeg lavfi
    bg_clip = tmp_path / "bg_demo.webm"
    master_wav = tmp_path / "master.wav"
    subprocess.run(
        [
            settings.ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=640x360:rate=30:duration=1",
            "-c:v",
            "libvpx",
            "-b:v",
            "500k",
            str(bg_clip),
        ],
        check=True,
        timeout=60,
    )
    subprocess.run(
        [
            settings.ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=stereo:d=1.2",
            str(master_wav),
        ],
        check=True,
        timeout=30,
    )

    theme = resolve_composer_theme("#16A85C", theme_mode="brand-light", texture="grid")
    scene1 = {
        "id": "s01",
        "template_id": "text_punch",
        "start": 0.0,
        "end": 0.6,
        "data": {
            "kicker": "TEST FIT TEXT",
            # Cố tình truyền chuỗi rất dài để kiểm chứng fitText co font không tràn khung
            "headline": "TIÊU ĐỀ RẤT DÀI ĐỂ KIỂM CHỨNG TỰ ĐỘNG CO CỠ CHỮ KHÔNG CẮT KHUNG",
            "subtitle": "Kiểm thử tự động khung dọc 9:16",
        },
    }
    scene2 = {
        "id": "s02",
        "template_id": "clip_hero_overlay",
        "start": 0.0,
        "end": 0.6,
        "data": {
            "kicker": "LIVE OVERLAY",
            "badge": "WEBM",
            "headline": "Chồng Lớp Trong Suốt",
            "subtitle": "FFmpeg overlay mượt mà",
        },
    }

    jobs = [
        SceneJob(
            index=0,
            scene_id="s01",
            stage_html=MODULAR_SHELL_HTML,
            payload={
                "width": 540,
                "height": 960,
                "theme": theme,
                "motion_profile": "snappy",
                "scene": scene1,
                "timeline": [scene1],
            },
            start_s=0.0,
            end_s=0.6,
            width=540,
            height=960,
            fps=15,
            cache_namespace="test-e2e",
        ),
        SceneJob(
            index=1,
            scene_id="s02",
            stage_html=MODULAR_SHELL_HTML,
            payload={
                "width": 540,
                "height": 960,
                "theme": theme,
                "motion_profile": "smooth",
                "scene": scene2,
                "timeline": [scene2],
            },
            start_s=0.0,
            end_s=0.6,
            width=540,
            height=960,
            fps=15,
            bg_video_path=bg_clip,
            bg_video_speed=1.2,
            cache_namespace="test-e2e",
        ),
    ]

    cache_dir = tmp_path / "_scene_cache"
    files_run1, stats1 = render_scenes_parallel(
        jobs, tmp_path / "run1", settings, cache_dir=cache_dir
    )
    assert len(files_run1) == 2
    assert stats1.rendered_scenes == 2
    assert stats1.cache_hits == 0

    # Lần 2 với cùng dữ liệu phải hit cache 100% (không mở Playwright)
    files_run2, stats2 = render_scenes_parallel(
        jobs, tmp_path / "run2", settings, cache_dir=cache_dir
    )
    assert len(files_run2) == 2
    assert stats2.cache_hits == 2
    assert stats2.rendered_scenes == 0

    final_mp4 = tmp_path / "final.mp4"
    stitch_scenes_and_mix_audio(files_run2, master_wav, final_mp4, settings, fps=15)
    assert final_mp4.is_file() and final_mp4.stat().st_size > 10_000

    probe = json.loads(
        subprocess.run(
            [
                settings.ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type,codec_name,width,height,sample_rate",
                "-of",
                "json",
                str(final_mp4),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout
    )
    v_stream = next(s for s in probe["streams"] if s["codec_type"] == "video")
    a_stream = next(s for s in probe["streams"] if s["codec_type"] == "audio")
    assert v_stream["codec_name"] == "h264"
    assert v_stream["width"] == 540
    assert v_stream["height"] == 960
    assert a_stream["codec_name"] == "aac"
    assert str(a_stream["sample_rate"]) == "48000"


def _probe_media(ffprobe_bin: str, media_path: Path) -> dict[str, Any]:
    return dict(
        json.loads(
            subprocess.run(
                [
                    ffprobe_bin,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration:stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate",
                    "-of",
                    "json",
                    str(media_path),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            ).stdout
        )
    )


def test_transparent_bg_without_bg_video_uses_png_codec(tmp_path: Path) -> None:
    """BUG-01: transparent_bg=True không bg_video_path phải dùng -vcodec png, tránh mjpeg."""
    cmd_mp4, alpha_mp4 = _build_scene_ffmpeg_cmd(
        ffmpeg_bin="ffmpeg",
        width=640,
        height=360,
        fps=15,
        num_frames=5,
        out_mp4=tmp_path / "alpha.mp4",
        bg_video_path=None,
        bg_video_speed=1.0,
        transparent_bg=True,
    )
    assert alpha_mp4 is True
    assert "png" in cmd_mp4
    assert "mjpeg" not in cmd_mp4

    cmd_webm, alpha_webm = _build_scene_ffmpeg_cmd(
        ffmpeg_bin="ffmpeg",
        width=640,
        height=360,
        fps=15,
        num_frames=5,
        out_mp4=tmp_path / "alpha.webm",
        bg_video_path=None,
        bg_video_speed=1.0,
        transparent_bg=True,
    )
    assert alpha_webm is True
    assert "png" in cmd_webm
    assert "libvpx-vp9" in cmd_webm
    assert "yuva420p" in cmd_webm

    # Render thật 1 cảnh ngắn với transparent_bg=True và bg_video_path=None
    settings = Settings(
        video_output_dir=str(tmp_path / "videos"),
        render_scene_workers=1,
        render_scene_cache_enabled=False,
    )
    theme = resolve_composer_theme("#16A85C", theme_mode="brand-light", texture="grid")
    scene = {
        "id": "alpha01",
        "template_id": "text_punch",
        "start": 0.0,
        "end": 0.3,
        "data": {"kicker": "ALPHA", "headline": "PNG Pipe Safe", "subtitle": "No mjpeg mismatch"},
    }
    job = SceneJob(
        index=0,
        scene_id="alpha01",
        stage_html=MODULAR_SHELL_HTML,
        payload={
            "width": 320,
            "height": 180,
            "theme": theme,
            "motion_profile": "snappy",
            "scene": scene,
            "timeline": [scene],
        },
        start_s=0.0,
        end_s=0.3,
        width=320,
        height=180,
        fps=10,
        transparent_bg=True,
        cache_namespace="test-alpha",
    )
    files, _stats = render_scenes_parallel([job], tmp_path / "out", settings)
    assert len(files) == 1 and files[0].is_file()
    probe = _probe_media(settings.ffprobe_bin, files[0])
    v_stream = next(s for s in probe["streams"] if s["codec_type"] == "video")
    assert v_stream["codec_name"] == "h264"
    assert v_stream["width"] == 320 and v_stream["height"] == 180


def test_ffmpeg_broken_pipe_preserves_stderr_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BUG-02: Khi FFmpeg thoát sớm gây BrokenPipeError vẫn phải giữ trọn log stderr gốc."""

    class _FakePage:
        def set_viewport_size(self, _size: dict[str, int]) -> None:
            return None

        def goto(self, _url: str, **_kwargs: Any) -> None:
            return None

        def evaluate(self, _expr: str, *_args: Any) -> None:
            return None

        def screenshot(self, **_kwargs: Any) -> bytes:
            return b"\xff\xd8\xff" + (b"x" * 65536)

        def close(self) -> None:
            return None

    class _FakeContext:
        def new_page(self) -> _FakePage:
            return _FakePage()

    def _failing_cmd(**_kwargs: Any) -> tuple[list[str], bool]:
        return (
            [
                sys.executable,
                "-c",
                "import sys; sys.stderr.write('SIMULATED_FFMPEG_STDERR_BOOM\\n'); "
                "sys.stderr.flush(); sys.exit(2)",
            ],
            False,
        )

    monkeypatch.setattr("worker.render.scene_renderer._build_scene_ffmpeg_cmd", _failing_cmd)
    job = SceneJob(
        index=0,
        scene_id="broken01",
        stage_html=MODULAR_SHELL_HTML,
        payload={},
        start_s=0.0,
        end_s=1.0,
        width=320,
        height=180,
        fps=30,
    )
    with pytest.raises(RuntimeError) as exc_info:
        _render_scene_on_context(_FakeContext(), job, 0, 30, tmp_path / "broken.mp4", "ffmpeg")

    msg = str(exc_info.value)
    assert "exit 2" in msg
    assert "SIMULATED_FFMPEG_STDERR_BOOM" in msg


def test_mixed_viewport_and_fps_batch(tmp_path: Path) -> None:
    """BUG-04: Batch trộn khác viewport (16:9 + 9:16) và khác fps phải render đúng từng cảnh."""
    settings = Settings(
        video_output_dir=str(tmp_path / "videos"),
        render_scene_workers=1,
        render_scene_cache_enabled=False,
    )
    theme = resolve_composer_theme("#2563EB", theme_mode="brand-light", texture="grid")
    s_wide = {
        "id": "wide",
        "template_id": "text_punch",
        "start": 0.0,
        "end": 0.4,
        "data": {"kicker": "16:9", "headline": "Wide Scene", "subtitle": "15 fps"},
    }
    s_tall = {
        "id": "tall",
        "template_id": "text_punch",
        "start": 0.0,
        "end": 0.5,
        "data": {"kicker": "9:16", "headline": "Tall Scene", "subtitle": "10 fps"},
    }
    jobs = [
        SceneJob(
            index=0,
            scene_id="wide",
            stage_html=MODULAR_SHELL_HTML,
            payload={
                "width": 640,
                "height": 360,
                "theme": theme,
                "motion_profile": "snappy",
                "scene": s_wide,
                "timeline": [s_wide],
            },
            start_s=0.0,
            end_s=0.4,
            width=640,
            height=360,
            fps=15,
            cache_namespace="test-mixed",
        ),
        SceneJob(
            index=1,
            scene_id="tall",
            stage_html=MODULAR_SHELL_HTML,
            payload={
                "width": 360,
                "height": 640,
                "theme": theme,
                "motion_profile": "snappy",
                "scene": s_tall,
                "timeline": [s_tall],
            },
            start_s=0.0,
            end_s=0.5,
            width=360,
            height=640,
            fps=10,
            cache_namespace="test-mixed",
        ),
    ]

    files, _stats = render_scenes_parallel(jobs, tmp_path / "mixed", settings)
    p0 = _probe_media(settings.ffprobe_bin, files[0])
    p1 = _probe_media(settings.ffprobe_bin, files[1])
    v0 = next(s for s in p0["streams"] if s["codec_type"] == "video")
    v1 = next(s for s in p1["streams"] if s["codec_type"] == "video")
    assert (v0["width"], v0["height"]) == (640, 360)
    assert v0["r_frame_rate"] == "15/1"
    assert (v1["width"], v1["height"]) == (360, 640)
    assert v1["r_frame_rate"] == "10/1"


def test_modular_composer_xfade_preserves_av_sync_and_ducking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BUG-03 & BUG-05: Bật xfade không bị rút ngắn video lệch audio và có sidechaincompress."""
    settings = Settings(
        video_output_dir=str(tmp_path / "videos"),
        page_store_dir=str(tmp_path / "store"),
        render_scene_workers=1,
        render_scene_cache_enabled=False,
    )

    assert resolve_xfade_name("smoothup") == "smoothup"
    assert resolve_xfade_name("none") == ""
    assert compute_safe_xfade([2.0, 2.0, 2.0], 0.28) == 0.28
    assert compute_safe_xfade([0.6, 2.0], 0.28) == 0.21

    # 1. Kiểm chứng _assemble_composer_audio chạy với voice + BGM (sidechaincompress) + SFX
    voice_wav = tmp_path / "voice.wav"
    with wave.open(str(voice_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(48000)
        wf.writeframes(b"\x00\x04" * (48000 * 3))

    master_wav = _assemble_composer_audio(
        timeline=[
            {"id": "c01", "start": 0.0, "end": 1.5},
            {"id": "c02", "start": 1.5, "end": 3.0},
        ],
        total_s=3.0,
        voice_wav=voice_wav,
        output_dir=tmp_path / "audio_check",
        settings=settings,
        bgm_preset="upbeat-social",
        sfx_preset="ui-minimal",
    )
    assert master_wav.is_file()
    audio_probe = _probe_media(settings.ffprobe_bin, master_wav)
    assert abs(float(audio_probe["format"]["duration"]) - 3.0) <= 0.1

    # 2. Kiểm chứng render_modular_composer bù đúng `xfade_pad_s` và stitch ra video khớp audio
    class _StubTts:
        provider = "stub"

        def synthesize(self, scene_id: str, text: str, output_dir: Path) -> tuple[Path, float]:
            del text
            output_dir.mkdir(parents=True, exist_ok=True)
            wav_path = output_dir / f"{scene_id}.wav"
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(48000)
                wf.writeframes(b"\x00\x02" * int(48000 * 2.0))
            return wav_path, 2.0

    captured_jobs: list[SceneJob] = []

    def _fake_render_scenes_parallel(
        jobs: list[SceneJob],
        scenes_dir: Path,
        cfg: Settings,
        **_kwargs: Any,
    ) -> tuple[list[Path], SceneRenderStats]:
        scenes_dir.mkdir(parents=True, exist_ok=True)
        captured_jobs.extend(jobs)
        out_paths: list[Path] = []
        colors = ("#16A85C", "#2563EB", "#F59E0B")
        for job in jobs:
            dur = round(job.end_s - job.start_s, 4)
            out_file = scenes_dir / f"scene_{job.index:02d}_{job.scene_id}.mp4"
            color_hex = colors[job.index % len(colors)]
            lavfi_src = f"color=c={color_hex}:s={job.width}x{job.height}:r={job.fps}:d={dur:.4f}"
            subprocess.run(
                [
                    cfg.ffmpeg_bin,
                    "-y",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    lavfi_src,
                    "-c:v",
                    "libx264",
                    "-preset",
                    "ultrafast",
                    "-pix_fmt",
                    "yuv420p",
                    "-video_track_timescale",
                    "30000",
                    "-an",
                    str(out_file),
                ],
                check=True,
                timeout=60,
            )
            out_paths.append(out_file)
        return out_paths, SceneRenderStats(
            total_scenes=len(jobs),
            cache_hits=0,
            rendered_scenes=len(jobs),
            workers_used=1,
            elapsed_s=0.1,
        )

    monkeypatch.setattr(
        "worker.render.modular_composer.render_scenes_parallel", _fake_render_scenes_parallel
    )

    composer_script = {
        "scenes": [
            {
                "scene_id": "c01_hook",
                "template_id": "text_punch",
                "duration_s": 2.0,
                "narration": "Cảnh mở đầu",
                "data": {"headline": "Hook"},
            },
            {
                "scene_id": "c02_mid",
                "template_id": "bento_grid",
                "duration_s": 2.0,
                "narration": "Cảnh giữa",
                "data": {"headline": "Mid"},
            },
            {
                "scene_id": "c03_cta",
                "template_id": "cta_pulse",
                "duration_s": 2.0,
                "narration": "Cảnh kết thúc",
                "data": {"headline": "CTA"},
            },
        ]
    }
    video_path, manifest = render_modular_composer(
        script={},
        options={
            "aspect_ratio": "16:9",
            "resolution": "720p",
            "transition": "smoothup",
            "audio_mode": "voiceover",
            "bgm_preset": "upbeat-social",
            "sfx_preset": "ui-minimal",
            "product_name": "CodeCast",
            "website_url": "https://codecast.ai",
            "composer_script": composer_script,
        },
        output_dir=tmp_path / "composer_xfade",
        settings=settings,
        tts=_StubTts(),
    )

    # 2 cảnh đầu được bù +0.28s, cảnh cuối giữ nguyên 2.0s → sau 2 lần xfade còn đúng ~6.0s
    assert len(captured_jobs) == 3
    assert captured_jobs[0].end_s == pytest.approx(2.28, abs=0.01)
    assert captured_jobs[1].end_s == pytest.approx(2.28, abs=0.01)
    assert captured_jobs[2].end_s == pytest.approx(2.0, abs=0.01)
    assert video_path.is_file()
    assert abs(float(manifest["duration_s"]) - 6.0) <= 0.15
    assert manifest["qa"]["technical_passed"] is True
