"""Adapter gọi ElevenLabs Sound Effects & Music API có cache đĩa (tự fallback cục bộ).

- Nếu `ELEVENLABS_API_KEY` đã cấu hình trong `.env`, có thể sinh SFX phòng thu
  (`POST /v1/sound-generation`) và nhạc nền (`POST /v1/music`), lưu cache WAV 48kHz
  theo hash prompt để chỉ tốn quota đúng 1 lần cho mỗi âm thanh.
- Nếu chưa cấu hình key hoặc API trả lỗi/chưa mở quyền Music, trả về `None` để renderer
  tự fallback sang `minimal-tech.wav` và bộ SFX tổng hợp sẵn trong hệ thống.
"""

from __future__ import annotations

import array
import hashlib
import logging
import math
import subprocess
import tempfile
import urllib.error
import urllib.request
import uuid
import wave
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from worker.settings import Settings

log = logging.getLogger("worker.render.elevenlabs_audio")

ELEVENLABS_SFX_URL = "https://api.elevenlabs.io/v1/sound-generation"
ELEVENLABS_MUSIC_URL = "https://api.elevenlabs.io/v1/music"
ELEVENLABS_STT_URL = "https://api.elevenlabs.io/v1/speech-to-text"
ELEVENLABS_TTS_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
ELEVENLABS_VOCAL_TAG_VOICE_ID = "EXAVITQu4vr4xnSDxMaL"  # Sarah — smooth airy studio voice
CACHE_DIR = Path(__file__).resolve().parent / "assets" / "elevenlabs_cache"
SAMPLE_RATE = 48_000

DEFAULT_SFX_PROMPTS: dict[str, tuple[str, float]] = {
    "key_tick": ("Crisp minimal mechanical laptop keystroke click, clean modern UI sound", 0.5),
    "click": ("Clean crisp modern SaaS UI mouse click, minimalist tactile snap", 0.5),
    "pop": ("Soft minimal glassy UI bubble pop notification, modern tech interface", 0.5),
    "whoosh": (
        "Single clean fast modern cinematic air whoosh transition for sleek motion graphics",
        0.55,
    ),
    "ripple_bloom": ("Warm modern tech resonant chime bloom with soft tactile button click", 1.2),
    "cta_chime": ("Clean bright minimalist glass marimba chord resolve for SaaS brand logo", 1.5),
    # Bộ gõ acoustic thuần Stomp & Clap (trống dậm, vỗ tay/snare, gõ dùi gỗ/rimshot, búng tay)
    "bass_hit": (
        "Single punchy acoustic foot stomp and bass kick drum hit on wooden stage, tight dry "
        "studio percussion one-shot, no synth, no reverb tail",
        0.65,
    ),
    "perc_hit": (
        "Single loud crisp layered studio handclap and tight acoustic snare drum crack, snappy "
        "rhythmic stomp percussion one-shot, dry studio",
        0.65,
    ),
    "perc_accent": (
        "Single crisp acoustic wooden drumstick rimshot and woodblock knock tap, tight dry "
        "percussion accent one-shot, clean studio",
        0.65,
    ),
    "digital_tick": (
        "Single crisp dry wooden drumstick click and finger snap percussion tap, short acoustic "
        "stomp groove one-shot, clean studio",
        0.6,
    ),
    "impact_tail": (
        "Single powerful deep cinematic bass impact boom hit with long smooth atmospheric "
        "reverb tail fading out cleanly for logo reveal ending",
        2.2,
    ),
    "slash_cut": (
        "Single sharp fast metallic air swoosh slash cut for kinetic typography transition",
        0.6,
    ),
    "stomp_kick": (
        "Single punchy deep cinematic foot stomp kick drum hit, tight energetic promo percussion",
        0.65,
    ),
    "clap_hit": (
        "Single crisp layered studio handclap and snare snap for upbeat stomp typography promo",
        0.65,
    ),
    "flash_impact": (
        "Single short tight cinematic bass drop boom impact for black flash brand logo reveal",
        0.9,
    ),
    "whip_whoosh": ("Single fast snappy air whip whoosh transition for bold motion graphics", 0.6),
    "sub_drop": ("Single tight punchy sub-bass drop impact for bold logo reveal", 0.8),
    "riser": ("Short energetic percussion sweep riser build-up for promo opener", 0.8),
    # 4 one-shot điện tử tối giản 120 BPM cho Swiss Motion Lab (Glitch-House / Tech Showreel)
    "tech_kick": (
        "Single clean tight modern minimal electronic house kick drum punch, warm sub bass, "
        "dry studio one-shot",
        0.65,
    ),
    "tech_clap": (
        "Single crisp minimal electronic tech house snare clap snap, clean studio percussion "
        "one-shot",
        0.65,
    ),
    "glitch_blip": (
        "Single ultra-short futuristic minimal UI digital glitch synth blip micro click, "
        "clean Swiss tech design one-shot",
        0.6,
    ),
    "synth_chord": (
        "Warm modern minimalist electronic synth pad chord resolve with smooth atmospheric "
        "reverb tail fading out cleanly for tech brand outro",
        2.2,
    ),
}

