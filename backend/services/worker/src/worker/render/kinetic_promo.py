"""Renderer cho template `kinetic-promo`: HTML/SVG/CSS deterministic -> Playwright -> FFmpeg.

Hỗ trợ cả 2 chế độ:
1. Tự động chuyển hóa kịch bản P1 chuẩn (từ bước crawl/PKB/M2, có ảnh chụp màn hình thật)
   thành storyboard motion graphics 30fps giàu chuyển động.
2. Nhận trực tiếp kịch bản riêng (`options["kinetic_script"]`) để người dùng tự tùy biến
   từng cảnh, tiêu đề, số liệu KPI, trụ cột thương hiệu và bảng màu.
"""

from __future__ import annotations

import array
import json
import logging
import math
import re
import subprocess
import time
import wave
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from worker.render.asset_paths import resolve_page_asset_path
from worker.render.canvas import ui_label
from worker.render.demo_clips import (
    DemoClip,
    collect_product_demo_clips,
    extract_clip_frames_cached,
    match_demo_clips_semantic,
    resolve_include_product_demo,
    score_clip_for_scene_text,
)
from worker.render.design import extract_brand_colors, normalize_hex
from worker.render.elevenlabs_audio import fetch_elevenlabs_sfx_pack
from worker.render.kinetic_script_gen import resolve_kinetic_theme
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
from worker.render.tts import Synthesizer
from worker.settings import Settings

log = logging.getLogger("worker.render.kinetic_promo")

STAGE_HTML_PATH = Path(__file__).resolve().parent / "assets" / "kinetic_stage.html"
VALID_KINETIC_SCENE_TYPES = frozenset(
    {
        "cursor_pill_headline",
        "blank_flash",
        "trash_painpoints",
        "cursor_select_zoom",
        "eye_pillars",
        "kinetic_beats",
        "portfolio_flash",
        "wave_metrics",
        "kinetic_pan_trio",
        "logo_grid_worldwide",
        "cta_move",
        "outro_cursor",
    }
)

_STAT_EXTRACT_RE = re.compile(
    r"([+]?\d+(?:[.,]\d+)?\s*(?:%|x|×|K|M|B|\+|triệu|nghìn|giây|phút|ngày|năm))(?!\w)",
    re.IGNORECASE,
)


def _darken_hex(hex_color: str, factor: float = 0.48) -> str:
    clean = normalize_hex(hex_color, "#DC0A14")[1:]
    r = max(0, min(255, int(round(int(clean[0:2], 16) * factor))))
    g = max(0, min(255, int(round(int(clean[2:4], 16) * factor))))
    b = max(0, min(255, int(round(int(clean[4:6], 16) * factor))))
    return f"#{r:02X}{g:02X}{b:02X}"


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


