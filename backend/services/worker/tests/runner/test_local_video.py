import base64
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from worker.render.ffmpeg import (
    RenderError,
    _display_headline,
    _motion_filter,
    _plan_continuous_timeline,
    render_video,
)
from worker.render.tts import (
    ContinuousAudio,
    ElevenLabsTts,
    FallbackTts,
    TtsError,
    WordTiming,
    align_beats_to_words,
    alignment_to_words,
    make_tts,
    split_tts_text,
)
from worker.settings import Settings


class ToneTts:
    def synthesize(self, scene_id: str, text: str, output_dir: Path) -> tuple[Path, float]:
        del text
        output_dir.mkdir(parents=True, exist_ok=True)
        target = output_dir / f"{scene_id}.wav"
        with wave.open(str(target), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(8000)
            audio.writeframes(b"\0\0" * 8000)
        return target, 1.0


class StubTts:
    def __init__(self, *, fail_on: str | None = None) -> None:
        self.fail_on = fail_on
        self.calls: list[str] = []

    def synthesize(self, scene_id: str, text: str, output_dir: Path) -> tuple[Path, float]:
        del text
        self.calls.append(scene_id)
        if scene_id == self.fail_on:
            raise TtsError("provider tạm lỗi")
        return output_dir / f"{scene_id}.wav", 1.0


def test_video_headlines_use_approved_copy_instead_of_internal_roles() -> None:
    script = {
        "hook": {"text": "Ảnh quá nặng, website tải mãi chưa xong?"},
        "cta": {"text": "Khám phá Squoosh để nén ảnh của bạn."},
    }
    assert _display_headline({"role": "hook"}, script, {}, "Lời đọc") == script["hook"]["text"]
    assert _display_headline({"role": "cta"}, script, {}, "Lời đọc") == script["cta"]["text"]
    assert (
        _display_headline({"role": "demo"}, script, {}, "Kéo ảnh vào Squoosh")
        == "Kéo ảnh vào Squoosh"
    )


def test_tts_text_is_split_on_safe_boundaries() -> None:
    text = "Câu thứ nhất khá dài nhưng vẫn phải dễ nghe. " * 12
    chunks = split_tts_text(text)
    assert len(chunks) > 1
    assert all(chunk and len(chunk) <= 160 for chunk in chunks)
    assert " ".join(chunks) == " ".join(text.split())


def test_fallback_tts_recreates_every_scene_with_one_provider(tmp_path: Path) -> None:
    primary = StubTts(fail_on="s02")
    fallback = StubTts()
    result = FallbackTts(primary, fallback).synthesize_all(
        [("s01", "Một"), ("s02", "Hai"), ("s03", "Ba")], tmp_path
    )
    assert set(result) == {"s01", "s02", "s03"}
    assert primary.calls == ["s01", "s02"]
    assert fallback.calls == ["s01", "s02", "s03"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg chưa cài")
@pytest.mark.parametrize(
    ("ratio", "resolution", "template", "expected_resolution", "expected_fps"),
    [
        ("16:9", "720p", "cinematic", "1280x720", "24/1"),
        ("9:16", "720p", "cinematic", "720x1280", "24/1"),
        ("9:16", "1080p", "review-pro", "1080x1920", "30/1"),
        ("9:16", "720p", "reels-aurora", "720x1280", "30/1"),
    ],
)
def test_ffmpeg_renderer_outputs_qa_video(
    tmp_path: Path,
    ratio: str,
    resolution: str,
    template: str,
    expected_resolution: str,
    expected_fps: str,
) -> None:
    images = [tmp_path / "product-a.png", tmp_path / "product-b.png"]
    for index, image in enumerate(images):
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"{'testsrc' if index == 0 else 'testsrc2'}=size=320x180:rate=1",
                "-frames:v",
                "1",
                str(image),
            ],
            check=True,
        )
    scenes = []
    for index in range(1, 5):
        scenes.append(
            {
                "scene_id": f"s{index:02}",
                "role": "hook" if index == 1 else "cta" if index == 4 else "demo",
                "narration_segments": [
                    {"segment_id": f"s{index:02}-u01", "text": f"Tìm kiếm kết quả cảnh số {index}"}
                ],
                "subtitle_text": f"Cảnh số {index}",
                "visual_plan": {"asset_id": f"product-image-{(index - 1) % 2}"},
            }
        )
    result = render_video(
        {"scenes": scenes},
        {
            "aspect_ratio": ratio,
            "resolution": resolution,
            "template": template,
            "asset_paths": {
                "product-image-0": str(images[0]),
                "product-image-1": str(images[1]),
            },
        },
        tmp_path / "output",
        Settings(page_store_dir=str(tmp_path)),
        ToneTts(),
    )
    assert result.video.is_file()
    assert result.manifest["qa"]["passed"] is True
    assert result.manifest["resolution"] == expected_resolution
    assert result.manifest["fit_mode"] == "contain"
    if template in {"review-pro", "reels-aurora"}:
        assert result.manifest["scenes"][0]["graphics"]["card"] == "hook"
        assert result.manifest["scenes"][0]["graphics"]["badge"] == "TÌM KIẾM"
        assert result.manifest["scenes"][-1]["graphics"]["card"] == "cta"
    video_stream = next(
        stream for stream in result.manifest["probe"]["streams"] if stream["codec_type"] == "video"
    )
    assert video_stream["r_frame_rate"] == expected_fps
    assert 5.0 <= result.manifest["duration_s"] < 60.0
    # Lời test ngắn không bị ép kéo lên 40 giây; các cảnh giữ đúng thời lượng nội dung.
    durations = [scene["duration_s"] for scene in result.manifest["scenes"]]
    assert max(durations) - min(durations) < 0.01


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg chưa cài")
def test_renderer_combines_browser_clip_and_motion_image(tmp_path: Path) -> None:
    clip = tmp_path / "agent.webm"
    image = tmp_path / "product.png"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=640x360:rate=24",
            "-t",
            "2",
            "-c:v",
            "libvpx",
            str(clip),
        ],
        check=True,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=640x360:rate=1",
            "-frames:v",
            "1",
            str(image),
        ],
        check=True,
    )
    result = render_video(
        {
            "scenes": [
                {
                    "scene_id": "s01",
                    "narration_segments": [{"text": "Clip thao tác sản phẩm"}],
                    "visual_plan": {"asset_id": "agent-clip"},
                },
                {
                    "scene_id": "s02",
                    "narration_segments": [{"text": "Ảnh giới thiệu sản phẩm"}],
                    "visual_plan": {"asset_id": "product-image"},
                },
            ]
        },
        {
            "aspect_ratio": "9:16",
            "asset_paths": {"agent-clip": str(clip), "product-image": str(image)},
            "scene_overrides": {"s02": {"motion": "pan_right"}},
        },
        tmp_path / "output",
        Settings(page_store_dir=str(tmp_path)),
        ToneTts(),
    )
    assert result.manifest["qa"]["passed"] is True
    assert result.manifest["scenes"][0]["asset_id"] == "agent-clip"
    assert result.manifest["scenes"][1]["motion"] == "pan_right"