# Độ dài tối đa (ms) cho mỗi one-shot sau khi cắt khoảng lặng đầu — khóa chính xác từng transient
ONESHOT_TRIM_MS: dict[str, int] = {
    "click": 140,
    "pop": 190,
    "sub_drop": 680,
    "riser": 780,
    "cta_chime": 1450,
    "bass_hit": 280,
    "stomp_kick": 280,
    "perc_hit": 210,
    "clap_hit": 210,
    "perc_accent": 150,
    "digital_tick": 65,
    "whoosh": 420,
    "whip_whoosh": 380,
    "slash_cut": 360,
    "flash_impact": 850,
    "impact_tail": 2150,
    "tech_kick": 240,
    "tech_clap": 175,
    "glitch_blip": 95,
    "synth_chord": 2150,
}

DEFAULT_MUSIC_PROMPT = (
    "Modern minimalist deep house and clean tech electronica instrumental for a sleek SaaS "
    "product launch video, 120 BPM, warm sub bass, soft Rhodes synth plucks, subtle crisp "
    "hi-hats, uplifting intelligent atmosphere, no vocals"
)

STOMP_MUSIC_PROMPT = (
    "Energetic rhythmic stomp and clap percussion beat 128 BPM, deep punchy foot stomps, "
    "crisp layered handclaps, tight snare rimshots, snappy upbeat typography opener groove, "
    "instrumental only, no vocals"
)

STOMP_PERCUSSION_GROOVE_PROMPT = (
    "Energetic upbeat stomp and clap percussion drumline groove at 128 BPM, crisp snappy "
    "wooden drumsticks and woodblock clicks, tight layered handclaps, punchy acoustic foot "
    "stomps, fast syncopated snare drum rolls and finger snaps, lively commercial promo "
    "rhythm, no melody, dry studio punch"
)


def _hash_key(prefix: str, payload: dict[str, Any]) -> str:
    raw = f"{prefix}:{sorted(payload.items())}".encode()
    return hashlib.sha256(raw).hexdigest()[:16]


def _decode_to_wav(raw_bytes: bytes, out_wav: Path, ffmpeg_bin: str, *, channels: int) -> Path:
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    tmp_mp3 = out_wav.with_suffix(".mp3")
    tmp_mp3.write_bytes(raw_bytes)
    try:
        subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-i",
                str(tmp_mp3),
                "-ac",
                str(channels),
                "-ar",
                str(SAMPLE_RATE),
                "-c:a",
                "pcm_s16le",
                str(out_wav),
            ],
            check=True,
            timeout=60,
        )
    finally:
        tmp_mp3.unlink(missing_ok=True)
    return out_wav


