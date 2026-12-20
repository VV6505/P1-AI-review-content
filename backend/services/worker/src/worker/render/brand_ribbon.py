"""Renderer cho template `brand-ribbon` (Brand Ribbon Anthem · 16:9 & 9:16 · 1 giọng đọc TTS).

Đặc điểm:
- Dải ruy-băng đa sắc uốn lượn theo đường cong Bézier, thanh màu quét mở tiêu đề, khung ảnh cắt
  chéo 4 chấm góc, dải thẻ UI trên nền tối thương hiệu, Pill Portal Zoom, con trỏ Figma kéo bo góc
  `px` bật thẻ thông báo KPI và kéo đa giác rối thành hình chữ nhật gọn (`Phức tạp → Đơn giản`).
- Hỗ trợ đầy đủ cả `16:9` (ngang chuẩn brand film) và `9:16` (dọc social), 1 giọng đọc TTS liền
  mạch (`synthesize_continuous` + fallback), nhạc nền tự giảm âm (`sidechaincompress`) và SFX khớp
  từng điểm nhấn hoạt ảnh, render song song qua `scene_renderer.py`.
"""

from __future__ import annotations

import json
import logging
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from worker.render.asset_paths import resolve_page_asset_path
from worker.render.brand_ribbon_script_gen import (
    BRAND_RIBBON_SCENE_TYPES,
    DEFAULT_DURATION_BY_SCENE,
    _blueprint_key,
    _compact_pkb,
    build_fallback_ribbon_scenes,
    load_local_ribbon_history,
    pick_ribbon_scene_blueprint,
    pick_ribbon_visual_style,
    record_local_ribbon_history,
    sanitize_ribbon_scene,
)
from worker.render.demo_clips import (
    DemoClip,
    collect_product_demo_clips,
    extract_clip_frames_cached,
    match_demo_clips_semantic,
    resolve_include_product_demo,
)
from worker.render.design import extract_brand_colors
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

log = logging.getLogger("worker.render.brand_ribbon")

BRAND_RIBBON_STAGE_HTML = Path(__file__).resolve().parent / "assets" / "brand_ribbon_stage.html"
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_RIBBON_MEDIA_SCENE_TYPES = frozenset(
    {
        "quad_mask_gallery",
        "dark_ui_strip",
        "pill_portal_burst",
        "ticker_marquee_showcase",
        "heart_ribbon_mosaic",
    }
)
_RIBBON_MULTI_CARD_TYPES = frozenset({"quad_mask_gallery", "heart_ribbon_mosaic"})


def _ribbon_scene_text(sc: dict[str, Any]) -> str:
    parts = [str(sc.get("narration") or "").strip()]
    data = sc.get("data")
    if isinstance(data, dict):
        for key in ("headline", "card_title", "badge", "top_text", "bottom_text", "suffix"):
            val = str(data.get(key) or "").strip()
            if val:
                parts.append(val)
        for list_key in ("corners", "roles", "card_bullets", "pills", "tags"):
            vals = data.get(list_key)
            if isinstance(vals, list):
                parts.extend(str(v).strip() for v in vals if str(v).strip())
    return " ".join(p for p in parts if p)


def _plan_ribbon_demo_clips(
    timeline: list[dict[str, Any]],
    demo_clips: list[DemoClip],
) -> tuple[dict[int, DemoClip], dict[int, list[DemoClip]]]:
    """Khớp ngữ nghĩa clip thao tác cho các cảnh hỗ trợ media của brand-ribbon (opt-in)."""
    if not timeline or not demo_clips:
        return {}, {}
    slots: list[dict[str, Any]] = []
    for sc in timeline:
        st = str(sc.get("scene_type") or "").strip()
        if st not in _RIBBON_MEDIA_SCENE_TYPES:
            slots.append({"role": "skip", "allow_video": False})
            continue
        role = "demo" if st in {"dark_ui_strip", "ticker_marquee_showcase"} else "feature"
        slots.append(
            {
                "role": role,
                "text": _ribbon_scene_text(sc),
                "parent_id": str(sc.get("scene_id") or ""),
                "allow_video": True,
            }
        )
    matched = match_demo_clips_semantic(slots, demo_clips)
    scene_map: dict[int, DemoClip] = {}
    multi_map: dict[int, list[DemoClip]] = {}
    for idx, clip in enumerate(matched):
        if clip is not None:
            scene_map[idx] = clip

    for idx, sc in enumerate(timeline):
        st = str(sc.get("scene_type") or "").strip()
        if st in _RIBBON_MULTI_CARD_TYPES:
            primary = scene_map.get(idx)
            ordered: list[DemoClip] = []
            if primary is not None:
                ordered.append(primary)
            for c in demo_clips:
                if all(x.asset_id != c.asset_id for x in ordered):
                    ordered.append(c)
                if len(ordered) >= 3:
                    break
            if ordered:
                multi_map[idx] = ordered[:3]
    return scene_map, multi_map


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