def test_renderer_rejects_asset_outside_worker_store(tmp_path: Path) -> None:
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"not-read")
    with pytest.raises(RenderError, match="ngoài kho tư liệu"):
        render_video(
            {
                "scenes": [
                    {
                        "scene_id": "s01",
                        "narration_segments": [{"segment_id": "u1", "text": "Xin chào"}],
                        "visual_plan": {"asset_id": "outside"},
                    }
                ]
            },
            {"asset_paths": {"outside": str(outside)}},
            tmp_path / "output",
            Settings(page_store_dir=str(tmp_path / "allowed")),
            ToneTts(),
        )


def test_align_beats_to_words_keeps_sentence_and_handles_expanded_tokens() -> None:
    items = [
        ("s01", "Ghép PDF 100% miễn phí."),
        ("s02_b1", "Xử lý ngay trên trình duyệt,"),
        ("s02_b2", "không cần cài đặt."),
    ]
    words = [
        WordTiming("Ghép", 0.10, 0.35),
        WordTiming("PDF", 0.36, 0.70),
        WordTiming("100", 0.72, 1.00),
        WordTiming("phần", 1.01, 1.20),
        WordTiming("trăm", 1.21, 1.40),
        WordTiming("miễn", 1.42, 1.65),
        WordTiming("phí", 1.66, 1.90),
        WordTiming("Xử", 2.50, 2.70),
        WordTiming("lý", 2.71, 2.90),
        WordTiming("ngay", 2.91, 3.10),
        WordTiming("trên", 3.11, 3.30),
        WordTiming("trình", 3.31, 3.55),
        WordTiming("duyệt", 3.56, 3.85),
        WordTiming("không", 4.05, 4.25),
        WordTiming("cần", 4.26, 4.45),
        WordTiming("cài", 4.46, 4.65),
        WordTiming("đặt", 4.66, 4.95),
    ]
    segments, words_by_id = align_beats_to_words(items, words, total_duration_s=5.40)
    assert segments["s01"] == (0.10, 1.90)
    assert segments["s02_b1"] == (2.50, 3.85)
    assert segments["s02_b2"] == (4.05, 4.95)
    assert [w.text for w in words_by_id["s01"]] == [
        "Ghép",
        "PDF",
        "100",
        "phần",
        "trăm",
        "miễn",
        "phí",
    ]
    assert [w.text for w in words_by_id["s02_b2"]] == ["không", "cần", "cài", "đặt"]


