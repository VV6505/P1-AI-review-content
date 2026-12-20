"""Renderer `modular-composer`: Modular / Scene-based Rendering + Alpha Compositing + TTS Lock.

Đặc điểm chính:
- Mỗi phân cảnh dùng 1 `template_id` từ Kho 14 Scene (`scene_registry.py`) chạy trên
  `modular_shell.html` với Dynamic Brand Theme (`--accent-color` trích từ web thật).
- Hỗ trợ 2 chế độ âm thanh:
  1. `voiceover` (mặc định): tổng hợp TTS 1 mạch qua `synthesize_continuous` → khóa thời lượng
     từng scene đúng theo `WordTiming` → ghép track giọng đọc liền mạch + BGM auto-duck ở bước cuối.
  2. `music-sfx`: khóa thời lượng từng scene theo lưới 120 BPM + BGM + SFX.
- Cảnh `clip_hero_overlay` / `clip_demo_overlay` tự động dùng `omitBackground: true` overlay lên
  clip `.webm` quay màn hình thật (với `setpts=PTS-STARTPTS`), fallback mượt sang ảnh chụp nếu
  sản phẩm không có clip video.
- Hỗ trợ `scene_overrides` kết hợp Scene Cache SHA-256: sửa nội dung 1 cảnh chỉ chạy lại worker
  cho đúng `scene_id` đó rồi `concat` lại.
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
from worker.render.composer_script_gen import (
    _compact_pkb,
    _sanitize_scene_data,
    build_fallback_composer_scenes,
)
from worker.render.demo_clips import (
    DemoClip,
    collect_product_demo_clips,
    compute_clip_playback_speed,
    match_demo_clips_semantic,
    resolve_include_product_demo,
    scale_virtual_rect,
)
from worker.render.design import extract_brand_colors
from worker.render.scene_registry import (
    SCENE_CATALOG,
    load_local_composer_history,
    pick_non_repeating_scenes,
    record_local_composer_history,
    resolve_composer_theme,
)
from worker.render.scene_renderer import (
    DEFAULT_XFADE_DURATION_S,
    SceneJob,
    compute_safe_xfade,
    render_scenes_parallel,
    resolve_xfade_name,
    stitch_scenes_and_mix_audio,
)
from worker.render.sfx import (
    SfxEvent,
    bgm_base_volume_db,
    build_sfx_track,
    normalize_bgm_preset,
    normalize_sfx_preset,
    resolve_bgm_path,
)
from worker.render.tts import ContinuousAudio, FallbackTts, Synthesizer, TtsError
from worker.settings import Settings

log = logging.getLogger("worker.render.modular_composer")

MODULAR_SHELL_HTML = Path(__file__).resolve().parent / "assets" / "modular_shell.html"
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_VIDEO_EXTS = {".webm", ".mp4", ".mov", ".mkv"}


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


def _collect_media_assets(
    options: dict[str, Any], settings: Settings
) -> tuple[list[Path], list[Path]]:
    raw_assets = options.get("asset_paths")
    if not isinstance(raw_assets, dict):
        return [], []
    asset_root = Path(settings.page_store_dir).resolve()
    images: list[Path] = []
    videos: list[Path] = []
    seen: set[str] = set()
    for raw_path in raw_assets.values():
        path = resolve_page_asset_path(raw_path, asset_root)
        if path is None or str(path) in seen:
            continue
        seen.add(str(path))
        ext = path.suffix.lower()
        if ext in _IMAGE_EXTS:
            images.append(path)
        elif ext in _VIDEO_EXTS:
            videos.append(path)
    return images, videos


def _composer_window_rects(
    template_id: str, width: int, height: int
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]] | None:
    """Trả về `(virtual_rect, target_rect)` pixel chẵn khớp cutout `modular_shell.html`."""
    portrait = height >= width
    virtual_w, virtual_h = (1080, 1920) if portrait else (1920, 1080)
    if template_id == "ui_showcase":
        vrect = (60, 636, 960, 540) if portrait else (368, 362, 1184, 666)
    elif template_id == "split_reveal":
        vrect = (60, 820, 960, 540) if portrait else (832, 180, 1024, 576)
    else:
        return None
    trect = scale_virtual_rect(
        vrect,
        virtual_w=virtual_w,
        virtual_h=virtual_h,
        target_w=width,
        target_h=height,
    )
    return vrect, trect


def _synthesize_scene_voice_track(
    scenes: list[dict[str, Any]],
    tts: Synthesizer,
    audio_dir: Path,
    settings: Settings,
) -> tuple[Path | None, list[float], str]:
    """Đọc liền 1 mạch toàn bộ lời thoại để giữ ngữ điệu tự nhiên và lấy duration từng scene."""
    audio_dir.mkdir(parents=True, exist_ok=True)
    items = [
        (
            str(sc["scene_id"]),
            str(sc.get("narration") or "").strip()
            or str((sc.get("data") or {}).get("headline") or "Giới thiệu sản phẩm"),
        )
        for sc in scenes
    ]
    continuous: ContinuousAudio | None = None
    if isinstance(tts, FallbackTts):
        try:
            continuous = tts.synthesize_continuous(items, audio_dir)
        except TtsError as exc:
            log.warning("modular-composer continuous TTS fallback: %s", exc)
    else:
        synth_cont = getattr(tts, "synthesize_continuous", None)
        if callable(synth_cont):
            try:
                raw_cont = synth_cont(items, audio_dir)
                if isinstance(raw_cont, ContinuousAudio):
                    continuous = raw_cont
            except TtsError as exc:
                log.warning("modular-composer continuous TTS lỗi: %s", exc)

    if continuous is not None:
        durations: list[float] = []
        for idx, (sid, _txt) in enumerate(items):
            spec = SCENE_CATALOG.get(str(scenes[idx]["template_id"]))
            min_d = 1.8 if spec is None else max(1.8, spec.default_duration_s * 0.55)
            span = continuous.segments.get(sid)
            if span is not None:
                dur = max(min_d, round(float(span[1]) - float(span[0]), 3))
            else:
                dur = float(scenes[idx].get("duration_s") or 3.2)
            durations.append(dur)
        return continuous.audio_path, durations, continuous.provider

    # Fallback từng đoạn riêng rồi nối thành 1 file voice.wav chuẩn 48kHz
    seg_wavs: list[Path] = []
    durations = []
    provider = str(getattr(tts, "provider", settings.tts_provider) or settings.tts_provider)
    for sid, txt in items:
        wav_path, dur_s = tts.synthesize(sid, txt, audio_dir)
        seg_wavs.append(wav_path)
        durations.append(max(1.8, round(float(dur_s), 3)))

    merged_wav = audio_dir / "composer_voice.wav"
    listing = audio_dir / "voice.ffconcat"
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
            "48000",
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


def _assemble_composer_audio(
    *,
    timeline: list[dict[str, Any]],
    total_s: float,
    voice_wav: Path | None,
    output_dir: Path,
    settings: Settings,
    bgm_preset: str,
    sfx_preset: str,
) -> Path:
    """Trộn Voiceover liền mạch + BGM auto-duck + SFX chuyển cảnh ở 48000Hz."""
    master_wav = output_dir / "master_audio.wav"
    bgm_path = resolve_bgm_path(bgm_preset)

    sfx_events: list[SfxEvent] = []
    for idx, sc in enumerate(timeline):
        if idx > 0:
            sfx_events.append(SfxEvent(time_s=float(sc["start"]), kind="whoosh", gain=0.42))
    sfx_wav = output_dir / "composer_sfx.wav"
    has_sfx = False
    if sfx_preset != "none" and sfx_events:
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
            "anullsrc=r=48000:cl=stereo",
            "-ar",
            "48000",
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
                f"[{v_i}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"apad=whole_dur={total_s:.3f},atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS,"
                f"asplit=2[v_clean][v_sc]"
            )
        else:
            parts.append(
                f"[{v_i}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"apad=whole_dur={total_s:.3f},atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS[v_clean]"
            )
        mix_labels.append("[v_clean]")

    if has_bgm:
        b_i = idx_map["bgm"]
        bgm_db = bgm_base_volume_db(bgm_preset) if has_voice else -8.0
        fade_out_st = max(0.0, total_s - 0.8)
        if has_voice:
            # Đặt mức nền cao hơn +4dB để khoảng nghỉ/outro nhạc nổi nhẹ tự nhiên
            # rồi sidechaincompress kéo xuống đúng mức mục tiêu khi có giọng đọc.
            parts.append(
                f"[{b_i}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS,"
                f"volume={bgm_db + 4.0:.1f}dB,afade=t=in:st=0:d=0.35,"
                f"afade=t=out:st={fade_out_st:.3f}:d=0.8[bgm_lvl]"
            )
            parts.append(
                "[bgm_lvl][v_sc]sidechaincompress="
                "threshold=0.02:ratio=4.5:attack=35:release=320:makeup=1[bgm_clean]"
            )
        else:
            parts.append(
                f"[{b_i}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS,"
                f"volume={bgm_db:.1f}dB,afade=t=in:st=0:d=0.35,"
                f"afade=t=out:st={fade_out_st:.3f}:d=0.8[bgm_clean]"
            )
        mix_labels.append("[bgm_clean]")

    if "sfx" in idx_map:
        s_i = idx_map["sfx"]
        parts.append(
            f"[{s_i}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS,volume=-6dB[sfx_clean]"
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
        "48000",
        "-ac",
        "2",
        str(master_wav),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=180)
    return master_wav


def _parse_custom_composer_script(raw: Any) -> dict[str, Any] | None:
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
        tid = str(sc.get("template_id") or sc.get("type") or "").strip()
        if tid not in SCENE_CATALOG:
            continue
        cleaned.append(
            {
                "scene_id": str(sc.get("scene_id") or sc.get("id") or f"c{idx:02d}_{tid}"),
                "template_id": tid,
                "duration_s": float(sc.get("duration_s") or SCENE_CATALOG[tid].default_duration_s),
                "narration": str(sc.get("narration") or "").strip(),
                "data": dict(sc.get("data") or {}),
            }
        )
    if not cleaned:
        return None
    return {
        "theme": dict(raw.get("theme") or {}) if isinstance(raw.get("theme"), dict) else {},
        "motion_profile": str(raw.get("motion_profile") or "snappy"),
        "variation": (
            dict(raw.get("variation") or {}) if isinstance(raw.get("variation"), dict) else {}
        ),
        "scenes": cleaned,
    }


def render_modular_composer(
    script: dict[str, Any],
    options: dict[str, Any],
    output_dir: Path,
    settings: Settings,
    tts: Synthesizer,
) -> tuple[Path, dict[str, Any]]:
    """Render video `modular-composer` song song theo scene + Alpha Overlay + Scene Cache."""
    started = time.monotonic()
    ratio = str(options.get("aspect_ratio") or "9:16")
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
    audio_mode = str(options.get("audio_mode") or "voiceover").strip().lower()
    if audio_mode not in {"voiceover", "music-sfx"}:
        audio_mode = "voiceover"
    bgm_preset = normalize_bgm_preset(options.get("bgm_preset"), default="upbeat-social")
    sfx_preset = normalize_sfx_preset(options.get("sfx_preset"), default="ui-minimal")
    transition = str(options.get("transition") or "none").strip().lower()
    format_length = str(options.get("format_length") or "standard").strip().lower()

    include_product_demo = resolve_include_product_demo(options, "modular-composer")
    image_assets, _legacy_videos = _collect_media_assets(options, settings)
    demo_clips: list[DemoClip] = (
        collect_product_demo_clips(options, settings, max_clips=6) if include_product_demo else []
    )
    website_url = str(options.get("website_url") or "").strip()
    product_name = str(options.get("product_name") or "").strip() or "Sản phẩm"
    host = (urlparse(website_url).hostname or product_name.lower()).replace("www.", "")

    brand_accent = str(options.get("brand_accent") or options.get("accent_color") or "").strip()
    if not brand_accent and image_assets:
        brand_accent = str(extract_brand_colors(image_assets).get("primary_accent") or "#16A85C")

    history_key = (
        str(options.get("product_id") or website_url or product_name or "default").strip().lower()
    )
    custom = _parse_custom_composer_script(options.get("composer_script"))

    if custom is not None:
        scenes = custom["scenes"]
        theme = {
            **resolve_composer_theme(brand_accent),
            **custom["theme"],
        }
        motion_profile = custom["motion_profile"]
        variation_meta = custom["variation"] or {
            "template": "modular-composer",
            "scene_sequence": [s["template_id"] for s in scenes],
            "theme_mode": theme.get("mode", "brand-light"),
            "texture": theme.get("texture", "grid"),
            "motion_profile": motion_profile,
        }
    else:
        db_hist = (
            list(options.get("recent_template_history") or [])
            if isinstance(options.get("recent_template_history"), list)
            else []
        )
        local_hist = load_local_composer_history(history_key, store_dir=output_dir.parent)
        plan = pick_non_repeating_scenes(
            format_length=format_length,
            variation_seed=max(1, int(options.get("variation_seed") or 1)),
            has_video_clip=bool(demo_clips),
            has_images=bool(image_assets),
            recent_history=[*db_hist, *local_hist],
        )
        theme = resolve_composer_theme(
            brand_accent,
            theme_mode=plan.theme_mode,
            texture=plan.texture,
        )
        motion_profile = plan.motion_profile
        variation_meta = plan.to_dict()
        raw_pkb = options.get("pkb")
        pkb: dict[str, Any] = raw_pkb if isinstance(raw_pkb, dict) else {}
        compact = _compact_pkb(pkb)
        if not compact.get("name"):
            compact["name"] = product_name
        scenes = build_fallback_composer_scenes(
            compact,
            plan,
            product_name=product_name,
            host=host,
            aspect_ratio=ratio,
        )
        # Nếu script P1 có lời đọc thật theo cảnh, tận dụng làm narration cho các cảnh
        raw_p1_scenes = script.get("scenes")
        p1_scenes: list[Any] = raw_p1_scenes if isinstance(raw_p1_scenes, list) else []
        for idx, sc in enumerate(scenes):
            if idx < len(p1_scenes) and isinstance(p1_scenes[idx], dict):
                segs = p1_scenes[idx].get("narration_segments") or []
                spoken = " ".join(
                    str(s.get("text") or "").strip()
                    for s in segs
                    if isinstance(s, dict) and str(s.get("text") or "").strip()
                ).strip()
                if spoken:
                    sc["narration"] = spoken
                p1_headline = str(p1_scenes[idx].get("headline") or "").strip()
                if p1_headline and isinstance(sc.get("data"), dict):
                    sc["data"]["headline"] = p1_headline
                p1_claims = p1_scenes[idx].get("claims") or []
                first_claim = next(
                    (
                        str(c.get("text") or "").strip()
                        for c in p1_claims
                        if isinstance(c, dict) and str(c.get("text") or "").strip()
                    ),
                    "",
                )
                if first_claim and isinstance(sc.get("data"), dict) and "subtitle" in sc["data"]:
                    sc["data"]["subtitle"] = first_claim

    # Áp dụng scene_overrides (sửa lẻ 1 scene vẫn giữ cache các scene khác)
    overrides = options.get("scene_overrides")
    if isinstance(overrides, dict):
        for sc in scenes:
            ov = overrides.get(sc["scene_id"])
            if isinstance(ov, dict):
                if ov.get("template_id") in SCENE_CATALOG:
                    sc["template_id"] = str(ov["template_id"])
                if isinstance(ov.get("narration"), str) and ov["narration"].strip():
                    sc["narration"] = ov["narration"].strip()
                if isinstance(ov.get("data"), dict):
                    merged_data = {**sc.get("data", {}), **ov["data"]}
                    sc["data"] = _sanitize_scene_data(
                        sc["template_id"],
                        merged_data,
                        aspect_ratio=ratio,
                        product_name=product_name,
                        host=host,
                    )

    # Gán ảnh chụp màn hình & clip thao tác khớp ngữ nghĩa lời thoại cho các cảnh hỗ trợ video
    img_idx = 0
    slots_payload: list[dict[str, Any]] = []
    for sc in scenes:
        spec = SCENE_CATALOG[sc["template_id"]]
        raw_data = sc.get("data")
        data: dict[str, Any] = raw_data if isinstance(raw_data, dict) else {}
        if not demo_clips or not (spec.supports_bg_video or spec.supports_window_video):
            slots_payload.append({"role": spec.slot, "allow_video": False})
        else:
            sc_text = " ".join(
                str(p).strip()
                for p in (
                    data.get("headline") or "",
                    data.get("subtitle") or "",
                    sc.get("narration") or "",
                )
                if str(p).strip()
            )
            slots_payload.append(
                {
                    "role": "hook" if spec.slot == "hook" else "demo",
                    "text": sc_text,
                    "allow_video": True,
                }
            )
    assigned_clips = (
        match_demo_clips_semantic(slots_payload, demo_clips) if demo_clips else [None] * len(scenes)
    )

    bg_video_specs: list[tuple[DemoClip | None, tuple[int, int, int, int] | None]] = []
    for sc, clip in zip(scenes, assigned_clips, strict=True):
        spec = SCENE_CATALOG[sc["template_id"]]
        data = sc.setdefault("data", {})
        if spec.needs_image and image_assets and not data.get("image_url"):
            data["image_url"] = image_assets[img_idx % len(image_assets)].resolve().as_uri()
            img_idx += 1
        if clip is not None and spec.supports_bg_video:
            data.pop("video_cutout_rect", None)
            data.setdefault("clip_label", clip.label)
            bg_video_specs.append((clip, None))
        elif clip is not None and spec.supports_window_video:
            rects = _composer_window_rects(sc["template_id"], width, height)
            if rects is not None:
                vrect, trect = rects
                data["video_cutout_rect"] = list(vrect)
                data["clip_label"] = clip.label
                data.setdefault("domain", host)
                bg_video_specs.append((clip, trect))
            else:
                bg_video_specs.append((None, None))
        else:
            data.pop("video_cutout_rect", None)
            bg_video_specs.append((None, None))

    output_dir.mkdir(parents=True, exist_ok=True)
    voice_wav: Path | None = None
    tts_provider = "none"
    if audio_mode == "voiceover":
        voice_wav, durations, tts_provider = _synthesize_scene_voice_track(
            scenes, tts, output_dir / "audio", settings
        )
    else:
        # Khóa thời lượng theo lưới 120 BPM (bội số 0.5s)
        durations = [
            max(2.0, round(float(sc.get("duration_s") or 3.0) * 2.0) / 2.0) for sc in scenes
        ]

    timeline: list[dict[str, Any]] = []
    cursor = 0.0
    for sc, dur in zip(scenes, durations, strict=True):
        timeline.append(
            {
                "id": sc["scene_id"],
                "template_id": sc["template_id"],
                "start": round(cursor, 4),
                "end": round(cursor + dur, 4),
                "data": sc["data"],
            }
        )
        cursor += dur
    total_s = cursor

    master_wav = _assemble_composer_audio(
        timeline=timeline,
        total_s=total_s,
        voice_wav=voice_wav,
        output_dir=output_dir,
        settings=settings,
        bgm_preset=bgm_preset,
        sfx_preset=sfx_preset,
    )

    use_xfade = bool(resolve_xfade_name(transition)) and len(timeline) > 1
    xfade_pad_s = compute_safe_xfade(durations, DEFAULT_XFADE_DURATION_S) if use_xfade else 0.0

    scene_jobs: list[SceneJob] = []
    last_idx = len(timeline) - 1
    for idx, (sc_item, (clip, v_rect)) in enumerate(zip(timeline, bg_video_specs, strict=True)):
        # Mốc cục bộ [0, dur] giúp hit cache ngay cả khi đổi thứ tự hoặc độ dài cảnh trước.
        # Khi bật xfade, bù thêm `xfade_pad_s` vào đuôi các cảnh trước để sau khi FFmpeg chồng
        # cảnh tổng độ dài video khớp tuyệt đối với track audio/SFX và không cắt cụt giọng đọc.
        dur_s = round(float(sc_item["end"]) - float(sc_item["start"]), 4)
        render_dur_s = round(dur_s + (xfade_pad_s if idx < last_idx else 0.0), 4)
        local_scene = {
            **sc_item,
            "start": 0.0,
            "end": render_dur_s,
        }
        clip_speed = (
            compute_clip_playback_speed(clip.duration_s, render_dur_s) if clip is not None else 1.0
        )
        scene_jobs.append(
            SceneJob(
                index=idx,
                scene_id=str(sc_item["id"]),
                stage_html=MODULAR_SHELL_HTML,
                payload={
                    "width": width,
                    "height": height,
                    "theme": theme,
                    "motion_profile": motion_profile,
                    "scene": local_scene,
                    "timeline": [local_scene],
                },
                start_s=0.0,
                end_s=render_dur_s,
                width=width,
                height=height,
                fps=fps,
                bg_video_path=clip.path if clip is not None else None,
                bg_video_speed=clip_speed,
                bg_video_rect=v_rect,
                bg_video_start_s=clip.start_s if clip is not None else 0.0,
                bg_video_fit="contain",
                bg_video_pad_color=theme.get("surface", theme.get("bg", "#090b0f")),
                bg_video_loop=False,
                transparent_bg=clip is not None,
                cache_namespace="modular-composer",
                extra_asset_paths=(
                    MODULAR_SHELL_HTML.with_name("creative_scenes.js"),
                    *(p for p in image_assets if p.resolve().as_uri() in sc_item["data"].values()),
                ),
            )
        )

    video = output_dir / "video.mp4"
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
        transition=transition,
        xfade_duration_s=xfade_pad_s if use_xfade else DEFAULT_XFADE_DURATION_S,
        fps=fps,
    )

    probe = _probe_video(settings, video)
    streams = probe.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), {})
    actual = float(probe.get("format", {}).get("duration") or total_s)
    technical = (
        v_stream.get("codec_name") == "h264"
        and a_stream.get("codec_name") == "aac"
        and v_stream.get("width") == width
        and v_stream.get("height") == height
        and actual >= 3.0
    )

    manifest: dict[str, Any] = {
        "video_path": str(video.resolve()),
        "duration_s": round(actual, 3),
        "ratio": ratio,
        "resolution": f"{width}x{height}",
        "template": "modular-composer",
        "palette": {
            "bg_color": theme["bg"],
            "accent_color": theme["accent_color"],
            "card_color": theme["surface"],
        },
        "transition": transition,
        "caption_style": "clean-minimal",
        "fit_mode": "contain",
        "tts_provider": tts_provider,
        "audio_mode": audio_mode,
        "bgm_preset": bgm_preset,
        "sfx_preset": sfx_preset,
        "template_variation": {
            **variation_meta,
            "scene_sequence": [str(item["template_id"]) for item in timeline],
        },
        "scene_render_stats": {
            "total_scenes": render_stats.total_scenes,
            "cache_hits": render_stats.cache_hits,
            "rendered_scenes": render_stats.rendered_scenes,
            "workers_used": render_stats.workers_used,
        },
        "render_seconds": round(time.monotonic() - started, 3),
        "include_product_demo": include_product_demo,
        "product_demo_clips_used": sum(1 for clip, _ in bg_video_specs if clip is not None),
        "product_demo_clip_ids": [clip.asset_id for clip, _ in bg_video_specs if clip is not None],
        "scenes": [
            {
                "scene_id": item["id"],
                "template_id": item["template_id"],
                "duration_s": round(float(item["end"]) - float(item["start"]), 3),
                "start_s": item["start"],
                "end_s": item["end"],
                "has_bg_video": bg_video_specs[i][0] is not None,
                "demo_clip_id": (
                    clip_i.asset_id if (clip_i := bg_video_specs[i][0]) is not None else None
                ),
            }
            for i, item in enumerate(timeline)
        ],
        "qa": {
            "technical_passed": technical,
            "product_media_present": bool(image_assets or demo_clips),
            "include_product_demo": include_product_demo,
            "product_demo_clips_used": sum(1 for clip, _ in bg_video_specs if clip is not None),
            "passed": technical,
            "warnings": [],
        },
        "probe": probe,
    }
    (output_dir / "result_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    record_local_composer_history(
        history_key,
        manifest["template_variation"],
        store_dir=output_dir.parent,
    )
    log.info(
        "Rendered modular-composer (%dx%d, %.2fs, scenes=%d, cache_hits=%d) in %.1fs",
        width,
        height,
        actual,
        render_stats.total_scenes,
        render_stats.cache_hits,
        manifest["render_seconds"],
    )
    return video, manifest