def _synthesize_ribbon_voice(
    scenes: list[dict[str, Any]],
    tts: Synthesizer,
    audio_dir: Path,
    settings: Settings,
) -> tuple[Path | None, list[float], str]:
    """Đọc liền 1 mạch toàn bộ lời thoại bằng 1 giọng đọc duy nhất để giữ nhịp phim thương hiệu."""
    audio_dir.mkdir(parents=True, exist_ok=True)
    items = [
        (
            str(sc["scene_id"]),
            str(sc.get("narration") or "").strip() or "Thiết kế kết nối trải nghiệm.",
        )
        for sc in scenes
    ]
    continuous: ContinuousAudio | None = None
    if isinstance(tts, FallbackTts):
        try:
            continuous = tts.synthesize_continuous(items, audio_dir)
        except TtsError as exc:
            log.warning("brand-ribbon continuous TTS fallback: %s", exc)
    else:
        synth_cont = getattr(tts, "synthesize_continuous", None)
        if callable(synth_cont):
            try:
                raw_cont = synth_cont(items, audio_dir)
                if isinstance(raw_cont, ContinuousAudio):
                    continuous = raw_cont
            except TtsError as exc:
                log.warning("brand-ribbon continuous TTS lỗi: %s", exc)

    if continuous is not None:
        durations: list[float] = []
        for idx, (sid, _txt) in enumerate(items):
            st = str(scenes[idx]["scene_type"])
            min_d = max(2.2, DEFAULT_DURATION_BY_SCENE.get(st, 3.8) * 0.55)
            span = continuous.segments.get(sid)
            if span is not None:
                dur = max(min_d, round(float(span[1]) - float(span[0]), 3))
            else:
                dur = float(scenes[idx].get("duration_s") or 3.8)
            durations.append(dur)
        return continuous.audio_path, durations, continuous.provider

    seg_wavs: list[Path] = []
    durations = []
    provider = str(getattr(tts, "provider", settings.tts_provider) or settings.tts_provider)
    for idx, (sid, txt) in enumerate(items):
        wav_path, dur_s = tts.synthesize(sid, txt, audio_dir)
        seg_wavs.append(wav_path)
        st = str(scenes[idx]["scene_type"])
        min_d = max(2.2, DEFAULT_DURATION_BY_SCENE.get(st, 3.8) * 0.55)
        durations.append(max(min_d, round(float(dur_s), 3)))

    merged_wav = audio_dir / "brand_ribbon_voice.wav"
    listing = audio_dir / "brand_ribbon_voice.ffconcat"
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
    return merged_wav, durations, provider