def test_plan_continuous_timeline_aligns_xfade_offsets_with_zero_drift() -> None:
    ids = ["s01", "s02_b1", "s02_b2", "s03"]
    segments = {
        "s01": (0.12, 2.72),
        "s02_b1": (3.50, 6.12),
        "s02_b2": (6.34, 8.48),
        "s03": (9.24, 11.18),
    }
    tl = _plan_continuous_timeline(ids, segments, 11.90, fps=30, want_xfade=True)
    assert tl.use_xfade is True
    assert tl.xfade_dur > 0
    # Tổng độ dài sau khi xfade khớp đúng mốc kết thúc cuối cùng (không lệch frame).
    stitched = sum(tl.clip_durations) - (len(ids) - 1) * tl.xfade_dur
    assert abs(stitched - tl.total_video_s) < 1e-6
    # Mỗi chuyển cảnh nằm chính giữa khoảng nghỉ giữa hai beat.
    for idx in range(1, len(ids)):
        assert abs(tl.clip_origins[idx] - (tl.cuts[idx] - tl.xfade_dur / 2.0)) < 1e-6
        assert segments[ids[idx - 1]][1] <= tl.cuts[idx] <= segments[ids[idx]][0]


class ContinuousToneTts:
    def synthesize(self, scene_id: str, text: str, output_dir: Path) -> tuple[Path, float]:
        raise AssertionError(f"expected continuous synthesis, got per-scene {scene_id}")

    def synthesize_continuous(
        self, items: list[tuple[str, str]], output_dir: Path
    ) -> ContinuousAudio:
        output_dir.mkdir(parents=True, exist_ok=True)
        wav = output_dir / "full.wav"
        total_s = max(6.0, len(items) * 2.2)
        n_frames = int(total_s * 24000)
        with wave.open(str(wav), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(24000)
            audio.writeframes(b"\0\0" * n_frames)
        segments: dict[str, tuple[float, float]] = {}
        words_by_id: dict[str, list[WordTiming]] = {}
        cursor = 0.15
        for beat_id, text in items:
            tokens = text.split()
            span = 1.65
            step = span / max(1, len(tokens))
            beat_words = [
                WordTiming(
                    text=tok,
                    start_s=round(cursor + i * step, 3),
                    end_s=round(cursor + (i + 1) * step - 0.02, 3),
                )
                for i, tok in enumerate(tokens)
            ]
            segments[beat_id] = (beat_words[0].start_s, beat_words[-1].end_s)
            words_by_id[beat_id] = beat_words
            cursor += 2.10
        return ContinuousAudio(
            audio_path=wav,
            total_duration_s=total_s,
            provider="edge",
            segments=segments,
            words_by_id=words_by_id,
        )


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg chưa cài")
@pytest.mark.parametrize("template", ["offset-shadow", "cinematic"])
def test_renderer_continuous_tts_renders_single_audio_track(tmp_path: Path, template: str) -> None:
    images = [tmp_path / "p1.png", tmp_path / "p2.png"]
    for idx, image in enumerate(images):
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"{'testsrc' if idx == 0 else 'testsrc2'}=size=320x180:rate=1",
                "-frames:v",
                "1",
                str(image),
            ],
            check=True,
        )
    scenes = [
        {
            "scene_id": "s01",
            "role": "hook",
            "narration_segments": [{"text": "Bạn muốn xử lý PDF cực nhanh ngay trên web?"}],
            "visual_plan": {"asset_id": "img-0"},
        },
        {
            "scene_id": "s02",
            "role": "demo",
            "narration_segments": [
                {
                    "text": (
                        "Công cụ này cho phép ghép và nén hàng chục tài liệu ngay trên trình "
                        "duyệt, không cần tải phần mềm hay gửi file lên máy chủ."
                    )
                }
            ],
            "visual_plan": {"asset_id": "img-1"},
        },
        {
            "scene_id": "s03",
            "role": "cta",
            "narration_segments": [{"text": "Dùng thử miễn phí ngay hôm nay."}],
            "visual_plan": {"asset_id": "img-0"},
        },
    ]
    result = render_video(
        {"scenes": scenes},
        {
            "aspect_ratio": "9:16",
            "resolution": "720p",
            "template": template,
            "asset_paths": {"img-0": str(images[0]), "img-1": str(images[1])},
        },
        tmp_path / "out",
        Settings(page_store_dir=str(tmp_path)),
        ContinuousToneTts(),
    )
    assert result.video.is_file()
    assert result.manifest["audio_mode"] == "continuous"
    assert result.manifest["tts_provider"] == "edge"
    assert result.manifest["qa"]["passed"] is True
    assert all("start_s" in s and "end_s" in s for s in result.manifest["scenes"])
    sum_scenes = sum(s["duration_s"] for s in result.manifest["scenes"])
    assert abs(sum_scenes - result.manifest["duration_s"]) < 0.25


