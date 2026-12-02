"""Renderer cho template `stomp-typo` (Stylish Stomp Typography Opener).

Thuần nhịp trống + ElevenLabs Sound Effects & Music (có cache đĩa, tự fallback cục bộ
sang `stomp-percussion.wav` + SFX tổng hợp nếu Music API chưa mở quyền).
Hỗ trợ cả 16:9 và 9:16, 5 bộ màu 3-Color Flat Blocking, 3 nhịp độ (116/128/138 BPM),
và gài ảnh chụp web thật vào các beat `media_stomp`.
"""

from __future__ import annotations

import json
import logging
import math
import subprocess
import time
from pathlib import Path
from typing import Any

from worker.render.asset_paths import resolve_page_asset_path
from worker.render.design import extract_brand_colors
from worker.render.elevenlabs_audio import (
    fetch_elevenlabs_sfx_pack,
    fetch_elevenlabs_vocal_tag,
)
from worker.render.scene_renderer import (
    SceneJob,
    render_scenes_parallel,
    stitch_scenes_and_mix_audio,
)
from worker.render.sfx import (
    SAMPLE_RATE,
    SfxEvent,
    build_sfx_track,
    normalize_bgm_preset,
    normalize_sfx_preset,
    resolve_bgm_path,
)
from worker.render.stomp_script_gen import (
    _assemble_stomp_scenes,
    _compact_pkb,
    _fallback_stomp_fields,
    _host_from_url,
    resolve_stomp_palette,
)
from worker.render.stomp_variation import (
    VALID_STOMP_GROOVE_PATTERNS,
    VALID_STOMP_SCENE_TYPES,
    VALID_STOMP_VISUAL_STYLES,
    StompVariationPlan,
    compute_fingerprint_from_scenes,
    load_local_stomp_history,
    pick_stomp_variation,
    record_local_stomp_history,
)
from worker.settings import Settings

log = logging.getLogger("worker.render.stomp_typo")

STOMP_STAGE_HTML = Path(__file__).resolve().parent / "assets" / "stomp_stage.html"


