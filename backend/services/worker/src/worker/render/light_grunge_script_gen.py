"""AI sinh kịch bản & hệ biến thể thị giác 4 lớp cho template `light-grunge`.

Lấy cảm hứng từ dòng video Light Grunge Editorial / Paper Ink Intro:
- Nền giấy grunge chuyển động nhẹ kiểu stop-motion, chữ Serif báo chí đậm nét, vệt cọ sơn
  nhấn màu thương hiệu, nét bút mực vẽ tay, khung ảnh cắt mảnh ghép khớp và màn kết tối giản.
- 4 lớp biến thể tự động chống trùng lặp giữa các video liên tiếp:
  1. Bảng màu (6 bộ tương phản cao: 5 nền giấy sáng + 1 nền đen mực `ink-noir`).
  2. Họa tiết giấy nền (`fine-dust`, `heavy-grain`, `halftone-speck`, `folded-paper`).
  3. Phong cách nét cọ & khung (`rough-brush`, `marker-slash`, `ink-frame`).
  4. Bố cục & hướng quét (`editorial-ltr`, `editorial-rtl`, `tilted-zine`).
- Kho 12 phân cảnh xoay vòng blueprint theo lịch sử render gần nhất.
- Hỗ trợ đầy đủ cả `9:16` và `16:9`, song ngữ `vi`/`en`, và cả 2 chế độ âm thanh:
  `voiceover` (1 giọng đọc TTS liền mạch) lẫn `music-sfx` (nhạc nhịp nhanh không lời đọc).
"""

from __future__ import annotations

import colorsys
import hashlib
import json
import logging
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from worker.language_utils import normalize_language, script_language_prompt_rule
from worker.m1.llm import make_llm
from worker.render.design import normalize_hex
from worker.render.text_budget import enforce_text_budget

log = logging.getLogger("worker.render.light_grunge_script_gen")

LIGHT_GRUNGE_SCENE_TYPES: tuple[str, ...] = (
    "grunge_title_intro",
    "ink_stagger_problem",
    "marquee_frame_feature",
    "bracket_brush_reveal",
    "highlight_ribbon_quote",
    "shattered_collage_ui",
    "braces_stack_usp",
    "typo_wall_showcase",
    "dual_word_tilt_gallery",
    "polaroid_tape_steps",
    "zine_metric_cutout",
    "heart_ink_outro",
)

LIGHT_GRUNGE_ROTATING_BLUEPRINTS: dict[str, tuple[tuple[str, ...], ...]] = {
    "short": (
        (
            "grunge_title_intro",
            "ink_stagger_problem",
            "bracket_brush_reveal",
            "shattered_collage_ui",
            "braces_stack_usp",
            "heart_ink_outro",
        ),
        (
            "grunge_title_intro",
            "marquee_frame_feature",
            "highlight_ribbon_quote",
            "typo_wall_showcase",
            "zine_metric_cutout",
            "heart_ink_outro",
        ),
        (
            "grunge_title_intro",
            "ink_stagger_problem",
            "polaroid_tape_steps",
            "dual_word_tilt_gallery",
            "braces_stack_usp",
            "heart_ink_outro",
        ),
        (
            "grunge_title_intro",
            "bracket_brush_reveal",
            "shattered_collage_ui",
            "typo_wall_showcase",
            "polaroid_tape_steps",
            "heart_ink_outro",
        ),
    ),
    "standard": (
        (
            "grunge_title_intro",
            "ink_stagger_problem",
            "marquee_frame_feature",
            "bracket_brush_reveal",
            "highlight_ribbon_quote",
            "shattered_collage_ui",
            "braces_stack_usp",
            "heart_ink_outro",
        ),
        (
            "grunge_title_intro",
            "ink_stagger_problem",
            "bracket_brush_reveal",
            "polaroid_tape_steps",
            "typo_wall_showcase",
            "dual_word_tilt_gallery",
            "zine_metric_cutout",
            "heart_ink_outro",
        ),
        (
            "grunge_title_intro",
            "marquee_frame_feature",
            "highlight_ribbon_quote",
            "shattered_collage_ui",
            "braces_stack_usp",
            "typo_wall_showcase",
            "zine_metric_cutout",
            "heart_ink_outro",
        ),
        (
            "grunge_title_intro",
            "polaroid_tape_steps",
            "bracket_brush_reveal",
            "shattered_collage_ui",
            "braces_stack_usp",
            "dual_word_tilt_gallery",
            "highlight_ribbon_quote",
            "heart_ink_outro",
        ),
    ),
    "full": (
        (
            "grunge_title_intro",
            "ink_stagger_problem",
            "marquee_frame_feature",
            "bracket_brush_reveal",
            "highlight_ribbon_quote",
            "shattered_collage_ui",
            "braces_stack_usp",
            "typo_wall_showcase",
            "dual_word_tilt_gallery",
            "heart_ink_outro",
        ),
        (
            "grunge_title_intro",
            "ink_stagger_problem",
            "bracket_brush_reveal",
            "polaroid_tape_steps",
            "shattered_collage_ui",
            "highlight_ribbon_quote",
            "zine_metric_cutout",
            "typo_wall_showcase",
            "braces_stack_usp",
            "heart_ink_outro",
        ),
        (
            "grunge_title_intro",
            "marquee_frame_feature",
            "polaroid_tape_steps",
            "highlight_ribbon_quote",
            "shattered_collage_ui",
            "braces_stack_usp",
            "zine_metric_cutout",
            "dual_word_tilt_gallery",
            "typo_wall_showcase",
            "heart_ink_outro",
        ),
        (
            "grunge_title_intro",
            "ink_stagger_problem",
            "marquee_frame_feature",
            "shattered_collage_ui",
            "polaroid_tape_steps",
            "bracket_brush_reveal",
            "zine_metric_cutout",
            "braces_stack_usp",
            "dual_word_tilt_gallery",
            "heart_ink_outro",
        ),
    ),
}

LIGHT_GRUNGE_BLUEPRINTS: dict[str, tuple[str, ...]] = {
    k: v[0] for k, v in LIGHT_GRUNGE_ROTATING_BLUEPRINTS.items()
}

DEFAULT_DURATION_VOICEOVER: dict[str, float] = {
    "grunge_title_intro": 3.4,
    "ink_stagger_problem": 3.8,
    "marquee_frame_feature": 4.2,
    "bracket_brush_reveal": 4.0,
    "highlight_ribbon_quote": 3.6,
    "shattered_collage_ui": 4.2,
    "braces_stack_usp": 3.6,
    "typo_wall_showcase": 4.2,
    "dual_word_tilt_gallery": 4.2,
    "polaroid_tape_steps": 4.4,
    "zine_metric_cutout": 4.2,
    "heart_ink_outro": 4.6,
}