def _build_ribbon_sfx_events(timeline: list[dict[str, Any]]) -> list[SfxEvent]:
    """Sinh chuỗi SFX nhịp nhanh khớp thanh quét ruy-băng, nút dot, portal zoom và con trỏ Figma."""
    events: list[SfxEvent] = []
    for idx, sc in enumerate(timeline):
        st = str(sc["scene_type"])
        t0 = float(sc["start"])
        dur = float(sc["duration_s"])
        if idx > 0:
            events.append(SfxEvent(kind="whip_whoosh", time_s=max(0.0, t0 - 0.05), gain=0.4))
        if st == "ribbon_wipe_intro":
            events.append(SfxEvent(kind="pop", time_s=t0 + 0.12, gain=0.45))
            events.append(SfxEvent(kind="whoosh", time_s=t0 + dur * 0.46, gain=0.52))
        elif st == "ribbon_nodes":
            for f in (0.18, 0.52, 0.84):
                events.append(SfxEvent(kind="pop", time_s=t0 + dur * f, gain=0.46))
        elif st == "quad_mask_gallery":
            events.append(SfxEvent(kind="pop", time_s=t0 + 0.1, gain=0.42))
            events.append(SfxEvent(kind="whoosh", time_s=t0 + dur * 0.44, gain=0.48))
        elif st == "dark_ui_strip":
            events.append(SfxEvent(kind="whoosh", time_s=t0 + dur * 0.36, gain=0.48))
            events.append(SfxEvent(kind="click", time_s=t0 + dur * 0.62, gain=0.42))
        elif st == "pill_portal_burst":
            for i in range(4):
                events.append(SfxEvent(kind="pop", time_s=t0 + (i / 4.0) * (dur * 0.64), gain=0.48))
            events.append(SfxEvent(kind="sub_drop", time_s=t0 + dur * 0.66, gain=0.5))
        elif st == "ribbon_wave_stack":
            events.append(SfxEvent(kind="whoosh", time_s=t0 + dur * 0.52, gain=0.5))
            events.append(SfxEvent(kind="ripple_bloom", time_s=t0 + dur * 0.66, gain=0.45))
        elif st == "cursor_radius_toast":
            events.append(SfxEvent(kind="click", time_s=t0 + dur * 0.22, gain=0.42))
            events.append(SfxEvent(kind="pop", time_s=t0 + dur * 0.54, gain=0.52))
            events.append(SfxEvent(kind="pop", time_s=t0 + dur * 0.66, gain=0.48))
        elif st == "ribbon_split_kpi":
            events.append(SfxEvent(kind="whoosh", time_s=t0 + dur * 0.14, gain=0.48))
            for f in (0.28, 0.44, 0.60):
                events.append(SfxEvent(kind="pop", time_s=t0 + dur * f, gain=0.48))
        elif st == "ticker_marquee_showcase":
            events.append(SfxEvent(kind="whoosh", time_s=t0 + dur * 0.16, gain=0.46))
            events.append(SfxEvent(kind="pop", time_s=t0 + dur * 0.48, gain=0.44))
        elif st == "cursor_checklist_build":
            for f in (0.22, 0.44, 0.66):
                events.append(SfxEvent(kind="click", time_s=t0 + dur * f, gain=0.44))
                events.append(SfxEvent(kind="pop", time_s=t0 + dur * (f + 0.08), gain=0.46))
        elif st == "heart_ribbon_mosaic":
            events.append(SfxEvent(kind="ripple_bloom", time_s=t0 + dur * 0.20, gain=0.48))
            events.append(SfxEvent(kind="pop", time_s=t0 + dur * 0.52, gain=0.46))
        elif st == "complex_to_simple_outro":
            events.append(SfxEvent(kind="click", time_s=t0 + dur * 0.36, gain=0.48))
            events.append(SfxEvent(kind="whoosh", time_s=t0 + dur * 0.48, gain=0.52))
            events.append(SfxEvent(kind="ripple_bloom", time_s=t0 + dur * 0.70, gain=0.56))
    return events