def test_alignment_to_words_groups_vietnamese_characters() -> None:
    text = "Xin chào  Việt Nam!"
    chars = list(text)
    starts = [round(i * 0.05, 3) for i in range(len(chars))]
    ends = [round((i + 1) * 0.05, 3) for i in range(len(chars))]
    words = alignment_to_words(
        {
            "characters": chars,
            "character_start_times_seconds": starts,
            "character_end_times_seconds": ends,
        }
    )
    assert [w.text for w in words] == ["Xin", "chào", "Việt", "Nam!"]
    assert words[0] == WordTiming("Xin", 0.0, 0.15)
    assert words[1] == WordTiming("chào", 0.2, 0.4)
    assert words[-1] == WordTiming("Nam!", 0.75, 0.95)


def test_elevenlabs_tts_requires_key_and_voice_and_redacts_errors(tmp_path: Path) -> None:
    with pytest.raises(TtsError, match="ELEVENLABS_API_KEY"):
        make_tts(Settings(tts_provider="elevenlabs"))
    with pytest.raises(TtsError, match="ELEVENLABS_VOICE_ID"):
        make_tts(
            Settings(
                tts_provider="elevenlabs",
                elevenlabs_api_key=SecretStr("sk_secret_abc"),
                elevenlabs_voice_id="",
            )
        )

    class _ErrorResponse:
        status_code = 401
        text = '{"detail":{"message":"Invalid key sk_secret_abc"}}'

        def json(self) -> dict[str, Any]:
            return {"detail": {"message": "Invalid key sk_secret_abc"}}

    class _ErrorClient:
        def post(self, *args: Any, **kwargs: Any) -> _ErrorResponse:
            del args, kwargs
            return _ErrorResponse()

    tts = ElevenLabsTts(
        Settings(
            tts_provider="elevenlabs",
            elevenlabs_api_key=SecretStr("sk_secret_abc"),
            elevenlabs_voice_id="voice_123",
        ),
        client=_ErrorClient(),
    )
    with pytest.raises(TtsError) as exc_info:
        tts.synthesize("s01", "Xin chào", tmp_path)
    assert "HTTP 401" in str(exc_info.value)
    assert "sk_secret_abc" not in str(exc_info.value)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg chưa cài")