DEFAULT_DURATION_MUSIC_ONLY: dict[str, float] = {
    "grunge_title_intro": 2.2,
    "ink_stagger_problem": 2.2,
    "marquee_frame_feature": 2.4,
    "bracket_brush_reveal": 2.2,
    "highlight_ribbon_quote": 2.0,
    "shattered_collage_ui": 2.4,
    "braces_stack_usp": 2.0,
    "typo_wall_showcase": 2.4,
    "dual_word_tilt_gallery": 2.4,
    "polaroid_tape_steps": 2.6,
    "zine_metric_cutout": 2.4,
    "heart_ink_outro": 2.8,
}

GRUNGE_PALETTE_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "vermilion-paper",
        "bg": "#F6F5F1",
        "ink": "#141414",
        "accent": "#E03A2E",
        "accent_alt": "#E03A2E",
        "paper_tint": "#E8E4DC",
        "ink_soft": "#4A4742",
        "is_dark": False,
    },
    {
        "id": "cream-cobalt",
        "bg": "#F8F4EC",
        "ink": "#12182B",
        "accent": "#1D4ED8",
        "accent_alt": "#1D4ED8",
        "paper_tint": "#E5DFD3",
        "ink_soft": "#475569",
        "is_dark": False,
    },
    {
        "id": "newsprint-emerald",
        "bg": "#EFEFEB",
        "ink": "#111C18",
        "accent": "#0F9D6B",
        "accent_alt": "#0F9D6B",
        "paper_tint": "#DFE3DD",
        "ink_soft": "#3F4E47",
        "is_dark": False,
    },
    {
        "id": "sand-terracotta",
        "bg": "#F5EFE6",
        "ink": "#1F1814",
        "accent": "#D9532F",
        "accent_alt": "#D9532F",
        "paper_tint": "#E5D9C8",
        "ink_soft": "#574B42",
        "is_dark": False,
    },
    {
        "id": "blush-plum",
        "bg": "#F8F3F5",
        "ink": "#231020",
        "accent": "#C2185B",
        "accent_alt": "#C2185B",
        "paper_tint": "#EADCE3",
        "ink_soft": "#5E4657",
        "is_dark": False,
    },
    {
        "id": "ink-noir",
        "bg": "#151517",
        "ink": "#F4F2EC",
        "accent": "#FF4336",
        "accent_alt": "#FF4336",
        "paper_tint": "#242428",
        "ink_soft": "#B8B4AC",
        "is_dark": True,
    },
)

GRUNGE_PAPER_TEXTURES: tuple[str, ...] = (
    "fine-dust",
    "heavy-grain",
    "halftone-speck",
    "folded-paper",
)
GRUNGE_BRUSH_STYLES: tuple[str, ...] = ("rough-brush", "marker-slash", "ink-frame")
GRUNGE_LAYOUT_VARIANTS: tuple[str, ...] = ("editorial-ltr", "editorial-rtl", "tilted-zine")

GRUNGE_HISTORY_FILENAME = "_light_grunge_history.json"


def default_scene_duration(scene_type: str, audio_mode: str = "voiceover") -> float:
    """Trả về thời lượng mặc định theo cảnh và chế độ âm thanh (`voiceover` / `music-sfx`)."""
    table = (
        DEFAULT_DURATION_MUSIC_ONLY
        if str(audio_mode or "voiceover").strip().lower() == "music-sfx"
        else DEFAULT_DURATION_VOICEOVER
    )
    return float(table.get(scene_type, 2.4 if table is DEFAULT_DURATION_MUSIC_ONLY else 4.0))


def _hex_to_rgb01(hex_color: str) -> tuple[float, float, float]:
    clean = normalize_hex(hex_color, "#E03A2E")[1:]
    return (
        int(clean[0:2], 16) / 255.0,
        int(clean[2:4], 16) / 255.0,
        int(clean[4:6], 16) / 255.0,
    )


def _normalize_history_entry(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, str) and raw.strip():
        return {"palette_id": raw.strip()}
    if isinstance(raw, dict):
        out: dict[str, Any] = {}
        for k in (
            "palette_id",
            "paper_texture",
            "brush_style",
            "layout_variant",
            "blueprint_key",
            "fingerprint",
        ):
            val = raw.get(k)
            if isinstance(val, str) and val.strip():
                out[k] = val.strip()
        if out:
            return out
    return None


def _default_auto_palette_id(accent: str) -> str:
    r, g, b = _hex_to_rgb01(accent)
    h, s, _v = colorsys.rgb_to_hsv(r, g, b)
    if s < 0.14:
        return GRUNGE_PALETTE_PRESETS[0]["id"]
    if 0.25 <= h <= 0.48:
        return "newsprint-emerald"
    if 0.52 <= h <= 0.74:
        return "cream-cobalt"
    if 0.75 <= h <= 0.96:
        return "blush-plum"
    if 0.05 <= h <= 0.14:
        return "sand-terracotta"
    return "vermilion-paper"


def build_grunge_palette(
    brand_accent: str | None = None,
    *,
    palette_id: str = "auto",
    variation_seed: int = 1,
    use_preset_accent: bool = False,
) -> dict[str, Any]:
    """Sinh bảng màu Editorial Light Grunge có độ tương phản cao từ màu web hoặc preset."""
    chosen = next(
        (p for p in GRUNGE_PALETTE_PRESETS if p["id"] == palette_id),
        None,
    )
    if chosen is None:
        if palette_id == "auto" and variation_seed <= 1 and brand_accent:
            target_id = _default_auto_palette_id(brand_accent)
            chosen = next(
                (p for p in GRUNGE_PALETTE_PRESETS if p["id"] == target_id),
                GRUNGE_PALETTE_PRESETS[0],
            )
        else:
            chosen = GRUNGE_PALETTE_PRESETS[
                max(0, int(variation_seed) - 1) % len(GRUNGE_PALETTE_PRESETS)
            ]

    fallback_accent = str(chosen["accent_alt"])
    if use_preset_accent or not str(brand_accent or "").strip():
        resolved_accent = fallback_accent
    else:
        resolved_accent = normalize_hex(str(brand_accent), fallback_accent)

    return {
        "id": str(chosen["id"]),
        "bg": str(chosen["bg"]),
        "ink": str(chosen["ink"]),
        "accent": resolved_accent,
        "paper_tint": str(chosen["paper_tint"]),
        "ink_soft": str(chosen["ink_soft"]),
        "is_dark": bool(chosen["is_dark"]),
    }