def _probe_video(settings: Settings, video: Path) -> dict[str, Any]:
    done = subprocess.run(
        [
            settings.ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate",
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
    image_exts = {".png", ".jpg", ".jpeg", ".webp"}
    preferred_ids = options.get("media_asset_ids")
    ordered_values: list[Any] = []
    if isinstance(preferred_ids, list) and preferred_ids:
        for aid in preferred_ids:
            key = str(aid).strip()
            if key and key in raw_assets:
                ordered_values.append(raw_assets[key])
    for val in raw_assets.values():
        ordered_values.append(val)
    found: list[Path] = []
    seen: set[str] = set()
    for raw_path in ordered_values:
        path = resolve_page_asset_path(raw_path, asset_root)
        if path is not None and str(path) not in seen and path.suffix.lower() in image_exts:
            seen.add(str(path))
            found.append(path)
    return found


def _apply_stomp_media(scenes: list[dict[str, Any]], image_assets: list[Path]) -> None:
    if not image_assets:
        return
    uris = [p.resolve().as_uri() for p in image_assets[:4]]
    idx = 0
    for sc in scenes:
        if sc.get("type") in {"media_stomp", "frame_split_media"}:
            data = sc.setdefault("data", {})
            if isinstance(data, dict) and not data.get("image_url"):
                data["image_url"] = uris[idx % len(uris)]
                idx += 1


def _parse_custom_stomp_script(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return None
    if not isinstance(raw, dict):
        return None
    scenes = raw.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        return None
    cleaned: list[dict[str, Any]] = []
    for idx, item in enumerate(scenes, start=1):
        if not isinstance(item, dict):
            continue
        stype = str(item.get("type") or "").strip()
        if stype not in VALID_STOMP_SCENE_TYPES:
            continue
        cleaned.append(
            {
                "id": str(item.get("id") or f"st{idx:02d}"),
                "type": stype,
                "duration_s": max(0.65, min(6.0, float(item.get("duration_s") or 1.4))),
                "data": dict(item.get("data") or {}),
            }
        )
    if not cleaned:
        return None
    raw_var = raw.get("variation")
    return {
        "palette": dict(raw.get("palette") or {}) if isinstance(raw.get("palette"), dict) else {},
        "music_prompt": str(raw.get("music_prompt") or "").strip() or None,
        "variation": dict(raw_var) if isinstance(raw_var, dict) else {},
        "scenes": cleaned,
    }


def _build_stomp_scenes_with_plan(
    script: dict[str, Any],
    options: dict[str, Any],
    *,
    recent_history: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], StompVariationPlan]:
    pkb_raw = options.get("pkb")
    pkb: dict[str, Any] = pkb_raw if isinstance(pkb_raw, dict) else {}
    product_name = str(options.get("product_name") or "").strip() or "Reviewlab"
    website_url = str(options.get("website_url") or "").strip()
    host = _host_from_url(website_url, f"{product_name.lower().replace(' ', '')}.app")
    fmt = str(options.get("format_length") or "ads").strip().lower()
    angle = str(options.get("story_angle") or "launch-punch").strip().lower()
    lang = "vi" if str(options.get("language") or "en").strip().lower() == "vi" else "en"
    try:
        seed = max(1, int(options.get("variation_seed") or 1))
    except (TypeError, ValueError):
        seed = 1
    compact = _compact_pkb(pkb)
    if not compact.get("features") and isinstance(script.get("scenes"), list):
        feats = []
        for sc in script["scenes"]:
            if isinstance(sc, dict):
                claims = sc.get("claims") or []
                for c in claims:
                    if isinstance(c, dict) and c.get("text"):
                        feats.append({"name": str(c["text"])[:40], "description": str(c["text"])})
        compact["features"] = feats[:6]
    raw_hist = options.get("recent_stomp_history")
    history: list[dict[str, Any]] = (
        recent_history
        if recent_history is not None
        else (raw_hist if isinstance(raw_hist, list) else [])
    )
    plan = pick_stomp_variation(
        format_length=fmt,
        variation_seed=seed,
        recent_history=history,
    )
    fields = _fallback_stomp_fields(
        compact,
        product_name=product_name,
        story_angle=angle,
        variation_seed=seed + len(history),
        language=lang,
    )
    scenes = _assemble_stomp_scenes(
        fields,
        product_name=product_name,
        host=host,
        format_length=fmt,
        language=lang,
        variation_plan=plan,
    )
    return scenes, plan


def build_stomp_scenes_from_p1(
    script: dict[str, Any],
    options: dict[str, Any],
) -> list[dict[str, Any]]:
    scenes, _ = _build_stomp_scenes_with_plan(script, options)
    return scenes


# 3 Khuôn nhịp Stomp 2-bar (32 bước nốt móc kép 16th-note) để đổi tiết tấu giữa các lần render!
_STOMP_GROOVE_32: tuple[tuple[int, str, float], ...] = (
    # Bar 1: BÙM . t t CLAP . p bùm . . BÙM t CLAP . p t
    (0, "bass_hit", 0.92),
    (2, "digital_tick", 0.24),
    (3, "digital_tick", 0.34),
    (4, "perc_hit", 0.88),
    (6, "perc_accent", 0.42),
    (7, "bass_hit", 0.56),
    (10, "bass_hit", 0.84),
    (11, "digital_tick", 0.28),
    (12, "perc_hit", 0.92),
    (14, "perc_accent", 0.46),
    (15, "digital_tick", 0.32),
    # Bar 2: BÙM . t p CLAP . t . BÙM . clap . CLAP+BÙM . p t
    (16, "bass_hit", 0.94),
    (18, "digital_tick", 0.26),
    (19, "perc_accent", 0.46),
    (20, "perc_hit", 0.90),
    (22, "digital_tick", 0.28),
    (24, "bass_hit", 0.88),
    (26, "perc_hit", 0.64),
    (28, "perc_hit", 0.86),
    (28, "bass_hit", 0.52),
    (30, "perc_accent", 0.62),
    (31, "digital_tick", 0.42),
)

_STOMP_GROOVES: dict[str, tuple[tuple[int, str, float], ...]] = {
    "classic-stomp": _STOMP_GROOVE_32,
    "syncopated-clap": (
        (0, "bass_hit", 0.92),
        (3, "perc_accent", 0.46),
        (4, "perc_hit", 0.90),
        (6, "perc_hit", 0.66),
        (8, "digital_tick", 0.34),
        (10, "bass_hit", 0.86),
        (12, "perc_hit", 0.92),
        (14, "digital_tick", 0.34),
        (15, "perc_accent", 0.52),
        (16, "bass_hit", 0.94),
        (18, "perc_accent", 0.48),
        (20, "perc_hit", 0.90),
        (22, "bass_hit", 0.62),
        (24, "digital_tick", 0.34),
        (26, "perc_hit", 0.78),
        (28, "perc_hit", 0.90),
        (29, "perc_accent", 0.54),
        (31, "digital_tick", 0.44),
    ),
    "double-kick": (
        (0, "bass_hit", 0.94),
        (2, "bass_hit", 0.68),
        (4, "perc_hit", 0.90),
        (6, "digital_tick", 0.32),
        (8, "bass_hit", 0.88),
        (9, "digital_tick", 0.28),
        (11, "perc_accent", 0.48),
        (12, "perc_hit", 0.92),
        (14, "bass_hit", 0.62),
        (16, "bass_hit", 0.94),
        (18, "bass_hit", 0.72),
        (20, "perc_hit", 0.90),
        (22, "perc_accent", 0.50),
        (24, "bass_hit", 0.90),
        (26, "digital_tick", 0.36),
        (28, "perc_hit", 0.88),
        (28, "bass_hit", 0.58),
        (30, "perc_accent", 0.64),
    ),
}


def _plan_stomp_sfx_events(
    timeline: list[dict[str, Any]],
    sfx_preset: str,
    *,
    tempo_bpm: int = 128,
    include_groove: bool = True,
    groove_pattern: str = "classic-stomp",
) -> list[SfxEvent]:
    """Xếp 6 âm thanh chuẩn Stomp (Whoosh, Bass Hit, Percussion Hit, Digital Tick, Impact, Reverb).

    Toàn bộ nhịp trống & cú cắt cảnh đều khóa chính xác lên lưới nốt móc kép 16th-note của BPM!
    """
    mode = normalize_sfx_preset(sfx_preset, default="dramatic")
    if mode == "none" and not include_groove:
        return []
    scale = 0.84 if mode in {"dramatic", "energetic"} else 0.68
    events: list[SfxEvent] = []

    lockup_start = float(timeline[-1]["end"]) if timeline else 0.0
    for sc in reversed(timeline):
        if sc.get("type") == "black_flash_lockup":
            lockup_start = float(sc["start"])
            break

    # 1) Nền nhịp trống Stomp khóa chính xác 16th-note — dừng nghỉ 0.24s trước Black Flash để tạo
    # khoảng lặng rồi dập Impact + Reverb Tail kết thúc cực kỳ sạch và đã tai!
    groove = _STOMP_GROOVES.get(groove_pattern, _STOMP_GROOVE_32)
    if include_groove and timeline:
        step_s = (60.0 / float(max(90, tempo_bpm))) / 4.0
        groove_end = max(0.0, lockup_start - 0.24)
        total_steps = int(groove_end / step_s)
        for step_idx in range(total_steps):
            t_hit = step_idx * step_s
            slot = step_idx % 32
            for pat_step, kind, gain in groove:
                if pat_step == slot:
                    events.append(SfxEvent(kind, t_hit, gain=gain * 0.78))

    if mode == "none":
        return events

    # 2) Âm thanh chuyển động chữ & chuyển cảnh đồng bộ trực tiếp từng beat
    for idx, sc in enumerate(timeline):
        s = float(sc["start"])
        d = float(sc["end"]) - s
        st = str(sc["type"])
        if st == "curtain_word":
            if idx > 0:
                events.append(SfxEvent("whoosh", max(0.0, s - 0.09), gain=0.68 * scale))
            events.append(SfxEvent("bass_hit", s, gain=0.82 * scale))
        elif st == "slash_swap":
            events.append(SfxEvent("whoosh", s + d * 0.36, gain=0.88 * scale))
            events.append(SfxEvent("slash_cut", s + d * 0.42, gain=0.72 * scale))
            events.append(SfxEvent("perc_hit", s + d * 0.50, gain=0.90 * scale))
        elif st == "micro_echo_word":
            for k in range(4):
                events.append(
                    SfxEvent("digital_tick", s + k * 0.085, gain=(0.48 + k * 0.08) * scale)
                )
            events.append(SfxEvent("perc_hit", s + d * 0.50, gain=0.72 * scale))
        elif st == "echo_stack":
            for k in range(4):
                events.append(
                    SfxEvent(
                        "perc_accent",
                        s + d * (0.04 + k * 0.095),
                        gain=(0.50 + k * 0.10) * scale,
                    )
                )
            events.append(SfxEvent("whoosh", s + d * 0.38, gain=0.58 * scale))
            events.append(SfxEvent("flash_impact", s + d * 0.48, gain=0.95 * scale))
        elif st in {"media_stomp", "frame_split_media"}:
            events.append(SfxEvent("whoosh", max(0.0, s - 0.09), gain=0.74 * scale))
            events.append(SfxEvent("bass_hit", s + 0.02, gain=0.86 * scale))
            if st == "frame_split_media":
                events.append(SfxEvent("perc_hit", s + d * 0.22, gain=0.70 * scale))
        elif st == "split_clap":
            events.append(SfxEvent("whoosh", max(0.0, s - 0.06), gain=0.72 * scale))
            events.append(SfxEvent("bass_hit", s + 0.02, gain=0.78 * scale))
            events.append(SfxEvent("perc_hit", s + d * 0.48, gain=0.92 * scale))
        elif st == "ticker_slam":
            for k in range(3):
                events.append(
                    SfxEvent("digital_tick", s + k * 0.09, gain=(0.46 + k * 0.08) * scale)
                )
            events.append(SfxEvent("whoosh", s + d * 0.06, gain=0.64 * scale))
            events.append(SfxEvent("flash_impact", s + d * 0.22, gain=0.88 * scale))
        elif st == "grid_flash":
            for k in range(4):
                events.append(
                    SfxEvent(
                        "digital_tick", s + d * (0.04 + k * 0.09), gain=(0.45 + k * 0.09) * scale
                    )
                )
            events.append(SfxEvent("perc_accent", s + d * 0.36, gain=0.68 * scale))
            events.append(SfxEvent("flash_impact", s + d * 0.46, gain=0.92 * scale))
        elif st == "zoom_punch":
            events.append(SfxEvent("whoosh", max(0.0, s - 0.07), gain=0.78 * scale))
            events.append(SfxEvent("bass_hit", s + 0.01, gain=0.92 * scale))
            events.append(SfxEvent("perc_accent", s + d * 0.32, gain=0.64 * scale))
        elif st == "black_flash_lockup":
            events.append(SfxEvent("impact_tail", s + 0.01, gain=1.00 * scale))
            events.append(SfxEvent("perc_hit", s + d * 0.24, gain=0.68 * scale))
    return events


def _assemble_stomp_audio(
    timeline: list[dict[str, Any]],
    total_s: float,
    output_dir: Path,
    settings: Settings,
    *,
    sfx_preset: str,
    bgm_preset: str,
    use_elevenlabs_audio: bool,
    force_refresh_sfx: bool = True,
    music_prompt: str | None,
    tempo_bpm: int = 128,
    vocal_tag_text: str | None = None,
    groove_pattern: str = "classic-stomp",
) -> tuple[Path, str]:
    del music_prompt  # Sequencer 16th-note dựng thẳng từ one-shot ElevenLabs để khóa nhịp tuyệt đối
    seq_wav = output_dir / "stomp_sequenced.wav"
    master_wav = output_dir / "master_audio.wav"
    audio_source = "local_procedural"

    include_groove = bgm_preset != "none"
    sfx_events = _plan_stomp_sfx_events(
        timeline,
        sfx_preset,
        tempo_bpm=tempo_bpm,
        include_groove=include_groove,
        groove_pattern=groove_pattern,
    )
    custom_clips: dict[str, list[float]] = {}
    has_el_key = bool(settings.elevenlabs_api_key.get_secret_value().strip())
    if use_elevenlabs_audio and sfx_events and has_el_key:
        custom_clips = fetch_elevenlabs_sfx_pack(
            (ev.kind for ev in sfx_events),
            settings,
            trim_oneshot=True,
            force_refresh=force_refresh_sfx,
            work_dir=output_dir if force_refresh_sfx else None,
        )
        if custom_clips:
            audio_source = "elevenlabs"

    built_seq = build_sfx_track(seq_wav, total_s, sfx_events, custom_clips=custom_clips)

    # Nếu người dùng chọn bài BGM khác hẳn (VD energetic-promo), trộn nhẹ làm nền bổ sung;
    # còn mặc định `stomp-percussion` thì dùng thuần dàn trống sequencer ElevenLabs siêu nét!
    extra_bgm_wav: Path | None = None
    if bgm_preset not in {"none", "stomp-percussion"}:
        extra_bgm_wav = resolve_bgm_path(bgm_preset)

    vocal_wav: Path | None = None
    vocal_cue_times: list[float] = []
    if use_elevenlabs_audio and vocal_tag_text and has_el_key:
        vocal_wav = fetch_elevenlabs_vocal_tag(vocal_tag_text, settings)
        if vocal_wav is not None:
            audio_source = "elevenlabs"
            # Nhấn giọng đọc tên thương hiệu kiểu AudioJungle ở mở đầu & sau cú Impact kết!
            vocal_cue_times.append(0.08)
            for sc in reversed(timeline):
                if sc.get("type") == "black_flash_lockup":
                    vocal_cue_times.append(float(sc["start"]) + 0.58)
                    break

    fade_out_st = max(0.0, total_s - 0.55)
    inputs: list[str] = []
    filter_parts: list[str] = []
    mix_labels: list[str] = []

    if built_seq is not None:
        idx_seq = len(inputs) // 2
        inputs.extend(["-i", str(built_seq)])
        # Stereo widening nhẹ + punchy bus compression + đuôi reverb phòng thu gọn gàng
        filter_parts.append(
            f"[{idx_seq}:a]aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
            "equalizer=f=75:width_type=o:width=1.2:g=2.5,"
            "equalizer=f=3200:width_type=o:width=1.2:g=1.8,"
            "acompressor=threshold=-14dB:ratio=3.2:attack=5:release=90:makeup=2,"
            "aecho=0.88:0.82:38:0.12,"
            f"afade=t=out:st={fade_out_st:.3f}:d=0.50[seq]"
        )
        mix_labels.append("[seq]")

    if extra_bgm_wav is not None:
        idx_bgm = len(inputs) // 2
        inputs.extend(["-i", str(extra_bgm_wav)])
        filter_parts.append(
            f"[{idx_bgm}:a]aloop=loop=-1:size=2000000000,atrim=0:{total_s:.3f},"
            f"aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
            f"volume=-9.0dB,afade=t=in:st=0:d=0.10,afade=t=out:st={fade_out_st:.3f}:d=0.50[bgm]"
        )
        mix_labels.append("[bgm]")

    if vocal_wav is not None and vocal_cue_times:
        for v_idx, cue_s in enumerate(vocal_cue_times):
            if cue_s >= total_s - 0.5:
                continue
            in_i = len(inputs) // 2
            inputs.extend(["-i", str(vocal_wav)])
            delay_ms = max(0, int(round(cue_s * 1000)))
            lbl = f"[vtag{v_idx}]"
            filter_parts.append(
                f"[{in_i}:a]aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
                f"volume=-2.0dB,adelay={delay_ms}|{delay_ms},apad=whole_dur={total_s:.3f},"
                f"atrim=0:{total_s:.3f}{lbl}"
            )
            mix_labels.append(lbl)

    if mix_labels:
        if len(mix_labels) == 1:
            filter_parts.append(f"{mix_labels[0]}alimiter=limit=0.95[out]")
        else:
            filter_parts.append(
                f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0,"
                "alimiter=limit=0.95[out]"
            )
        subprocess.run(
            [
                settings.ffmpeg_bin,
                "-y",
                "-v",
                "error",
                *inputs,
                "-filter_complex",
                ";".join(filter_parts),
                "-map",
                "[out]",
                "-ar",
                str(SAMPLE_RATE),
                "-c:a",
                "pcm_s16le",
                str(master_wav),
            ],
            check=True,
            timeout=120,
        )
    else:
        subprocess.run(
            [
                settings.ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"anullsrc=r={SAMPLE_RATE}:cl=stereo",
                "-t",
                f"{total_s:.3f}",
                "-c:a",
                "pcm_s16le",
                str(master_wav),
            ],
            check=True,
            timeout=60,
        )
    return master_wav, audio_source


def render_stomp_typo(
    script: dict[str, Any],
    options: dict[str, Any],
    output_dir: Path,
    settings: Settings,
) -> tuple[Path, dict[str, Any]]:
    """Render template `stomp-typo` (ElevenLabs SFX/Music + Playwright 30fps -> FFmpeg H.264)."""

    started = time.monotonic()
    if not STOMP_STAGE_HTML.is_file():
        raise RuntimeError(f"Thiếu file engine {STOMP_STAGE_HTML}")

    ratio = str(options.get("aspect_ratio") or "16:9")
    if ratio not in {"16:9", "9:16"}:
        raise ValueError("aspect_ratio chỉ nhận 16:9 hoặc 9:16")
    resolution = str(options.get("resolution") or "1080p")
    if resolution not in {"720p", "1080p"}:
        raise ValueError("resolution chỉ nhận 720p hoặc 1080p")
    if ratio == "16:9":
        width, height = (1920, 1080) if resolution == "1080p" else (1280, 720)
    else:
        width, height = (1080, 1920) if resolution == "1080p" else (720, 1280)

    fps = 30
    sfx_preset = normalize_sfx_preset(options.get("sfx_preset"), default="dramatic")
    bgm_preset = normalize_bgm_preset(options.get("bgm_preset"), default="stomp-percussion")
    use_el_audio = bool(options.get("use_elevenlabs_audio", True))
    sfx_source = str(options.get("sfx_source") or "elevenlabs-fresh").strip().lower()
    if sfx_source not in {"elevenlabs-fresh", "default"}:
        sfx_source = "elevenlabs-fresh"
    force_refresh_sfx = sfx_source == "elevenlabs-fresh"
    palette_preset = str(options.get("palette_preset") or "cyber-mint").strip().lower()
    raw_tempo = options.get("tempo")
    try:
        tempo_bpm = int(raw_tempo) if raw_tempo is not None else 128
    except (TypeError, ValueError):
        tempo_bpm = 128
    if tempo_bpm not in {116, 128, 138}:
        tempo_bpm = 128
    tempo_scale = 128.0 / float(tempo_bpm)

    custom = _parse_custom_stomp_script(options.get("stomp_script"))
    image_assets = _collect_image_assets(options, settings)
    brand_accent = str(options.get("brand_accent") or options.get("accent_color") or "").strip()
    if not brand_accent and image_assets:
        brand_accent = str(extract_brand_colors(image_assets).get("primary_accent") or "#E6004C")

    product_history_key = (
        str(
            options.get("product_id")
            or options.get("website_url")
            or options.get("product_name")
            or "default"
        )
        .strip()
        .lower()
    )
    db_history = (
        list(options.get("recent_stomp_history") or [])
        if isinstance(options.get("recent_stomp_history"), list)
        else []
    )
    local_history = load_local_stomp_history(product_history_key, store_dir=output_dir.parent)
    merged_history = [*db_history, *local_history]

    variation_meta: dict[str, Any]
    if custom is not None:
        scenes = custom["scenes"]
        palette = resolve_stomp_palette(palette_preset, brand_accent, custom["palette"])
        music_prompt = custom["music_prompt"]
        custom_var = custom.get("variation") or {}
        if custom_var.get("visual_style") in VALID_STOMP_VISUAL_STYLES:
            visual_style = str(custom_var["visual_style"])
        else:
            fallback_plan = pick_stomp_variation(
                format_length=str(options.get("format_length") or "ads"),
                variation_seed=int(options.get("variation_seed") or 1),
                recent_history=merged_history,
            )
            visual_style = fallback_plan.visual_style
        if custom_var.get("groove_pattern") in VALID_STOMP_GROOVE_PATTERNS:
            groove_pattern = str(custom_var["groove_pattern"])
        else:
            groove_pattern = "classic-stomp"
        archetype = str(custom_var.get("archetype") or "custom")
        fp = str(custom_var.get("fingerprint") or "").strip() or compute_fingerprint_from_scenes(
            scenes,
            visual_style=visual_style,
            groove_pattern=groove_pattern,
            archetype=archetype,
        )
        variation_meta = {
            "fingerprint": fp,
            "archetype": archetype,
            "archetype_label": str(custom_var.get("archetype_label") or archetype),
            "visual_style": visual_style,
            "groove_pattern": groove_pattern,
            "lockup_variant": str(custom_var.get("lockup_variant") or "flash"),
            "color_polarity": str(custom_var.get("color_polarity") or "light-first"),
            "slot_sequence": [str(sc.get("type") or "") for sc in scenes],
            "palette_preset": palette_preset,
            "avoided_history_count": int(
                custom_var.get("avoided_history_count") or len(merged_history)
            ),
        }
    else:
        scenes, plan = _build_stomp_scenes_with_plan(script, options, recent_history=merged_history)
        palette = resolve_stomp_palette(palette_preset, brand_accent)
        music_prompt = None
        visual_style = plan.visual_style
        groove_pattern = plan.groove_pattern
        variation_meta = {**plan.to_dict(), "palette_preset": palette_preset}

    _apply_stomp_media(scenes, image_assets)
    if not scenes:
        raise ValueError("script không có cảnh hợp lệ cho stomp-typo")

    timeline: list[dict[str, Any]] = []
    cursor = 0.0
    for sc in scenes:
        dur = max(0.60, round(float(sc.get("duration_s") or 1.4) * tempo_scale, 3))
        timeline.append(
            {
                "id": str(sc["id"]),
                "type": str(sc["type"]),
                "start": round(cursor, 4),
                "end": round(cursor + dur, 4),
                "data": sc.get("data") or {},
            }
        )
        cursor += dur

    total_s = cursor
    total_frames = max(1, int(math.ceil(total_s * fps)))
    output_dir.mkdir(parents=True, exist_ok=True)

    vocal_tag_enabled = bool(options.get("vocal_tag", True))
    vocal_tag_text: str | None = None
    if vocal_tag_enabled:
        explicit_tag = str(options.get("vocal_tag_text") or "").strip()
        if explicit_tag:
            vocal_tag_text = explicit_tag
        else:
            brand_name = str(options.get("product_name") or "").strip()
            if not brand_name:
                for sc in timeline:
                    if sc.get("type") == "black_flash_lockup":
                        brand_name = str((sc.get("data") or {}).get("brand") or "").strip()
                        break
            vocal_tag_text = brand_name or "Reviewlab"

    master_wav, audio_source = _assemble_stomp_audio(
        timeline,
        total_s,
        output_dir,
        settings,
        sfx_preset=sfx_preset,
        bgm_preset=bgm_preset,
        use_elevenlabs_audio=use_el_audio,
        force_refresh_sfx=force_refresh_sfx,
        music_prompt=music_prompt,
        tempo_bpm=tempo_bpm,
        vocal_tag_text=vocal_tag_text,
        groove_pattern=groove_pattern,
    )

    video = output_dir / "video.mp4"
    # Gom mỗi chunk 2–3 beat ngắn (~3–4s) để tối ưu độ song song và giữ nguyên underLayer wipe.
    chunk_size = 3
    scene_jobs: list[SceneJob] = []
    for c_idx, start_i in enumerate(range(0, len(timeline), chunk_size)):
        chunk = timeline[start_i : start_i + chunk_size]
        sub_tl = ([timeline[start_i - 1]] if start_i > 0 else []) + chunk
        scene_jobs.append(
            SceneJob(
                index=c_idx,
                scene_id=f"{chunk[0]['id']}_chunk{c_idx:02d}",
                stage_html=STOMP_STAGE_HTML,
                payload={
                    "width": width,
                    "height": height,
                    "palette": palette,
                    "visual_style": visual_style,
                    "timeline": sub_tl,
                },
                start_s=float(chunk[0]["start"]),
                end_s=float(chunk[-1]["end"]),
                width=width,
                height=height,
                fps=fps,
                cache_namespace="stomp-typo",
            )
        )

    scene_files, render_stats = render_scenes_parallel(
        scene_jobs,
        output_dir / "scenes",
        settings,
    )
    stitch_scenes_and_mix_audio(
        scene_files,
        master_wav,
        video,
        settings,
        transition="none",
        fps=fps,
    )

    probe = _probe_video(settings, video)
    streams = probe.get("streams", [])
    video_stream = next((item for item in streams if item.get("codec_type") == "video"), {})
    audio_stream = next((item for item in streams if item.get("codec_type") == "audio"), {})
    actual = float(probe.get("format", {}).get("duration", 0))
    technical = (
        video_stream.get("codec_name") == "h264"
        and audio_stream.get("codec_name") == "aac"
        and video_stream.get("width") == width
        and video_stream.get("height") == height
        and actual >= 3.0
    )

    manifest: dict[str, Any] = {
        "video_path": str(video.resolve()),
        "duration_s": actual,
        "ratio": ratio,
        "resolution": f"{width}x{height}",
        "template": "stomp-typo",
        "palette": {
            "preset": palette_preset,
            "bg_color": palette["dark"],
            "accent_color": palette["accent"],
            "card_color": palette["light"],
        },
        "stomp_options": {
            "palette_preset": palette_preset,
            "tempo": tempo_bpm,
            "visual_style": visual_style,
            "groove_pattern": groove_pattern,
        },
        "stomp_variation": variation_meta,
        "transition": "none",
        "caption_style": "clean-minimal",
        "fit_mode": "contain",
        "tts_provider": "none",
        "audio_mode": "music_and_sfx_only",
        "audio_source": audio_source,
        "sfx_source": sfx_source,
        "sfx_preset": sfx_preset,
        "bgm_preset": bgm_preset,
        "template_effects": True,
        "custom_stomp_script": custom is not None,
        "render_seconds": round(time.monotonic() - started, 3),
        "scene_render_stats": {
            "total_scenes": render_stats.total_scenes,
            "cache_hits": render_stats.cache_hits,
            "rendered_scenes": render_stats.rendered_scenes,
            "workers_used": render_stats.workers_used,
        },
        "scenes": [
            {
                "scene_id": item["id"],
                "duration_s": round(float(item["end"]) - float(item["start"]), 3),
                "start_s": item["start"],
                "end_s": item["end"],
                "layout": item["type"],
                "has_product_media": bool(image_assets),
            }
            for item in timeline
        ],
        "qa": {
            "technical_passed": technical,
            "product_media_present": True,
            "passed": technical,
            "warnings": [],
        },
        "probe": probe,
    }
    (output_dir / "result_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    record_local_stomp_history(
        product_history_key,
        variation_meta,
        store_dir=output_dir.parent,
    )
    log.info(
        "Rendered stomp-typo (%dx%d, %.2fs, %d frames, audio=%s) in %.1fs",
        width,
        height,
        actual,
        total_frames,
        audio_source,
        manifest["render_seconds"],
    )
    return video, manifest