def test_elevenlabs_tts_continuous_aligns_and_caches(tmp_path: Path) -> None:
    sample_mp3 = tmp_path / "sample.mp3"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=mono",
            "-t",
            "1.8",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            str(sample_mp3),
        ],
        check=True,
    )
    audio_b64 = base64.b64encode(sample_mp3.read_bytes()).decode("ascii")
    full_text = "Xin chào bạn. Dùng thử ngay."
    chars = list(full_text)
    step = 1.6 / len(chars)
    alignment = {
        "characters": chars,
        "character_start_times_seconds": [round(i * step, 4) for i in range(len(chars))],
        "character_end_times_seconds": [round((i + 1) * step, 4) for i in range(len(chars))],
    }

    calls: list[dict[str, Any]] = []

    class _OkResponse:
        status_code = 200
        text = ""

        def json(self) -> dict[str, Any]:
            return {"audio_base64": audio_b64, "alignment": alignment}

    class _FakeClient:
        def post(self, url: str, **kwargs: Any) -> _OkResponse:
            calls.append({"url": url, **kwargs})
            return _OkResponse()

    settings = Settings(
        tts_provider="elevenlabs",
        elevenlabs_api_key=SecretStr("sk_el_test_key"),
        elevenlabs_voice_id="voice_vi_demo",
        elevenlabs_model_id="eleven_v4",
        elevenlabs_language_code="vi",
        elevenlabs_speed=1.08,
    )
    assert isinstance(make_tts(settings), ElevenLabsTts)

    tts = ElevenLabsTts(settings, client=_FakeClient())
    items = [("s01", "Xin chào bạn."), ("s02", "Dùng thử ngay.")]
    out_dir = tmp_path / "audio"

    first = tts.synthesize_continuous(items, out_dir)
    assert first.provider == "elevenlabs"
    assert first.audio_path.is_file()
    assert first.total_duration_s > 1.5
    assert set(first.segments) == {"s01", "s02"}
    assert first.segments["s01"][1] <= first.segments["s02"][0] + 0.05
    assert [w.text for w in first.words_by_id["s01"]] == ["Xin", "chào", "bạn."]
    assert [w.text for w in first.words_by_id["s02"]] == ["Dùng", "thử", "ngay."]
    assert len(calls) == 1
    assert (
        calls[0]["url"]
        == "https://api.elevenlabs.io/v1/text-to-speech/voice_vi_demo/with-timestamps"
    )
    assert calls[0]["headers"]["xi-api-key"] == "sk_el_test_key"
    assert calls[0]["json"]["model_id"] == "eleven_v4"
    assert calls[0]["json"]["language_code"] == "vi"
    assert calls[0]["json"]["voice_settings"] == {"stability": 0.5, "similarity_boost": 0.75}

    # Lần gọi thứ hai dùng cache trên đĩa, không gọi lại API.
    second = tts.synthesize_continuous(items, out_dir)
    assert len(calls) == 1
    assert second.segments == first.segments

    # Model cũ (eleven_flash_v2_5) vẫn gửi `speed` trong `voice_settings`.
    legacy = ElevenLabsTts(
        settings.model_copy(update={"elevenlabs_model_id": "eleven_flash_v2_5"}),
        client=_FakeClient(),
    )
    assert legacy._build_payload("Thử nghiệm")["voice_settings"]["speed"] == 1.08


def test_motion_filter_supersamples_before_zoompan_to_prevent_jitter() -> None:
    expr = _motion_filter("zoom_in", 680, 382, 30, 4.0)
    assert expr.startswith("scale=2720:1528:flags=lanczos,setsar=1,zoompan=")
    assert ":s=1360x764:fps=30,scale=680:382:flags=lanczos,setsar=1" in expr

    static = _motion_filter("none", 680, 382, 30, 4.0)
    assert static == "scale=680:382:flags=lanczos,setsar=1,loop=loop=-1:size=1:start=0,fps=30"


def test_word_by_word_ass_caption_styles_and_fallback(tmp_path: Path) -> None:
    from worker.render.ffmpeg import _ass

    words = [
        WordTiming("Ghép", 0.10, 0.35),
        WordTiming("PDF", 0.36, 0.65),
        WordTiming("siêu", 0.66, 0.90),
        WordTiming("nhanh", 0.91, 1.20),
    ]
    graphics = {"badge": "DEMO", "keywords": ["nhanh"]}

    # highlight-box: khối nền màu accent nhảy từng từ
    hb_path = tmp_path / "hb.ass"
    _ass(
        hb_path,
        "Ghép PDF siêu nhanh",
        "Ghép PDF",
        1080,
        1920,
        2.0,
        "offset-shadow",
        graphics,
        accent_hex="e44332",
        captions_only=True,
        word_timings=words,
        caption_style="highlight-box",
    )
    hb_text = hb_path.read_text(encoding="utf-8-sig")
    assert r"\3c&H003243e4" in hb_text
    assert hb_text.count("Dialogue: 3,") == 4

    # karaoke-pop: đổi màu nhấn + phóng 108% theo từ đang đọc
    kp_path = tmp_path / "kp.ass"
    _ass(
        kp_path,
        "Ghép PDF siêu nhanh",
        "Ghép PDF",
        1080,
        1920,
        2.0,
        "social-media",
        graphics,
        accent_hex="e1306c",
        captions_only=True,
        word_timings=words,
        caption_style="karaoke-pop",
    )
    kp_text = kp_path.read_text(encoding="utf-8-sig")
    assert r"\fscx108\fscy108" in kp_text
    assert kp_text.count("Dialogue: 3,") == 4

    # fallback mượt về chunk khi thiếu WordTiming
    fb_path = tmp_path / "fb.ass"
    _ass(
        fb_path,
        "Ghép PDF siêu nhanh",
        "Ghép PDF",
        1080,
        1920,
        2.0,
        "social-media",
        graphics,
        accent_hex="e1306c",
        captions_only=True,
        word_timings=None,
        caption_style="karaoke-pop",
    )
    fb_text = fb_path.read_text(encoding="utf-8-sig")
    assert fb_text.count("Dialogue: 3,") == 1