def _blueprint_key(blueprint: tuple[str, ...] | list[str]) -> str:
    return "|".join(str(s) for s in blueprint)


def pick_grunge_scene_blueprint(
    format_length: str = "standard",
    *,
    variation_seed: int = 1,
    recent_history: Sequence[dict[str, Any] | str] | None = None,
) -> tuple[str, ...]:
    """Chọn chuỗi phân cảnh `light-grunge` tránh lặp blueprint của video liền trước."""
    fmt = format_length if format_length in LIGHT_GRUNGE_ROTATING_BLUEPRINTS else "standard"
    variants = LIGHT_GRUNGE_ROTATING_BLUEPRINTS[fmt]
    norm_hist = [
        entry
        for raw in (recent_history or [])
        if (entry := _normalize_history_entry(raw)) is not None
    ]
    recent_bps = [str(h.get("blueprint_key") or "") for h in norm_hist if h.get("blueprint_key")]
    last_bp = recent_bps[-1] if recent_bps else ""

    if not norm_hist and variation_seed <= 1:
        return variants[0]

    base_idx = (max(0, int(variation_seed) - 1) + len(norm_hist)) % len(variants)
    best_bp = variants[base_idx]
    best_score = 10_000.0
    for offset in range(len(variants)):
        cand = variants[(base_idx + offset) % len(variants)]
        ckey = _blueprint_key(cand)
        score = float(offset) * 0.1
        if ckey == last_bp:
            score += 50.0
        score += float(recent_bps[-4:].count(ckey)) * 8.0
        if score < best_score:
            best_score = score
            best_bp = cand
    return best_bp


def pick_grunge_visual_style(
    brand_accent: str | None = None,
    *,
    palette_id: str = "auto",
    variation_seed: int = 1,
    recent_history: Sequence[dict[str, Any] | str] | None = None,
    salt: str = "",
) -> dict[str, Any]:
    """Chọn đồng thời 4 lớp (bảng màu + họa tiết giấy + nét cọ + bố cục) chống lặp."""
    accent = normalize_hex(brand_accent or "#E03A2E", "#E03A2E")
    norm_hist = [
        entry
        for raw in (recent_history or [])
        if (entry := _normalize_history_entry(raw)) is not None
    ]
    recent_palettes = [str(h.get("palette_id") or "") for h in norm_hist if h.get("palette_id")]
    recent_tex = [str(h.get("paper_texture") or "") for h in norm_hist if h.get("paper_texture")]
    recent_brush = [str(h.get("brush_style") or "") for h in norm_hist if h.get("brush_style")]
    recent_layouts = [
        str(h.get("layout_variant") or "") for h in norm_hist if h.get("layout_variant")
    ]
    recent_fps = {str(h.get("fingerprint") or "") for h in norm_hist if h.get("fingerprint")}

    digest = hashlib.sha256(f"{salt}|{variation_seed}|{len(norm_hist)}".encode()).digest()
    seed_offset = int.from_bytes(digest[:4], "big")

    explicit = next((p for p in GRUNGE_PALETTE_PRESETS if p["id"] == palette_id), None)
    if explicit is not None:
        chosen_pid = str(explicit["id"])
        use_preset_accent = chosen_pid != "vermilion-paper"
    elif not norm_hist and variation_seed <= 1:
        chosen_pid = _default_auto_palette_id(accent)
        use_preset_accent = False
    else:
        last_pid = recent_palettes[-1] if recent_palettes else ""
        start_i = (max(0, int(variation_seed) - 1) + len(norm_hist) + (seed_offset % 3)) % len(
            GRUNGE_PALETTE_PRESETS
        )
        best_pid = str(GRUNGE_PALETTE_PRESETS[start_i]["id"])
        best_score = 10_000.0
        for off in range(len(GRUNGE_PALETTE_PRESETS)):
            cand = GRUNGE_PALETTE_PRESETS[(start_i + off) % len(GRUNGE_PALETTE_PRESETS)]
            cid = str(cand["id"])
            score = float(off) * 0.1
            if cid == last_pid:
                score += 60.0
            score += float(recent_palettes[-5:].count(cid)) * 10.0
            if score < best_score:
                best_score = score
                best_pid = cid
        chosen_pid = best_pid
        use_preset_accent = chosen_pid != _default_auto_palette_id(accent)

    def _pick_dim(options: tuple[str, ...], recent_vals: list[str], dim_salt: int) -> str:
        last_v = recent_vals[-1] if recent_vals else ""
        if not norm_hist and variation_seed <= 1:
            return options[0]
        start = (max(0, int(variation_seed) - 1) + len(norm_hist) + dim_salt) % len(options)
        best_v = options[start]
        best_s = 10_000.0
        for off in range(len(options)):
            cand = options[(start + off) % len(options)]
            sc = float(off) * 0.1
            if cand == last_v:
                sc += 50.0
            sc += float(recent_vals[-4:].count(cand)) * 7.0
            if sc < best_s:
                best_s = sc
                best_v = cand
        return best_v

    paper_texture = _pick_dim(
        GRUNGE_PAPER_TEXTURES, recent_tex, digest[4] % len(GRUNGE_PAPER_TEXTURES)
    )
    brush_style = _pick_dim(GRUNGE_BRUSH_STYLES, recent_brush, digest[5] % len(GRUNGE_BRUSH_STYLES))
    layout_variant = _pick_dim(
        GRUNGE_LAYOUT_VARIANTS, recent_layouts, digest[6] % len(GRUNGE_LAYOUT_VARIANTS)
    )

    fp = f"{chosen_pid}:{paper_texture}:{brush_style}:{layout_variant}"
    if fp in recent_fps and len(GRUNGE_PAPER_TEXTURES) > 1:
        idx_t = (GRUNGE_PAPER_TEXTURES.index(paper_texture) + 1) % len(GRUNGE_PAPER_TEXTURES)
        paper_texture = GRUNGE_PAPER_TEXTURES[idx_t]
        fp = f"{chosen_pid}:{paper_texture}:{brush_style}:{layout_variant}"

    palette = build_grunge_palette(
        accent,
        palette_id=chosen_pid,
        variation_seed=variation_seed,
        use_preset_accent=use_preset_accent,
    )
    return {
        "palette": palette,
        "palette_id": chosen_pid,
        "paper_texture": paper_texture,
        "brush_style": brush_style,
        "layout_variant": layout_variant,
        "fingerprint": fp,
    }


