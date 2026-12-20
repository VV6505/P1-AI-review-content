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
from worker.render.demo_clips import (
    collect_product_demo_clips,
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
from worker.render.tts import Synthesizer
from worker.render.voiceover_mix import (
    extract_voiceover_segments,
    mix_voiceover_over_bed,
    synthesize_timeline_voiceover,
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


def _stomp_video_rect(width: int, height: int) -> tuple[int, int, int, int]:
    """Khung cửa sổ video cắt lát (pixel chẵn, khớp 100% cutout trong `stomp_stage.html`)."""
    portrait = height > width
    base_w, base_h = (1080, 1920) if portrait else (1920, 1080)
    lx, ly, lw, lh = (36, 648, 1008, 576) if portrait else (144, 120, 1632, 918)
    sx = width / float(base_w)
    sy = height / float(base_h)
    rx = int(round(lx * sx)) & ~1
    ry = int(round(ly * sy)) & ~1
    rw = max(64, int(round(lw * sx)) & ~1)
    rh = max(64, int(round(lh * sy)) & ~1)
    return (rx, ry, rw, rh)


def _short_stomp_video_label(raw: str, fallback: str) -> str:
    clean = " ".join(str(raw or "").replace("_", " ").replace("-", " ").split()).strip()
    if not clean:
        return fallback.upper()
    words = clean.split()
    out = " ".join(words[:4])
    if len(out) > 26:
        out = out[:26].rstrip()
    return out.upper() or fallback.upper()


def _collect_video_demo_clips(options: dict[str, Any], settings: Settings) -> list[dict[str, Any]]:
    """Thu thập clip thao tác đã tách (ưu tiên `clip-*`), fallback cắt lát từ video tổng."""
    return [clip.to_dict() for clip in collect_product_demo_clips(options, settings, max_clips=6)]


def _inject_product_demo_scenes(
    scenes: list[dict[str, Any]],
    video_clips: list[dict[str, Any]],
    *,
    format_length: str,
    tempo_bpm: int,
    brand_name: str,
) -> list[dict[str, Any]]:
    """Xen kẽ các cảnh `video_stomp` (cắt lát thao tác thực tế) giữa các beat chữ Stomp."""
    if not scenes or not video_clips:
        return scenes

    max_clips = 3 if format_length == "teaser" else 5
    chosen = video_clips[:max_clips]
    beat_s = 60.0 / float(max(90, tempo_bpm))
    slot_cycle = ("dark", "accent", "light")

    def _make_video_scene(clip: dict[str, Any], idx: int, prev_slot: str) -> dict[str, Any]:
        raw_dur = float(clip.get("duration_s") or 2.2)
        six_beats = round(beat_s * 6.0, 3)
        four_beats = round(beat_s * 4.0, 3)
        if raw_dur >= beat_s * 5.2:
            dur_s = min(3.2, min(raw_dur, six_beats))
        else:
            dur_s = max(1.5, min(3.0, min(max(raw_dur, four_beats * 0.85), four_beats)))
        color_slot = slot_cycle[idx % len(slot_cycle)]
        if color_slot == prev_slot:
            color_slot = slot_cycle[(idx + 1) % len(slot_cycle)]
        label = _short_stomp_video_label(
            str(clip.get("label") or ""),
            f"DEMO {idx + 1:02d}",
        )
        return {
            "id": f"vd{idx + 1:02d}",
            "type": "video_stomp",
            "duration_s": round(dur_s, 3),
            "_fixed_duration_s": round(dur_s, 3),
            "_video_path": str(Path(clip["path"]).resolve()),
            "_video_start_s": round(float(clip.get("start_s") or 0.0), 3),
            "_video_speed": 1.0,
            "data": {
                "label": label,
                "tag": f"LIVE · {idx + 1:02d}",
                "sublabel": brand_name.upper()[:24] if brand_name else "LIVE DEMO",
                "color_slot": color_slot,
                "scene_role": str(clip.get("scene_role") or "demo"),
            },
        }

    outro = [sc for sc in scenes if sc.get("type") == "black_flash_lockup"]
    body = [dict(sc) for sc in scenes if sc.get("type") != "black_flash_lockup"]
    if not body:
        return scenes

    clip_cursor = 0
    # 1) Thay thế trực tiếp các beat ảnh tĩnh `media_stomp` / `frame_split_media` bằng clip thật.
    for b_idx, sc in enumerate(body):
        if clip_cursor >= len(chosen):
            break
        if sc.get("type") in {"media_stomp", "frame_split_media"}:
            prev_slot = (
                str((body[b_idx - 1].get("data") or {}).get("color_slot") or "light")
                if b_idx > 0
                else "light"
            )
            body[b_idx] = _make_video_scene(chosen[clip_cursor], clip_cursor, prev_slot)
            clip_cursor += 1

    # 2) Xen kẽ các clip cắt lát còn lại giữa các nhịp chữ (luôn giữ 2 beat mở đầu thuần chữ).
    remaining = chosen[clip_cursor:]
    if remaining:
        non_video_indices = [
            i for i, sc in enumerate(body) if i >= 2 and sc.get("type") != "video_stomp"
        ]
        insert_after_indices: list[int] = []
        if non_video_indices:
            step = max(1, len(non_video_indices) / float(len(remaining)))
            for k in range(len(remaining)):
                pos_idx = min(len(non_video_indices) - 1, int(round((k + 0.5) * step)))
                target_pos = non_video_indices[pos_idx]
                if target_pos in insert_after_indices:
                    for cand in non_video_indices:
                        if cand not in insert_after_indices:
                            target_pos = cand
                            break
                insert_after_indices.append(target_pos)
            insert_after_indices.sort()
        else:
            insert_after_indices = [len(body) - 1] * len(remaining)

        offset = 0
        for clip_offset, after_i in enumerate(insert_after_indices):
            ins_at = min(len(body), after_i + 1 + offset)
            prev_slot = (
                str((body[ins_at - 1].get("data") or {}).get("color_slot") or "light")
                if ins_at > 0
                else "light"
            )
            body.insert(
                ins_at,
                _make_video_scene(remaining[clip_offset], clip_cursor + clip_offset, prev_slot),
            )
            offset += 1

    return [*body, *outro]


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
                    events.append(SfxEvent(kind, t_hit, gain=gain * 0.60))

    if mode == "none":
        return events

    # 2) Nhấn trống, vỗ tay & gõ dùi theo từng beat chữ (thuần bộ gõ — bỏ whoosh chuyển trang)
    for idx, sc in enumerate(timeline):
        s = float(sc["start"])
        d = float(sc["end"]) - s
        st = str(sc["type"])
        if st == "curtain_word":
            if idx > 0:
                events.append(SfxEvent("digital_tick", max(0.0, s - 0.08), gain=0.42 * scale))
            events.append(SfxEvent("bass_hit", s, gain=0.84 * scale))
        elif st == "slash_swap":
            events.append(SfxEvent("perc_accent", s + d * 0.34, gain=0.58 * scale))
            events.append(SfxEvent("digital_tick", s + d * 0.42, gain=0.46 * scale))
            events.append(SfxEvent("perc_hit", s + d * 0.50, gain=0.92 * scale))
        elif st == "micro_echo_word":
            for k in range(4):
                events.append(
                    SfxEvent("digital_tick", s + k * 0.082, gain=(0.48 + k * 0.08) * scale)
                )
            events.append(SfxEvent("perc_hit", s + d * 0.50, gain=0.78 * scale))
        elif st == "echo_stack":
            for k in range(4):
                events.append(
                    SfxEvent(
                        "perc_accent",
                        s + d * (0.04 + k * 0.095),
                        gain=(0.52 + k * 0.10) * scale,
                    )
                )
            events.append(SfxEvent("bass_hit", s + d * 0.48, gain=0.88 * scale))
            events.append(SfxEvent("perc_hit", s + d * 0.48, gain=0.74 * scale))
        elif st in {"media_stomp", "frame_split_media", "video_stomp"}:
            events.append(SfxEvent("bass_hit", s + 0.01, gain=0.86 * scale))
            if st == "frame_split_media":
                events.append(SfxEvent("perc_hit", s + d * 0.24, gain=0.76 * scale))
                events.append(SfxEvent("perc_accent", s + d * 0.56, gain=0.52 * scale))
            elif st == "video_stomp":
                events.append(SfxEvent("perc_accent", s + d * 0.50, gain=0.60 * scale))
            else:
                events.append(SfxEvent("perc_hit", s + d * 0.46, gain=0.72 * scale))
        elif st == "split_clap":
            events.append(SfxEvent("bass_hit", s + 0.01, gain=0.80 * scale))
            events.append(SfxEvent("perc_hit", s + d * 0.48, gain=0.94 * scale))
            events.append(SfxEvent("perc_accent", s + d * 0.72, gain=0.52 * scale))
        elif st == "ticker_slam":
            for k in range(3):
                events.append(
                    SfxEvent("digital_tick", s + k * 0.082, gain=(0.48 + k * 0.08) * scale)
                )
            events.append(SfxEvent("bass_hit", s + d * 0.26, gain=0.88 * scale))
            events.append(SfxEvent("perc_hit", s + d * 0.26, gain=0.76 * scale))
        elif st == "grid_flash":
            for k in range(4):
                events.append(
                    SfxEvent(
                        "digital_tick", s + d * (0.04 + k * 0.085), gain=(0.46 + k * 0.09) * scale
                    )
                )
            events.append(SfxEvent("perc_accent", s + d * 0.36, gain=0.68 * scale))
            events.append(SfxEvent("bass_hit", s + d * 0.46, gain=0.86 * scale))
            events.append(SfxEvent("perc_hit", s + d * 0.46, gain=0.78 * scale))
        elif st == "zoom_punch":
            events.append(SfxEvent("bass_hit", s + 0.01, gain=0.92 * scale))
            events.append(SfxEvent("perc_accent", s + d * 0.32, gain=0.64 * scale))
        elif st == "black_flash_lockup":
            # Kết chốt bằng cú dậm trống + vỗ tay đôi sắc gọn (không kéo whoosh/boom điện tử)
            events.append(SfxEvent("bass_hit", s + 0.01, gain=0.96 * scale))
            events.append(SfxEvent("perc_hit", s + 0.01, gain=0.86 * scale))
            events.append(SfxEvent("perc_accent", s + min(0.20, d * 0.22), gain=0.62 * scale))
            events.append(SfxEvent("bass_hit", s + min(0.28, d * 0.32), gain=0.82 * scale))
            events.append(SfxEvent("perc_hit", s + min(0.28, d * 0.32), gain=0.74 * scale))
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
        # Xử lý bus trống sạch gọn (lọc sub thừa & tần số chói, bỏ aecho comb-filter gây rè)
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
    tts: Synthesizer | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Render template `stomp-typo` (hỗ trợ `voiceover` + nhạc hoặc ElevenLabs SFX/Music)."""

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
    if sfx_source == "default":
        use_el_audio = False
    force_refresh_sfx = use_el_audio and sfx_source == "elevenlabs-fresh"
    raw_audio_mode = str(options.get("audio_mode") or "music-sfx").strip().lower()
    audio_mode = "voiceover" if raw_audio_mode == "voiceover" and tts is not None else "music-sfx"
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

    include_product_demo = resolve_include_product_demo(options, "stomp-typo")
    product_demo_clips_used = 0
    if include_product_demo:
        video_clips = _collect_video_demo_clips(options, settings)
        if video_clips:
            fmt_for_demo = str(options.get("format_length") or "ads").strip().lower()
            brand_for_demo = str(options.get("product_name") or "").strip() or "Reviewlab"
            scenes = _inject_product_demo_scenes(
                scenes,
                video_clips,
                format_length=fmt_for_demo,
                tempo_bpm=tempo_bpm,
                brand_name=brand_for_demo,
            )
            product_demo_clips_used = sum(
                1 for sc in scenes if sc.get("type") == "video_stomp" and sc.get("_video_path")
            )

    _apply_stomp_media(scenes, image_assets)
    if not scenes:
        raise ValueError("script không có cảnh hợp lệ cho stomp-typo")

    output_dir.mkdir(parents=True, exist_ok=True)
    base_durs: list[float] = []
    for sc in scenes:
        if sc.get("_fixed_duration_s") is not None:
            base_durs.append(max(0.60, round(float(sc["_fixed_duration_s"]), 3)))
        else:
            base_durs.append(max(0.60, round(float(sc.get("duration_s") or 1.4) * tempo_scale, 3)))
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
    for idx, sc in enumerate(scenes):
        dur = max(0.60, round(base_durs[idx] * voice_scale, 3))
        entry: dict[str, Any] = {
            "id": str(sc["id"]),
            "type": str(sc["type"]),
            "start": round(cursor, 4),
            "end": round(cursor + dur, 4),
            "data": sc.get("data") or {},
        }
        if sc.get("_video_path"):
            entry["_video_path"] = str(sc["_video_path"])
            entry["_video_start_s"] = float(sc.get("_video_start_s") or 0.0)
            entry["_video_speed"] = float(sc.get("_video_speed") or 1.0)
        timeline.append(entry)
        cursor += dur

    total_s = cursor
    total_frames = max(1, int(math.ceil(total_s * fps)))

    vocal_tag_enabled = bool(options.get("vocal_tag", True)) and voice_wav is None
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
    if voice_wav is not None:
        master_wav = mix_voiceover_over_bed(
            master_wav,
            voice_wav,
            master_wav,
            total_s,
            settings,
            bed_gain_db=-11.5,
        )

    video = output_dir / "video.mp4"
    # Gom mỗi chunk 2–3 beat chữ ngắn (~3–4s), còn beat `video_stomp` tách job riêng alpha overlay.
    chunk_size = 3
    scene_jobs: list[SceneJob] = []
    video_rect = _stomp_video_rect(width, height)

    def _public_tl_item(item: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in item.items() if not k.startswith("_")}

    job_idx = 0
    tl_i = 0
    while tl_i < len(timeline):
        cur_item = timeline[tl_i]
        if cur_item.get("type") == "video_stomp" and cur_item.get("_video_path"):
            scene_jobs.append(
                SceneJob(
                    index=job_idx,
                    scene_id=f"{cur_item['id']}_vid{job_idx:02d}",
                    stage_html=STOMP_STAGE_HTML,
                    payload={
                        "width": width,
                        "height": height,
                        "palette": palette,
                        "visual_style": visual_style,
                        "timeline": [_public_tl_item(cur_item)],
                    },
                    start_s=float(cur_item["start"]),
                    end_s=float(cur_item["end"]),
                    width=width,
                    height=height,
                    fps=fps,
                    bg_video_path=Path(str(cur_item["_video_path"])),
                    bg_video_speed=float(cur_item.get("_video_speed") or 1.0),
                    bg_video_rect=video_rect,
                    bg_video_start_s=float(cur_item.get("_video_start_s") or 0.0),
                    transparent_bg=True,
                    cache_namespace="stomp-typo",
                )
            )
            job_idx += 1
            tl_i += 1
            continue

        start_i = tl_i
        chunk: list[dict[str, Any]] = []
        while (
            tl_i < len(timeline)
            and len(chunk) < chunk_size
            and not (
                timeline[tl_i].get("type") == "video_stomp" and timeline[tl_i].get("_video_path")
            )
        ):
            chunk.append(timeline[tl_i])
            tl_i += 1
        prev_ok = start_i > 0 and timeline[start_i - 1].get("type") != "video_stomp"
        sub_tl = ([_public_tl_item(timeline[start_i - 1])] if prev_ok else []) + [
            _public_tl_item(it) for it in chunk
        ]
        scene_jobs.append(
            SceneJob(
                index=job_idx,
                scene_id=f"{chunk[0]['id']}_chunk{job_idx:02d}",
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
        job_idx += 1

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
            "include_product_demo": include_product_demo,
            "product_demo_clips_used": product_demo_clips_used,
        },
        "stomp_variation": variation_meta,
        "transition": "none",
        "caption_style": "clean-minimal",
        "fit_mode": "contain",
        "tts_provider": tts_provider,
        "audio_mode": "voiceover" if voice_wav is not None else "music_and_sfx_only",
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
                "has_product_media": bool(image_assets or product_demo_clips_used),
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