def test_bgm_presets_and_license_present() -> None:
    from worker.render.sfx import (
        BGM_ASSETS_DIR,
        VALID_BGM_PRESETS,
        normalize_bgm_preset,
        plan_sfx_events,
        resolve_bgm_path,
    )

    assert (BGM_ASSETS_DIR / "LICENSE.txt").is_file()
    for preset in VALID_BGM_PRESETS:
        if preset == "none":
            assert resolve_bgm_path(preset) is None
        else:
            p = resolve_bgm_path(preset)
            assert p is not None and p.is_file() and p.stat().st_size > 10_000
    assert normalize_bgm_preset("LOFI") == "lofi-tech"
    assert normalize_bgm_preset("off") == "none"

    social_events = plan_sfx_events(
        [0.0, 3.0], ["hook", "demo"], preset="subtle", template="social-media"
    )
    assert any(abs(ev.time_s - 0.72) < 1e-3 and ev.kind == "pop" for ev in social_events)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg chưa cài")
@pytest.mark.parametrize(
    ("template", "expected_transition", "expected_caption", "expected_bgm"),
    [
        ("offset-shadow", "slide", "highlight-box", "lofi-tech"),
        ("offset-shadow-lite", "wipeup", "highlight-box", "lofi-tech"),
        ("social-media", "smoothup", "karaoke-pop", "upbeat-social"),
        ("review-pro", "zoomin", "clean-minimal", "corporate-clean"),
    ],
)
def test_four_p1_templates_render_with_default_effects_and_bgm(
    tmp_path: Path,
    template: str,
    expected_transition: str,
    expected_caption: str,
    expected_bgm: str,
) -> None:
    images = [tmp_path / "p1.png", tmp_path / "p2.png"]
    for idx, image in enumerate(images):
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"{'testsrc' if idx == 0 else 'testsrc2'}=size=640x360:rate=1",
                "-frames:v",
                "1",
                str(image),
            ],
            check=True,
        )
    scenes = [
        {
            "scene_id": "s01",
            "role": "hook",
            "narration_segments": [{"text": "Xử lý tài liệu PDF nhanh chóng ngay trên web."}],
            "visual_plan": {"asset_id": "img-0"},
        },
        {
            "scene_id": "s02",
            "role": "demo",
            "narration_segments": [{"text": "Kéo thả tập tin và nhận kết quả trong vài giây."}],
            "visual_plan": {"asset_id": "img-1"},
        },
        {
            "scene_id": "s03",
            "role": "feature",
            "narration_segments": [{"text": "Gói miễn phí $0 hoặc nâng cấp Pro chỉ $5 mỗi tháng."}],
            "visual_plan": {"asset_id": "img-0"},
        },
        {
            "scene_id": "s04",
            "role": "cta",
            "narration_segments": [{"text": "Trải nghiệm miễn phí ngay hôm nay."}],
            "visual_plan": {"asset_id": "img-1"},
        },
    ]
    result = render_video(
        {"scenes": scenes},
        {
            "aspect_ratio": "9:16",
            "resolution": "720p",
            "template": template,
            "product_name": "PDFCraft",
            "website_url": "https://pdfcraft.app",
            "asset_paths": {"img-0": str(images[0]), "img-1": str(images[1])},
        },
        tmp_path / f"out-{template}",
        Settings(page_store_dir=str(tmp_path)),
        ContinuousToneTts(),
    )
    assert result.video.is_file()
    assert result.manifest["qa"]["passed"] is True
    assert result.manifest["transition"] == expected_transition
    assert result.manifest["caption_style"] == expected_caption
    assert result.manifest["bgm_preset"] == expected_bgm
    assert result.manifest["template_effects"] is True
    scene_layouts = [s["layout"] for s in result.manifest["scenes"]]
    assert len(scene_layouts) == 4
    assert all(a != b for a, b in zip(scene_layouts, scene_layouts[1:], strict=False))
    assert len(set(scene_layouts)) >= 3
    assert scene_layouts[0] == "hero-hook"
    assert scene_layouts[-1] == "cta-closer"