def extract_grunge_history_from_jobs(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Trích lịch sử biến thể `light-grunge` từ các job video đã hoàn thành trong DB."""
    history: list[dict[str, Any]] = []
    for row in jobs:
        if not isinstance(row, dict):
            continue
        manifest = row.get("result_manifest")
        if not isinstance(manifest, dict) or manifest.get("template") != "light-grunge":
            continue
        vs = manifest.get("visual_style")
        pal = manifest.get("palette")
        scenes = manifest.get("scenes")
        entry: dict[str, Any] = {}
        if isinstance(vs, dict):
            for k in (
                "palette_id",
                "paper_texture",
                "brush_style",
                "layout_variant",
                "blueprint_key",
                "fingerprint",
            ):
                val = vs.get(k)
                if isinstance(val, str) and val.strip():
                    entry[k] = val.strip()
        if "palette_id" not in entry and isinstance(pal, dict) and pal.get("id"):
            entry["palette_id"] = str(pal["id"])
        if "blueprint_key" not in entry and isinstance(scenes, list) and scenes:
            st_list = [str(s.get("scene_type") or "") for s in scenes if isinstance(s, dict)]
            if st_list:
                entry["blueprint_key"] = _blueprint_key(st_list)
        if entry:
            history.append(entry)
    return list(reversed(history))[-12:]


def load_local_grunge_history(
    history_key: str, *, store_dir: Path | None = None
) -> list[dict[str, Any]]:
    if store_dir is None:
        return []
    path = store_dir / GRUNGE_HISTORY_FILENAME
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            rows = raw.get(history_key) or []
            if isinstance(rows, list):
                out: list[dict[str, Any]] = []
                for item in rows:
                    norm = _normalize_history_entry(item)
                    if norm is not None:
                        out.append(norm)
                return out[-12:]
    except Exception:  # noqa: BLE001
        return []
    return []


def record_local_grunge_history(
    history_key: str,
    entry: dict[str, Any] | str,
    *,
    store_dir: Path | None = None,
) -> None:
    if store_dir is None:
        return
    norm = _normalize_history_entry(entry)
    if norm is None:
        return
    try:
        store_dir.mkdir(parents=True, exist_ok=True)
        path = store_dir / GRUNGE_HISTORY_FILENAME
        data: dict[str, Any] = {}
        if path.is_file():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        rows = data.get(history_key)
        seq = list(rows) if isinstance(rows, list) else []
        seq.append(norm)
        data[history_key] = seq[-12:]
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


LIGHT_GRUNGE_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["summary", "scenes"],
    "properties": {
        "summary": {"type": "string"},
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["scene_id", "scene_type", "narration", "data"],
                "properties": {
                    "scene_id": {"type": "string"},
                    "scene_type": {"type": "string"},
                    "narration": {"type": "string"},
                    "data": {"type": "object"},
                },
            },
        },
    },
}


def _host_from_url(url: str, fallback: str) -> str:
    try:
        host = urlparse(url).hostname or ""
        host = re.sub(r"^www\.", "", host).strip()
        if host:
            return host
    except ValueError:
        pass
    return fallback


def _compact_pkb(pkb: dict[str, Any]) -> dict[str, Any]:
    id_raw = pkb.get("identity")
    identity: dict[str, Any] = id_raw if isinstance(id_raw, dict) else {}
    id_name = identity.get("name")
    id_tag = identity.get("tagline")
    features = [
        {
            "name": str(item.get("name") or "").strip()[:48],
            "description": str(item.get("description") or "").strip()[:110],
        }
        for item in (pkb.get("features") or [])[:8]
        if isinstance(item, dict) and str(item.get("name") or "").strip()
    ]
    audiences = [
        str(a.get("text") or a.get("name") or "").strip()[:40]
        for a in (pkb.get("audiences") or [])[:4]
        if isinstance(a, dict) and str(a.get("text") or a.get("name") or "").strip()
    ]
    usps = [
        str(u.get("text") or "").strip()[:100]
        for u in (pkb.get("usp") or [])[:4]
        if isinstance(u, dict) and str(u.get("text") or "").strip()
    ]
    pr_raw = pkb.get("pricing")
    pricing: dict[str, Any] = pr_raw if isinstance(pr_raw, dict) else {}
    plans = [
        {
            "name": str(p.get("name") or "").strip()[:28],
            "price": p.get("list_price"),
            "currency": p.get("currency"),
        }
        for p in (pricing.get("plans") or [])[:4]
        if isinstance(p, dict)
    ]
    return {
        "name": (id_name.get("value") if isinstance(id_name, dict) else "") or "",
        "tagline": (
            (id_tag.get("value") or id_tag.get("evidence")) if isinstance(id_tag, dict) else ""
        )
        or "",
        "features": features,
        "audiences": audiences,
        "usp": usps,
        "pricing_plans": plans,
        "has_free_tier": bool(pricing.get("has_free_tier")),
    }


def _clean_str_list(raw: Any, fallback: list[str], *, limit: int, max_chars: int) -> list[str]:
    out: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            txt = str(item or "").strip()
            if txt:
                out.append(txt[:max_chars])
            if len(out) >= limit:
                break
    return out or [x[:max_chars] for x in fallback[:limit]]


def _clean_metrics_list(
    raw: Any, fallback: list[dict[str, str]], *, limit: int = 3
) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                val = str(item.get("value") or "").strip()[:12]
                lbl = str(item.get("label") or "").strip()[:22]
                if val and lbl:
                    out.append({"value": val, "label": lbl})
            if len(out) >= limit:
                break
    return out or fallback[:limit]


def _clean_steps_list(
    raw: Any, fallback: list[dict[str, str]], *, limit: int = 3
) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if isinstance(raw, list):
        for idx, item in enumerate(raw, start=1):
            if isinstance(item, dict):
                num = str(item.get("num") or f"0{idx}").strip()[:4]
                title = str(item.get("title") or "").strip()[:22]
                note = str(item.get("note") or "").strip()[:36]
                if title:
                    out.append({"num": num, "title": title, "note": note})
            if len(out) >= limit:
                break
    return out or fallback[:limit]


def sanitize_grunge_scene(
    scene: dict[str, Any],
    *,
    index: int,
    expected_type: str,
    product_name: str,
    domain: str,
    language: str,
    aspect_ratio: str,
    audio_mode: str = "voiceover",
) -> dict[str, Any]:
    """Chuẩn hóa payload cho từng phân cảnh Light Grunge, khóa chữ gọn sắc nét."""
    st = str(scene.get("scene_type") or expected_type).strip()
    if st not in LIGHT_GRUNGE_SCENE_TYPES:
        st = expected_type

    is_en = language == "en"
    mode = "music-sfx" if str(audio_mode).strip().lower() == "music-sfx" else "voiceover"
    raw_data = scene.get("data")
    data: dict[str, Any] = dict(raw_data) if isinstance(raw_data, dict) else {}

    narration = str(scene.get("narration") or "").strip()[:220]
    default_dur = default_scene_duration(st, mode)
    raw_dur = scene.get("duration_s")
    if mode == "music-sfx":
        dur = float(raw_dur) if raw_dur is not None else default_dur
        dur = max(1.6, min(3.4, round(dur, 2)))
    else:
        dur = float(raw_dur) if raw_dur is not None else default_dur
        dur = max(2.2, min(8.5, round(dur, 2)))

    if st == "grunge_title_intro":
        data["kicker"] = enforce_text_budget(
            str(data.get("kicker") or ("Editorial Review" if is_en else "Đánh giá nhanh")),
            slot_role="kicker",
            aspect_ratio=aspect_ratio,
            max_words=3,
            max_chars=20,
        )
        data["title_main"] = enforce_text_budget(
            str(data.get("title_main") or product_name),
            slot_role="word_punch",
            aspect_ratio=aspect_ratio,
            max_words=2,
            max_chars=16,
        )
        data["title_accent"] = enforce_text_budget(
            str(data.get("title_accent") or ("In Focus" if is_en else "Tinh Gọn")),
            slot_role="word_punch",
            aspect_ratio=aspect_ratio,
            max_words=2,
            max_chars=16,
        )
        data["subtitle"] = str(data.get("subtitle") or ("Intro" if is_en else "Mở đầu")).strip()[
            :18
        ]
    elif st == "ink_stagger_problem":
        default_words = (
            ["Stop", "wasting", "hours", "on", "manual", "work"]
            if is_en
            else ["Đừng", "tốn", "thêm", "giờ", "làm", "thủ công"]
        )
        raw_words = data.get("words")
        if isinstance(raw_words, str):
            raw_words = raw_words.split()
        words = _clean_str_list(raw_words, default_words, limit=6, max_chars=14)
        if len(words) < 3:
            words = default_words[:5]
        data["words"] = words
        accent_word = str(data.get("accent_word") or words[min(1, len(words) - 1)]).strip()[:14]
        data["accent_word"] = accent_word
        data["sub_note"] = enforce_text_budget(
            str(data.get("sub_note") or ("for clarity" if is_en else "cho nhịp làm việc mới")),
            slot_role="kicker",
            aspect_ratio=aspect_ratio,
            max_words=4,
            max_chars=26,
        )
    elif st == "marquee_frame_feature":
        data["top_label"] = enforce_text_budget(
            str(data.get("top_label") or ("Begin" if is_en else "Bắt đầu")),
            slot_role="kicker",
            aspect_ratio=aspect_ratio,
            max_words=3,
            max_chars=20,
        )
        data["marquee_text"] = str(
            data.get("marquee_text") or ("ZERO SETUP" if is_en else "KHÔNG RƯỜM RÀ")
        ).strip()[:22]
    elif st == "bracket_brush_reveal":
        data["keyword"] = str(data.get("keyword") or ("ELEGANT" if is_en else "TINH TẾ")).strip()[
            :16
        ]
        data["caption"] = enforce_text_budget(
            str(data.get("caption") or ("Smart UI" if is_en else "Giao diện gọn")),
            slot_role="kicker",
            aspect_ratio=aspect_ratio,
            max_words=4,
            max_chars=24,
        )
    elif st == "highlight_ribbon_quote":
        data["lead_text"] = enforce_text_budget(
            str(data.get("lead_text") or ("Easy and quick" if is_en else "Nhanh gọn mỗi")),
            slot_role="headline",
            aspect_ratio=aspect_ratio,
            max_words=4,
            max_chars=24,
        )
        data["accent_text"] = enforce_text_budget(
            str(data.get("accent_text") or ("to launch" if is_en else "thao tác")),
            slot_role="kicker",
            aspect_ratio=aspect_ratio,
            max_words=3,
            max_chars=18,
        )
    elif st == "shattered_collage_ui":
        data["label_top_right"] = enforce_text_budget(
            str(data.get("label_top_right") or ("Control" if is_en else "Kiểm soát")),
            slot_role="kicker",
            aspect_ratio=aspect_ratio,
            max_words=3,
            max_chars=18,
        )
        data["label_bottom_left"] = enforce_text_budget(
            str(data.get("label_bottom_left") or ("Visual" if is_en else "Trực quan")),
            slot_role="kicker",
            aspect_ratio=aspect_ratio,
            max_words=3,
            max_chars=18,
        )
    elif st == "braces_stack_usp":
        data["stack_word"] = (
            str(data.get("stack_word") or ("STYLISH" if is_en else "MƯỢT MÀ")).strip()[:12].upper()
        )
        data["sub_caption"] = enforce_text_budget(
            str(
                data.get("sub_caption") or (f"Built with {product_name}" if is_en else product_name)
            ),
            slot_role="kicker",
            aspect_ratio=aspect_ratio,
            max_words=4,
            max_chars=24,
        )
    elif st == "typo_wall_showcase":
        data["wall_word"] = (
            str(data.get("wall_word") or ("CRAFT" if is_en else "CHẤT")).strip()[:10].upper()
        )
        data["caption"] = enforce_text_budget(
            str(data.get("caption") or ("Live Workspace" if is_en else "Giao diện thực tế")),
            slot_role="kicker",
            aspect_ratio=aspect_ratio,
            max_words=4,
            max_chars=24,
        )
    elif st == "dual_word_tilt_gallery":
        data["top_word"] = (
            str(data.get("top_word") or ("EXCELLENT" if is_en else "CHUẨN MỰC"))
            .strip()[:12]
            .upper()
        )
        data["bottom_word"] = (
            str(data.get("bottom_word") or ("EFFORTLESS" if is_en else "TỨC THÌ"))
            .strip()[:12]
            .upper()
        )
    elif st == "polaroid_tape_steps":
        data["headline"] = enforce_text_budget(
            str(data.get("headline") or ("Three crisp steps" if is_en else "Ba bước gọn gàng")),
            slot_role="headline",
            aspect_ratio=aspect_ratio,
            max_words=4,
            max_chars=24,
        )
        default_steps = (
            [
                {"num": "01", "title": "Connect", "note": "Paste URL or workspace"},
                {"num": "02", "title": "Refine", "note": "AI extracts real structure"},
                {"num": "03", "title": "Publish", "note": "Ready in minutes"},
            ]
            if is_en
            else [
                {"num": "01", "title": "Kết nối", "note": "Nhập dữ liệu trong 1 bước"},
                {"num": "02", "title": "Tinh chỉnh", "note": "Tự động sắp xếp gọn gàng"},
                {"num": "03", "title": "Xuất bản", "note": "Sẵn sàng chia sẻ ngay"},
            ]
        )
        data["steps"] = _clean_steps_list(data.get("steps"), default_steps, limit=3)
    elif st == "zine_metric_cutout":
        data["headline"] = enforce_text_budget(
            str(data.get("headline") or ("Measured impact" if is_en else "Hiệu quả đo được")),
            slot_role="headline",
            aspect_ratio=aspect_ratio,
            max_words=4,
            max_chars=24,
        )
        default_metrics = (
            [
                {"value": "3x", "label": "Faster setup"},
                {"value": "100%", "label": "Visual clarity"},
                {"value": "24/7", "label": "Ready sync"},
            ]
            if is_en
            else [
                {"value": "3x", "label": "Nhanh hơn mỗi ngày"},
                {"value": "100%", "label": "Rõ ràng từng bước"},
                {"value": "24/7", "label": "Sẵn sàng đồng bộ"},
            ]
        )
        data["metrics"] = _clean_metrics_list(data.get("metrics"), default_metrics, limit=3)
    elif st == "heart_ink_outro":
        data["closing_line"] = enforce_text_budget(
            str(
                data.get("closing_line")
                or ("All features are made with care" if is_en else "Mọi chi tiết đều chỉn chu")
            ),
            slot_role="subtitle",
            aspect_ratio=aspect_ratio,
            max_words=7,
            max_chars=44,
        )
        data["brand_name"] = str(data.get("brand_name") or product_name).strip()[:20]
        data["domain"] = str(data.get("domain") or domain).strip()[:36]

    if not narration:
        narration = f"Khám phá {product_name}." if not is_en else f"Discover {product_name}."

    return {
        "scene_id": str(scene.get("scene_id") or f"lg{index:02d}_{st}"),
        "scene_type": st,
        "narration": narration,
        "duration_s": dur,
        "data": data,
    }


def build_fallback_grunge_scenes(
    *,
    compact_pkb: dict[str, Any],
    domain: str,
    format_length: str = "standard",
    language: str = "vi",
    aspect_ratio: str = "9:16",
    audio_mode: str = "voiceover",
    blueprint: tuple[str, ...] | list[str] | None = None,
) -> list[dict[str, Any]]:
    """Tạo kịch bản dự phòng 100% bám dữ liệu PKB thật cho cả `voiceover` và `music-sfx`."""
    name = str(compact_pkb.get("name") or domain or "Sản phẩm").strip()
    tagline = str(compact_pkb.get("tagline") or "").strip()
    feats = [
        str(f.get("name") or "").strip()
        for f in (compact_pkb.get("features") or [])
        if isinstance(f, dict) and str(f.get("name") or "").strip()
    ]
    usps = [str(u).strip() for u in (compact_pkb.get("usp") or []) if str(u).strip()]

    is_en = language == "en"
    resolved_bp = (
        tuple(blueprint)
        if blueprint
        else LIGHT_GRUNGE_BLUEPRINTS.get(format_length, LIGHT_GRUNGE_BLUEPRINTS["standard"])
    )

    f1 = feats[0] if len(feats) > 0 else ("Smart Flow" if is_en else "Quy trình mượt")
    f2 = feats[1] if len(feats) > 1 else ("Live Sync" if is_en else "Đồng bộ nhanh")
    f3 = feats[2] if len(feats) > 2 else ("Clean UI" if is_en else "Giao diện gọn")
    u1 = usps[0] if usps else tagline or f1

    bank_vi: dict[str, dict[str, Any]] = {
        "grunge_title_intro": {
            "narration": f"Chào mừng bạn đến với {name}, trải nghiệm mới gọn gàng và sắc nét hơn.",
            "data": {
                "kicker": "Trải nghiệm mới",
                "title_main": name[:15],
                "title_accent": "Tinh Gọn",
                "subtitle": "Intro",
            },
        },
        "ink_stagger_problem": {
            "narration": f"Không còn rối rắm thủ công — {name} dọn gọn từng đầu việc phức tạp.",
            "data": {
                "words": ["Bớt", "rối", "rắm", "thủ công", "mỗi ngày"],
                "accent_word": "rối",
                "sub_note": "cho sự tập trung",
            },
        },
        "marquee_frame_feature": {
            "narration": f"Khởi chạy ngay với {f1} mà không cần cài đặt rườm rà.",
            "data": {
                "top_label": "Bắt đầu",
                "marquee_text": "KHÔNG CÀI ĐẶT",
            },
        },
        "bracket_brush_reveal": {
            "narration": f"Mọi thao tác trong {f1} đều được trình bày tinh tế và dễ nắm bắt.",
            "data": {
                "keyword": "TINH TẾ",
                "caption": f1[:22],
            },
        },
        "highlight_ribbon_quote": {
            "narration": f"Dễ dàng tinh chỉnh theo đúng nhịp làm việc của bạn cùng {f2}.",
            "data": {
                "lead_text": "Nhanh và dễ",
                "accent_text": "tinh chỉnh",
            },
        },
        "shattered_collage_ui": {
            "narration": (
                f"Từ {f2} đến {f3}, toàn bộ dữ liệu khớp nối trực quan trên một khung hình."
            ),
            "data": {
                "label_top_right": "Kiểm soát",
                "label_bottom_left": "Đồng bộ",
            },
        },
        "braces_stack_usp": {
            "narration": f"Điểm nhấn của {name}: {u1[:70]}.",
            "data": {
                "stack_word": "CHẤT RIÊNG",
                "sub_caption": name[:20],
            },
        },
        "typo_wall_showcase": {
            "narration": f"Ngôn ngữ thiết kế rõ ràng giúp {f1} nổi bật ngay từ cái nhìn đầu tiên.",
            "data": {
                "wall_word": "HIỆU QUẢ",
                "caption": f2[:22],
            },
        },
        "dual_word_tilt_gallery": {
            "narration": (
                "Vừa chuẩn mực về hiệu năng, vừa mượt mà trong từng chuyển động giao diện."
            ),
            "data": {
                "top_word": "CHUẨN MỰC",
                "bottom_word": "MƯỢT MÀ",
            },
        },
        "polaroid_tape_steps": {
            "narration": f"Chỉ ba bước gọn gàng để vận hành {f1}, {f2} và {f3} cùng {name}.",
            "data": {
                "headline": "Ba bước gọn gàng",
                "steps": [
                    {"num": "01", "title": f1[:20], "note": "Thiết lập trong vài giây"},
                    {"num": "02", "title": f2[:20], "note": "Tự động ghép nối dữ liệu"},
                    {"num": "03", "title": f3[:20], "note": "Sẵn sàng chia sẻ ngay"},
                ],
            },
        },
        "zine_metric_cutout": {
            "narration": f"Hiệu quả đo được rõ rệt ngay khi đưa {name} vào quy trình hàng ngày.",
            "data": {
                "headline": "Hiệu quả rõ rệt",
                "metrics": [
                    {"value": "3x", "label": f1[:20]},
                    {"value": "100%", "label": f2[:20]},
                    {"value": "24/7", "label": f3[:20]},
                ],
            },
        },
        "heart_ink_outro": {
            "narration": (
                f"Mọi chi tiết đều được trau chuốt kỹ lưỡng. Khám phá {name} tại {domain}."
            ),
            "data": {
                "closing_line": "Mọi chi tiết đều làm bằng tâm huyết",
                "brand_name": name[:18],
                "domain": domain,
            },
        },
    }

    bank_en: dict[str, dict[str, Any]] = {
        "grunge_title_intro": {
            "narration": f"Meet {name} — crisp editorial clarity built for modern workflows.",
            "data": {
                "kicker": "Editorial Intro",
                "title_main": name[:15],
                "title_accent": "In Focus",
                "subtitle": "Intro",
            },
        },
        "ink_stagger_problem": {
            "narration": f"Leave messy manual steps behind with {name}.",
            "data": {
                "words": ["A", "simpler", "way", "for", "clarity"],
                "accent_word": "simpler",
                "sub_note": "built for creativity",
            },
        },
        "marquee_frame_feature": {
            "narration": f"Begin immediately with {f1} and zero complex setup.",
            "data": {
                "top_label": "Begin",
                "marquee_text": "NO PLUGINS",
            },
        },
        "bracket_brush_reveal": {
            "narration": f"Every detail of {f1} feels sharp, fast, and unmistakable.",
            "data": {
                "keyword": "ELEGANT",
                "caption": f1[:22],
            },
        },
        "highlight_ribbon_quote": {
            "narration": f"Easy and quick to tailor {f2} to your daily flow.",
            "data": {
                "lead_text": "Easy and quick",
                "accent_text": "to edit",
            },
        },
        "shattered_collage_ui": {
            "narration": f"From {f2} to {f3}, every piece locks neatly into view.",
            "data": {
                "label_top_right": "Control",
                "label_bottom_left": "Color",
            },
        },
        "braces_stack_usp": {
            "narration": f"What sets {name} apart: {u1[:70]}.",
            "data": {
                "stack_word": "STYLISH",
                "sub_caption": name[:20],
            },
        },
        "typo_wall_showcase": {
            "narration": f"Bold typography meets a live interface built around {f1}.",
            "data": {
                "wall_word": "TYPO",
                "caption": f2[:22],
            },
        },
        "dual_word_tilt_gallery": {
            "narration": "Excellent speed underneath, effortless beauty right on top.",
            "data": {
                "top_word": "EXCELLENT",
                "bottom_word": "BEAUTIFUL",
            },
        },
        "polaroid_tape_steps": {
            "narration": f"Three clean steps combining {f1}, {f2}, and {f3} inside {name}.",
            "data": {
                "headline": "Three clean steps",
                "steps": [
                    {"num": "01", "title": f1[:20], "note": "Instant project start"},
                    {"num": "02", "title": f2[:20], "note": "Structured smart flow"},
                    {"num": "03", "title": f3[:20], "note": "Ship with confidence"},
                ],
            },
        },
        "zine_metric_cutout": {
            "narration": f"Real momentum you can measure across {name} every single day.",
            "data": {
                "headline": "Measured impact",
                "metrics": [
                    {"value": "3x", "label": f1[:20]},
                    {"value": "100%", "label": f2[:20]},
                    {"value": "24/7", "label": f3[:20]},
                ],
            },
        },
        "heart_ink_outro": {
            "narration": f"All elements are made with love. Try {name} today at {domain}.",
            "data": {
                "closing_line": "All elements are made with love",
                "brand_name": name[:18],
                "domain": domain,
            },
        },
    }

    bank = bank_en if is_en else bank_vi
    out: list[dict[str, Any]] = []
    for idx, st in enumerate(resolved_bp, start=1):
        raw = dict(bank[st])
        raw["scene_id"] = f"lg{idx:02d}_{st}"
        raw["scene_type"] = st
        out.append(
            sanitize_grunge_scene(
                raw,
                index=idx,
                expected_type=st,
                product_name=name,
                domain=domain,
                language=language,
                aspect_ratio=aspect_ratio,
                audio_mode=audio_mode,
            )
        )
    return out


async def generate_light_grunge_script(
    *,
    pkb: dict[str, Any],
    product: dict[str, Any],
    format_length: str = "standard",
    aspect_ratio: str = "9:16",
    language: str = "vi",
    audio_mode: str = "voiceover",
    palette_id: str = "auto",
    variation_seed: int = 1,
    detected_brand_color: str | None = None,
    previous_summary: str | None = None,
    recent_history: Sequence[dict[str, Any] | str] | None = None,
) -> dict[str, Any]:
    """Gọi LLM sinh kịch bản `light-grunge` + phối 4 lớp biến thể thị giác chống lặp."""
    fmt = format_length if format_length in LIGHT_GRUNGE_BLUEPRINTS else "standard"
    lang = normalize_language(language, default="vi")
    ratio = "16:9" if str(aspect_ratio or "9:16").strip() == "16:9" else "9:16"
    mode = (
        "music-sfx"
        if str(audio_mode or "voiceover").strip().lower() == "music-sfx"
        else "voiceover"
    )
    seed = max(1, int(variation_seed))

    compact = _compact_pkb(pkb)
    product_name = (
        str(compact.get("name") or "").strip()
        or str(product.get("name") or "").strip()
        or "Sản phẩm"
    )
    compact["name"] = product_name
    website_url = str(product.get("website_url") or "").strip()
    domain = _host_from_url(website_url, product_name.lower().replace(" ", "") + ".com")

    blueprint = pick_grunge_scene_blueprint(
        fmt,
        variation_seed=seed,
        recent_history=recent_history,
    )
    bp_key = _blueprint_key(blueprint)

    visual_pack = pick_grunge_visual_style(
        detected_brand_color,
        palette_id=palette_id,
        variation_seed=seed,
        recent_history=recent_history,
        salt=f"{product.get('id') or domain}:{fmt}:{ratio}",
    )
    palette = visual_pack["palette"]
    visual_style = {
        "palette_id": visual_pack["palette_id"],
        "paper_texture": visual_pack["paper_texture"],
        "brush_style": visual_pack["brush_style"],
        "layout_variant": visual_pack["layout_variant"],
        "blueprint_key": bp_key,
        "fingerprint": visual_pack["fingerprint"],
    }

    fallback_scenes = build_fallback_grunge_scenes(
        compact_pkb=compact,
        domain=domain,
        format_length=fmt,
        language=lang,
        aspect_ratio=ratio,
        audio_mode=mode,
        blueprint=blueprint,
    )

    if lang == "vi":
        lang_instruction = (
            "Viết bằng Tiếng Việt sắc nét theo phong cách tạp chí/editorial hiện đại."
        )
    elif lang == "en":
        lang_instruction = "Write in sharp, editorial magazine-style English."
    else:
        lang_instruction = script_language_prompt_rule(lang)
    narration_rule = (
        "- `narration`: 1 câu gọn giàu nhịp điệu (8-18 từ) cho 1 giọng đọc TTS liền mạch."
        if mode == "voiceover"
        else "- `narration`: ghi chú nhịp 4-8 từ siêu ngắn (nhạc nhịp nhanh không lời đọc)."
    )
    scene_guide = "\n".join(
        f"  {i + 1}. scene_id='lg{i + 1:02d}_{st}', scene_type='{st}'"
        for i, st in enumerate(blueprint)
    )
    system_prompt = (
        "Bạn là Giám đốc Sáng tạo viết kịch bản video 'Light Grunge Editorial' "
        "(nền giấy grunge, chữ Serif đậm nét, vệt cọ sơn, nét mực vẽ tay). "
        "Chỉ dùng sự thật từ PKB.\n"
        f"{lang_instruction}\n"
        "Quy tắc cứng:\n"
        "- Trả về đúng danh sách scenes theo thứ tự scene_type được chỉ định.\n"
        f"{narration_rule}\n"
        "- Chữ hiển thị trong `data` phải CỰC NGẮN (1-5 từ) đúng thẩm mỹ tạp chí:\n"
        "  * grunge_title_intro: {kicker, title_main, title_accent, subtitle}\n"
        "  * ink_stagger_problem: {words: [4-6 từ rời], accent_word, sub_note}\n"
        "  * marquee_frame_feature: {top_label, marquee_text (<=18 ký tự IN HOA)}\n"
        "  * bracket_brush_reveal: {keyword (1-2 từ IN HOA), caption}\n"
        "  * highlight_ribbon_quote: {lead_text (<=22 ký tự), accent_text (<=16 ký tự)}\n"
        "  * shattered_collage_ui: {label_top_right (1-2 từ), label_bottom_left (1-2 từ)}\n"
        "  * braces_stack_usp: {stack_word (1 từ IN HOA <=12 ký tự), sub_caption}\n"
        "  * typo_wall_showcase: {wall_word (1 từ IN HOA <=10 ký tự), caption}\n"
        "  * dual_word_tilt_gallery: {top_word (1 từ IN HOA), bottom_word (1 từ IN HOA)}\n"
        "  * polaroid_tape_steps: {headline, steps: [{num, title, note} x3]}\n"
        "  * zine_metric_cutout: {headline, metrics: [{value, label} x3]}\n"
        "  * heart_ink_outro: {closing_line (<=40 ký tự), brand_name, domain}\n"
    )
    user_prompt = (
        f"Sản phẩm: {product_name} ({domain})\n"
        f"PKB: {json.dumps(compact, ensure_ascii=False)}\n"
        f"Tỷ lệ: {ratio} · Chế độ âm thanh: {mode} · Seed #{seed} · "
        f"Visual: {visual_style['fingerprint']}\n"
        + (f"Tránh lặp lại góc cũ: {previous_summary}\n" if previous_summary else "")
        + f"Danh sách {len(blueprint)} cảnh:\n{scene_guide}"
    )

    scenes = fallback_scenes
    summary = (
        f"Light Grunge Editorial ({palette['id']} · {visual_style['paper_texture']}) "
        f"cho {product_name}."
        if lang == "vi"
        else (
            f"Light Grunge Editorial ({palette['id']} · {visual_style['paper_texture']}) "
            f"for {product_name}."
        )
    )
    used_llm = False

    try:
        llm = make_llm()
        resp = await llm.generate_json(
            step="light_grunge_script",
            system=system_prompt,
            prompt=user_prompt,
            response_schema=LIGHT_GRUNGE_RESPONSE_SCHEMA,
        )
        raw_obj = resp.data if isinstance(resp.data, dict) else None
        if isinstance(raw_obj, dict) and isinstance(raw_obj.get("scenes"), list):
            raw_scenes = [s for s in raw_obj["scenes"] if isinstance(s, dict)]
            if raw_scenes:
                assembled: list[dict[str, Any]] = []
                for idx, st in enumerate(blueprint, start=1):
                    src = (
                        raw_scenes[idx - 1]
                        if idx - 1 < len(raw_scenes)
                        else fallback_scenes[idx - 1]
                    )
                    assembled.append(
                        sanitize_grunge_scene(
                            src,
                            index=idx,
                            expected_type=st,
                            product_name=product_name,
                            domain=domain,
                            language=lang,
                            aspect_ratio=ratio,
                            audio_mode=mode,
                        )
                    )
                scenes = assembled
                used_llm = True
                if isinstance(raw_obj.get("summary"), str) and raw_obj["summary"].strip():
                    summary = raw_obj["summary"].strip()[:240]
    except Exception as exc:  # noqa: BLE001
        log.warning("light-grunge LLM fallback sang PKB: %s", exc)

    return {
        "template": "light-grunge",
        "product_name": product_name,
        "domain": domain,
        "language": lang,
        "format_length": fmt,
        "aspect_ratio": ratio,
        "audio_mode": mode,
        "detected_brand_color": palette["accent"],
        "palette": palette,
        "visual_style": visual_style,
        "summary": summary,
        "used_llm": used_llm,
        "llm_used": used_llm,
        "scenes": scenes,
    }
