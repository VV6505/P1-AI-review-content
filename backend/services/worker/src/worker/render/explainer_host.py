"""Renderer cho template `explainer-host` (Paper Explainer Host 2D · 9:16 & 16:9).

Đặc điểm:
- Hỗ trợ đồng thời `9:16` (Reels/Shorts/TikTok dọc) và `16:9` (YouTube/Demo ngang 2 cột).
- Mỗi video tự động sinh 1 nhân vật Host 2D SVG khác nhau (nam/nữ/trung tính, kiểu tóc,
  kính, phụ kiện đầu, trang phục, phụ kiện kèm theo) né trùng lịch sử video gần nhất.
- Đồng bộ khẩu hình nhép miệng 30fps theo năng lượng RMS thật của giọng đọc TTS
  (`synthesize_continuous` hoặc per-scene fallback), nối mượt tư thế tay xuyên giữa các cảnh
  (`start_pose -> end_pose`), chèn ảnh chụp sản phẩm thật vào thẻ UI nổi và trộn BGM auto-duck
  (`sidechaincompress`) + SFX pop/tick/click theo từng micro-scene.
"""

from __future__ import annotations

import json
import logging
import math
import struct
import subprocess
import time
import wave
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from worker.render.asset_paths import resolve_page_asset_path
from worker.render.demo_clips import (
    DemoClip,
    collect_product_demo_clips,
    extract_clip_frames_cached,
    match_demo_clips_semantic,
    resolve_include_product_demo,
)
from worker.render.design import extract_brand_colors, normalize_hex
from worker.render.explainer_script_gen import (
    DEFAULT_DURATION_BY_SCENE,
    DEFAULT_POSE_BY_SCENE,
    EXPLAINER_SCENE_TYPES,
    _compact_pkb,
    build_fallback_explainer_scenes,
    describe_character_vi,
    generate_character_profile,
    load_local_explainer_history,
    pick_explainer_scene_blueprint,
    record_local_explainer_history,
    sanitize_explainer_scene,
)
from worker.render.scene_renderer import (
    SceneJob,
    render_scenes_parallel,
    stitch_scenes_and_mix_audio,
)
from worker.render.sfx import (
    SAMPLE_RATE,
    SfxEvent,
    bgm_base_volume_db,
    build_sfx_track,
    normalize_bgm_preset,
    normalize_sfx_preset,
    resolve_bgm_path,
)
from worker.render.tts import ContinuousAudio, FallbackTts, Synthesizer, TtsError
from worker.settings import Settings

log = logging.getLogger("worker.render.explainer_host")

EXPLAINER_STAGE_HTML = Path(__file__).resolve().parent / "assets" / "explainer_host_stage.html"
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_EXPLAINER_MEDIA_SCENE_TYPES = frozenset(
    {"checklist_preview", "fan_deck", "chat_demo", "platform_checks"}
)


def _explainer_scene_text(sc: dict[str, Any]) -> str:
    parts: list[str] = [
        str(sc.get("headline") or "").strip(),
        str(sc.get("narration") or "").strip(),
    ]
    data = sc.get("data")
    if isinstance(data, dict):
        for key in ("preview_label", "user_msg", "reply_msg", "card_title", "card_sub"):
            val = str(data.get(key) or "").strip()
            if val:
                parts.append(val)
        items = data.get("items")
        if isinstance(items, list):
            parts.extend(str(it).strip() for it in items if str(it).strip())
        cards = data.get("cards")
        if isinstance(cards, list):
            for c in cards:
                if isinstance(c, dict):
                    parts.append(str(c.get("title") or "").strip())
                    parts.append(str(c.get("subtitle") or "").strip())
    return " ".join(p for p in parts if p)