def _trim_and_normalize_oneshot(samples: list[float], kind: str) -> list[float] | None:
    """Cắt khoảng lặng đầu & chuẩn hóa biên độ an toàn; loại bỏ mẫu quá nhỏ/nhiễu nền."""
    if not samples:
        return None
    peak = max(abs(x) for x in samples)
    rms = math.sqrt(sum(x * x for x in samples) / len(samples))
    # Chặn các mẫu gần như im lặng / nhiễu nền MP3 (tránh khuếch đại +30..45dB gây rè loa)
    if peak < 0.08 or rms < 0.004:
        log.warning(
            "ElevenLabs SFX '%s' quá nhỏ hoặc nhiễu nền (peak=%.4f, rms=%.4f); dùng synth sạch",
            kind,
            peak,
            rms,
        )
        return None
    thresh = peak * (0.04 if kind in {"whoosh", "whip_whoosh", "slash_cut"} else 0.08)
    start_idx = 0
    for i, x in enumerate(samples):
        if abs(x) >= thresh:
            # Lùi lại 3ms để giữ trọn mũi transient tự nhiên
            start_idx = max(0, i - int(SAMPLE_RATE * 0.003))
            break
    trimmed = samples[start_idx:]
    max_ms = ONESHOT_TRIM_MS.get(kind)
    if max_ms:
        max_len = int(SAMPLE_RATE * (max_ms / 1000.0))
        if len(trimmed) > max_len:
            trimmed = trimmed[:max_len]
    if len(trimmed) < int(SAMPLE_RATE * 0.015):
        return None
    # Fade-in 2ms ở đầu + fade-out mượt ở cuối mẫu để triệt tiêu tiếng "tách" zero-crossing
    fade_in_n = min(len(trimmed) // 8, int(SAMPLE_RATE * 0.002))
    if fade_in_n > 1:
        for j in range(fade_in_n):
            trimmed[j] *= j / float(fade_in_n)
    fade_n = min(len(trimmed) // 4, int(SAMPLE_RATE * 0.025))
    if fade_n > 1:
        for j in range(fade_n):
            trimmed[len(trimmed) - 1 - j] *= j / float(fade_n)
    # Chuẩn hóa peak tối đa 0.82 và giới hạn trần gain <= 3.0x (~+9.5dB) để không kéo nhiễu nền
    new_peak = max((abs(x) for x in trimmed), default=0.0)
    if new_peak < 0.05:
        return None
    gain = min(3.0, 0.82 / new_peak)
    trimmed = [max(-0.92, min(0.92, x * gain)) for x in trimmed]
    return trimmed


def fetch_elevenlabs_sfx_samples(
    kind: str,
    settings: Settings,
    *,
    prompt_override: str | None = None,
    trim_oneshot: bool = False,
    force_refresh: bool = False,
    work_dir: Path | None = None,
) -> list[float] | None:
    """Trả về mẫu PCM float [-1..1] từ ElevenLabs SFX, hoặc None nếu fallback.

    Khi `force_refresh=True`, luôn gọi trực tiếp ElevenLabs để tạo hiệu ứng âm thanh mới cho
    từng lần dựng và KHÔNG đọc lại file cache cũ trong `elevenlabs_cache/sfx`.
    """
    api_key = settings.elevenlabs_api_key.get_secret_value().strip()
    if not api_key:
        return None
    default_prompt, duration_s = DEFAULT_SFX_PROMPTS.get(
        kind, ("Clean minimal modern UI click sound effect", 0.5)
    )
    prompt = (prompt_override or default_prompt).strip()
    body = {
        "text": prompt,
        "duration_seconds": duration_s,
        "prompt_influence": 0.45,
    }
    cleanup_wav = False
    if force_refresh:
        if work_dir is not None:
            wav_path = work_dir / "elevenlabs_sfx" / f"{kind}_{uuid.uuid4().hex[:8]}.wav"
        else:
            wav_path = Path(tempfile.gettempdir()) / f"el_sfx_{kind}_{uuid.uuid4().hex[:8]}.wav"
            cleanup_wav = True
    else:
        wav_path = CACHE_DIR / "sfx" / f"{kind}_{_hash_key('sfx', body)}.wav"

    if force_refresh or not wav_path.is_file():
        import json

        req = urllib.request.Request(
            ELEVENLABS_SFX_URL,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "xi-api-key": api_key,
                "Content-Type": "application/json",
                "Accept": "audio/mpeg",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                audio_bytes = resp.read()
            if not audio_bytes:
                return None
            _decode_to_wav(audio_bytes, wav_path, settings.ffmpeg_bin, channels=1)
        except (urllib.error.URLError, TimeoutError, OSError, subprocess.SubprocessError) as exc:
            log.warning("ElevenLabs SFX '%s' unavailable (%s); using local synth", kind, exc)
            return None

    try:
        with wave.open(str(wav_path), "rb") as wf:
            pcm = array.array("h")
            pcm.frombytes(wf.readframes(wf.getnframes()))
        samples = [sample / 32768.0 for sample in pcm]
        if trim_oneshot:
            return _trim_and_normalize_oneshot(samples, kind)
        if not samples or max(abs(x) for x in samples) < 0.03:
            return None
        return samples
    except (OSError, wave.Error):
        return None
    finally:
        if cleanup_wav:
            wav_path.unlink(missing_ok=True)


def fetch_elevenlabs_sfx_pack(
    kinds: Iterable[str],
    settings: Settings,
    *,
    trim_oneshot: bool = False,
    force_refresh: bool = False,
    work_dir: Path | None = None,
) -> dict[str, list[float]]:
    """Sinh song song bộ SFX ElevenLabs theo danh sách `kinds` (tối ưu thời gian tạo mới)."""
    unique = sorted({str(k).strip() for k in kinds if str(k).strip()})
    if not unique or not settings.elevenlabs_api_key.get_secret_value().strip():
        return {}

    def _one(kind: str) -> tuple[str, list[float] | None]:
        return (
            kind,
            fetch_elevenlabs_sfx_samples(
                kind,
                settings,
                trim_oneshot=trim_oneshot,
                force_refresh=force_refresh,
                work_dir=work_dir,
            ),
        )

    out: dict[str, list[float]] = {}
    with ThreadPoolExecutor(max_workers=min(4, len(unique))) as pool:
        for kind, samples in pool.map(_one, unique):
            if samples:
                out[kind] = samples
    return out


def fetch_elevenlabs_bgm(
    settings: Settings,
    *,
    prompt: str = DEFAULT_MUSIC_PROMPT,
    duration_ms: int = 32_000,
) -> Path | None:
    """Gọi ElevenLabs Music API để tạo nhạc nền instrumental (có cache đĩa), trả None nếu lỗi."""
    api_key = settings.elevenlabs_api_key.get_secret_value().strip()
    if not api_key:
        return None
    body = {
        "prompt": prompt.strip(),
        "music_length_ms": max(10_000, min(120_000, int(duration_ms))),
        "force_instrumental": True,
    }
    wav_path = CACHE_DIR / "bgm" / f"el_bgm_{_hash_key('bgm', body)}.wav"
    if wav_path.is_file():
        return wav_path

    import json

    req = urllib.request.Request(
        ELEVENLABS_MUSIC_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "xi-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            audio_bytes = resp.read()
        if not audio_bytes:
            return None
        return _decode_to_wav(audio_bytes, wav_path, settings.ffmpeg_bin, channels=2)
    except (urllib.error.URLError, TimeoutError, OSError, subprocess.SubprocessError) as exc:
        log.warning("ElevenLabs Music API unavailable (%s); falling back to local BGM", exc)
        return None


def fetch_elevenlabs_sfx_groove(
    settings: Settings,
    *,
    prompt: str = STOMP_PERCUSSION_GROOVE_PROMPT,
    duration_s: float = 15.0,
) -> Path | None:
    """Sinh nhịp trống/gõ sôi động dài 10–20s bằng ElevenLabs Sound Effects API (chạy mọi gói)."""
    api_key = settings.elevenlabs_api_key.get_secret_value().strip()
    if not api_key:
        return None
    body = {
        "text": prompt.strip(),
        "duration_seconds": round(max(6.0, min(20.0, float(duration_s))), 2),
        "prompt_influence": 0.55,
    }
    wav_path = CACHE_DIR / "bgm" / f"el_groove_{_hash_key('groove', body)}.wav"
    if wav_path.is_file():
        return wav_path

    import json

    req = urllib.request.Request(
        ELEVENLABS_SFX_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "xi-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=50) as resp:
            audio_bytes = resp.read()
        if not audio_bytes:
            return None
        return _decode_to_wav(audio_bytes, wav_path, settings.ffmpeg_bin, channels=2)
    except (urllib.error.URLError, TimeoutError, OSError, subprocess.SubprocessError) as exc:
        log.warning("ElevenLabs SFX groove unavailable (%s); falling back", exc)
        return None


def fetch_elevenlabs_vocal_tag(
    text: str,
    settings: Settings,
    *,
    voice_id: str = ELEVENLABS_VOCAL_TAG_VOICE_ID,
) -> Path | None:
    """Sinh giọng đọc nhãn hiệu kiểu AudioJungle mượt + vang nhẹ bằng ElevenLabs TTS (có cache)."""
    api_key = settings.elevenlabs_api_key.get_secret_value().strip()
    cleaned = " ".join(str(text or "").strip().split())[:40]
    if not api_key or not cleaned:
        return None
    body: dict[str, Any] = {
        "text": f"{cleaned}.",
        "model_id": "eleven_multilingual_v2",
        "voice_settings": {
            "stability": 0.52,
            "similarity_boost": 0.78,
            "style": 0.25,
        },
    }
    wav_path = CACHE_DIR / "vocal_tags" / f"vtag_{_hash_key(voice_id, body)}.wav"
    if wav_path.is_file():
        return wav_path

    import json

    req = urllib.request.Request(
        ELEVENLABS_TTS_URL.format(voice_id=voice_id),
        data=json.dumps(body).encode("utf-8"),
        headers={
            "xi-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            audio_bytes = resp.read()
        if not audio_bytes:
            return None
        raw_wav = wav_path.with_suffix(".raw.wav")
        _decode_to_wav(audio_bytes, raw_wav, settings.ffmpeg_bin, channels=2)
        try:
            # Lọc gọn dải trầm + thêm độ vang phòng thu giống giọng drop AudioJungle trong bản gốc
            subprocess.run(
                [
                    settings.ffmpeg_bin,
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(raw_wav),
                    "-af",
                    (
                        "highpass=f=180,acompressor=threshold=-16dB:ratio=3:attack=8:release=80,"
                        "aecho=0.8:0.65:135:0.24,apad=pad_dur=0.25"
                    ),
                    "-ac",
                    "2",
                    "-ar",
                    str(SAMPLE_RATE),
                    "-c:a",
                    "pcm_s16le",
                    str(wav_path),
                ],
                check=True,
                timeout=30,
            )
        finally:
            raw_wav.unlink(missing_ok=True)
        return wav_path
    except (urllib.error.URLError, TimeoutError, OSError, subprocess.SubprocessError) as exc:
        log.warning("ElevenLabs vocal tag '%s' unavailable (%s)", cleaned, exc)
        return None


class MusicGenerationError(RuntimeError):
    """Safe actionable provider error, without response bodies or credentials."""


def _music_error(exc: BaseException) -> MusicGenerationError:
    code = getattr(exc, "code", None)
    messages = {
        401: "ElevenLabs Music: API key không hợp lệ (401). Kiểm tra cấu hình key.",
        402: "ElevenLabs Music: yêu cầu thanh toán (402). Kiểm tra gói hỗ trợ Music API và quota.",
        403: "ElevenLabs Music: tài khoản hoặc API key chưa có quyền tạo bài hát (403).",
        429: "ElevenLabs Music: vượt hạn mức hoặc gọi quá nhanh (429). Hãy thử lại sau.",
    }
    return MusicGenerationError(
        messages.get(
            code if isinstance(code, int) else 0,
            "Không tạo được bài hát ElevenLabs Music. "
            "Hãy thử lại hoặc chọn upload nhạc có giọng hát.",
        )
    )


def fetch_elevenlabs_vocal_song(
    settings: Settings,
    *,
    composition_plan: dict[str, Any] | None = None,
    prompt: str | None = None,
    duration_ms: int = 32_000,
    force_refresh: bool = False,
) -> tuple[Path, Path] | None:
    """Sinh bài hát hoàn chỉnh có vocal + lời tự viết qua ElevenLabs Music API (có cache đĩa).

    Trả về `(wav_48k_path, mp3_path)` để vừa mux audio chất lượng cao vừa gửi file MP3 gọn
    sang ElevenLabs Scribe STT lấy timestamp từng từ cho Karaoke.
    """
    api_key = settings.elevenlabs_api_key.get_secret_value().strip()
    if not api_key:
        raise MusicGenerationError(
            "Thiếu ELEVENLABS_API_KEY để tạo bài hát. Cấu hình key hoặc chọn upload nhạc."
        )

    import json

    body: dict[str, Any]
    if isinstance(composition_plan, dict) and composition_plan.get("sections"):
        body = {"composition_plan": composition_plan}
    elif prompt and prompt.strip():
        body = {
            "prompt": prompt.strip(),
            "music_length_ms": max(10_000, min(120_000, int(duration_ms))),
            "force_instrumental": False,
        }
    else:
        return None

    key_hash = _hash_key("vocal_song_v1", body)
    song_dir = CACHE_DIR / "songs"
    song_dir.mkdir(parents=True, exist_ok=True)
    wav_path = song_dir / f"el_song_{key_hash}.wav"
    mp3_path = song_dir / f"el_song_{key_hash}.mp3"

    if not force_refresh and wav_path.is_file() and mp3_path.is_file():
        return wav_path, mp3_path

    def _post(payload: dict[str, Any]) -> bytes | None:
        req = urllib.request.Request(
            ELEVENLABS_MUSIC_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "xi-api-key": api_key,
                "Content-Type": "application/json",
                "Accept": "audio/mpeg",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=150) as resp:
            data = resp.read()
        return data if data and len(data) > 1024 else None

    audio_bytes: bytes | None = None
    try:
        audio_bytes = _post(body)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        log.warning("ElevenLabs vocal song composition_plan failed (%s)", exc)
        if getattr(exc, "code", None) in {401, 402, 403, 429}:
            raise _music_error(exc) from exc
        if "composition_plan" in body and prompt and prompt.strip():
            try:
                audio_bytes = _post(
                    {
                        "prompt": prompt.strip(),
                        "music_length_ms": max(10_000, min(120_000, int(duration_ms))),
                        "force_instrumental": False,
                    }
                )
            except (urllib.error.URLError, TimeoutError, OSError) as exc2:
                log.warning("ElevenLabs vocal song prompt fallback failed (%s)", exc2)
                raise _music_error(exc2) from exc2

    if not audio_bytes:
        return None

    try:
        tmp_mp3 = song_dir / f".tmp_{uuid.uuid4().hex[:8]}.mp3"
        tmp_mp3.write_bytes(audio_bytes)
        tmp_mp3.replace(mp3_path)
        _decode_to_wav(audio_bytes, wav_path, settings.ffmpeg_bin, channels=2)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Failed to decode ElevenLabs vocal song: %s", exc)
        return None
    return wav_path, mp3_path


def transcribe_audio_word_timings(
    audio_path: Path,
    settings: Settings,
) -> list[dict[str, Any]]:
    """Dùng ElevenLabs Scribe (`scribe_v1`) tách timestamp từng từ cho Karaoke (có cache đĩa)."""
    api_key = settings.elevenlabs_api_key.get_secret_value().strip()
    if not api_key or not audio_path.is_file():
        return []

    import json

    import httpx

    cache_path = audio_path.with_suffix(audio_path.suffix + ".scribe.json")
    if cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(cached, list):
                return [item for item in cached if isinstance(item, dict)]
        except (OSError, ValueError):
            pass

    mime = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
        ".ogg": "audio/ogg",
        ".webm": "audio/webm",
    }.get(audio_path.suffix.lower(), "application/octet-stream")

    try:
        with audio_path.open("rb") as fh:
            resp = httpx.post(
                ELEVENLABS_STT_URL,
                headers={"xi-api-key": api_key},
                data={"model_id": "scribe_v1", "timestamps_granularity": "word"},
                files={"file": (audio_path.name, fh, mime)},
                timeout=90.0,
            )
        if resp.status_code != 200:
            log.warning("ElevenLabs Scribe returned %d: %s", resp.status_code, resp.text[:240])
            return []
        payload = resp.json()
        raw_words = payload.get("words") if isinstance(payload, dict) else None
        if not isinstance(raw_words, list):
            return []
        timings: list[dict[str, Any]] = []
        for item in raw_words:
            if not isinstance(item, dict) or item.get("type") != "word":
                continue
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            start = float(item.get("start") or 0.0)
            end = max(start + 0.05, float(item.get("end") or (start + 0.2)))
            timings.append({"text": text, "start": round(start, 3), "end": round(end, 3)})
        if timings:
            try:
                cache_path.write_text(
                    json.dumps(timings, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            except OSError:
                pass
        return timings
    except Exception as exc:  # noqa: BLE001
        log.warning("ElevenLabs Scribe transcription failed (%s); falling back", exc)
        return []