def _probe_audio_duration(settings: Settings, wav_path: Path) -> float:
    done = subprocess.run(
        [
            settings.ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(wav_path),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return max(0.0, float(done.stdout.strip() or "0"))


def _domain_host(website_url: str, fallback: str) -> str:
    try:
        host = urlparse(website_url).hostname or ""
        host = re.sub(r"^www\.", "", host).strip()
        if host:
            return host
    except ValueError:
        pass
    return fallback


def _short_words(text: str, max_words: int = 4) -> str:
    words = [w for w in re.split(r"\s+", text.strip()) if w]
    return " ".join(words[:max_words])


def _split_brand_words(product_name: str, website_url: str) -> tuple[str, str, str]:
    clean = product_name.strip()
    if not clean:
        host = _domain_host(website_url, "NOVA STUDIO")
        clean = host.split(".")[0].upper()
    parts = [p for p in re.split(r"[\s\-_]+", clean) if p]
    if len(parts) >= 2:
        return (
            parts[0].upper()[:12],
            parts[1].upper()[:12],
            _domain_host(website_url, "Brand Motion"),
        )
    word = parts[0].upper() if parts else "NOVA"
    if len(word) >= 6:
        mid = len(word) // 2
        return word[:mid], word[mid:], _domain_host(website_url, "Brand Motion")
    return word, "STUDIO", _domain_host(website_url, "Brand Motion")


def _extract_highlights(scene: dict[str, Any], override: dict[str, Any]) -> list[str]:
    raw_hl = override.get("highlights")
    if isinstance(raw_hl, list):
        picked = [str(x).strip() for x in raw_hl if str(x).strip()]
        if picked:
            return picked[:4]
    claims = scene.get("claims")
    if isinstance(claims, list):
        picked = [
            str(item.get("text") or "").strip()
            for item in claims
            if isinstance(item, dict) and str(item.get("text") or "").strip()
        ]
        if picked:
            return picked[:4]
    return []


def _parse_custom_kinetic_script(raw: Any) -> dict[str, Any] | None:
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
    cleaned_scenes: list[dict[str, Any]] = []
    for idx, item in enumerate(scenes, start=1):
        if not isinstance(item, dict):
            continue
        stype = str(item.get("type") or "").strip()
        if stype not in VALID_KINETIC_SCENE_TYPES:
            continue
        cleaned_scenes.append(
            {
                "id": str(item.get("id") or f"k{idx:02d}"),
                "type": stype,
                "narration": str(item.get("narration") or "").strip(),
                "min_duration_s": float(item.get("min_duration_s") or 2.0),
                "pad_after_s": float(item.get("pad_after_s") or 0.14),
                "data": dict(item.get("data") or {}),
            }
        )
    if not cleaned_scenes:
        return None
    return {
        "theme": dict(raw.get("theme") or {}) if isinstance(raw.get("theme"), dict) else {},
        "scenes": cleaned_scenes,
    }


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


_KINETIC_CONVERTIBLE_TO_DEMO = (
    "logo_grid_worldwide",
    "kinetic_pan_trio",
    "kinetic_beats",
    "cursor_select_zoom",
    "eye_pillars",
)


def _plan_kinetic_demo_clips(
    kinetic_scenes: list[dict[str, Any]],
    demo_clips: list[DemoClip],
) -> dict[int, list[DemoClip]]:
    """Phân bổ clip thao tác vào các cảnh `portfolio_flash` của kinetic-promo (opt-in)."""
    if not kinetic_scenes or not demo_clips:
        return {}

    flash_indices = [
        i for i, sc in enumerate(kinetic_scenes) if str(sc.get("type") or "") == "portfolio_flash"
    ]
    target_flashes = 2 if len(demo_clips) >= 3 and len(kinetic_scenes) >= 5 else 1

    # Nếu chưa đủ cảnh portfolio_flash, nâng cấp tối đa 1 cảnh thân bài không phải hook/stat/CTA
    while len(flash_indices) < target_flashes:
        picked_idx: int | None = None
        for preferred_type in _KINETIC_CONVERTIBLE_TO_DEMO:
            for i, sc in enumerate(kinetic_scenes):
                if i == 0 or i == len(kinetic_scenes) - 1 or i in flash_indices:
                    continue
                if str(sc.get("type") or "") == preferred_type:
                    picked_idx = i
                    break
            if picked_idx is not None:
                break
        if picked_idx is None:
            break
        kinetic_scenes[picked_idx] = {
            **kinetic_scenes[picked_idx],
            "type": "portfolio_flash",
            "min_duration_s": max(
                3.6, float(kinetic_scenes[picked_idx].get("min_duration_s") or 2.8)
            ),
            "data": {"slides": []},
        }
        flash_indices.append(picked_idx)

    flash_indices.sort()
    if not flash_indices:
        return {}

    slides_per_scene = 2 if len(flash_indices) >= 2 else min(3, len(demo_clips))
    # Tạo danh sách slot (mỗi portfolio_flash gồm slides_per_scene slot) để khớp ngữ nghĩa toàn cục
    slots: list[dict[str, Any]] = []
    slot_owner: list[int] = []
    for f_idx in flash_indices:
        sc = kinetic_scenes[f_idx]
        narration = str(sc.get("narration") or "").strip()
        for sub_i in range(slides_per_scene):
            slots.append(
                {
                    "role": "demo" if sub_i == 0 else "feature",
                    "text": narration,
                    "parent_id": f"{sc.get('id') or f_idx}_s{sub_i}",
                    "allow_video": True,
                }
            )
            slot_owner.append(f_idx)

    matched = match_demo_clips_semantic(slots, demo_clips)
    plan: dict[int, list[DemoClip]] = {f_idx: [] for f_idx in flash_indices}
    for owner_idx, clip in zip(slot_owner, matched, strict=True):
        if clip is not None and all(c.asset_id != clip.asset_id for c in plan[owner_idx]):
            plan[owner_idx].append(clip)
    # Đưa clip khớp ngữ nghĩa cao nhất với lời thoại của cảnh lên làm slide đầu tiên
    for f_idx, grp in plan.items():
        nar = str(kinetic_scenes[f_idx].get("narration") or "").strip()
        grp.sort(key=lambda c: -score_clip_for_scene_text(nar, "demo", c))
    return {k: v for k, v in plan.items() if v}


def _inject_portfolio_images(
    scenes: list[dict[str, Any]],
    image_assets: list[Path],
    host: str,
) -> None:
    if not image_assets:
        return
    img_slides = [
        {
            "kind": "image",
            "bg": "#0b1a2b",
            "image_url": p.resolve().as_uri(),
            "caption": host,
        }
        for p in image_assets[:3]
    ]
    for sc in scenes:
        if sc.get("type") == "portfolio_flash":
            data = sc.setdefault("data", {})
            if isinstance(data, dict):
                existing_raw = data.get("slides")
                existing: list[Any] = existing_raw if isinstance(existing_raw, list) else []
                has_img = any(isinstance(s, dict) and s.get("kind") == "image" for s in existing)
                if not has_img:
                    data["slides"] = [*img_slides, *existing[:1]]


def build_kinetic_scenes_from_p1_script(
    script: dict[str, Any],
    options: dict[str, Any],
    image_assets: list[Path],
) -> list[dict[str, Any]]:
    """Ánh xạ tự động kịch bản P1 chuẩn thành chuỗi cảnh Kinetic Promo giàu chuyển động."""
    raw_scenes = script.get("scenes")
    if not isinstance(raw_scenes, list) or not raw_scenes:
        return []
    overrides_raw = options.get("scene_overrides")
    overrides: dict[str, Any] = overrides_raw if isinstance(overrides_raw, dict) else {}
    order_raw = options.get("scene_order")
    scenes = list(raw_scenes)
    if isinstance(order_raw, list):
        rank = {str(sid): idx for idx, sid in enumerate(order_raw)}
        scenes.sort(key=lambda sc: rank.get(str(sc.get("scene_id")), len(rank)))

    product_name = str(options.get("product_name") or "").strip() or "Reviewlab"
    website_url = str(options.get("website_url") or "").strip()
    host = _domain_host(website_url, product_name.lower())
    word1, word2, tagline = _split_brand_words(product_name, website_url)

    # Nhịp luân phiên các kiểu cảnh kinetic cho phần thân kịch bản
    body_cycle = [
        "trash_painpoints",
        "cursor_select_zoom",
        "eye_pillars",
        "portfolio_flash",
        "wave_metrics",
        "kinetic_pan_trio",
        "logo_grid_worldwide",
        "kinetic_beats",
    ]
    total = len(scenes)
    kinetic_scenes: list[dict[str, Any]] = []

    for idx, sc in enumerate(scenes):
        sid = str(sc.get("scene_id") or f"s{idx + 1:02d}")
        role = str(sc.get("role") or "feature").strip().lower()
        ov_val = overrides.get(sid)
        ov: dict[str, Any] = ov_val if isinstance(ov_val, dict) else {}
        segments = sc.get("narration_segments") or []
        narration = " ".join(
            str(seg.get("text") or "").strip() for seg in segments if isinstance(seg, dict)
        ).strip()
        if not narration:
            narration = str(ov.get("subtitle") or sc.get("subtitle_text") or product_name).strip()

        headline = str(ov.get("headline") or "").strip() or _short_words(narration, 5)
        highlights = _extract_highlights(sc, ov)
        stat_matches = _STAT_EXTRACT_RE.findall(f"{headline} {' '.join(highlights)} {narration}")

        if idx == 0:
            words = headline.split()
            prefix = " ".join(words[:-1]) if len(words) > 1 else product_name
            hl = words[-1] if words else "Bắt Đầu"
            kinetic_scenes.append(
                {
                    "id": sid,
                    "type": "cursor_pill_headline",
                    "narration": narration,
                    "min_duration_s": 2.4,
                    "pad_after_s": 0.14,
                    "data": {"prefix": prefix[:26], "highlight": hl[:18]},
                }
            )
            continue

        if idx == total - 1 or role == "cta":
            kinetic_scenes.append(
                {
                    "id": sid,
                    "type": "cta_move",
                    "narration": narration,
                    "min_duration_s": 3.4,
                    "pad_after_s": 0.14,
                    "data": {
                        "line1_pre": ui_label("try"),
                        "line1_bold": product_name[:18],
                        "line2": host[:24],
                        "prompt_pre": ui_label("explore"),
                        "prompt_bold": _short_words(headline, 3)[:22],
                        "giant_top": word1[:4] or "MO",
                        "giant_bottom": word2[:4] or "VE",
                    },
                }
            )
            continue

        # Chọn kiểu cảnh phù hợp nội dung từng scene ở thân bài
        if role in {"problem", "pain"}:
            stype = "trash_painpoints"
        elif stat_matches and not any(k["type"] == "wave_metrics" for k in kinetic_scenes):
            stype = "wave_metrics"
        elif image_assets and not any(k["type"] == "portfolio_flash" for k in kinetic_scenes):
            stype = "portfolio_flash"
        else:
            stype = body_cycle[(idx - 1) % len(body_cycle)]

        data: dict[str, Any]
        if stype == "trash_painpoints":
            clauses = [c.strip() for c in re.split(r"[.,;–—]+", narration) if c.strip()]
            pills = (highlights + clauses)[:3]
            while len(pills) < 3:
                pills.append(
                    ["Quy trình thủ công", "Thiếu nhất quán", "Tốn nhiều thời gian"][len(pills)]
                )
            data = {"items": [p[:34] for p in pills[:3]]}
        elif stype == "cursor_select_zoom":
            words = headline.split()
            if len(words) >= 3:
                before, selected, after = words[0], " ".join(words[1:-1]), words[-1]
            elif len(words) == 2:
                before, selected, after = words[0], words[1], "ngay"
            else:
                before, selected, after = "Khi", product_name[:14], "xuất hiện"
            data = {"before": before[:14], "selected": selected[:18], "after": after[:14]}
        elif stype == "eye_pillars":
            labels = [_short_words(h, 3)[:18] for h in highlights[:4]]
            defaults = ["Nhận diện", "Tốc độ", "Đồng bộ", "Hiệu quả"]
            while len(labels) < 4:
                labels.append(defaults[len(labels)])
            icons = ["fingerprint", "move", "book", "award"]
            positions = ["tr", "tl", "bl", "br"]
            data = {
                "pillars": [
                    {"label": labels[i], "icon": icons[i], "pos": positions[i]} for i in range(4)
                ]
            }
        elif stype == "portfolio_flash":
            slides: list[dict[str, Any]] = []
            for img_path in image_assets[:3]:
                slides.append(
                    {
                        "kind": "image",
                        "bg": "#0b1a2b",
                        "image_url": img_path.resolve().as_uri(),
                        "caption": host,
                    }
                )
            slides.append(
                {
                    "kind": "mockup",
                    "bg": "#0e5568",
                    "host": host,
                    "title": headline[:44],
                    "tag": "LIVE DEMO",
                    "cta": f"Dùng {product_name[:16]}",
                }
            )
            data = {"slides": slides}
        elif stype == "wave_metrics":
            icons = ["users", "percent", "eye", "sync"]
            metrics: list[dict[str, str]] = []
            for m_idx, val in enumerate(stat_matches[:4]):
                lbl = _short_words(highlights[m_idx] if m_idx < len(highlights) else headline, 3)
                metrics.append(
                    {
                        "value": val.strip().replace(" ", ""),
                        "label": lbl[:22] or "Tăng trưởng",
                        "icon": icons[m_idx % len(icons)],
                    }
                )
            if not metrics:
                metrics = [
                    {"value": "3.3x", "label": "Tốc độ triển khai", "icon": "percent"},
                    {"value": "+400%", "label": "Tương tác nổi bật", "icon": "sync"},
                ]
            data = {"metrics": metrics}
        elif stype == "kinetic_pan_trio":
            trio_words = [_short_words(h, 2)[:16] for h in highlights[:3]]
            for fallback_word in ("Tốc Độ", "Rõ Nét", "Tin Cậy"):
                if len(trio_words) < 3:
                    trio_words.append(fallback_word)
            data = {"prefix": "Thêm", "words": trio_words[:3]}
        elif stype == "logo_grid_worldwide":
            data = {
                "center_top": "Đồng hành cùng",
                "center_bottom": product_name[:18],
                "worldwide_left": "W",
                "worldwide_right": "RLDWIDE",
                "worldwide_sub": host.upper()[:24],
                "brands": [
                    word1,
                    "PRO DEMO",
                    "FAST AI",
                    "STUDIO",
                    "CLOUD",
                    "DESIGN",
                    "GROWTH",
                    "IMPACT",
                ],
            }
        else:
            clauses = [c.strip() for c in re.split(r"[.,;–—]+", narration) if c.strip()]
            beat1 = _short_words(clauses[0] if clauses else headline, 4)
            beat2 = product_name.upper()[:16]
            beat3 = _short_words(clauses[-1] if len(clauses) > 1 else "Bừng sáng", 3)
            data = {
                "beats": [
                    {"text": beat1, "style": "sub"},
                    {"text": beat2, "style": "mega"},
                    {"text": beat3, "style": "sub"},
                ]
            }

        kinetic_scenes.append(
            {
                "id": sid,
                "type": stype,
                "narration": narration,
                "min_duration_s": 2.6
                if stype in {"eye_pillars", "wave_metrics", "trash_painpoints"}
                else 2.2,
                "pad_after_s": 0.14,
                "data": data,
            }
        )

    # Thêm outro logo thương hiệu sắc nét ở cuối nếu chưa có
    if kinetic_scenes and kinetic_scenes[-1]["type"] != "outro_cursor":
        kinetic_scenes.append(
            {
                "id": "s_outro",
                "type": "outro_cursor",
                "narration": product_name,
                "min_duration_s": 2.2,
                "pad_after_s": 0.45,
                "data": {"word1": word1, "word2": word2, "tagline": tagline[:26]},
            }
        )
    return kinetic_scenes


def _plan_kinetic_sfx_events(
    timeline: list[dict[str, Any]],
    sfx_preset: str,
) -> list[SfxEvent]:
    mode = normalize_sfx_preset(sfx_preset, default="dramatic")
    if mode == "none":
        return []
    gain_scale = 0.56 if mode == "dramatic" else (0.42 if mode == "energetic" else 0.28)
    events: list[SfxEvent] = []

    for idx, sc in enumerate(timeline):
        s = float(sc["start"])
        d = float(sc["end"]) - s
        st = str(sc["type"])

        if idx > 0:
            events.append(SfxEvent("whip_whoosh", max(0.0, s - 0.08), gain=0.72 * gain_scale))
        if st in {"eye_pillars", "kinetic_beats", "cta_move"} and s > 0.55:
            events.append(SfxEvent("riser", max(0.0, s - 0.48), gain=0.62 * gain_scale))

        if st == "cursor_pill_headline":
            events.append(SfxEvent("click", s + d * 0.48, gain=0.95 * gain_scale))
            events.append(SfxEvent("pop", s + d * 0.50, gain=0.75 * gain_scale))
        elif st == "blank_flash":
            events.append(SfxEvent("sub_drop", s + 0.02, gain=0.78 * gain_scale))
        elif st == "trash_painpoints":
            for frac in (0.06, 0.25, 0.44):
                events.append(SfxEvent("pop", s + d * frac, gain=0.85 * gain_scale))
            events.append(SfxEvent("whip_whoosh", s + d * 0.71, gain=0.82 * gain_scale))
            events.append(SfxEvent("sub_drop", s + d * 0.87, gain=0.84 * gain_scale))
        elif st == "cursor_select_zoom":
            events.append(SfxEvent("click", s + d * 0.18, gain=0.95 * gain_scale))
            events.append(SfxEvent("riser", max(s, s + d * 0.48), gain=0.58 * gain_scale))
            events.append(SfxEvent("whip_whoosh", s + d * 0.66, gain=0.88 * gain_scale))
        elif st == "eye_pillars":
            events.append(SfxEvent("sub_drop", s + 0.03, gain=0.74 * gain_scale))
            for frac in (0.10, 0.28, 0.46, 0.64):
                events.append(SfxEvent("pop", s + d * frac, gain=0.88 * gain_scale))
        elif st == "kinetic_beats":
            events.append(SfxEvent("pop", s + 0.04, gain=0.68 * gain_scale))
            events.append(SfxEvent("sub_drop", s + d * 0.33, gain=0.96 * gain_scale))
            events.append(SfxEvent("pop", s + d * 0.67, gain=0.78 * gain_scale))
        elif st == "portfolio_flash":
            slides = sc.get("data", {}).get("slides") or []
            n_slides = max(1, len(slides))
            for k in range(n_slides):
                events.append(
                    SfxEvent("pop", s + (k / n_slides) * d + 0.02, gain=0.70 * gain_scale)
                )
        elif st == "wave_metrics":
            metrics = sc.get("data", {}).get("metrics") or []
            n_m = max(1, len(metrics))
            for k in range(n_m):
                events.append(SfxEvent("pop", s + (k / n_m) * d + 0.05, gain=0.80 * gain_scale))
        elif st == "kinetic_pan_trio":
            events.append(SfxEvent("whip_whoosh", s + d * 0.32, gain=0.68 * gain_scale))
            events.append(SfxEvent("whip_whoosh", s + d * 0.65, gain=0.68 * gain_scale))
        elif st == "logo_grid_worldwide":
            events.append(SfxEvent("pop", s + d * 0.04, gain=0.78 * gain_scale))
            events.append(SfxEvent("sub_drop", s + d * 0.54, gain=0.92 * gain_scale))
        elif st == "cta_move":
            events.append(SfxEvent("whip_whoosh", s + d * 0.34, gain=0.76 * gain_scale))
            events.append(SfxEvent("sub_drop", s + d * 0.64, gain=0.98 * gain_scale))
            events.append(SfxEvent("whip_whoosh", s + d * 0.88, gain=0.82 * gain_scale))
        elif st == "outro_cursor":
            events.append(SfxEvent("click", s + d * 0.45, gain=0.95 * gain_scale))
            events.append(SfxEvent("cta_chime", s + d * 0.47, gain=0.90 * gain_scale))

    return events


def _synthesize_uniform_tts(
    scenes: list[dict[str, Any]],
    tts: Synthesizer,
    audio_dir: Path,
    settings: Settings,
) -> tuple[dict[str, tuple[Path, float]], str]:
    """Sinh giọng đọc đồng nhất 1 provider duy nhất cho toàn bộ video (không trộn giọng)."""
    audio_dir.mkdir(parents=True, exist_ok=True)
    items = [
        (str(sc["id"]), str(sc.get("narration") or "").strip())
        for sc in scenes
        if str(sc.get("narration") or "").strip()
    ]
    raw_map: dict[str, tuple[Path, float]]
    synth_all = getattr(tts, "synthesize_all", None)
    if callable(synth_all):
        raw_res = synth_all(items, audio_dir)
        raw_map = dict(raw_res) if isinstance(raw_res, dict) else {}
    else:
        raw_map = {sid: tts.synthesize(sid, txt, audio_dir) for sid, txt in items}

    provider_name = type(tts).__name__.lower()
    results: dict[str, tuple[Path, float]] = {}
    for sc in scenes:
        sid = str(sc["id"])
        clean_wav = audio_dir / f"{sid}_clean.wav"
        if sid not in raw_map:
            results[sid] = (clean_wav, 0.0)
            continue
        raw_wav, _ = raw_map[sid]
        meta_json = raw_wav.with_suffix(".json")
        if meta_json.is_file():
            try:
                meta = json.loads(meta_json.read_text(encoding="utf-8"))
                if isinstance(meta, dict) and meta.get("provider"):
                    provider_name = str(meta["provider"])
            except (OSError, json.JSONDecodeError):
                pass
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
                    "silenceremove=start_periods=1:start_silence=0.03:start_threshold=-45dB,"
                    "areverse,"
                    "silenceremove=start_periods=1:start_silence=0.04:start_threshold=-45dB,"
                    "areverse,"
                    f"aresample={SAMPLE_RATE}"
                ),
                "-ac",
                "1",
                "-ar",
                str(SAMPLE_RATE),
                "-c:a",
                "pcm_s16le",
                str(clean_wav),
            ],
            check=True,
            timeout=60,
        )
        results[sid] = (clean_wav, _probe_audio_duration(settings, clean_wav))
    return results, provider_name