def _assemble_ribbon_audio(
    *,
    timeline: list[dict[str, Any]],
    total_s: float,
    voice_wav: Path | None,
    output_dir: Path,
    settings: Settings,
    bgm_preset: str,
    sfx_preset: str,
) -> Path:
    """Trộn 1 track Voiceover liền mạch + BGM auto-duck (`sidechaincompress`) + SFX ở 48kHz."""
    master_wav = output_dir / "brand_ribbon_master_audio.wav"
    bgm_path = resolve_bgm_path(bgm_preset)

    sfx_wav = output_dir / "brand_ribbon_sfx.wav"
    has_sfx = False
    if sfx_preset != "none":
        sfx_events = _build_ribbon_sfx_events(timeline)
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
        bgm_db = bgm_base_volume_db(bgm_preset) if has_voice else -8.5
        fade_out_st = max(0.0, total_s - 0.9)
        if has_voice:
            parts.append(
                f"[{b_i}:a]aformat=sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
                f"atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS,"
                f"volume={bgm_db + 3.0:.1f}dB,afade=t=in:st=0:d=0.3,"
                f"afade=t=out:st={fade_out_st:.3f}:d=0.9[bgm_lvl]"
            )
            parts.append(
                "[bgm_lvl][v_sc]sidechaincompress="
                "threshold=0.02:ratio=4.5:attack=30:release=300:makeup=1[bgm_clean]"
            )
        else:
            parts.append(
                f"[{b_i}:a]aformat=sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
                f"atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS,"
                f"volume={bgm_db:.1f}dB,afade=t=in:st=0:d=0.3,"
                f"afade=t=out:st={fade_out_st:.3f}:d=0.9[bgm_clean]"
            )
        mix_labels.append("[bgm_clean]")

    if "sfx" in idx_map:
        s_i = idx_map["sfx"]
        parts.append(
            f"[{s_i}:a]aformat=sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
            f"atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS,volume=-6.5dB[sfx_clean]"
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


def _parse_custom_ribbon_script(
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
        if st not in BRAND_RIBBON_SCENE_TYPES:
            continue
        cleaned.append(
            sanitize_ribbon_scene(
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
    pal = raw.get("palette")
    vs = raw.get("visual_style")
    return {
        "scenes": cleaned,
        "palette": dict(pal) if isinstance(pal, dict) else None,
        "visual_style": dict(vs) if isinstance(vs, dict) else None,
        "brand_accent": str(raw.get("detected_brand_color") or "").strip(),
    }


def render_brand_ribbon(
    script: dict[str, Any],
    options: dict[str, Any],
    output_dir: Path,
    settings: Settings,
    tts: Synthesizer,
) -> tuple[Path, dict[str, Any]]:
    """Render video `brand-ribbon` song song theo scene (16:9 & 9:16 + 1 giọng đọc TTS)."""
    started = time.monotonic()
    ratio = str(options.get("aspect_ratio") or "16:9").strip()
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
    palette_id = str(options.get("palette_preset") or "auto").strip().lower()
    audio_mode = str(options.get("audio_mode") or "voiceover").strip().lower()
    if audio_mode not in {"voiceover", "music-sfx"}:
        audio_mode = "voiceover"
    bgm_preset = normalize_bgm_preset(options.get("bgm_preset"), default="kinetic-funk")
    sfx_preset = normalize_sfx_preset(options.get("sfx_preset"), default="dramatic")

    image_assets = _collect_image_assets(options, settings)
    website_url = str(options.get("website_url") or "").strip()
    product_name = str(options.get("product_name") or "").strip() or "Sản phẩm"
    domain = (urlparse(website_url).hostname or product_name.lower()).replace("www.", "")

    brand_accent = str(options.get("brand_accent") or options.get("accent_color") or "").strip()
    if not brand_accent and image_assets:
        brand_accent = str(extract_brand_colors(image_assets).get("primary_accent") or "#FF3008")

    history_key = (
        str(options.get("product_id") or website_url or product_name or "default").strip().lower()
    )
    raw_db_hist = options.get("recent_ribbon_history")
    db_hist = list(raw_db_hist) if isinstance(raw_db_hist, list) else []
    local_hist = load_local_ribbon_history(history_key, store_dir=output_dir.parent)
    combined_hist: list[dict[str, Any] | str] = [*db_hist, *local_hist]
    seed = max(1, int(options.get("variation_seed") or (len(combined_hist) + 1)))

    custom = _parse_custom_ribbon_script(
        options.get("brand_ribbon_script"),
        product_name=product_name,
        domain=domain,
        language=language,
        aspect_ratio=ratio,
    )

    last_hist = combined_hist[-1] if combined_hist and isinstance(combined_hist[-1], dict) else {}
    last_fp = str(last_hist.get("fingerprint") or "")
    last_pid = str(last_hist.get("palette_id") or "")

    if custom is not None:
        scenes = custom["scenes"]
        if custom["brand_accent"] and not options.get("brand_accent"):
            brand_accent = custom["brand_accent"]
        custom_vs = custom.get("visual_style")
        custom_pal = custom.get("palette")
        has_fresh_custom_style = (
            isinstance(custom_vs, dict)
            and bool(custom_vs.get("bg_pattern"))
            and bool(custom_vs.get("card_style"))
            and bool(custom_vs.get("layout_variant"))
            and isinstance(custom_pal, dict)
            and bool(custom_pal.get("ribbon_colors"))
            and (palette_id == "auto" or str(custom_pal.get("id") or "") == palette_id)
            and (
                not combined_hist
                or (
                    str(custom_vs.get("fingerprint") or "") != last_fp
                    and (palette_id != "auto" or str(custom_pal.get("id") or "") != last_pid)
                )
            )
        )
        if has_fresh_custom_style and isinstance(custom_vs, dict) and isinstance(custom_pal, dict):
            palette = custom_pal
            visual_style = {
                "palette_id": str(custom_vs.get("palette_id") or palette.get("id") or ""),
                "bg_pattern": str(custom_vs["bg_pattern"]),
                "card_style": str(custom_vs["card_style"]),
                "layout_variant": str(custom_vs["layout_variant"]),
                "blueprint_key": _blueprint_key([str(s["scene_type"]) for s in scenes]),
                "fingerprint": str(custom_vs.get("fingerprint") or ""),
            }
        else:
            picked = pick_ribbon_visual_style(
                brand_accent,
                palette_id=palette_id,
                variation_seed=seed,
                recent_history=combined_hist,
                salt=f"{history_key}:{format_length}:{ratio}:{len(combined_hist)}",
            )
            palette = picked["palette"]
            visual_style = {
                "palette_id": picked["palette_id"],
                "bg_pattern": picked["bg_pattern"],
                "card_style": picked["card_style"],
                "layout_variant": picked["layout_variant"],
                "blueprint_key": _blueprint_key([str(s["scene_type"]) for s in scenes]),
                "fingerprint": picked["fingerprint"],
            }
    else:
        raw_pkb = options.get("pkb")
        pkb: dict[str, Any] = raw_pkb if isinstance(raw_pkb, dict) else {}
        compact = _compact_pkb(pkb)
        if not compact.get("name"):
            compact["name"] = product_name
        blueprint = pick_ribbon_scene_blueprint(
            format_length,
            variation_seed=seed,
            recent_history=combined_hist,
        )
        scenes = build_fallback_ribbon_scenes(
            compact_pkb=compact,
            domain=domain,
            format_length=format_length,
            language=language,
            aspect_ratio=ratio,
            blueprint=blueprint,
        )
        picked = pick_ribbon_visual_style(
            brand_accent,
            palette_id=palette_id,
            variation_seed=seed,
            recent_history=combined_hist,
            salt=f"{history_key}:{format_length}:{ratio}:{len(combined_hist)}",
        )
        palette = picked["palette"]
        visual_style = {
            "palette_id": picked["palette_id"],
            "bg_pattern": picked["bg_pattern"],
            "card_style": picked["card_style"],
            "layout_variant": picked["layout_variant"],
            "blueprint_key": _blueprint_key(blueprint),
            "fingerprint": picked["fingerprint"],
        }

    output_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = output_dir / "audio"

    voice_wav: Path | None = None
    tts_provider = "none"
    if audio_mode == "voiceover":
        voice_wav, durations, tts_provider = _synthesize_ribbon_voice(
            scenes, tts, audio_dir, settings
        )
        for idx, dur in enumerate(durations):
            scenes[idx]["duration_s"] = dur

    timeline: list[dict[str, Any]] = []
    cursor = 0.0
    for sc in scenes:
        dur = max(2.0, float(sc.get("duration_s") or 3.8))
        timeline.append(
            {
                **sc,
                "start": round(cursor, 3),
                "end": round(cursor + dur, 3),
                "duration_s": round(dur, 3),
            }
        )
        cursor += dur
    total_s = round(cursor, 3)

    master_wav = _assemble_ribbon_audio(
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

    include_demo = resolve_include_product_demo(options, "brand-ribbon")
    demo_clips = collect_product_demo_clips(options, settings, max_clips=6) if include_demo else []
    scene_clip_map, multi_clip_map = _plan_ribbon_demo_clips(timeline, demo_clips)
    frames_root = output_dir / "_clip_frames"
    used_clip_ids: list[str] = []
    clip_frames_by_idx: dict[int, dict[str, Any]] = {}
    card_frames_by_idx: dict[int, list[dict[str, Any]]] = {}

    if demo_clips:
        for idx, sc in enumerate(timeline):
            dur = max(1.0, float(sc.get("duration_s") or 3.8))
            st = str(sc.get("scene_type") or "")
            if idx in scene_clip_map:
                c_main = scene_clip_map[idx]
                try:
                    info = extract_clip_frames_cached(
                        settings,
                        c_main.path,
                        duration_s=dur,
                        out_root=frames_root,
                        start_s=c_main.start_s,
                        clip_duration_s=c_main.duration_s,
                        fps=fps,
                        max_width=1280 if st == "ticker_marquee_showcase" else 960,
                    )
                    clip_frames_by_idx[idx] = info
                    if c_main.asset_id not in used_clip_ids:
                        used_clip_ids.append(c_main.asset_id)
                except Exception as exc:  # noqa: BLE001
                    log.warning("brand-ribbon tách frame cảnh %s lỗi: %s", sc.get("scene_id"), exc)
            if idx in multi_clip_map:
                packs: list[dict[str, Any]] = []
                for c_sub in multi_clip_map[idx]:
                    try:
                        pack = extract_clip_frames_cached(
                            settings,
                            c_sub.path,
                            duration_s=dur,
                            out_root=frames_root,
                            start_s=c_sub.start_s,
                            clip_duration_s=c_sub.duration_s,
                            fps=fps,
                            max_width=720,
                        )
                        packs.append(pack)
                        if c_sub.asset_id not in used_clip_ids:
                            used_clip_ids.append(c_sub.asset_id)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("brand-ribbon tách frame thẻ %s lỗi: %s", c_sub.asset_id, exc)
                        packs.append({})
                if any(p.get("count") for p in packs):
                    card_frames_by_idx[idx] = packs

    scene_jobs: list[SceneJob] = []
    for idx, sc in enumerate(timeline):
        sid = str(sc["scene_id"])
        scene_clip = scene_clip_map.get(idx)
        sc["demo_clip_id"] = scene_clip.asset_id if scene_clip is not None else None
        payload = {
            "product_name": product_name,
            "domain": domain,
            "aspect_ratio": ratio,
            "palette": palette,
            "visual_style": visual_style,
            "images": image_uris,
            "clip_frames": clip_frames_by_idx.get(idx),
            "card_clip_frames": card_frames_by_idx.get(idx),
            "scene": sc,
            "scene_start_s": float(sc["start"]),
            "scene_duration_s": float(sc["duration_s"]),
        }
        scene_jobs.append(
            SceneJob(
                index=idx,
                scene_id=sid,
                stage_html=BRAND_RIBBON_STAGE_HTML,
                payload=payload,
                start_s=float(sc["start"]),
                end_s=float(sc["end"]),
                width=width,
                height=height,
                fps=fps,
                cache_namespace="brand-ribbon",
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

    record_local_ribbon_history(
        history_key,
        visual_style,
        store_dir=output_dir.parent,
    )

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
        "template": "brand-ribbon",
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
        "palette": palette,
        "visual_style": visual_style,
        "include_product_demo": include_demo,
        "product_demo_clips_used": len(used_clip_ids),
        "product_demo_clip_ids": used_clip_ids,
        "scene_count": len(timeline),
        "scenes": [
            {
                "scene_id": sc["scene_id"],
                "scene_type": sc["scene_type"],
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
        "Rendered brand-ribbon (%dx%d, %.2fs, scenes=%d, palette=%s, cache_hits=%d) in %.1fs",
        width,
        height,
        total_s,
        len(timeline),
        palette.get("id", ""),
        render_stats.cache_hits,
        elapsed,
    )
    return final_video, manifest
