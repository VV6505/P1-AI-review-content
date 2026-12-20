"""Renderer cho template `swiss-lab` (Swiss Editorial Motion Lab — 9:16 / 16:9 · 120 BPM).

Kiến trúc HTML/CSS/SVG/Canvas 2D + Playwright 30fps -> FFmpeg H.264, đồng bộ chính xác từng
nốt móc kép 16th-note với ElevenLabs Tech-Beat Sequencer (`tech_kick`, `tech_clap`, `digital_tick`,
`glitch_blip`, `whoosh`, `synth_chord`, `impact_tail`) và tùy chọn vocal drop thương hiệu.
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
from worker.render.demo_clips import (
    DemoClip,
    collect_product_demo_clips,
    extract_clip_frames_cached,
    match_demo_clips_semantic,
    resolve_include_product_demo,
)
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
from worker.render.swiss_script_gen import (
    _assemble_swiss_scenes,
    _compact_pkb,
    _fallback_swiss_fields,
    _host_from_url,
    _pricing_summary,
    resolve_swiss_palette,
)
from worker.render.tts import Synthesizer
from worker.render.voiceover_mix import (
    extract_voiceover_segments,
    mix_voiceover_over_bed,
    synthesize_timeline_voiceover,
)
from worker.settings import Settings

log = logging.getLogger("worker.render.swiss_lab")

SWISS_STAGE_HTML = Path(__file__).resolve().parent / "assets" / "swiss_stage.html"
VALID_SWISS_SCENE_TYPES = frozenset(
    {
        "init_radar",
        "type_verbs",
        "form_geometry",
        "particle_system",
        "depth_carousel",
        "bento_interface",
        "fluid_metaball",
        "rhythm_marquee",
        "editorial_outro",
    }
)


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


def _plan_swiss_demo_clips(
    scenes: list[dict[str, Any]],
    demo_clips: list[DemoClip],
) -> dict[tuple[int, int], DemoClip]:
    """Khớp ngữ nghĩa clip thao tác cho các thẻ media trong vòng xoay 3D `depth_carousel`."""
    if not scenes or not demo_clips:
        return {}
    slots: list[dict[str, Any]] = []
    owners: list[tuple[int, int]] = []
    for s_idx, sc in enumerate(scenes):
        if str(sc.get("type") or "") != "depth_carousel":
            continue
        data = sc.get("data")
        if not isinstance(data, dict):
            continue
        cards = data.get("cards")
        if not isinstance(cards, list):
            continue
        for c_idx, card in enumerate(cards):
            if not isinstance(card, dict) or c_idx % 2 != 0:
                continue
            slots.append(
                {
                    "role": "demo" if c_idx == 0 else "feature",
                    "text": str(card.get("title") or "").strip(),
                    "parent_id": f"{sc.get('id') or s_idx}_c{c_idx}",
                    "allow_video": True,
                }
            )
            owners.append((s_idx, c_idx))
    if not slots:
        return {}
    matched = match_demo_clips_semantic(slots, demo_clips)
    return {owner: clip for owner, clip in zip(owners, matched, strict=True) if clip is not None}


def _apply_swiss_media(scenes: list[dict[str, Any]], image_assets: list[Path]) -> None:
    """Gài tối đa 4 ảnh chụp web thật xen kẽ vào vòng xoay thẻ 3D (`depth_carousel`)."""
    if not image_assets:
        return
    uris = [p.resolve().as_uri() for p in image_assets[:4]]
    for sc in scenes:
        if sc.get("type") != "depth_carousel":
            continue
        data = sc.setdefault("data", {})
        if not isinstance(data, dict):
            continue
        cards = data.get("cards")
        if not isinstance(cards, list) or not cards:
            continue
        img_i = 0
        for idx, card in enumerate(cards):
            if not isinstance(card, dict):
                continue
            if idx % 2 == 0 and not card.get("image_url"):
                card["image_url"] = uris[img_i % len(uris)]
                img_i += 1


def _parse_custom_swiss_script(raw: Any) -> dict[str, Any] | None:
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
        if stype not in VALID_SWISS_SCENE_TYPES:
            continue
        cleaned.append(
            {
                "id": str(item.get("id") or f"sw{idx:02d}"),
                "type": stype,
                "duration_s": max(0.8, min(6.0, float(item.get("duration_s") or 1.5))),
                "data": dict(item.get("data") or {}),
            }
        )
    if not cleaned:
        return None
    return {
        "palette": dict(raw.get("palette") or {}) if isinstance(raw.get("palette"), dict) else {},
        "scenes": cleaned,
    }


def build_swiss_scenes_from_p1(
    script: dict[str, Any],
    options: dict[str, Any],
) -> list[dict[str, Any]]:
    pkb_raw = options.get("pkb")
    pkb: dict[str, Any] = pkb_raw if isinstance(pkb_raw, dict) else {}
    product_name = str(options.get("product_name") or "").strip() or "Reviewlab"
    website_url = str(options.get("website_url") or "").strip()
    host = _host_from_url(website_url, f"{product_name.lower().replace(' ', '')}.app")
    fmt = str(options.get("format_length") or "standard").strip().lower()
    angle = str(options.get("story_angle") or "product-showreel").strip().lower()
    lang = "vi" if str(options.get("language") or "en").strip().lower() == "vi" else "en"
    compact = _compact_pkb(pkb)
    if not compact.get("features") and isinstance(script.get("scenes"), list):
        feats = []
        for sc in script["scenes"]:
            if isinstance(sc, dict):
                for c in sc.get("claims") or []:
                    if isinstance(c, dict) and c.get("text"):
                        feats.append({"name": str(c["text"])[:40], "description": str(c["text"])})
        compact["features"] = feats[:8]
    fields = _fallback_swiss_fields(
        compact,
        product_name=product_name,
        host=host,
        story_angle=angle,
        variation_seed=1,
        language=lang,
    )
    pricing_line = _pricing_summary(compact.get("pricing_plans") or [], lang != "vi")
    return _assemble_swiss_scenes(
        fields,
        product_name=product_name,
        host=host,
        pricing_line=pricing_line,
        format_length=fmt,
        language=lang,
    )


# Khuôn nhịp Glitch-House / Tech Showreel 120 BPM (32 bước 16th-note = 2 ô nhịp 4.0s):
_SWISS_TECH_GROOVE_32: tuple[tuple[int, str, float], ...] = (
    (0, "tech_kick", 0.90),
    (2, "digital_tick", 0.26),
    (4, "tech_kick", 0.82),
    (4, "tech_clap", 0.86),
    (6, "digital_tick", 0.28),
    (7, "glitch_blip", 0.36),
    (8, "tech_kick", 0.88),
    (10, "digital_tick", 0.30),
    (12, "tech_kick", 0.82),
    (12, "tech_clap", 0.90),
    (14, "digital_tick", 0.28),
    (15, "glitch_blip", 0.34),
    (16, "tech_kick", 0.92),
    (18, "digital_tick", 0.28),
    (19, "glitch_blip", 0.32),
    (20, "tech_kick", 0.82),
    (20, "tech_clap", 0.88),
    (22, "digital_tick", 0.30),
    (24, "tech_kick", 0.90),
    (26, "tech_kick", 0.62),
    (27, "digital_tick", 0.34),
    (28, "tech_clap", 0.92),
    (29, "glitch_blip", 0.40),
    (30, "digital_tick", 0.36),
    (31, "glitch_blip", 0.44),
)


def _plan_swiss_audio_events(
    timeline: list[dict[str, Any]],
    sfx_preset: str,
    *,
    tempo_bpm: int = 120,
    include_groove: bool = True,
) -> list[SfxEvent]:
    """Xếp nhịp Glitch-House 120 BPM + hiệu ứng chuyển cảnh kỹ thuật cho Swiss Motion Lab."""
    mode = normalize_sfx_preset(sfx_preset, default="dramatic")
    if mode == "none" and not include_groove:
        return []
    scale = 0.82 if mode in {"dramatic", "energetic"} else 0.64
    events: list[SfxEvent] = []

    outro_start = float(timeline[-1]["end"]) if timeline else 0.0
    for sc in reversed(timeline):
        if sc.get("type") == "editorial_outro":
            outro_start = float(sc["start"])
            break

    if include_groove and timeline:
        step_s = (60.0 / float(max(90, tempo_bpm))) / 4.0
        groove_start = min(0.50, float(timeline[0]["end"]) * 0.35)
        groove_end = max(groove_start, outro_start - 0.22)
        step_idx = 0
        t_hit = groove_start
        while t_hit < groove_end:
            slot = step_idx % 32
            for pat_step, kind, gain in _SWISS_TECH_GROOVE_32:
                if pat_step == slot:
                    events.append(SfxEvent(kind, t_hit, gain=gain * 0.76))
            step_idx += 1
            t_hit = groove_start + step_idx * step_s

    if mode == "none":
        return events

    for idx, sc in enumerate(timeline):
        s = float(sc["start"])
        d = float(sc["end"]) - s
        st = str(sc["type"])
        if st == "init_radar":
            events.append(SfxEvent("glitch_blip", s + 0.06, gain=0.62 * scale))
            for k in range(4):
                events.append(SfxEvent("digital_tick", s + 0.18 + k * 0.14, gain=0.36 * scale))
        elif st == "type_verbs":
            events.append(SfxEvent("whoosh", max(0.0, s - 0.08), gain=0.72 * scale))
            for k in range(4):
                events.append(SfxEvent("glitch_blip", s + d * (k / 4.0), gain=0.56 * scale))
        elif st == "form_geometry":
            events.append(SfxEvent("whoosh", max(0.0, s - 0.08), gain=0.68 * scale))
            events.append(SfxEvent("tech_kick", s + 0.01, gain=0.78 * scale))
        elif st == "particle_system":
            events.append(SfxEvent("whoosh", max(0.0, s - 0.08), gain=0.76 * scale))
            events.append(SfxEvent("glitch_blip", s + 0.04, gain=0.58 * scale))
        elif st == "depth_carousel":
            events.append(SfxEvent("whoosh", max(0.0, s - 0.09), gain=0.84 * scale))
            events.append(SfxEvent("tech_clap", s + d * 0.32, gain=0.72 * scale))
            events.append(SfxEvent("tech_clap", s + d * 0.66, gain=0.76 * scale))
        elif st == "bento_interface":
            events.append(SfxEvent("whoosh", max(0.0, s - 0.08), gain=0.70 * scale))
            for k in range(3):
                events.append(SfxEvent("digital_tick", s + 0.12 + k * 0.12, gain=0.44 * scale))
            events.append(SfxEvent("glitch_blip", s + d * 0.56, gain=0.78 * scale))
        elif st == "fluid_metaball":
            events.append(SfxEvent("whoosh", max(0.0, s - 0.08), gain=0.74 * scale))
            events.append(SfxEvent("tech_kick", s + 0.02, gain=0.80 * scale))
        elif st == "rhythm_marquee":
            events.append(SfxEvent("whoosh", max(0.0, s - 0.08), gain=0.86 * scale))
            events.append(SfxEvent("whoosh", s + d * 0.72, gain=0.78 * scale))
        elif st == "editorial_outro":
            events.append(SfxEvent("impact_tail", s + 0.01, gain=0.84 * scale))
            events.append(SfxEvent("synth_chord", s + 0.06, gain=0.92 * scale))
            if idx > 0:
                events.append(SfxEvent("glitch_blip", s + d * 0.42, gain=0.48 * scale))
    return events


def _assemble_swiss_audio(
    timeline: list[dict[str, Any]],
    total_s: float,
    output_dir: Path,
    settings: Settings,
    *,
    sfx_preset: str,
    bgm_preset: str,
    use_elevenlabs_audio: bool,
    force_refresh_sfx: bool = True,
    tempo_bpm: int = 120,
    vocal_tag_text: str | None = None,
) -> tuple[Path, str]:
    seq_wav = output_dir / "swiss_sequenced.wav"
    master_wav = output_dir / "master_audio.wav"
    audio_source = "local_procedural"

    include_groove = bgm_preset != "none"
    events = _plan_swiss_audio_events(
        timeline,
        sfx_preset,
        tempo_bpm=tempo_bpm,
        include_groove=include_groove,
    )
    custom_clips: dict[str, list[float]] = {}
    has_el_key = bool(settings.elevenlabs_api_key.get_secret_value().strip())
    if use_elevenlabs_audio and events and has_el_key:
        custom_clips = fetch_elevenlabs_sfx_pack(
            (ev.kind for ev in events),
            settings,
            trim_oneshot=True,
            force_refresh=force_refresh_sfx,
            work_dir=output_dir if force_refresh_sfx else None,
        )
        if custom_clips:
            audio_source = "elevenlabs"

    built_seq = build_sfx_track(seq_wav, total_s, events, custom_clips=custom_clips)

    extra_bgm_wav: Path | None = None
    if bgm_preset not in {"none", "minimal-tech"}:
        extra_bgm_wav = resolve_bgm_path(bgm_preset)

    vocal_wav: Path | None = None
    vocal_cue_s: float | None = None
    if use_elevenlabs_audio and vocal_tag_text and has_el_key:
        vocal_wav = fetch_elevenlabs_vocal_tag(vocal_tag_text, settings)
        if vocal_wav is not None:
            audio_source = "elevenlabs"
            for sc in reversed(timeline):
                if sc.get("type") == "editorial_outro":
                    vocal_cue_s = float(sc["start"]) + 0.30
                    break

    fade_out_st = max(0.0, total_s - 0.55)
    inputs: list[str] = []
    filter_parts: list[str] = []
    mix_labels: list[str] = []

    if built_seq is not None:
        idx_seq = len(inputs) // 2
        inputs.extend(["-i", str(built_seq)])
        filter_parts.append(
            f"[{idx_seq}:a]aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
            "highpass=f=32,lowpass=f=15500,"
            "acompressor=threshold=-16dB:ratio=2.2:attack=8:release=110:makeup=1,"
            f"afade=t=out:st={fade_out_st:.3f}:d=0.50[seq]"
        )
        mix_labels.append("[seq]")

    if extra_bgm_wav is not None:
        idx_bgm = len(inputs) // 2
        inputs.extend(["-i", str(extra_bgm_wav)])
        filter_parts.append(
            f"[{idx_bgm}:a]aloop=loop=-1:size=2000000000,atrim=0:{total_s:.3f},"
            f"aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
            f"volume=-9.5dB,afade=t=in:st=0:d=0.10,afade=t=out:st={fade_out_st:.3f}:d=0.50[bgm]"
        )
        mix_labels.append("[bgm]")

    if vocal_wav is not None and vocal_cue_s is not None and vocal_cue_s < total_s - 0.4:
        in_i = len(inputs) // 2
        inputs.extend(["-i", str(vocal_wav)])
        delay_ms = max(0, int(round(vocal_cue_s * 1000)))
        filter_parts.append(
            f"[{in_i}:a]aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
            f"volume=-2.5dB,adelay={delay_ms}|{delay_ms},apad=whole_dur={total_s:.3f},"
            f"atrim=0:{total_s:.3f}[vtag]"
        )
        mix_labels.append("[vtag]")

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


def render_swiss_lab(
    script: dict[str, Any],
    options: dict[str, Any],
    output_dir: Path,
    settings: Settings,
    tts: Synthesizer | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Render template `swiss-lab` (hỗ trợ `voiceover` + nhạc hoặc ElevenLabs Tech-Beat)."""

    started = time.monotonic()
    if not SWISS_STAGE_HTML.is_file():
        raise RuntimeError(f"Thiếu file engine {SWISS_STAGE_HTML}")

    ratio = str(options.get("aspect_ratio") or "9:16")
    if ratio not in {"9:16", "16:9"}:
        raise ValueError("aspect_ratio chỉ nhận 9:16 hoặc 16:9")
    resolution = str(options.get("resolution") or "1080p")
    if resolution not in {"720p", "1080p"}:
        raise ValueError("resolution chỉ nhận 720p hoặc 1080p")
    if ratio == "9:16":
        width, height = (1080, 1920) if resolution == "1080p" else (720, 1280)
    else:
        width, height = (1920, 1080) if resolution == "1080p" else (1280, 720)

    fps = 30
    sfx_preset = normalize_sfx_preset(options.get("sfx_preset"), default="dramatic")
    bgm_preset = normalize_bgm_preset(options.get("bgm_preset"), default="minimal-tech")
    use_el_audio = bool(options.get("use_elevenlabs_audio", True))
    sfx_source = str(options.get("sfx_source") or "elevenlabs-fresh").strip().lower()
    if sfx_source not in {"elevenlabs-fresh", "default"}:
        sfx_source = "elevenlabs-fresh"
    if sfx_source == "default":
        use_el_audio = False
    force_refresh_sfx = use_el_audio and sfx_source == "elevenlabs-fresh"
    raw_audio_mode = str(options.get("audio_mode") or "music-sfx").strip().lower()
    audio_mode = "voiceover" if raw_audio_mode == "voiceover" and tts is not None else "music-sfx"
    palette_preset = str(options.get("palette_preset") or "vermilion-carbon").strip().lower()
    raw_tempo = options.get("tempo")
    try:
        tempo_bpm = int(raw_tempo) if raw_tempo is not None else 120
    except (TypeError, ValueError):
        tempo_bpm = 120
    if tempo_bpm not in {116, 120, 128}:
        tempo_bpm = 120
    tempo_scale = 120.0 / float(tempo_bpm)

    custom = _parse_custom_swiss_script(options.get("swiss_script"))
    image_assets = _collect_image_assets(options, settings)
    brand_accent = str(options.get("brand_accent") or options.get("accent_color") or "").strip()
    if not brand_accent and image_assets:
        brand_accent = str(extract_brand_colors(image_assets).get("primary_accent") or "#E53E22")

    from worker.render.motion_variation import (
        MotionVariationPlan,
        apply_swiss_variation_to_scenes,
        load_local_motion_history,
        pick_motion_variation,
        record_local_motion_history,
    )

    raw_sw = options.get("swiss_script")
    raw_var = (
        raw_sw.get("variation")
        if isinstance(raw_sw, dict) and isinstance(raw_sw.get("variation"), dict)
        else options.get("variation")
    )
    history_key = (
        str(
            options.get("product_id")
            or options.get("website_url")
            or options.get("product_name")
            or "default"
        )
        .strip()
        .lower()
    )
    variation_meta: dict[str, Any]
    if isinstance(raw_var, dict) and raw_var.get("fingerprint"):
        variation_meta = dict(raw_var)
    else:
        db_hist = (
            list(options.get("recent_template_history") or [])
            if isinstance(options.get("recent_template_history"), list)
            else []
        )
        local_hist = load_local_motion_history(
            history_key, template="swiss-lab", store_dir=output_dir.parent
        )
        plan = pick_motion_variation(
            template="swiss-lab",
            variation_seed=max(1, int(options.get("variation_seed") or 1)),
            has_brand_color=bool(brand_accent),
            recent_history=[*db_hist, *local_hist],
        )
        variation_meta = plan.to_dict()
        if (
            custom is None
            and plan.archetype != "vermilion-showreel"
            and "palette_preset" not in options
        ):
            palette_preset = plan.color_preset
    visual_style = (
        dict(variation_meta.get("visual_style") or {})
        if isinstance(variation_meta.get("visual_style"), dict)
        else {}
    )

    if custom is not None:
        scenes = custom["scenes"]
        palette = resolve_swiss_palette(palette_preset, brand_accent, custom["palette"])
    else:
        scenes = build_swiss_scenes_from_p1(script, options)
        if variation_meta.get("scene_order_mode"):
            scenes = apply_swiss_variation_to_scenes(
                scenes,
                MotionVariationPlan(
                    fingerprint=str(variation_meta.get("fingerprint") or ""),
                    template="swiss-lab",
                    archetype=str(variation_meta.get("archetype") or ""),
                    archetype_label=str(variation_meta.get("archetype_label") or ""),
                    color_preset=palette_preset,
                    story_angle=str(variation_meta.get("story_angle") or "product-showreel"),
                    scene_order_mode=str(variation_meta.get("scene_order_mode") or "classic"),
                    visual_style=visual_style,
                ),
            )
        palette = resolve_swiss_palette(palette_preset, brand_accent)

    _apply_swiss_media(scenes, image_assets)
    if not scenes:
        raise ValueError("script không có cảnh hợp lệ cho swiss-lab")

    include_demo = resolve_include_product_demo(options, "swiss-lab")
    demo_clips = collect_product_demo_clips(options, settings, max_clips=6) if include_demo else []
    planned_swiss_clips = _plan_swiss_demo_clips(scenes, demo_clips)
    output_dir.mkdir(parents=True, exist_ok=True)
    frames_root = output_dir / "_clip_frames"
    used_clip_ids: list[str] = []

    base_durs = [
        max(0.75, round(float(sc.get("duration_s") or 1.5) * tempo_scale, 4)) for sc in scenes
    ]
    base_total_s = sum(base_durs)
    voice_wav: Path | None = None
    tts_provider = "none"
    voice_scale = 1.0
    if audio_mode == "voiceover" and tts is not None:
        vo_items = extract_voiceover_segments(
            script,
            scenes,
            max_target_s=base_total_s,
            product_name=str(options.get("product_name") or ""),
        )
        voice_wav, voice_dur_s, tts_provider = synthesize_timeline_voiceover(
            vo_items, output_dir / "audio", settings, tts
        )
        if base_total_s > 0 and voice_dur_s + 0.5 > base_total_s:
            voice_scale = (voice_dur_s + 0.5) / base_total_s

    timeline: list[dict[str, Any]] = []
    cursor = 0.0
    for s_idx, sc in enumerate(scenes):
        dur = max(0.75, round(base_durs[s_idx] * voice_scale, 4))
        data = dict(sc.get("data") or {})
        scene_clip_ids: list[str] = []
        if str(sc.get("type") or "") == "depth_carousel" and isinstance(data.get("cards"), list):
            new_cards: list[Any] = []
            for c_idx, card in enumerate(data["cards"]):
                if not isinstance(card, dict):
                    new_cards.append(card)
                    continue
                c_copy = dict(card)
                clip = planned_swiss_clips.get((s_idx, c_idx))
                if clip is not None:
                    try:
                        info = extract_clip_frames_cached(
                            settings,
                            clip.path,
                            duration_s=max(1.5, dur),
                            out_root=frames_root,
                            start_s=clip.start_s,
                            clip_duration_s=clip.duration_s,
                            fps=fps,
                            max_width=640,
                        )
                        c_copy["clip_frames"] = info
                        c_copy["demo_clip_id"] = clip.asset_id
                        scene_clip_ids.append(clip.asset_id)
                        if clip.asset_id not in used_clip_ids:
                            used_clip_ids.append(clip.asset_id)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("swiss-lab tách frame thẻ %s lỗi: %s", c_idx, exc)
                new_cards.append(c_copy)
            data["cards"] = new_cards
        timeline.append(
            {
                "id": str(sc["id"]),
                "type": str(sc["type"]),
                "start": round(cursor, 4),
                "end": round(cursor + dur, 4),
                "data": data,
                "demo_clip_ids": scene_clip_ids,
            }
        )
        cursor += dur

    total_s = cursor
    total_frames = max(1, int(math.ceil(total_s * fps)))

    product_name = str(options.get("product_name") or "").strip()
    if not product_name:
        for sc in timeline:
            if sc.get("type") == "editorial_outro":
                product_name = str((sc.get("data") or {}).get("brand") or "").strip()
                break
    header_label = f"{(product_name or 'SHOWREEL').upper()[:14]} '26"

    vocal_tag_enabled = bool(options.get("vocal_tag", False)) and voice_wav is None
    vocal_tag_text = (product_name or "Reviewlab") if vocal_tag_enabled else None

    master_wav, audio_source = _assemble_swiss_audio(
        timeline,
        total_s,
        output_dir,
        settings,
        sfx_preset=sfx_preset,
        bgm_preset=bgm_preset,
        use_elevenlabs_audio=use_el_audio,
        force_refresh_sfx=force_refresh_sfx,
        tempo_bpm=tempo_bpm,
        vocal_tag_text=vocal_tag_text,
    )
    if voice_wav is not None:
        master_wav = mix_voiceover_over_bed(
            master_wav,
            voice_wav,
            master_wav,
            total_s,
            settings,
            bed_gain_db=-11.0,
        )

    video = output_dir / "video.mp4"
    base_payload = {
        "width": width,
        "height": height,
        "palette": palette,
        "visual_style": visual_style,
        "timeline": timeline,
        "total_s": round(total_s, 4),
        "bpm": tempo_bpm,
        "header_label": header_label,
    }
    scene_jobs = [
        SceneJob(
            index=idx,
            scene_id=str(sc_item["id"]),
            stage_html=SWISS_STAGE_HTML,
            payload=base_payload,
            start_s=float(sc_item["start"]),
            end_s=float(sc_item["end"]),
            width=width,
            height=height,
            fps=fps,
            cache_namespace="swiss-lab",
        )
        for idx, sc_item in enumerate(timeline)
    ]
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
    duration = float(probe.get("format", {}).get("duration") or total_s)
    elapsed = round(time.monotonic() - started, 2)
    log.info(
        "Rendered swiss-lab (%dx%d, %.2fs, %d frames, audio=%s) in %.1fs",
        width,
        height,
        duration,
        total_frames,
        audio_source,
        elapsed,
    )
    meta: dict[str, Any] = {
        "video_path": str(video.resolve()),
        "template": "swiss-lab",
        "transition": "none",
        "caption_style": "none",
        "aspect_ratio": ratio,
        "resolution": resolution,
        "width": width,
        "height": height,
        "fps": fps,
        "duration_s": round(duration, 2),
        "include_product_demo": include_demo,
        "product_demo_clips_used": len(used_clip_ids),
        "product_demo_clip_ids": used_clip_ids,
        "scene_count": len(timeline),
        "scenes": [
            {
                "scene_id": item["id"],
                "layout": item["type"],
                "start_s": item["start"],
                "end_s": item["end"],
                "duration_s": round(float(item["end"]) - float(item["start"]), 3),
                "demo_clip_ids": item.get("demo_clip_ids") or [],
            }
            for item in timeline
        ],
        "sfx_preset": sfx_preset,
        "bgm_preset": bgm_preset,
        "palette_preset": palette_preset,
        "template_variation": {
            **variation_meta,
            "color_preset": palette_preset,
            "visual_style": visual_style,
            "scene_sequence": [str(item["type"]) for item in timeline],
        },
        "tempo": tempo_bpm,
        "audio_mode": "voiceover" if voice_wav is not None else "music_and_sfx_only",
        "audio_source": audio_source,
        "sfx_source": sfx_source,
        "tts_provider": tts_provider,
        "render_elapsed_s": elapsed,
        "scene_render_stats": {
            "total_scenes": render_stats.total_scenes,
            "cache_hits": render_stats.cache_hits,
            "rendered_scenes": render_stats.rendered_scenes,
            "workers_used": render_stats.workers_used,
        },
        "probe": probe,
        "qa": {
            "passed": duration >= 3.0 and video.is_file() and video.stat().st_size > 20_000,
            "duration_s": round(duration, 2),
            "file_size_bytes": video.stat().st_size if video.is_file() else 0,
        },
    }
    record_local_motion_history(
        history_key,
        meta["template_variation"],
        template="swiss-lab",
        store_dir=output_dir.parent,
    )
    return video, meta
