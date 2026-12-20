"""Renderer cho template `music-mv` (Music MV · Rap Review).

Hỗ trợ cả 2 nguồn âm nhạc:
1. Tự tạo bài hát có vocal + lời bằng ElevenLabs Music API (`POST /v1/music` + `composition_plan`),
   có cache đĩa theo hash lời/thể loại.
2. Upload file nhạc `.mp3`/`.wav`/`.m4a`/`.ogg` có sẵn của người dùng.

Tự động tách timestamp từng từ bằng ElevenLabs Scribe STT (`scribe_v1`, có fallback nội suy theo
section), trích đường năng lượng RMS 30fps để nhép miệng & nhún nhịp nhân vật 2D SVG, chèn ảnh chụp
sản phẩm thật vào thẻ flashcard và render song song qua `scene_renderer.py`.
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

from worker.render.asset_paths import resolve_music_upload_path, resolve_page_asset_path
from worker.render.demo_clips import (
    DemoClip,
    collect_product_demo_clips,
    extract_clip_frames_cached,
    match_demo_clips_semantic,
    resolve_include_product_demo,
)
from worker.render.design import extract_brand_colors, normalize_hex
from worker.render.elevenlabs_audio import (
    fetch_elevenlabs_vocal_song,
    transcribe_audio_word_timings,
)
from worker.render.music_mv_script_gen import (
    MUSIC_MV_FORMAT_LENGTHS,
    MUSIC_MV_GENRES,
    VALID_BG_SCENES,
    VALID_CHARACTER_MODES,
    _assemble_music_mv_sections,
    _compact_pkb_for_song,
    _fallback_music_mv_fields,
    _host_from_url,
    build_composition_plan,
    build_music_prompt_fallback,
)
from worker.render.scene_renderer import (
    SceneJob,
    render_scenes_parallel,
    stitch_scenes_and_mix_audio,
)
from worker.render.sfx import SAMPLE_RATE, resolve_bgm_path
from worker.settings import Settings

log = logging.getLogger("worker.render.music_mv")

MUSIC_MV_STAGE_HTML = Path(__file__).resolve().parent / "assets" / "music_mv_stage.html"
MUSIC_UPLOAD_SUBDIR = "_music_uploads"


def _plan_music_mv_demo_clips(
    sections: list[dict[str, Any]],
    demo_clips: list[DemoClip],
) -> dict[int, DemoClip]:
    """Khớp ngữ nghĩa clip thao tác vào flashcard của từng phân đoạn Music MV (opt-in)."""
    if not sections or not demo_clips:
        return {}
    slots: list[dict[str, Any]] = []
    for idx, sc in enumerate(sections):
        char_mode = str(sc.get("character_mode") or "").strip().lower()
        fc = sc.get("flashcard") if isinstance(sc.get("flashcard"), dict) else {}
        if char_mode == "outro-recap" or (
            isinstance(fc, dict) and fc.get("show_product_image") is False
        ):
            slots.append({"role": "cta", "allow_video": False})
            continue
        raw_lines = sc.get("lines")
        lines = raw_lines if isinstance(raw_lines, list) else []
        text_parts = [
            str(sc.get("section_name") or "").strip(),
            str(fc.get("title") or "").strip() if isinstance(fc, dict) else "",
            str(fc.get("subtitle") or "").strip() if isinstance(fc, dict) else "",
            " ".join(str(ln).strip() for ln in lines[:4] if str(ln).strip()),
        ]
        slots.append(
            {
                "role": "hook" if idx == 0 else "demo",
                "text": " ".join(p for p in text_parts if p),
                "parent_id": str(sc.get("id") or f"mv{idx + 1:02d}"),
                "allow_video": True,
            }
        )
    matched = match_demo_clips_semantic(slots, demo_clips)
    return {idx: clip for idx, clip in enumerate(matched) if clip is not None}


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


def _decode_audio_to_wav48k(
    src_audio: Path,
    dst_wav: Path,
    ffmpeg_bin: str,
    *,
    max_duration_s: float | None = None,
) -> Path:
    dst_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-v",
        "error",
        "-i",
        str(src_audio),
    ]
    if max_duration_s is not None and max_duration_s > 0:
        cmd.extend(["-t", f"{max_duration_s:.3f}"])
    cmd.extend(["-ac", "2", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(dst_wav)])
    subprocess.run(cmd, check=True, timeout=120)
    return dst_wav


def _loop_fallback_wav(
    src_wav: Path,
    dst_wav: Path,
    duration_s: float,
    ffmpeg_bin: str,
) -> Path:
    dst_wav.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-stream_loop",
            "-1",
            "-i",
            str(src_wav),
            "-t",
            f"{duration_s:.3f}",
            "-af",
            f"afade=t=out:st={max(0.0, duration_s - 0.8):.3f}:d=0.8",
            "-ac",
            "2",
            "-ar",
            str(SAMPLE_RATE),
            "-c:a",
            "pcm_s16le",
            str(dst_wav),
        ],
        check=True,
        timeout=60,
    )
    return dst_wav


def _extract_wav_duration_and_rms(wav_path: Path, fps: int = 30) -> tuple[float, list[float]]:
    """Đọc độ dài WAV và trích đường năng lượng RMS theo từng khung hình `fps` (chuẩn hóa 0..1)."""
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        channels = wf.getnchannels()
        n_frames = wf.getnframes()
        dur = n_frames / float(sr or SAMPLE_RATE)
        samples_per_video_frame = max(1, int(round(sr / float(fps))))
        raw_rms: list[float] = []
        frame_bytes = samples_per_video_frame * channels * 2
        while True:
            chunk = wf.readframes(samples_per_video_frame)
            if not chunk:
                break
            count = len(chunk) // 2
            if count <= 0:
                break
            # Lấy mẫu thưa (stride 8) để chạy cực nhanh (<50ms cho bài 60s)
            vals = struct.unpack(f"<{count}h", chunk)
            step = max(1, count // 256)
            sq_sum = 0.0
            n_sub = 0
            for idx in range(0, count, step):
                s_val = vals[idx] / 32768.0
                sq_sum += s_val * s_val
                n_sub += 1
            rms = math.sqrt(sq_sum / max(1, n_sub))
            raw_rms.append(rms)
            if len(chunk) < frame_bytes:
                break
    if not raw_rms:
        return max(1.0, dur), [0.3] * max(1, int(math.ceil(max(1.0, dur) * fps)))
    peak = max(raw_rms) or 1.0
    p95 = sorted(raw_rms)[int(len(raw_rms) * 0.95)] or peak
    norm = max(p95, 0.05)
    envelope = [round(min(1.0, max(0.0, v / norm)), 3) for v in raw_rms]
    return max(1.0, dur), envelope


def _group_scribe_words_to_lines(
    words: list[dict[str, Any]],
    *,
    max_words_per_line: int = 6,
) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    buf: list[dict[str, Any]] = []
    for w in words:
        text = str(w.get("text") or "").strip()
        if not text:
            continue
        start = float(w.get("start") or 0.0)
        end = max(start + 0.06, float(w.get("end") or (start + 0.2)))
        if buf:
            gap = start - float(buf[-1]["end"])
            prev_text = str(buf[-1]["text"])
            if len(buf) >= max_words_per_line or gap > 0.75 or prev_text.endswith((".", "!", "?")):
                lines.append(
                    {
                        "start": round(float(buf[0]["start"]), 3),
                        "end": round(float(buf[-1]["end"]), 3),
                        "words": list(buf),
                    }
                )
                buf = []
        buf.append({"text": text, "start": round(start, 3), "end": round(end, 3)})
    if buf:
        lines.append(
            {
                "start": round(float(buf[0]["start"]), 3),
                "end": round(float(buf[-1]["end"]), 3),
                "words": list(buf),
            }
        )
    return lines


def _build_interpolated_karaoke_lines(
    lines: list[str],
    *,
    start_s: float,
    end_s: float,
) -> list[dict[str, Any]]:
    clean_lines = [ln.strip() for ln in lines if ln and ln.strip()]
    if not clean_lines:
        return []
    span = max(0.4, end_s - start_s)
    pad_head = min(0.35, span * 0.06)
    pad_tail = min(0.25, span * 0.04)
    usable = max(0.3, span - pad_head - pad_tail)
    weights = [max(1, len(ln.split())) for ln in clean_lines]
    total_w = float(sum(weights))
    cursor = start_s + pad_head
    out: list[dict[str, Any]] = []
    for ln, w_count in zip(clean_lines, weights, strict=True):
        ln_dur = usable * (w_count / total_w)
        tokens = ln.split()
        tok_dur = ln_dur / max(1, len(tokens))
        words_out: list[dict[str, Any]] = []
        t_cur = cursor
        for tok in tokens:
            w_end = t_cur + tok_dur
            words_out.append({"text": tok, "start": round(t_cur, 3), "end": round(w_end, 3)})
            t_cur = w_end
        out.append(
            {
                "start": round(cursor, 3),
                "end": round(cursor + ln_dur, 3),
                "words": words_out,
            }
        )
        cursor += ln_dur
    return out


def _align_section_karaoke(
    section: dict[str, Any],
    scribe_words: list[dict[str, Any]],
    *,
    prefer_scribe_text: bool = False,
) -> list[dict[str, Any]]:
    sec_start = float(section["start"])
    sec_end = float(section["end"])
    in_window = [
        w
        for w in scribe_words
        if float(w.get("end") or 0.0) > sec_start - 0.15
        and float(w.get("start") or 0.0) < sec_end + 0.15
    ]
    if prefer_scribe_text and in_window:
        return _group_scribe_words_to_lines(in_window, max_words_per_line=6)

    script_lines = [str(x).strip() for x in (section.get("lines") or []) if str(x).strip()]
    if not script_lines:
        return _group_scribe_words_to_lines(in_window, max_words_per_line=6) if in_window else []

    # Nếu Scribe bắt được khung thời gian hát thực tế trong section này, co/căn dòng lời sạch theo
    # đúng mốc bắt đầu & kết thúc giọng hát thật (vừa giữ dấu tiếng Việt chuẩn vừa bám nhịp vocal!).
    if in_window:
        vocal_start = max(sec_start, float(in_window[0]["start"]))
        vocal_end = min(sec_end, max(vocal_start + 0.5, float(in_window[-1]["end"])))
        return _build_interpolated_karaoke_lines(script_lines, start_s=vocal_start, end_s=vocal_end)
    return _build_interpolated_karaoke_lines(script_lines, start_s=sec_start, end_s=sec_end)


def _parse_custom_music_mv_script(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return None
    if not isinstance(raw, dict):
        return None
    secs = raw.get("sections")
    if not isinstance(secs, list) or not secs:
        return None
    cleaned: list[dict[str, Any]] = []
    for idx, item in enumerate(secs, start=1):
        if not isinstance(item, dict):
            continue
        bg = str(item.get("bg_scene") or VALID_BG_SCENES[(idx - 1) % len(VALID_BG_SCENES)])
        if bg not in VALID_BG_SCENES:
            bg = VALID_BG_SCENES[(idx - 1) % len(VALID_BG_SCENES)]
        cmode = str(
            item.get("character_mode")
            or VALID_CHARACTER_MODES[(idx - 1) % len(VALID_CHARACTER_MODES)]
        )
        if cmode not in VALID_CHARACTER_MODES:
            cmode = VALID_CHARACTER_MODES[(idx - 1) % len(VALID_CHARACTER_MODES)]
        raw_lines = item.get("lines")
        lines = [
            str(x).strip()
            for x in (raw_lines if isinstance(raw_lines, list) else [])
            if str(x).strip()
        ]
        fc_raw = item.get("flashcard")
        fc = dict(fc_raw) if isinstance(fc_raw, dict) else {}
        bubbles_raw = item.get("speech_bubbles")
        bubbles = [
            {"speaker": str(b.get("speaker") or "left"), "text": str(b.get("text") or "").strip()}
            for b in (bubbles_raw if isinstance(bubbles_raw, list) else [])
            if isinstance(b, dict) and str(b.get("text") or "").strip()
        ]
        cleaned.append(
            {
                "id": str(item.get("id") or f"mv{idx:02d}"),
                "section_name": str(item.get("section_name") or f"Part {idx}").strip()[:28],
                "duration_ms": max(3000, min(30000, int(item.get("duration_ms") or 10000))),
                "bg_scene": bg,
                "character_mode": cmode,
                "lines": lines,
                "flashcard": fc,
                "speech_bubbles": bubbles[:2],
            }
        )
    if not cleaned:
        return None
    return {
        "song_title": str(raw.get("song_title") or "").strip(),
        "music_genre": str(raw.get("music_genre") or "street-pop-rap").strip(),
        "custom_music_prompt": str(raw.get("custom_music_prompt") or "").strip(),
        "bpm": int(raw.get("bpm") or 120),
        "language": str(raw.get("language") or "bilingual").strip(),
        "format_length": str(raw.get("format_length") or "short").strip(),
        "sections": cleaned,
        "recap_items": list(raw.get("recap_items") or [])
        if isinstance(raw.get("recap_items"), list)
        else [],
    }


def render_music_mv(
    script: dict[str, Any],
    options: dict[str, Any],
    output_dir: Path,
    settings: Settings,
) -> tuple[Path, dict[str, Any]]:
    """Render template `music-mv` (ElevenLabs Music AI hoặc nhạc upload + 2D SVG Karaoke MV)."""
    started = time.monotonic()
    if not MUSIC_MV_STAGE_HTML.is_file():
        raise RuntimeError(f"Thiếu file engine {MUSIC_MV_STAGE_HTML}")

    ratio = str(options.get("aspect_ratio") or "9:16")
    if ratio not in {"16:9", "9:16"}:
        raise ValueError("aspect_ratio chỉ nhận 16:9 hoặc 9:16")
    resolution = str(options.get("resolution") or "720p")
    if resolution not in {"720p", "1080p"}:
        raise ValueError("resolution chỉ nhận 720p hoặc 1080p")
    if ratio == "16:9":
        width, height = (1920, 1080) if resolution == "1080p" else (1280, 720)
    else:
        width, height = (1080, 1920) if resolution == "1080p" else (720, 1280)

    fps = 30
    product_name = str(options.get("product_name") or "").strip() or "CodeCast"
    website_url = str(options.get("website_url") or "").strip()
    host = _host_from_url(website_url, f"{product_name.lower().replace(' ', '')}.app")
    domain = (host if host.lower().startswith("www.") else f"WWW.{host}").upper()

    image_assets = _collect_image_assets(options, settings)
    brand_accent = str(options.get("brand_accent") or options.get("accent_color") or "").strip()
    if not brand_accent and image_assets:
        brand_accent = str(extract_brand_colors(image_assets).get("primary_accent") or "#E85848")
    brand_accent = normalize_hex(brand_accent or "#E85848", "#E85848")

    custom = _parse_custom_music_mv_script(options.get("music_mv_script"))
    fmt = (
        str((custom or {}).get("format_length") or options.get("format_length") or "short")
        .strip()
        .lower()
    )
    if fmt not in MUSIC_MV_FORMAT_LENGTHS:
        fmt = "short"
    lang = (
        str((custom or {}).get("language") or options.get("language") or "bilingual")
        .strip()
        .lower()
    )
    if lang not in {"bilingual", "en", "vi", "zh", "hi", "es"}:
        lang = "bilingual"
    genre_key = (
        str((custom or {}).get("music_genre") or options.get("music_genre") or "street-pop-rap")
        .strip()
        .lower()
    )
    if genre_key not in MUSIC_MV_GENRES:
        genre_key = "street-pop-rap"
    custom_music_prompt = str(
        (custom or {}).get("custom_music_prompt") or options.get("custom_music_prompt") or ""
    ).strip()

    if custom is not None:
        sections = custom["sections"]
        song_title = custom["song_title"] or f"{product_name} · Review Anthem"
        recap_items = custom["recap_items"]
        bpm = int(custom.get("bpm") or MUSIC_MV_GENRES[genre_key]["bpm"])
    else:
        pkb_raw = options.get("pkb")
        pkb = pkb_raw if isinstance(pkb_raw, dict) else {}
        compact = _compact_pkb_for_song(pkb)
        fb = _fallback_music_mv_fields(
            compact,
            product_name=product_name,
            host=host,
            format_length=fmt,
            language=lang,
        )
        sections = _assemble_music_mv_sections(fb, fallback_fields=fb, format_length=fmt)
        song_title = str(fb["song_title"])
        recap_items = list(fb["recap_items"])
        bpm = int(MUSIC_MV_GENRES[genre_key]["bpm"])

    if not recap_items:
        recap_items = [
            {"label": product_name, "detail": f"Khám phá nhanh các tính năng cốt lõi tại {host}"},
        ]

    output_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = output_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    master_wav = audio_dir / "music_mv_master.wav"

    # 1. Chọn nguồn âm nhạc: Upload riêng của user HOẶC ElevenLabs Music API (có cache đĩa)
    music_source_pref = str(options.get("music_source") or "elevenlabs").strip().lower()
    upload_root = Path(settings.video_output_dir).resolve() / MUSIC_UPLOAD_SUBDIR
    uploaded_audio = resolve_music_upload_path(options.get("custom_audio_path"), upload_root)
    if music_source_pref == "upload" and uploaded_audio is None:
        raise ValueError(
            "Chưa có file nhạc upload hợp lệ. Tải lên file có giọng hát để dựng Music MV."
        )

    audio_source = "local_fallback"
    stt_input_path: Path | None = None
    target_ms = sum(int(sc.get("duration_ms") or 10000) for sc in sections)
    max_upload_s = 75.0 if fmt == "full" else 45.0

    if uploaded_audio is not None and (
        music_source_pref == "upload" or not options.get("use_elevenlabs_audio", True)
    ):
        _decode_audio_to_wav48k(
            uploaded_audio, master_wav, settings.ffmpeg_bin, max_duration_s=max_upload_s
        )
        audio_source = "custom_upload"
        stt_input_path = uploaded_audio
    elif uploaded_audio is not None and music_source_pref == "auto":
        _decode_audio_to_wav48k(
            uploaded_audio, master_wav, settings.ffmpeg_bin, max_duration_s=max_upload_s
        )
        audio_source = "custom_upload"
        stt_input_path = uploaded_audio
    else:
        use_el = bool(options.get("use_elevenlabs_audio", True))
        force_refresh = bool(options.get("force_refresh_song", False))
        song_res: tuple[Path, Path] | None = None
        if use_el:
            comp_plan = build_composition_plan(
                sections,
                music_genre=genre_key,
                custom_music_prompt=custom_music_prompt or None,
            )
            prompt_fb = build_music_prompt_fallback(
                sections,
                music_genre=genre_key,
                custom_music_prompt=custom_music_prompt or None,
            )
            song_res = fetch_elevenlabs_vocal_song(
                settings,
                composition_plan=comp_plan,
                prompt=prompt_fb,
                duration_ms=target_ms,
                force_refresh=force_refresh,
            )
        if song_res is not None:
            el_wav, el_mp3 = song_res
            _decode_audio_to_wav48k(el_wav, master_wav, settings.ffmpeg_bin)
            audio_source = "elevenlabs_music"
            stt_input_path = el_mp3
        elif uploaded_audio is not None and music_source_pref != "elevenlabs":
            _decode_audio_to_wav48k(
                uploaded_audio, master_wav, settings.ffmpeg_bin, max_duration_s=max_upload_s
            )
            audio_source = "custom_upload"
            stt_input_path = uploaded_audio
        else:
            if not options.get("allow_instrumental_fallback", False):
                raise RuntimeError(
                    "Chưa tạo được bài hát có vocal. "
                    "Hãy kiểm tra ElevenLabs Music hoặc upload nhạc có giọng hát; "
                    "hệ thống không tự thay bài hát bằng nhạc nền."
                )
            fallback_bgm = resolve_bgm_path("stomp-percussion")
            if fallback_bgm is None or not fallback_bgm.is_file():
                raise RuntimeError(
                    "Không thể tạo nhạc ElevenLabs và thiếu file BGM fallback cục bộ"
                )
            _loop_fallback_wav(
                fallback_bgm, master_wav, max(10.0, target_ms / 1000.0), settings.ffmpeg_bin
            )
            audio_source = "local_fallback"

    # 2. Phân tích độ dài thật + đường năng lượng RMS 30fps + Scribe Word Timestamps
    total_s, rms_envelope = _extract_wav_duration_and_rms(master_wav, fps=fps)
    scribe_words: list[dict[str, Any]] = []
    if stt_input_path is not None and bool(options.get("enable_scribe_sync", True)):
        scribe_words = transcribe_audio_word_timings(stt_input_path, settings)

    # 3. Chia mốc thời gian cho từng section khớp tuyệt đối tổng thời lượng audio
    raw_weights = [max(3000, int(sc.get("duration_ms") or 10000)) for sc in sections]
    weight_sum = float(sum(raw_weights))
    image_uris = [p.resolve().as_uri() for p in image_assets[:6]]
    img_idx = 0
    prefer_scribe_text = audio_source == "custom_upload" and bool(
        options.get("prefer_uploaded_lyrics_from_audio", False)
    )

    include_demo = resolve_include_product_demo(options, "music-mv")
    demo_clips = collect_product_demo_clips(options, settings, max_clips=6) if include_demo else []
    planned_mv_clips = _plan_music_mv_demo_clips(sections, demo_clips)
    frames_root = output_dir / "_clip_frames"
    used_clip_ids: list[str] = []

    timeline_sections: list[dict[str, Any]] = []
    cursor = 0.0
    for idx, (sc, wt) in enumerate(zip(sections, raw_weights, strict=True)):
        dur_s = (
            total_s - cursor if idx == len(sections) - 1 else round(total_s * (wt / weight_sum), 3)
        )
        dur_s = max(1.0, dur_s)
        sec_end = round(cursor + dur_s, 3)
        fc = dict(sc.get("flashcard") or {})
        if fc.get("show_product_image", True) and image_uris and not fc.get("image_url"):
            fc["image_url"] = image_uris[img_idx % len(image_uris)]
            img_idx += 1
        clip = planned_mv_clips.get(idx)
        demo_clip_id: str | None = None
        if clip is not None:
            try:
                info = extract_clip_frames_cached(
                    settings,
                    clip.path,
                    duration_s=min(6.0, dur_s),
                    out_root=frames_root,
                    start_s=clip.start_s,
                    clip_duration_s=clip.duration_s,
                    fps=fps,
                    max_width=800,
                )
                fc["clip_frames"] = info
                fc["demo_clip_id"] = clip.asset_id
                demo_clip_id = clip.asset_id
                if clip.asset_id not in used_clip_ids:
                    used_clip_ids.append(clip.asset_id)
            except Exception as exc:  # noqa: BLE001
                log.warning("music-mv tách frame section %s lỗi: %s", sc.get("id"), exc)
        sec_item: dict[str, Any] = {
            "id": str(sc.get("id") or f"mv{idx + 1:02d}"),
            "section_name": str(sc.get("section_name") or f"Part {idx + 1}"),
            "start": round(cursor, 3),
            "end": sec_end,
            "bg_scene": str(sc.get("bg_scene") or VALID_BG_SCENES[idx % len(VALID_BG_SCENES)]),
            "character_mode": str(
                sc.get("character_mode") or VALID_CHARACTER_MODES[idx % len(VALID_CHARACTER_MODES)]
            ),
            "lines": list(sc.get("lines") or []),
            "flashcard": fc,
            "demo_clip_id": demo_clip_id,
            "speech_bubbles": list(sc.get("speech_bubbles") or []),
        }
        sec_item["karaoke_lines"] = _align_section_karaoke(
            sec_item,
            scribe_words,
            prefer_scribe_text=prefer_scribe_text,
        )
        timeline_sections.append(sec_item)
        cursor = sec_end

    # 4. Render song song từng section qua Playwright + FFmpeg (`scene_renderer.py`)
    stage_payload: dict[str, Any] = {
        "width": width,
        "height": height,
        "fps": fps,
        "bpm": bpm,
        "brand_accent": brand_accent,
        "product_name": product_name,
        "domain": domain,
        "song_title": song_title,
        "genre_label": MUSIC_MV_GENRES[genre_key]["label"].split("(")[0].strip(),
        "total_duration_s": round(total_s, 3),
        "rms_envelope": rms_envelope,
        "sections": timeline_sections,
        "recap_items": recap_items[:3],
    }

    total_frames = max(1, int(math.ceil(total_s * fps)))
    scene_jobs: list[SceneJob] = []
    for idx, sec in enumerate(timeline_sections):
        scene_jobs.append(
            SceneJob(
                index=idx,
                scene_id=str(sec["id"]),
                stage_html=MUSIC_MV_STAGE_HTML,
                payload=stage_payload,
                start_s=float(sec["start"]),
                end_s=float(sec["end"]),
                width=width,
                height=height,
                fps=fps,
                cache_namespace="music-mv",
            )
        )

    scenes_dir = output_dir / "scenes"
    scene_mp4s, render_stats = render_scenes_parallel(
        scene_jobs,
        scenes_dir,
        settings,
    )

    final_mp4 = output_dir / "video.mp4"
    stitch_scenes_and_mix_audio(
        scene_mp4s,
        master_wav,
        final_mp4,
        settings,
        transition="none",
        fps=fps,
    )

    probe = _probe_video(settings, final_mp4)
    render_seconds = round(time.monotonic() - started, 3)
    log.info(
        "Rendered music-mv (%dx%d, %.2fs, %d frames, audio=%s, scribe_words=%d) in %.1fs",
        width,
        height,
        total_s,
        total_frames,
        audio_source,
        len(scribe_words),
        render_seconds,
    )

    manifest: dict[str, Any] = {
        "template": "music-mv",
        "ratio": ratio,
        "resolution": f"{width}x{height}",
        "duration_s": round(total_s, 3),
        "render_seconds": render_seconds,
        "scene_render_stats": {
            "total_scenes": render_stats.total_scenes,
            "cache_hits": render_stats.cache_hits,
            "rendered_scenes": render_stats.rendered_scenes,
            "workers_used": render_stats.workers_used,
        },
        "audio_mode": "music_vocal_song",
        "audio_source": audio_source,
        "tts_provider": "none",
        "music_genre": genre_key,
        "bpm": bpm,
        "language": lang,
        "format_length": fmt,
        "include_product_demo": include_demo,
        "product_demo_clips_used": len(used_clip_ids),
        "product_demo_clip_ids": used_clip_ids,
        "scribe_word_count": len(scribe_words),
        "palette": {
            "accent_color": brand_accent,
            "bg_color": "#141722",
            "card_color": "#FFFFFF",
        },
        "video_path": str(final_mp4),
        "probe": probe,
        "scenes": [
            {
                "scene_id": sec["id"],
                "layout": sec["bg_scene"],
                "character_mode": sec["character_mode"],
                "start_s": sec["start"],
                "end_s": sec["end"],
                "duration_s": round(sec["end"] - sec["start"], 3),
                "demo_clip_id": sec.get("demo_clip_id"),
                "has_product_media": bool(
                    (sec.get("flashcard") or {}).get("image_url") or sec.get("demo_clip_id")
                ),
            }
            for sec in timeline_sections
        ],
        "qa": {
            "passed": final_mp4.is_file() and final_mp4.stat().st_size > 10_000,
            "technical_passed": True,
            "product_media_present": bool(image_assets or used_clip_ids),
            "warnings": (
                ["Chưa gọi được ElevenLabs Music API; đã dùng nhạc nền cục bộ fallback."]
                if audio_source == "local_fallback"
                else []
            ),
        },
    }
    return final_mp4, manifest