def _plan_explainer_demo_clips(
    timeline: list[dict[str, Any]],
    demo_clips: list[DemoClip],
) -> tuple[dict[int, DemoClip], dict[int, list[DemoClip]]]:
    """Khớp ngữ nghĩa danh sách clip thao tác vào các micro-scene có khung sản phẩm."""
    if not timeline or not demo_clips:
        return {}, {}

    slots: list[dict[str, Any]] = []
    for sc in timeline:
        st = str(sc.get("scene_type") or "").strip()
        if st not in _EXPLAINER_MEDIA_SCENE_TYPES:
            slots.append({"role": "skip", "allow_video": False})
            continue
        role = "demo" if st in {"checklist_preview", "chat_demo"} else "feature"
        slots.append(
            {
                "role": role,
                "text": _explainer_scene_text(sc),
                "parent_id": str(sc.get("scene_id") or ""),
                "allow_video": True,
            }
        )

    matched = match_demo_clips_semantic(slots, demo_clips)
    scene_clips: dict[int, DemoClip] = {}
    fan_card_clips: dict[int, list[DemoClip]] = {}
    for idx, clip in enumerate(matched):
        if clip is not None:
            scene_clips[idx] = clip

    # Riêng fan_deck có 3-5 thẻ xòe quạt: ghép clip riêng cho từng thẻ để toàn bộ quạt sống động
    for idx, sc in enumerate(timeline):
        if str(sc.get("scene_type") or "") != "fan_deck":
            continue
        data = sc.get("data") if isinstance(sc.get("data"), dict) else {}
        raw_cards = data.get("cards") if isinstance(data, dict) else None
        cards = (
            [c for c in raw_cards if isinstance(c, dict)][:5] if isinstance(raw_cards, list) else []
        )
        if not cards:
            continue
        card_slots = [
            {
                "role": "feature",
                "text": f"{c.get('title') or ''} {c.get('subtitle') or ''}".strip(),
                "parent_id": f"{sc.get('scene_id') or 'fan'}_{ci}",
                "allow_video": True,
            }
            for ci, c in enumerate(cards)
        ]
        card_matches = match_demo_clips_semantic(card_slots, demo_clips)
        resolved_cards: list[DemoClip] = []
        for ci, c_clip in enumerate(card_matches):
            resolved_cards.append(c_clip or demo_clips[ci % len(demo_clips)])
        fan_card_clips[idx] = resolved_cards
        if idx not in scene_clips and resolved_cards:
            scene_clips[idx] = resolved_cards[0]

    return scene_clips, fan_card_clips