def test_multi_layout_scene_planner_never_repeats_and_extracts_real_stats(tmp_path: Path) -> None:
    from worker.render.layouts import (
        VALID_SCENE_LAYOUTS,
        plan_scene_layouts,
        resolve_surface_palette,
    )

    dummy_img = tmp_path / "shot.png"
    dummy_img.write_bytes(b"png")
    prepared = [
        {
            "id": "s01",
            "role": "hook",
            "headline": "Quản lý công việc mượt mà",
            "narration": "Sắp xếp mọi đầu việc hằng ngày rõ ràng hơn.",
            "asset": dummy_img,
            "override": {},
            "scene": {"role": "hook", "claims": []},
        },
        {
            "id": "s02",
            "role": "proof",
            "headline": "Được 50M+ người dùng tin chọn",
            "narration": "Hơn 50M+ người dùng trên toàn cầu quản lý việc mỗi ngày.",
            "asset": dummy_img,
            "override": {},
            "scene": {"role": "proof", "claims": [{"text": "Hơn 50M+ người dùng tin tưởng"}]},
        },
        {
            "id": "s03",
            "role": "demo",
            "headline": "Lọc việc theo nhóm trực quan",
            "narration": "Tạo không gian làm việc chung và phân công nhanh.",
            "asset": dummy_img,
            "override": {},
            "scene": {"role": "demo", "claims": []},
        },
        {
            "id": "s04",
            "role": "feature",
            "headline": "Bảng giá minh bạch",
            "narration": "Bắt đầu miễn phí $0 hoặc nâng cấp gói Pro $5 mỗi tháng.",
            "asset": dummy_img,
            "override": {},
            "scene": {"role": "feature", "claims": []},
        },
        {
            "id": "s05",
            "role": "cta",
            "headline": "Dùng thử miễn phí ngay",
            "narration": "Truy cập trang chủ để tạo tài khoản ngay hôm nay.",
            "asset": None,
            "override": {},
            "scene": {"role": "cta", "claims": []},
        },
    ]
    plans = plan_scene_layouts(prepared, template="offset-shadow")
    layouts = [p.layout for p in plans]
    assert all(layout in VALID_SCENE_LAYOUTS for layout in layouts)
    assert all(a != b for a, b in zip(layouts, layouts[1:], strict=False))
    assert layouts[0] == "hero-hook"
    assert layouts[1] == "stat-callout"
    assert plans[1].stat_value == "50M+"
    assert plans[0].stat_value is None
    assert layouts[3] == "compare-pricing"
    assert layouts[4] == "cta-closer"
    assert plans[4].surface == "inverted"

    bg_base, acc_base, card_base = resolve_surface_palette("faf3ec", "e44332", "ffffff", "base")
    bg_tint, _, card_tint = resolve_surface_palette(
        "faf3ec", "e44332", "ffffff", "tinted", template="offset-shadow"
    )
    bg_swap, _, card_swap = resolve_surface_palette(
        "faf3ec", "e44332", "ffffff", "swap", template="offset-shadow"
    )
    bg_inv, _, card_inv = resolve_surface_palette(
        "faf3ec", "e44332", "ffffff", "inverted", template="offset-shadow"
    )
    assert bg_base == "faf3ec"
    assert acc_base == "e44332"
    # Nền chỉ qua lại giữa các màu đã chọn trong bảng màu chính, không bịa màu tối lạ
    assert {bg_base, bg_tint, bg_swap, bg_inv}.issubset({"faf3ec", "ffffff"})
    # Thẻ bên trong khung hình đổi sắc liên tục theo từng nhịp cảnh
    assert len({card_base, card_tint, card_swap, card_inv}) == 4
    assert card_inv == "e44332"
