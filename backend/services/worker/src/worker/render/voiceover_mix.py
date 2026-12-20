"""Trợ giúp dựng giọng đọc TTS & trộn tự giảm âm (ducking) dùng chung cho các mẫu Motion."""

from __future__ import annotations

import logging
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from worker.render.tts import ContinuousAudio, FallbackTts, Synthesizer, TtsError, duration_s
from worker.settings import Settings

log = logging.getLogger("worker.render.voiceover_mix")

VOICE_SAMPLE_RATE = 48_000


def _estimate_spoken_units(text: str) -> int:
    cjk_chars = len(re.findall(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]", text))
    non_cjk = re.sub(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]", " ", text)
    words = len([w for w in non_cjk.split() if w])
    return cjk_chars + words


def _extract_scene_fallback_text(sc: dict[str, Any]) -> str:
    data = sc.get("data") if isinstance(sc.get("data"), dict) else {}
    if not isinstance(data, dict):
        return ""
    parts: list[str] = []
    for key in (
        "title",
        "header",
        "prompt",
        "word",
        "brand",
        "cta",
        "top_left",
        "center",
        "bottom_right",
    ):
        val = str(data.get(key) or "").strip()
        if val and val not in parts:
            parts.append(val)
    return ". ".join(parts)


def extract_voiceover_segments(
    script: dict[str, Any],
    timeline_scenes: Sequence[dict[str, Any]],
    *,
    max_target_s: float | None = None,
    product_name: str = "",
) -> list[tuple[str, str]]:
    """Trích các đoạn lời đọc từ kịch bản M2 (hoặc fallback từ văn bản các cảnh)."""
    items: list[tuple[str, str]] = []
    raw_scenes = script.get("scenes") if isinstance(script, dict) else None
    if isinstance(raw_scenes, list):
        for idx, sc in enumerate(raw_scenes):
            if not isinstance(sc, dict):
                continue
            sid = str(sc.get("scene_id") or sc.get("id") or f"sc{idx:02d}").strip()
            segs = sc.get("narration_segments")
            if isinstance(segs, list) and segs:
                joined = " ".join(
                    str(seg.get("text") or "").strip()
                    for seg in segs
                    if isinstance(seg, dict) and str(seg.get("text") or "").strip()
                ).strip()
                if joined:
                    items.append((sid, joined))
                    continue
            single_narr = str(sc.get("narration") or "").strip()
            if single_narr:
                items.append((sid, single_narr))

    if not items:
        for idx, sc in enumerate(timeline_scenes):
            if not isinstance(sc, dict):
                continue
            txt = _extract_scene_fallback_text(sc)
            if txt:
                sid = str(sc.get("id") or sc.get("scene_id") or f"tl{idx:02d}").strip()
                items.append((sid, txt))

    if not items:
        fallback = str(product_name or "").strip() or "Reviewlab"
        items = [("vo00", fallback)]

    if max_target_s is not None and max_target_s < 28.0 and len(items) > 2:
        budget = int(max(24, float(max_target_s) * 3.6))
        first = items[0]
        last = items[-1]
        used = _estimate_spoken_units(first[1]) + _estimate_spoken_units(last[1])
        middle: list[tuple[str, str]] = []
        for mid in items[1:-1]:
            units = _estimate_spoken_units(mid[1])
            if used + units <= budget:
                middle.append(mid)
                used += units
        items = [first, *middle, last]

    return items


def _infer_tts_provider(tts: Synthesizer, settings: Settings) -> str:
    explicit = str(getattr(tts, "provider", "") or "").strip().lower()
    if explicit:
        return explicit
    cls_name = type(tts).__name__.lower()
    if "elevenlabs" in cls_name:
        return "elevenlabs"
    if "edge" in cls_name:
        return "edge"
    if "gemini" in cls_name:
        return "gemini"
    return str(settings.tts_provider or "custom").strip().lower() or "custom"


def synthesize_timeline_voiceover(
    items: Sequence[tuple[str, str]],
    audio_dir: Path,
    settings: Settings,
    tts: Synthesizer,
) -> tuple[Path, float, str]:
    """Tổng hợp 1 track giọng đọc WAV 48kHz liền mạch cho timeline video."""
    audio_dir.mkdir(parents=True, exist_ok=True)
    clean_items = [
        (str(sid or f"s{i:02d}"), str(txt or "").strip())
        for i, (sid, txt) in enumerate(items)
        if str(txt or "").strip()
    ]
    if not clean_items:
        clean_items = [("vo00", "Reviewlab")]

    synth_cont = getattr(tts, "synthesize_continuous", None)
    if callable(synth_cont):
        try:
            continuous = synth_cont(list(clean_items), audio_dir)
            if isinstance(continuous, ContinuousAudio) and continuous.audio_path.is_file():
                dur_s = max(
                    float(continuous.total_duration_s),
                    duration_s(continuous.audio_path),
                )
                provider = str(continuous.provider or _infer_tts_provider(tts, settings))
                return continuous.audio_path, dur_s, provider
        except TtsError as exc:
            log.warning("voiceover continuous TTS fallback sang từng đoạn: %s", exc)

    seg_wavs: list[Path] = []
    if isinstance(tts, FallbackTts):
        synthed = tts.synthesize_all(list(clean_items), audio_dir)
        for sid, _ in clean_items:
            wav_path, _ = synthed[sid]
            seg_wavs.append(wav_path)
    else:
        for sid, txt in clean_items:
            wav_path, _ = tts.synthesize(sid, txt, audio_dir)
            seg_wavs.append(wav_path)

    merged_wav = audio_dir / "voiceover_track.wav"
    if len(seg_wavs) == 1:
        subprocess.run(
            [
                settings.ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-i",
                str(seg_wavs[0]),
                "-ar",
                str(VOICE_SAMPLE_RATE),
                "-ac",
                "2",
                "-c:a",
                "pcm_s16le",
                str(merged_wav),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
    else:
        listing = audio_dir / "voiceover_track.ffconcat"
        listing.write_text(
            "ffconcat version 1.0\n"
            + "\n".join(f"file '{str(w.resolve()).replace(chr(92), '/')}'" for w in seg_wavs)
            + "\n",
            encoding="utf-8",
        )
        subprocess.run(
            [
                settings.ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(listing),
                "-ar",
                str(VOICE_SAMPLE_RATE),
                "-ac",
                "2",
                "-c:a",
                "pcm_s16le",
                str(merged_wav),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )

    provider = _infer_tts_provider(tts, settings)
    return merged_wav, duration_s(merged_wav), provider


def mix_voiceover_over_bed(
    bed_wav: Path,
    voice_wav: Path,
    out_wav: Path,
    total_s: float,
    settings: Settings,
    *,
    bed_gain_db: float = -10.5,
    voice_delay_ms: int = 250,
) -> Path:
    """Trộn track giọng đọc lên nền nhạc+SFX đã có kèm tự giảm âm (sidechaincompress)."""
    safe_total_s = max(1.0, float(total_s))
    delay = max(0, int(voice_delay_ms))
    tmp_wav = out_wav.with_name(f"{out_wav.stem}_vo_mix.wav")
    fc = (
        f"[0:a]aformat=sample_fmts=fltp:sample_rates={VOICE_SAMPLE_RATE}:channel_layouts=stereo,"
        f"atrim=0:{safe_total_s:.3f},apad=whole_dur={safe_total_s:.3f},"
        f"volume={bed_gain_db:.1f}dB[bed];"
        f"[1:a]aformat=sample_fmts=fltp:sample_rates={VOICE_SAMPLE_RATE}:channel_layouts=stereo,"
        f"adelay={delay}|{delay},apad=whole_dur={safe_total_s:.3f},"
        f"atrim=0:{safe_total_s:.3f},asplit=2[vmain][vsc];"
        "[bed][vsc]sidechaincompress=threshold=0.025:ratio=5:attack=15:release=260[bed_duck];"
        "[bed_duck][vmain]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[out]"
    )
    subprocess.run(
        [
            settings.ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-i",
            str(bed_wav),
            "-i",
            str(voice_wav),
            "-filter_complex",
            fc,
            "-map",
            "[out]",
            "-ar",
            str(VOICE_SAMPLE_RATE),
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(tmp_wav),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    tmp_wav.replace(out_wav)
    return out_wav