def _probe_video(settings: Settings, video: Path) -> dict[str, Any]:
    done = subprocess.run(
        [
            settings.ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate",
            "-of",
            "json",
            str(video),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return dict(json.loads(done.stdout))


def _collect_image_assets(options: dict[str, Any], settings: Settings) -> list[Path]:
    raw_assets = options.get("asset_paths")
    if not isinstance(raw_assets, dict):
        return []
    asset_root = Path(settings.page_store_dir).resolve()
    images: list[Path] = []
    seen: set[str] = set()
    for raw_path in raw_assets.values():
        path = resolve_page_asset_path(raw_path, asset_root)
        if path is None or str(path) in seen:
            continue
        if path.suffix.lower() in _IMAGE_EXTS:
            seen.add(str(path))
            images.append(path)
    return images


def _extract_rms_envelope(wav_path: Path, *, settings: Settings, fps: int = 30) -> list[float]:
    """Trích đường năng lượng RMS 30fps (0..1) từ file WAV/MP3 giọng đọc để nhép miệng."""
    pcm_wav = wav_path
    tmp_pcm: Path | None = None
    try:
        with wave.open(str(wav_path), "rb") as wf:
            if wf.getsampwidth() != 2:
                raise wave.Error("non-16bit")
    except Exception:  # noqa: BLE001
        tmp_pcm = wav_path.with_name(f"{wav_path.stem}_rms16.wav")
        subprocess.run(
            [
                settings.ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-i",
                str(wav_path),
                "-ac",
                "1",
                "-ar",
                str(SAMPLE_RATE),
                "-c:a",
                "pcm_s16le",
                str(tmp_pcm),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
        pcm_wav = tmp_pcm

    raw_rms: list[float] = []
    try:
        with wave.open(str(pcm_wav), "rb") as wf:
            sr = wf.getframerate() or SAMPLE_RATE
            channels = wf.getnchannels() or 1
            samples_per_video_frame = max(1, int(round(sr / float(fps))))
            frame_bytes = samples_per_video_frame * channels * 2
            while True:
                chunk = wf.readframes(samples_per_video_frame)
                if not chunk:
                    break
                count = len(chunk) // 2
                if count <= 0:
                    break
                vals = struct.unpack(f"<{count}h", chunk)
                step = max(1, count // 192)
                sq_sum = 0.0
                n_sub = 0
                for idx in range(0, count, step):
                    s_val = vals[idx] / 32768.0
                    sq_sum += s_val * s_val
                    n_sub += 1
                raw_rms.append(math.sqrt(sq_sum / max(1, n_sub)))
                if len(chunk) < frame_bytes:
                    break
    finally:
        if tmp_pcm is not None and tmp_pcm.exists():
            tmp_pcm.unlink(missing_ok=True)

    if not raw_rms:
        return [0.0]
    peak = max(raw_rms) or 1.0
    p95 = sorted(raw_rms)[int(len(raw_rms) * 0.95)] or peak
    norm = max(p95, 0.04)
    return [round(min(1.0, max(0.0, v / norm)), 3) for v in raw_rms]


def _synthesize_explainer_voice(
    scenes: list[dict[str, Any]],
    tts: Synthesizer,
    audio_dir: Path,
    settings: Settings,
) -> tuple[Path | None, list[float], dict[str, list[dict[str, Any]]], str]:
    """Đọc 1 mạch toàn bộ kịch bản Explainer để giữ ngữ điệu tự nhiên + lấy mốc từng từ."""
    audio_dir.mkdir(parents=True, exist_ok=True)
    items = [
        (
            str(sc["scene_id"]),
            str(sc.get("narration") or "").strip()
            or str(sc.get("headline") or "Giới thiệu sản phẩm"),
        )
        for sc in scenes
    ]
    continuous: ContinuousAudio | None = None
    if isinstance(tts, FallbackTts):
        try:
            continuous = tts.synthesize_continuous(items, audio_dir)
        except TtsError as exc:
            log.warning("explainer-host continuous TTS fallback: %s", exc)
    else:
        synth_cont = getattr(tts, "synthesize_continuous", None)
        if callable(synth_cont):
            try:
                raw_cont = synth_cont(items, audio_dir)
                if isinstance(raw_cont, ContinuousAudio):
                    continuous = raw_cont
            except TtsError as exc:
                log.warning("explainer-host continuous TTS lỗi: %s", exc)

    if continuous is not None:
        durations: list[float] = []
        words_map: dict[str, list[dict[str, Any]]] = {}
        for idx, (sid, _txt) in enumerate(items):
            st = str(scenes[idx]["scene_type"])
            min_d = max(2.0, DEFAULT_DURATION_BY_SCENE.get(st, 3.6) * 0.52)
            span = continuous.segments.get(sid)
            if span is not None:
                dur = max(min_d, round(float(span[1]) - float(span[0]), 3))
            else:
                dur = float(scenes[idx].get("duration_s") or 3.6)
            durations.append(dur)
            w_list = continuous.words_by_id.get(sid) or []
            words_map[sid] = [
                {"text": w.text, "start": round(w.start_s, 3), "end": round(w.end_s, 3)}
                for w in w_list
            ]
        return continuous.audio_path, durations, words_map, continuous.provider

    # Fallback: từng cảnh riêng rồi nối chuẩn 48kHz stereo
    seg_wavs: list[Path] = []
    durations = []
    provider = str(getattr(tts, "provider", settings.tts_provider) or settings.tts_provider)
    for idx, (sid, txt) in enumerate(items):
        wav_path, dur_s = tts.synthesize(sid, txt, audio_dir)
        seg_wavs.append(wav_path)
        st = str(scenes[idx]["scene_type"])
        min_d = max(2.0, DEFAULT_DURATION_BY_SCENE.get(st, 3.4) * 0.52)
        durations.append(max(min_d, round(float(dur_s), 3)))

    merged_wav = audio_dir / "explainer_voice.wav"
    listing = audio_dir / "explainer_voice.ffconcat"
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
            str(SAMPLE_RATE),
            "-ac",
            "2",
            str(merged_wav),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return merged_wav, durations, {}, provider


def _build_explainer_sfx_events(timeline: list[dict[str, Any]]) -> list[SfxEvent]:
    """Tạo chuỗi SFX gọn, ấm đúng khớp chuyển động của từng micro-scene."""
    events: list[SfxEvent] = []
    for idx, sc in enumerate(timeline):
        st = str(sc["scene_type"])
        t0 = float(sc["start"])
        dur = float(sc["duration_s"])
        if idx > 0:
            events.append(SfxEvent(kind="whoosh", time_s=max(0.0, t0 - 0.04), gain=0.35))
        if st == "comment_pills":
            for i in range(4):
                events.append(SfxEvent(kind="pop", time_s=t0 + i * 0.22, gain=0.45))
        elif st == "chaos_terminal":
            for i in range(4):
                events.append(SfxEvent(kind="pop", time_s=t0 + i * 0.16, gain=0.32))
            events.append(SfxEvent(kind="sub_drop", time_s=t0 + min(1.05, dur * 0.28), gain=0.42))
        elif st == "typing_prompt":
            for i in range(6):
                events.append(
                    SfxEvent(kind="key_tick", time_s=t0 + 0.4 + i * (dur * 0.08), gain=0.38)
                )
            events.append(SfxEvent(kind="pop", time_s=t0 + dur * 0.85, gain=0.5))
        elif st == "checklist_preview":
            for i in range(4):
                events.append(
                    SfxEvent(kind="click", time_s=t0 + 0.45 + (i / 4.0) * (dur * 0.62), gain=0.52)
                )
        elif st == "fan_deck":
            for i in range(4):
                events.append(SfxEvent(kind="pop", time_s=t0 + i * (dur * 0.14), gain=0.42))
        elif st == "word_flip":
            for i in range(3):
                events.append(SfxEvent(kind="click", time_s=t0 + (i + 1) * (dur / 4.0), gain=0.4))
        elif st == "chat_demo":
            events.append(SfxEvent(kind="pop", time_s=t0 + 0.35, gain=0.48))
            events.append(SfxEvent(kind="pop", time_s=t0 + min(1.3, dur * 0.42), gain=0.52))
        elif st == "platform_checks":
            for i in range(3):
                events.append(SfxEvent(kind="click", time_s=t0 + 0.85 + i * 0.28, gain=0.5))
        elif st == "metric_cards":
            for i in range(3):
                events.append(SfxEvent(kind="pop", time_s=t0 + i * 0.24, gain=0.46))
        elif st == "versus_compare":
            events.append(SfxEvent(kind="pop", time_s=t0 + 0.08, gain=0.42))
            events.append(SfxEvent(kind="click", time_s=t0 + 0.48, gain=0.52))
        elif st == "steps_flow":
            for i in range(3):
                events.append(SfxEvent(kind="click", time_s=t0 + i * 0.34, gain=0.48))
        elif st == "quote_spotlight":
            events.append(SfxEvent(kind="pop", time_s=t0 + 0.12, gain=0.46))
        elif st == "cta_outro":
            events.append(SfxEvent(kind="ripple_bloom", time_s=t0 + 0.3, gain=0.5))
    return events


def _assemble_explainer_audio(
    *,
    timeline: list[dict[str, Any]],
    total_s: float,
    voice_wav: Path | None,
    output_dir: Path,
    settings: Settings,
    bgm_preset: str,
    sfx_preset: str,
) -> Path:
    """Trộn Voiceover liền mạch + BGM auto-duck (`sidechaincompress`) + micro-SFX ở 48kHz."""
    master_wav = output_dir / "explainer_master_audio.wav"
    bgm_path = resolve_bgm_path(bgm_preset)

    sfx_wav = output_dir / "explainer_sfx.wav"
    has_sfx = False
    if sfx_preset != "none":
        sfx_events = _build_explainer_sfx_events(timeline)
        if sfx_events:
            build_sfx_track(sfx_wav, total_s, sfx_events)
            has_sfx = sfx_wav.is_file()

    cmd = [settings.ffmpeg_bin, "-y", "-v", "error"]
    inputs: list[tuple[str, int]] = []
    idx = 0
    if voice_wav is not None and voice_wav.is_file():
        cmd += ["-i", str(voice_wav)]
        inputs.append(("voice", idx))
        idx += 1
    if bgm_path is not None and bgm_path.is_file():
        cmd += ["-stream_loop", "-1", "-i", str(bgm_path)]
        inputs.append(("bgm", idx))
        idx += 1
    if has_sfx:
        cmd += ["-i", str(sfx_wav)]
        inputs.append(("sfx", idx))
        idx += 1

    if not inputs:
        cmd += [
            "-f",
            "lavfi",
            "-t",
            f"{total_s:.3f}",
            "-i",
            f"anullsrc=r={SAMPLE_RATE}:cl=stereo",
            "-ar",
            str(SAMPLE_RATE),
            "-ac",
            "2",
            str(master_wav),
        ]
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=120)
        return master_wav

    idx_map = dict(inputs)
    parts: list[str] = []
    mix_labels: list[str] = []
    has_voice = "voice" in idx_map
    has_bgm = "bgm" in idx_map

    if has_voice:
        v_i = idx_map["voice"]
        if has_bgm:
            parts.append(
                f"[{v_i}:a]aformat=sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
                f"apad=whole_dur={total_s:.3f},atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS,"
                f"asplit=2[v_clean][v_sc]"
            )
        else:
            parts.append(
                f"[{v_i}:a]aformat=sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
                f"apad=whole_dur={total_s:.3f},atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS[v_clean]"
            )
        mix_labels.append("[v_clean]")

    if has_bgm:
        b_i = idx_map["bgm"]
        bgm_db = bgm_base_volume_db(bgm_preset) if has_voice else -9.0
        fade_out_st = max(0.0, total_s - 0.85)
        if has_voice:
            parts.append(
                f"[{b_i}:a]aformat=sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
                f"atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS,"
                f"volume={bgm_db + 3.5:.1f}dB,afade=t=in:st=0:d=0.35,"
                f"afade=t=out:st={fade_out_st:.3f}:d=0.85[bgm_lvl]"
            )
            parts.append(
                "[bgm_lvl][v_sc]sidechaincompress="
                "threshold=0.02:ratio=4.5:attack=35:release=320:makeup=1[bgm_clean]"
            )
        else:
            parts.append(
                f"[{b_i}:a]aformat=sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
                f"atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS,"
                f"volume={bgm_db:.1f}dB,afade=t=in:st=0:d=0.35,"
                f"afade=t=out:st={fade_out_st:.3f}:d=0.85[bgm_clean]"
            )
        mix_labels.append("[bgm_clean]")

    if "sfx" in idx_map:
        s_i = idx_map["sfx"]
        parts.append(
            f"[{s_i}:a]aformat=sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
            f"atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS,volume=-7dB[sfx_clean]"
        )
        mix_labels.append("[sfx_clean]")

    if len(mix_labels) == 1:
        parts.append(f"{mix_labels[0]}alimiter=limit=0.95[aout]")
    else:
        parts.append(
            f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0,"
            f"alimiter=limit=0.95[aout]"
        )

    cmd += [
        "-filter_complex",
        ";".join(parts),
        "-map",
        "[aout]",
        "-ar",
        str(SAMPLE_RATE),
        "-ac",
        "2",
        str(master_wav),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=180)
    return master_wav


def _parse_custom_explainer_script(
    raw: Any,
    *,
    product_name: str,
    domain: str,
    language: str,
    aspect_ratio: str,
) -> dict[str, Any] | None:
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return None
    if not isinstance(raw, dict) or not isinstance(raw.get("scenes"), list):
        return None
    cleaned: list[dict[str, Any]] = []
    for idx, sc in enumerate(raw["scenes"], start=1):
        if not isinstance(sc, dict):
            continue
        st = str(sc.get("scene_type") or "").strip()
        if st not in EXPLAINER_SCENE_TYPES:
            continue
        cleaned.append(
            sanitize_explainer_scene(
                sc,
                index=idx,
                expected_type=st,
                product_name=product_name,
                domain=domain,
                language=language,
                aspect_ratio=aspect_ratio,
            )
        )
    if not cleaned:
        return None
    char_raw = raw.get("character")
    return {
        "scenes": cleaned,
        "character": dict(char_raw) if isinstance(char_raw, dict) else None,
        "brand_accent": str(raw.get("detected_brand_color") or "").strip(),
    }


def render_explainer_host(
    script: dict[str, Any],
    options: dict[str, Any],
    output_dir: Path,
    settings: Settings,
    tts: Synthesizer,
) -> tuple[Path, dict[str, Any]]:
    """Render video `explainer-host` song song theo scene (9:16 & 16:9 + nhân vật biến hóa)."""
    started = time.monotonic()
    ratio = str(options.get("aspect_ratio") or "9:16").strip()
    if ratio not in {"16:9", "9:16"}:
        raise ValueError("aspect_ratio chỉ nhận 16:9 hoặc 9:16")
    resolution = str(options.get("resolution") or "1080p").strip()
    if resolution not in {"720p", "1080p"}:
        raise ValueError("resolution chỉ nhận 720p hoặc 1080p")

    if ratio == "16:9":
        width, height = (1920, 1080) if resolution == "1080p" else (1280, 720)
    else:
        width, height = (1080, 1920) if resolution == "1080p" else (720, 1280)

    fps = 30
    language = "en" if str(options.get("language") or "vi").strip().lower() == "en" else "vi"
    format_length = str(options.get("format_length") or "standard").strip().lower()
    host_gender = str(options.get("host_gender") or "auto").strip().lower()
    audio_mode = str(options.get("audio_mode") or "voiceover").strip().lower()
    if audio_mode not in {"voiceover", "music-sfx"}:
        audio_mode = "voiceover"
    bgm_preset = normalize_bgm_preset(options.get("bgm_preset"), default="upbeat-social")
    sfx_preset = normalize_sfx_preset(options.get("sfx_preset"), default="ui-minimal")

    image_assets = _collect_image_assets(options, settings)
    website_url = str(options.get("website_url") or "").strip()
    product_name = str(options.get("product_name") or "").strip() or "Sản phẩm"
    domain = (urlparse(website_url).hostname or product_name.lower()).replace("www.", "")

    brand_accent = str(options.get("brand_accent") or options.get("accent_color") or "").strip()
    if not brand_accent and image_assets:
        brand_accent = str(extract_brand_colors(image_assets).get("primary_accent") or "#E85D2A")
    brand_accent = normalize_hex(brand_accent or "#E85D2A", "#E85D2A")

    history_key = (
        str(options.get("product_id") or website_url or product_name or "default").strip().lower()
    )
    db_hist = (
        list(options.get("recent_explainer_history") or [])
        if isinstance(options.get("recent_explainer_history"), list)
        else []
    )
    local_hist = load_local_explainer_history(history_key, store_dir=output_dir.parent)
    combined_hist = [*db_hist, *local_hist]

    custom = _parse_custom_explainer_script(
        options.get("explainer_script"),
        product_name=product_name,
        domain=domain,
        language=language,
        aspect_ratio=ratio,
    )

    if custom is not None:
        scenes = custom["scenes"]
        if custom["brand_accent"] and not options.get("brand_accent"):
            brand_accent = normalize_hex(custom["brand_accent"], brand_accent)
        # Nếu kịch bản có sẵn character + visual style chưa từng dùng ở video trước thì giữ nguyên;
        # nếu đã render trùng fingerprint trước đó (hoặc đổi host_gender) thì tự xoay trọn gói
        # nhân vật + bảng màu + họa tiết nền + khung thẻ + bố cục khung hình + tổ hợp phần tử mới.
        custom_char = custom["character"]
        recent_fps = {str(r.get("fingerprint") or "") for r in combined_hist if isinstance(r, dict)}
        custom_fp = (
            str(custom_char.get("fingerprint") or "") if isinstance(custom_char, dict) else ""
        )
        has_full_visual = isinstance(custom_char, dict) and bool(
            custom_char.get("bg_pattern")
            and custom_char.get("card_style")
            and custom_char.get("layout_variant")
        )
        if (
            isinstance(custom_char, dict)
            and custom_char.get("hair_style")
            and has_full_visual
            and (not custom_fp or custom_fp not in recent_fps)
            and (host_gender == "auto" or custom_char.get("gender") == host_gender)
        ):
            character = {
                **custom_char,
                "accent_color": str(custom_char.get("accent_color") or brand_accent),
            }
        else:
            raw_seed = int(options.get("variation_seed") or (len(combined_hist) + 1))
            character = generate_character_profile(
                variation_seed=max(1, raw_seed),
                host_gender=host_gender,
                brand_accent=brand_accent,
                recent_history=combined_hist,
                salt=f"{history_key}:{len(combined_hist)}:{time.time_ns()}",
            )
            # Nếu người dùng dựng lại cùng 1 tổ hợp scene đã dùng ở video trước và có PKB,
            # tự động xoay sang tổ hợp micro-scene mới để các phần tử UI khác hẳn video trước.
            cur_bp_key = ",".join(str(s["scene_type"]) for s in scenes)
            last_bp_key = str(
                (combined_hist[-1] if combined_hist else {}).get("blueprint_key") or ""
            )
            raw_pkb_opt = options.get("pkb")
            if cur_bp_key == last_bp_key and isinstance(raw_pkb_opt, dict) and raw_pkb_opt:
                compact_rot = _compact_pkb(raw_pkb_opt)
                if not compact_rot.get("name"):
                    compact_rot["name"] = product_name
                next_bp = pick_explainer_scene_blueprint(
                    format_length=format_length,
                    variation_seed=max(1, raw_seed),
                    recent_history=combined_hist,
                )
                scenes = build_fallback_explainer_scenes(
                    compact_pkb=compact_rot,
                    domain=domain,
                    format_length=format_length,
                    language=language,
                    aspect_ratio=ratio,
                    blueprint=next_bp,
                )
    else:
        raw_pkb = options.get("pkb")
        pkb: dict[str, Any] = raw_pkb if isinstance(raw_pkb, dict) else {}
        compact = _compact_pkb(pkb)
        if not compact.get("name"):
            compact["name"] = product_name
        raw_seed = int(options.get("variation_seed") or (len(combined_hist) + 1))
        chosen_bp = pick_explainer_scene_blueprint(
            format_length=format_length,
            variation_seed=max(1, raw_seed),
            recent_history=combined_hist,
        )
        scenes = build_fallback_explainer_scenes(
            compact_pkb=compact,
            domain=domain,
            format_length=format_length,
            language=language,
            aspect_ratio=ratio,
            blueprint=chosen_bp,
        )
        character = generate_character_profile(
            variation_seed=max(1, raw_seed),
            host_gender=host_gender,
            brand_accent=brand_accent,
            recent_history=combined_hist,
            salt=f"{history_key}:{len(combined_hist)}:{time.time_ns()}",
        )

    effective_accent = normalize_hex(
        str(character.get("accent_color") or brand_accent), brand_accent
    )
    character["accent_color"] = effective_accent
    character["blueprint_key"] = ",".join(str(s["scene_type"]) for s in scenes)

    output_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = output_dir / "audio"

    voice_wav: Path | None = None
    words_by_scene: dict[str, list[dict[str, Any]]] = {}
    tts_provider = "none"
    rms_envelope: list[float] = []

    if audio_mode == "voiceover":
        voice_wav, durations, words_by_scene, tts_provider = _synthesize_explainer_voice(
            scenes, tts, audio_dir, settings
        )
        for idx, dur in enumerate(durations):
            scenes[idx]["duration_s"] = dur
        if voice_wav is not None and voice_wav.is_file():
            rms_envelope = _extract_rms_envelope(voice_wav, settings=settings, fps=fps)

    # Xây timeline tuyệt đối + nối tư thế tay mượt xuyên scene
    timeline: list[dict[str, Any]] = []
    cursor = 0.0
    prev_pose = "rest_smile"
    for idx, sc in enumerate(scenes):
        dur = max(1.8, float(sc.get("duration_s") or 3.6))
        end_pose = str(sc.get("pose") or DEFAULT_POSE_BY_SCENE.get(sc["scene_type"], "open_both"))
        start_pose = end_pose if idx == 0 else prev_pose
        timeline.append(
            {
                **sc,
                "start": round(cursor, 3),
                "end": round(cursor + dur, 3),
                "duration_s": round(dur, 3),
                "start_pose": start_pose,
                "pose": end_pose,
            }
        )
        cursor += dur
        prev_pose = end_pose

    total_s = round(cursor, 3)

    master_wav = _assemble_explainer_audio(
        timeline=timeline,
        total_s=total_s,
        voice_wav=voice_wav,
        output_dir=output_dir,
        settings=settings,
        bgm_preset=bgm_preset,
        sfx_preset=sfx_preset,
    )

    image_uris = [p.resolve().as_uri() for p in image_assets[:6]]
    extra_assets = tuple(image_assets[:6])

    include_demo = resolve_include_product_demo(options, "explainer-host")
    demo_clips = collect_product_demo_clips(options, settings, max_clips=6) if include_demo else []
    scene_clip_map, fan_clip_map = _plan_explainer_demo_clips(timeline, demo_clips)
    frames_root = output_dir / "_clip_frames"
    used_clip_ids: list[str] = []
    clip_frames_by_idx: dict[int, dict[str, Any]] = {}
    fan_frames_by_idx: dict[int, list[dict[str, Any]]] = {}

    if demo_clips:
        for idx, sc in enumerate(timeline):
            st = str(sc.get("scene_type") or "")
            dur = max(1.0, float(sc.get("duration_s") or 3.6))
            if st == "fan_deck" and idx in fan_clip_map:
                packs: list[dict[str, Any]] = []
                for f_clip in fan_clip_map[idx]:
                    try:
                        pack = extract_clip_frames_cached(
                            settings,
                            f_clip.path,
                            duration_s=dur,
                            out_root=frames_root,
                            start_s=f_clip.start_s,
                            clip_duration_s=f_clip.duration_s,
                            fps=fps,
                            max_width=640,
                        )
                        packs.append(pack)
                        if f_clip.asset_id not in used_clip_ids:
                            used_clip_ids.append(f_clip.asset_id)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("explainer-host tách frame fan_deck lỗi: %s", exc)
                        packs.append({})
                if any(p.get("count") for p in packs):
                    fan_frames_by_idx[idx] = packs
            if idx in scene_clip_map and st != "fan_deck":
                s_clip = scene_clip_map[idx]
                max_w = 480 if st == "platform_checks" else 1080
                try:
                    info = extract_clip_frames_cached(
                        settings,
                        s_clip.path,
                        duration_s=dur,
                        out_root=frames_root,
                        start_s=s_clip.start_s,
                        clip_duration_s=s_clip.duration_s,
                        fps=fps,
                        max_width=max_w,
                    )
                    clip_frames_by_idx[idx] = info
                    if s_clip.asset_id not in used_clip_ids:
                        used_clip_ids.append(s_clip.asset_id)
                except Exception as exc:  # noqa: BLE001
                    log.warning(
                        "explainer-host tách frame cảnh %s lỗi: %s", sc.get("scene_id"), exc
                    )

    scene_jobs: list[SceneJob] = []
    for idx, sc in enumerate(timeline):
        sid = str(sc["scene_id"])
        scene_clip = scene_clip_map.get(idx)
        sc["demo_clip_id"] = scene_clip.asset_id if scene_clip is not None else None
        payload = {
            "product_name": product_name,
            "domain": domain,
            "aspect_ratio": ratio,
            "brand_accent": effective_accent,
            "audio_mode": audio_mode,
            "fps": fps,
            "character": character,
            "images": image_uris,
            "clip_frames": clip_frames_by_idx.get(idx),
            "fan_clip_frames": fan_frames_by_idx.get(idx),
            "scene": sc,
            "scene_start_s": float(sc["start"]),
            "scene_duration_s": float(sc["duration_s"]),
            "start_pose": str(sc["start_pose"]),
            "word_timings": words_by_scene.get(sid) or [],
            "rms_envelope": rms_envelope,
        }
        scene_jobs.append(
            SceneJob(
                index=idx,
                scene_id=sid,
                stage_html=EXPLAINER_STAGE_HTML,
                payload=payload,
                start_s=float(sc["start"]),
                end_s=float(sc["end"]),
                width=width,
                height=height,
                fps=fps,
                cache_namespace="explainer-host",
                extra_asset_paths=extra_assets,
            )
        )

    scene_files, render_stats = render_scenes_parallel(
        scene_jobs,
        scenes_dir=output_dir / "scenes",
        settings=settings,
    )

    final_video = output_dir / "final.mp4"
    stitch_scenes_and_mix_audio(
        scene_files=scene_files,
        master_audio_wav=master_wav,
        output_video=final_video,
        settings=settings,
        transition="none",
        fps=fps,
    )

    record_local_explainer_history(history_key, character, store_dir=output_dir.parent)

    elapsed = round(time.monotonic() - started, 2)
    probe = _probe_video(settings, final_video)
    streams = probe.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), {})
    actual_dur = float((probe.get("format") or {}).get("duration") or total_s)
    technical = (
        v_stream.get("codec_name") == "h264"
        and a_stream.get("codec_name") == "aac"
        and int(v_stream.get("width") or 0) == width
        and int(v_stream.get("height") or 0) == height
        and actual_dur >= 2.0
    )
    manifest: dict[str, Any] = {
        "video_path": str(final_video.resolve()),
        "template": "explainer-host",
        "ratio": ratio,
        "aspect_ratio": ratio,
        "resolution": resolution,
        "width": width,
        "height": height,
        "fps": fps,
        "duration_s": round(actual_dur, 3),
        "language": language,
        "audio_mode": audio_mode,
        "tts_provider": tts_provider,
        "bgm_preset": bgm_preset,
        "sfx_preset": sfx_preset,
        "brand_accent": effective_accent,
        "visual_style": {
            "theme_id": character.get("theme_id"),
            "bg_pattern": character.get("bg_pattern"),
            "card_style": character.get("card_style"),
            "layout_variant": character.get("layout_variant"),
            "blueprint_key": character.get("blueprint_key"),
        },
        "character": character,
        "character_label": describe_character_vi(character),
        "include_product_demo": include_demo,
        "product_demo_clips_used": len(used_clip_ids),
        "product_demo_clip_ids": used_clip_ids,
        "scene_count": len(timeline),
        "scenes": [
            {
                "scene_id": sc["scene_id"],
                "scene_type": sc["scene_type"],
                "headline": sc["headline"],
                "pose": sc["pose"],
                "start": sc["start"],
                "end": sc["end"],
                "start_s": sc["start"],
                "end_s": sc["end"],
                "duration_s": sc["duration_s"],
                "demo_clip_id": sc.get("demo_clip_id"),
            }
            for sc in timeline
        ],
        "render_elapsed_s": elapsed,
        "render_seconds": elapsed,
        "cache_hits": render_stats.cache_hits,
        "qa": {
            "technical_passed": technical,
            "product_media_present": bool(image_assets or used_clip_ids),
            "passed": technical,
            "warnings": [],
        },
        "probe": probe,
        "video_probe": probe,
    }
    (output_dir / "result_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    log.info(
        "Rendered explainer-host (%dx%d, %.2fs, scenes=%d, char=%s, cache_hits=%d) in %.1fs",
        width,
        height,
        total_s,
        len(timeline),
        character.get("fingerprint", ""),
        render_stats.cache_hits,
        elapsed,
    )
    return final_video, manifest