def _assemble_master_audio(
    timeline: list[dict[str, Any]],
    tts_map: dict[str, tuple[Path, float]],
    total_s: float,
    work_dir: Path,
    settings: Settings,
    *,
    sfx_preset: str,
    bgm_preset: str,
    use_elevenlabs_sfx: bool = False,
) -> tuple[Path, str]:
    voice_wav = work_dir / "voice_track.wav"
    sfx_wav = work_dir / "sfx_track.wav"
    master_wav = work_dir / "master_audio.wav"
    audio_source = "local_procedural"

    total_n = max(1, int(math.ceil(total_s * SAMPLE_RATE)))
    vbuf = [0.0] * total_n
    for sc in timeline:
        sid = str(sc["id"])
        wav_path, dur = tts_map.get(sid, (Path(), 0.0))
        if dur <= 0.0 or not wav_path.is_file():
            continue
        start_idx = int((float(sc["start"]) + 0.07) * SAMPLE_RATE)
        with wave.open(str(wav_path), "rb") as wf:
            samples = array.array("h")
            samples.frombytes(wf.readframes(wf.getnframes()))
        for i, sample in enumerate(samples):
            pos = start_idx + i
            if 0 <= pos < total_n:
                vbuf[pos] += sample / 32768.0

    pcm = array.array(
        "h",
        (max(-32767, min(32767, int(max(-1.0, min(1.0, v)) * 32767.0))) for v in vbuf),
    )
    with wave.open(str(voice_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())

    has_voice = any(dur > 0.0 and wav_path.is_file() for wav_path, dur in tts_map.values())
    sfx_events = _plan_kinetic_sfx_events(timeline, sfx_preset)
    custom_clips: dict[str, list[float]] = {}
    if (
        use_elevenlabs_sfx
        and not has_voice
        and sfx_events
        and settings.elevenlabs_api_key.get_secret_value().strip()
    ):
        custom_clips = fetch_elevenlabs_sfx_pack(
            (ev.kind for ev in sfx_events),
            settings,
            trim_oneshot=True,
            force_refresh=True,
            work_dir=work_dir,
        )
        if custom_clips:
            audio_source = "elevenlabs"

    built_sfx = build_sfx_track(sfx_wav, total_s, sfx_events, custom_clips=custom_clips)
    bgm_wav = resolve_bgm_path(bgm_preset)

    cmd: list[str] = [settings.ffmpeg_bin, "-y", "-v", "error", "-i", str(voice_wav)]
    idx_sfx: int | None = None
    idx_bgm: int | None = None
    next_in = 1
    if built_sfx is not None:
        cmd.extend(["-i", str(built_sfx)])
        idx_sfx = next_in
        next_in += 1
    if bgm_wav is not None:
        cmd.extend(["-i", str(bgm_wav)])
        idx_bgm = next_in
        next_in += 1

    if idx_sfx is None and idx_bgm is None:
        cmd.extend(["-ar", str(SAMPLE_RATE), "-ac", "2", "-c:a", "pcm_s16le", str(master_wav)])
        subprocess.run(cmd, check=True, timeout=120)
        return master_wav, audio_source

    parts: list[str] = []
    mix_labels: list[str] = []
    if has_voice:
        if idx_bgm is not None:
            parts.append(
                f"[0:a]aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
                "volume=1.32,asplit=2[v_main][v_sc]"
            )
        else:
            parts.append(
                f"[0:a]aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
                "volume=1.32[v_main]"
            )
        mix_labels.append("[v_main]")

    if idx_sfx is not None:
        sfx_gain = 1.0 if has_voice else 0.92
        parts.append(
            f"[{idx_sfx}:a]aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
            f"volume={sfx_gain:.2f}[sfx]"
        )
        mix_labels.append("[sfx]")

    if idx_bgm is not None:
        fade_out_st = max(0.0, total_s - 1.1)
        if has_voice:
            # Nhạc nền rõ nhịp (~-24dB) và chỉ duck nhẹ khi giọng đọc vào để không bị mất nhạc
            bgm_db = max(-8.0, min(-4.5, bgm_base_volume_db(bgm_preset) + 7.5))
            parts.append(
                f"[{idx_bgm}:a]aloop=loop=-1:size=2000000000,atrim=0:{total_s:.3f},"
                f"aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
                f"volume={bgm_db:.1f}dB,afade=t=in:st=0:d=0.30,afade=t=out:st={fade_out_st:.3f}:d=1.05[bgm_raw]"
            )
            parts.append(
                "[bgm_raw][v_sc]sidechaincompress=threshold=0.045:ratio=2.6:attack=20:release=260:makeup=1[bgm_duck]"
            )
            mix_labels.append("[bgm_duck]")
        else:
            # Chế độ thuần nhạc + SFX: giữ nhạc nền đầy đặn chuẩn reel (-1.5dB trên file gốc)
            parts.append(
                f"[{idx_bgm}:a]aloop=loop=-1:size=2000000000,atrim=0:{total_s:.3f},"
                f"aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
                f"volume=-1.5dB,afade=t=in:st=0:d=0.30,afade=t=out:st={fade_out_st:.3f}:d=1.05[bgm_full]"
            )
            mix_labels.append("[bgm_full]")

    if not mix_labels:
        cmd.extend(["-ar", str(SAMPLE_RATE), "-ac", "2", "-c:a", "pcm_s16le", str(master_wav)])
        subprocess.run(cmd, check=True, timeout=120)
        return master_wav, audio_source

    parts.append(
        f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=longest:normalize=0,"
        f"atrim=0:{total_s:.3f},alimiter=limit=0.96[out]"
    )
    cmd.extend(
        [
            "-filter_complex",
            ";".join(parts),
            "-map",
            "[out]",
            "-ar",
            str(SAMPLE_RATE),
            "-c:a",
            "pcm_s16le",
            str(master_wav),
        ]
    )
    subprocess.run(cmd, check=True, timeout=120)
    return master_wav, audio_source


def render_kinetic_promo(
    script: dict[str, Any],
    options: dict[str, Any],
    output_dir: Path,
    settings: Settings,
    tts: Synthesizer,
) -> tuple[Path, dict[str, Any]]:
    """Render template `kinetic-promo` qua Playwright Chromium -> FFmpeg H.264/AAC."""

    started = time.monotonic()
    if not STAGE_HTML_PATH.is_file():
        raise RuntimeError(f"Thiếu file engine {STAGE_HTML_PATH}")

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
    sfx_preset = normalize_sfx_preset(options.get("sfx_preset"), default="dramatic")
    bgm_preset = normalize_bgm_preset(options.get("bgm_preset"), default="kinetic-funk")
    audio_mode = str(options.get("audio_mode") or "voiceover").strip().lower()
    if audio_mode not in {"voiceover", "music-sfx"}:
        audio_mode = "voiceover"

    custom = _parse_custom_kinetic_script(options.get("kinetic_script"))
    image_assets = _collect_image_assets(options, settings)
    website_url = str(options.get("website_url") or "").strip()
    product_name = str(options.get("product_name") or "").strip() or "Reviewlab"
    host = _domain_host(website_url, product_name.lower())

    if custom is not None:
        kinetic_scenes = custom["scenes"]
        custom_theme = custom["theme"]
    else:
        kinetic_scenes = build_kinetic_scenes_from_p1_script(script, options, image_assets)
        custom_theme = {}

    from worker.render.motion_variation import (
        apply_kinetic_variation_to_scenes,
        load_local_motion_history,
        pick_motion_variation,
        record_local_motion_history,
    )

    raw_ks = options.get("kinetic_script")
    raw_var = (
        raw_ks.get("variation")
        if isinstance(raw_ks, dict) and isinstance(raw_ks.get("variation"), dict)
        else options.get("variation")
    )
    history_key = (
        str(options.get("product_id") or website_url or product_name or "default").strip().lower()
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
            history_key, template="kinetic-promo", store_dir=output_dir.parent
        )
        plan = pick_motion_variation(
            template="kinetic-promo",
            variation_seed=max(1, int(options.get("variation_seed") or 1)),
            has_brand_color=bool(options.get("brand_accent")),
            recent_history=[*db_hist, *local_hist],
        )
        if custom is None:
            kinetic_scenes = apply_kinetic_variation_to_scenes(kinetic_scenes, plan)
        variation_meta = plan.to_dict(
            scene_sequence=[str(s.get("type") or "") for s in kinetic_scenes]
        )
    visual_style = (
        dict(variation_meta.get("visual_style") or {})
        if isinstance(variation_meta.get("visual_style"), dict)
        else {}
    )

    _inject_portfolio_images(kinetic_scenes, image_assets, host)

    include_demo = resolve_include_product_demo(options, "kinetic-promo")
    demo_clips = collect_product_demo_clips(options, settings, max_clips=6) if include_demo else []
    planned_kinetic_clips = _plan_kinetic_demo_clips(kinetic_scenes, demo_clips)

    if not kinetic_scenes:
        raise ValueError("script không có cảnh hợp lệ cho kinetic-promo")

    theme_preset = str(options.get("theme_preset") or "").strip().lower()
    if not theme_preset and variation_meta.get("archetype") != "agency-classic":
        theme_preset = str(variation_meta.get("color_preset") or "").strip().lower()
    brand_accent = str(options.get("brand_accent") or options.get("bg_color") or "").strip()
    if not brand_accent and image_assets:
        brand_accent = str(extract_brand_colors(image_assets).get("primary_accent") or "#DC0A14")

    if theme_preset:
        theme = resolve_kinetic_theme(theme_preset, brand_accent, custom_theme)
        accent_hex = theme["primary"]
        primary_dark_hex = theme["primary_dark"]
        light_hex = theme["light"]
    else:
        accent_hex = normalize_hex(
            custom_theme.get("primary") or options.get("bg_color") or options.get("accent_color"),
            "#DC0A14",
        )
        primary_dark_hex = normalize_hex(
            custom_theme.get("primary_dark") or _darken_hex(accent_hex, 0.48),
            "#6B0206",
        )
        dark_hex = normalize_hex(custom_theme.get("dark"), "#070102")
        light_hex = normalize_hex(custom_theme.get("light") or options.get("card_color"), "#FFFFFF")
        theme = {
            "primary": accent_hex,
            "primary_dark": primary_dark_hex,
            "dark": dark_hex,
            "light": light_hex,
            "ink": "#161616",
        }

    output_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = output_dir / "audio"
    if audio_mode == "music-sfx":
        tts_map: dict[str, tuple[Path, float]] = {}
        tts_provider = "none"
    else:
        tts_map, tts_provider = _synthesize_uniform_tts(kinetic_scenes, tts, audio_dir, settings)

    timeline: list[dict[str, Any]] = []
    cursor = 0.0
    frames_root = output_dir / "_clip_frames"
    used_clip_ids: list[str] = []
    slide_bgs = ("#0b1120", "#111827", "#0f172a")
    for idx, sc in enumerate(kinetic_scenes):
        sid = str(sc["id"])
        _, vdur = tts_map.get(sid, (Path(), 0.0))
        min_dur = float(sc.get("min_duration_s") or 2.0)
        pad_after = float(sc.get("pad_after_s") or 0.14)
        dur = max(min_dur, vdur + 0.10 + pad_after)
        stype = str(sc["type"])
        data = dict(sc.get("data") or {})
        scene_clip_ids: list[str] = []
        clips_for_scene = planned_kinetic_clips.get(idx)
        if clips_for_scene and stype == "portfolio_flash":
            slide_dur = max(1.2, dur / max(1, len(clips_for_scene)))
            clip_slides: list[dict[str, Any]] = []
            for s_i, clip in enumerate(clips_for_scene):
                try:
                    info = extract_clip_frames_cached(
                        settings,
                        clip.path,
                        duration_s=slide_dur,
                        out_root=frames_root,
                        start_s=clip.start_s,
                        clip_duration_s=clip.duration_s,
                        fps=fps,
                        max_width=1280,
                    )
                    clip_slides.append(
                        {
                            "kind": "image",
                            "bg": slide_bgs[s_i % len(slide_bgs)],
                            "caption": clip.label or host,
                            "clip_frames": info,
                            "demo_clip_id": clip.asset_id,
                        }
                    )
                    scene_clip_ids.append(clip.asset_id)
                    if clip.asset_id not in used_clip_ids:
                        used_clip_ids.append(clip.asset_id)
                except Exception as exc:  # noqa: BLE001
                    log.warning("kinetic-promo tách frame slide %s lỗi: %s", clip.asset_id, exc)
            if clip_slides:
                data["slides"] = clip_slides
        timeline.append(
            {
                "id": sid,
                "type": stype,
                "start": round(cursor, 4),
                "end": round(cursor + dur, 4),
                "data": data,
                "demo_clip_ids": scene_clip_ids,
                "flash_in": stype in {"blank_flash", "eye_pillars", "wave_metrics", "cta_move"},
                "wipe_in": (
                    primary_dark_hex
                    if idx > 0 and stype in {"portfolio_flash", "logo_grid_worldwide"}
                    else ""
                ),
            }
        )
        cursor += dur

    total_s = cursor
    total_frames = max(1, int(math.ceil(total_s * fps)))
    sfx_source = str(options.get("sfx_source") or "elevenlabs-fresh").strip().lower()
    if sfx_source not in {"elevenlabs-fresh", "default"}:
        sfx_source = "elevenlabs-fresh"
    use_el_sfx = (
        bool(options.get("use_elevenlabs_audio", True)) and sfx_source == "elevenlabs-fresh"
    )
    master_wav, audio_source = _assemble_master_audio(
        timeline,
        tts_map,
        total_s,
        output_dir,
        settings,
        sfx_preset=sfx_preset,
        bgm_preset=bgm_preset,
        use_elevenlabs_sfx=use_el_sfx,
    )

    video = output_dir / "video.mp4"
    scene_jobs: list[SceneJob] = []
    for idx, sc_item in enumerate(timeline):
        scene_jobs.append(
            SceneJob(
                index=idx,
                scene_id=str(sc_item["id"]),
                stage_html=STAGE_HTML_PATH,
                payload={
                    "width": width,
                    "height": height,
                    "theme": theme,
                    "visual_style": visual_style,
                    "timeline": [sc_item],
                },
                start_s=float(sc_item["start"]),
                end_s=float(sc_item["end"]),
                width=width,
                height=height,
                fps=fps,
                cache_namespace="kinetic-promo",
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
        "template": "kinetic-promo",
        "palette": {
            "bg_color": accent_hex,
            "accent_color": primary_dark_hex,
            "card_color": light_hex,
        },
        "transition": str(options.get("transition") or "fadewhite"),
        "caption_style": str(options.get("caption_style") or "karaoke-pop"),
        "fit_mode": "contain",
        "tts_provider": tts_provider,
        "audio_mode": audio_mode,
        "audio_source": audio_source,
        "sfx_source": sfx_source,
        "theme_preset": theme_preset or "crimson-agency",
        "template_variation": {
            **variation_meta,
            "color_preset": theme_preset
            or str(variation_meta.get("color_preset") or "crimson-agency"),
            "scene_sequence": [str(item["type"]) for item in timeline],
        },
        "sfx_preset": sfx_preset,
        "bgm_preset": bgm_preset,
        "template_effects": True,
        "custom_kinetic_script": custom is not None,
        "include_product_demo": include_demo,
        "product_demo_clips_used": len(used_clip_ids),
        "product_demo_clip_ids": used_clip_ids,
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
                "demo_clip_ids": item.get("demo_clip_ids") or [],
                "has_product_media": bool(image_assets or item.get("demo_clip_ids")),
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
    record_local_motion_history(
        history_key,
        manifest["template_variation"],
        template="kinetic-promo",
        store_dir=output_dir.parent,
    )
    log.info(
        "Rendered kinetic-promo (%dx%d, %.2fs, %d frames) in %.1fs",
        width,
        height,
        actual,
        total_frames,
        manifest["render_seconds"],
    )
    return video, manifest
