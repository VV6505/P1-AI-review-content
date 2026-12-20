"""AI sinh kịch bản & hệ biến thể thị giác 4 lớp cho template `brand-ribbon`.

Lấy cảm hứng từ dòng phim thương hiệu Kinetic Ribbon / Design Anthem (DoorDash *Design Connects*):
- 4 lớp biến thể tự động chống trùng lặp giữa các video liên tiếp:
  1. Bảng màu (6 bộ nền sáng/tối tương phản + 5 dải ruy-băng phẳng).
  2. Họa tiết nền (`clean`, `dots`, `grid`, `radial-tint`).
  3. Phong cách khung thẻ (`pill-soft`, `brutal-ink`, `outline-accent`).
  4. Hướng quét & bố cục khung hình (`sweep-ltr`, `sweep-rtl`, `diagonal-bold`).
- Kho 12 phân cảnh biểu tượng xoay vòng blueprint theo lịch sử render gần nhất:
  8 cảnh kinh điển (`ribbon_wipe_intro`, `ribbon_nodes`, `quad_mask_gallery`, `dark_ui_strip`,
  `pill_portal_burst`, `ribbon_wave_stack`, `cursor_radius_toast`, `complex_to_simple_outro`)
  + 4 cảnh kinetic mới (`ribbon_split_kpi`, `ticker_marquee_showcase`, `cursor_checklist_build`,
  `heart_ribbon_mosaic`).
- Hỗ trợ đầy đủ cả `16:9` và `9:16`, 1 giọng đọc TTS liền mạch (`vi` / `en`).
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

log = logging.getLogger("worker.render.brand_ribbon_script_gen")

BRAND_RIBBON_SCENE_TYPES: tuple[str, ...] = (
    "ribbon_wipe_intro",
    "ribbon_nodes",
    "quad_mask_gallery",
    "dark_ui_strip",
    "pill_portal_burst",
    "ribbon_wave_stack",
    "cursor_radius_toast",
    "complex_to_simple_outro",
    "ribbon_split_kpi",
    "ticker_marquee_showcase",
    "cursor_checklist_build",
    "heart_ribbon_mosaic",
)

BRAND_RIBBON_BLUEPRINTS: dict[str, tuple[str, ...]] = {
    "short": (
        "ribbon_wipe_intro",
        "quad_mask_gallery",
        "pill_portal_burst",
        "cursor_radius_toast",
        "complex_to_simple_outro",
    ),
    "standard": (
        "ribbon_wipe_intro",
        "ribbon_nodes",
        "quad_mask_gallery",
        "dark_ui_strip",
        "pill_portal_burst",
        "ribbon_wave_stack",
        "cursor_radius_toast",
        "complex_to_simple_outro",
    ),
    "full": (
        "ribbon_wipe_intro",
        "ribbon_nodes",
        "quad_mask_gallery",
        "dark_ui_strip",
        "pill_portal_burst",
        "ribbon_wave_stack",
        "cursor_radius_toast",
        "complex_to_simple_outro",
    ),
}

BRAND_RIBBON_ROTATING_BLUEPRINTS: dict[str, tuple[tuple[str, ...], ...]] = {
    "short": (
        BRAND_RIBBON_BLUEPRINTS["short"],
        (
            "ribbon_wipe_intro",
            "ticker_marquee_showcase",
            "ribbon_split_kpi",
            "cursor_checklist_build",
            "complex_to_simple_outro",
        ),
        (
            "ribbon_wipe_intro",
            "heart_ribbon_mosaic",
            "dark_ui_strip",
            "ribbon_wave_stack",
            "complex_to_simple_outro",
        ),
        (
            "ribbon_wipe_intro",
            "ribbon_nodes",
            "ribbon_split_kpi",
            "ticker_marquee_showcase",
            "complex_to_simple_outro",
        ),
    ),
    "standard": (
        BRAND_RIBBON_BLUEPRINTS["standard"],
        (
            "ribbon_wipe_intro",
            "ticker_marquee_showcase",
            "ribbon_split_kpi",
            "cursor_checklist_build",
            "pill_portal_burst",
            "heart_ribbon_mosaic",
            "dark_ui_strip",
            "complex_to_simple_outro",
        ),
        (
            "ribbon_wipe_intro",
            "heart_ribbon_mosaic",
            "ribbon_nodes",
            "ribbon_split_kpi",
            "quad_mask_gallery",
            "cursor_checklist_build",
            "cursor_radius_toast",
            "complex_to_simple_outro",
        ),
        (
            "ribbon_wipe_intro",
            "dark_ui_strip",
            "ticker_marquee_showcase",
            "ribbon_wave_stack",
            "cursor_checklist_build",
            "ribbon_split_kpi",
            "heart_ribbon_mosaic",
            "complex_to_simple_outro",
        ),
    ),
    "full": (
        BRAND_RIBBON_BLUEPRINTS["full"],
        (
            "ribbon_wipe_intro",
            "ticker_marquee_showcase",
            "ribbon_split_kpi",
            "cursor_checklist_build",
            "pill_portal_burst",
            "heart_ribbon_mosaic",
            "dark_ui_strip",
            "complex_to_simple_outro",
        ),
        (
            "ribbon_wipe_intro",
            "heart_ribbon_mosaic",
            "ribbon_nodes",
            "ribbon_split_kpi",
            "quad_mask_gallery",
            "cursor_checklist_build",
            "cursor_radius_toast",
            "complex_to_simple_outro",
        ),
        (
            "ribbon_wipe_intro",
            "dark_ui_strip",
            "ticker_marquee_showcase",
            "ribbon_wave_stack",
            "cursor_checklist_build",
            "ribbon_split_kpi",
            "heart_ribbon_mosaic",
            "complex_to_simple_outro",
        ),
    ),
}

DEFAULT_DURATION_BY_SCENE: dict[str, float] = {
    "ribbon_wipe_intro": 3.2,
    "ribbon_nodes": 4.2,
    "quad_mask_gallery": 3.8,
    "dark_ui_strip": 4.8,
    "pill_portal_burst": 4.6,
    "ribbon_wave_stack": 4.6,
    "cursor_radius_toast": 4.4,
    "complex_to_simple_outro": 5.2,
    "ribbon_split_kpi": 4.4,
    "ticker_marquee_showcase": 4.2,
    "cursor_checklist_build": 4.4,
    "heart_ribbon_mosaic": 4.4,
}

# 6 bộ nền thương hiệu tương phản rõ rệt (tự xoay vòng khi palette_preset == "auto")
RIBBON_PALETTE_PRESETS: tuple[dict[str, str], ...] = (
    {
        "id": "doordash-plum",
        "light_bg": "#F5F4F2",
        "dark_bg": "#4B0436",
        "ink": "#3B062B",
        "accent_alt": "#FF3008",
        "c2": "#7AD7FF",
        "c3": "#F4D03F",
        "c4": "#FFB8F0",
    },
    {
        "id": "studio-indigo",
        "light_bg": "#F5F6FA",
        "dark_bg": "#15123D",
        "ink": "#15123D",
        "accent_alt": "#4F46E5",
        "c2": "#5CE1E6",
        "c3": "#FFD166",
        "c4": "#F9A8D4",
    },
    {
        "id": "editorial-emerald",
        "light_bg": "#F4F6F3",
        "dark_bg": "#0B2E26",
        "ink": "#0B2E26",
        "accent_alt": "#10B981",
        "c2": "#7DD3FC",
        "c3": "#FACC15",
        "c4": "#FDBA74",
    },
    {
        "id": "warm-burgundy",
        "light_bg": "#F7F4F1",
        "dark_bg": "#2B0F1A",
        "ink": "#2B0F1A",
        "accent_alt": "#E11D48",
        "c2": "#67E8F9",
        "c3": "#FDE047",
        "c4": "#E9B8FF",
    },
    {
        "id": "cobalt-pop",
        "light_bg": "#F1F5FD",
        "dark_bg": "#0B1C48",
        "ink": "#0B1C48",
        "accent_alt": "#2563EB",
        "c2": "#38BDF8",
        "c3": "#FBBF24",
        "c4": "#F472B6",
    },
    {
        "id": "terracotta-noir",
        "light_bg": "#FBF5EE",
        "dark_bg": "#16161C",
        "ink": "#1D1B22",
        "accent_alt": "#E05A2B",
        "c2": "#2DD4BF",
        "c3": "#FCD34D",
        "c4": "#C084FC",
    },
)

RIBBON_BG_PATTERNS: tuple[str, ...] = ("clean", "dots", "grid", "radial-tint")
RIBBON_CARD_STYLES: tuple[str, ...] = ("pill-soft", "brutal-ink", "outline-accent")
RIBBON_LAYOUT_VARIANTS: tuple[str, ...] = ("sweep-ltr", "sweep-rtl", "diagonal-bold")

RIBBON_HISTORY_FILENAME = "_brand_ribbon_history.json"


def _hex_to_rgb01(hex_color: str) -> tuple[float, float, float]:
    clean = normalize_hex(hex_color, "#FF3008")[1:]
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
            "bg_pattern",
            "card_style",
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
    h, _s, _v = colorsys.rgb_to_hsv(r, g, b)
    if 0.25 <= h <= 0.48:
        return RIBBON_PALETTE_PRESETS[2]["id"]
    if 0.52 <= h <= 0.75:
        return RIBBON_PALETTE_PRESETS[1]["id"]
    return RIBBON_PALETTE_PRESETS[0]["id"]


def build_ribbon_palette(
    brand_accent: str | None = None,
    *,
    palette_id: str = "auto",
    variation_seed: int = 1,
    use_preset_accent: bool = False,
) -> dict[str, Any]:
    """Sinh bảng màu ruy-băng đa sắc có độ tương phản cao từ màu thương hiệu hoặc bộ preset."""
    accent = normalize_hex(brand_accent or "#FF3008", "#FF3008")
    chosen = next(
        (p for p in RIBBON_PALETTE_PRESETS if p["id"] == palette_id),
        None,
    )
    if chosen is None:
        if palette_id == "auto" and variation_seed == 1:
            target_id = _default_auto_palette_id(accent)
            chosen = next(
                (p for p in RIBBON_PALETTE_PRESETS if p["id"] == target_id),
                RIBBON_PALETTE_PRESETS[0],
            )
        else:
            chosen = RIBBON_PALETTE_PRESETS[
                max(0, int(variation_seed) - 1) % len(RIBBON_PALETTE_PRESETS)
            ]

    resolved_accent = chosen["accent_alt"] if use_preset_accent else accent
    return {
        "id": chosen["id"],
        "light_bg": chosen["light_bg"],
        "dark_bg": chosen["dark_bg"],
        "ink": chosen["ink"],
        "accent": resolved_accent,
        "ribbon_colors": [
            chosen["dark_bg"],
            resolved_accent,
            chosen["c2"],
            chosen["c3"],
            chosen["c4"],
        ],
    }


def _blueprint_key(blueprint: tuple[str, ...] | list[str]) -> str:
    return "|".join(str(s) for s in blueprint)


def pick_ribbon_scene_blueprint(
    format_length: str = "standard",
    *,
    variation_seed: int = 1,
    recent_history: Sequence[dict[str, Any] | str] | None = None,
) -> tuple[str, ...]:
    """Chọn chuỗi phân cảnh `brand-ribbon` tránh lặp blueprint của video liền trước."""
    fmt = format_length if format_length in BRAND_RIBBON_ROTATING_BLUEPRINTS else "standard"
    variants = BRAND_RIBBON_ROTATING_BLUEPRINTS[fmt]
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


def pick_ribbon_visual_style(
    brand_accent: str | None = None,
    *,
    palette_id: str = "auto",
    variation_seed: int = 1,
    recent_history: Sequence[dict[str, Any] | str] | None = None,
    salt: str = "",
) -> dict[str, Any]:
    """Chọn đồng thời bộ màu + họa tiết nền + khung thẻ + hướng quét tránh lặp video gần nhất."""
    accent = normalize_hex(brand_accent or "#FF3008", "#FF3008")
    norm_hist = [
        entry
        for raw in (recent_history or [])
        if (entry := _normalize_history_entry(raw)) is not None
    ]
    recent_palettes = [str(h.get("palette_id") or "") for h in norm_hist if h.get("palette_id")]
    recent_bg = [str(h.get("bg_pattern") or "") for h in norm_hist if h.get("bg_pattern")]
    recent_cards = [str(h.get("card_style") or "") for h in norm_hist if h.get("card_style")]
    recent_layouts = [
        str(h.get("layout_variant") or "") for h in norm_hist if h.get("layout_variant")
    ]
    recent_fps = {str(h.get("fingerprint") or "") for h in norm_hist if h.get("fingerprint")}

    digest = hashlib.sha256(f"{salt}|{variation_seed}|{len(norm_hist)}".encode()).digest()
    seed_offset = int.from_bytes(digest[:4], "big")

    explicit = next((p for p in RIBBON_PALETTE_PRESETS if p["id"] == palette_id), None)
    if explicit is not None:
        chosen_pid = explicit["id"]
        use_preset_accent = False
    elif not norm_hist and variation_seed <= 1:
        chosen_pid = _default_auto_palette_id(accent)
        use_preset_accent = False
    else:
        last_pid = recent_palettes[-1] if recent_palettes else ""
        start_i = (max(0, int(variation_seed) - 1) + len(norm_hist) + (seed_offset % 3)) % len(
            RIBBON_PALETTE_PRESETS
        )
        best_pid = RIBBON_PALETTE_PRESETS[start_i]["id"]
        best_score = 10_000.0
        for off in range(len(RIBBON_PALETTE_PRESETS)):
            cand = RIBBON_PALETTE_PRESETS[(start_i + off) % len(RIBBON_PALETTE_PRESETS)]
            cid = cand["id"]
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

    bg_pattern = _pick_dim(RIBBON_BG_PATTERNS, recent_bg, digest[4] % len(RIBBON_BG_PATTERNS))
    card_style = _pick_dim(RIBBON_CARD_STYLES, recent_cards, digest[5] % len(RIBBON_CARD_STYLES))
    layout_variant = _pick_dim(
        RIBBON_LAYOUT_VARIANTS, recent_layouts, digest[6] % len(RIBBON_LAYOUT_VARIANTS)
    )

    fp = f"{chosen_pid}:{bg_pattern}:{card_style}:{layout_variant}"
    if fp in recent_fps and len(RIBBON_BG_PATTERNS) > 1:
        idx_bg = (RIBBON_BG_PATTERNS.index(bg_pattern) + 1) % len(RIBBON_BG_PATTERNS)
        bg_pattern = RIBBON_BG_PATTERNS[idx_bg]
        fp = f"{chosen_pid}:{bg_pattern}:{card_style}:{layout_variant}"

    palette = build_ribbon_palette(
        accent,
        palette_id=chosen_pid,
        variation_seed=variation_seed,
        use_preset_accent=use_preset_accent,
    )
    return {
        "palette": palette,
        "palette_id": chosen_pid,
        "bg_pattern": bg_pattern,
        "card_style": card_style,
        "layout_variant": layout_variant,
        "fingerprint": fp,
    }


def extract_ribbon_history_from_jobs(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Trích lịch sử biến thể `brand-ribbon` từ các job video đã hoàn thành trong DB."""
    history: list[dict[str, Any]] = []
    for row in jobs:
        if not isinstance(row, dict):
            continue
        manifest = row.get("result_manifest")
        if not isinstance(manifest, dict) or manifest.get("template") != "brand-ribbon":
            continue
        vs = manifest.get("visual_style")
        pal = manifest.get("palette")
        scenes = manifest.get("scenes")
        entry: dict[str, Any] = {}
        if isinstance(vs, dict):
            for k in (
                "palette_id",
                "bg_pattern",
                "card_style",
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


def load_local_ribbon_history(
    history_key: str, *, store_dir: Path | None = None
) -> list[dict[str, Any]]:
    if store_dir is None:
        return []
    path = store_dir / RIBBON_HISTORY_FILENAME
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


def record_local_ribbon_history(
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
        path = store_dir / RIBBON_HISTORY_FILENAME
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


RIBBON_RESPONSE_SCHEMA: dict[str, Any] = {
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
                val = str(item.get("value") or "").strip()[:14]
                lbl = str(item.get("label") or "").strip()[:24]
                if val and lbl:
                    out.append({"value": val, "label": lbl})
            if len(out) >= limit:
                break
    return out or fallback[:limit]


def sanitize_ribbon_scene(
    scene: dict[str, Any],
    *,
    index: int,
    expected_type: str,
    product_name: str,
    domain: str,
    language: str,
    aspect_ratio: str,
) -> dict[str, Any]:
    """Chuẩn hóa payload cho từng phân cảnh Brand Ribbon, khóa độ dài chữ chống tràn."""
    st = str(scene.get("scene_type") or expected_type).strip()
    if st not in BRAND_RIBBON_SCENE_TYPES:
        st = expected_type

    is_en = language == "en"
    raw_data = scene.get("data")
    data: dict[str, Any] = dict(raw_data) if isinstance(raw_data, dict) else {}

    narration = str(scene.get("narration") or "").strip()[:220]
    dur = float(scene.get("duration_s") or DEFAULT_DURATION_BY_SCENE.get(st, 4.0))
    dur = max(2.2, min(8.5, round(dur, 2)))

    if st == "ribbon_wipe_intro":
        data["kicker"] = enforce_text_budget(
            str(data.get("kicker") or (f"At {product_name}" if is_en else f"Tại {product_name}")),
            slot_role="kicker",
            aspect_ratio=aspect_ratio,
            max_words=4,
            max_chars=26,
        )
        data["word_lead"] = str(data.get("word_lead") or product_name.upper()).strip()[:18]
        data["word_sweep"] = str(
            data.get("word_sweep") or ("CONNECTS" if is_en else "KẾT NỐI")
        ).strip()[:18]
    elif st == "ribbon_nodes":
        default_nodes = (
            ["people", "workflows", "endless possibilities"]
            if is_en
            else ["con người", "công việc", "tiềm năng vô hạn"]
        )
        data["nodes"] = _clean_str_list(data.get("nodes"), default_nodes, limit=3, max_chars=24)
    elif st == "quad_mask_gallery":
        default_words = (
            ["clarity", "always", "comes first"]
            if is_en
            else ["trải nghiệm", "luôn đặt", "lên hàng đầu"]
        )
        data["corners"] = _clean_str_list(data.get("corners"), default_words, limit=3, max_chars=20)
    elif st == "dark_ui_strip":
        data["headline"] = enforce_text_budget(
            str(
                data.get("headline")
                or (f"{product_name} · empowers" if is_en else f"{product_name} · nâng tầm")
            ),
            slot_role="headline",
            aspect_ratio=aspect_ratio,
            max_words=5,
            max_chars=30,
        )
        default_roles = (
            ["creators", "teams", "builders"] if is_en else ["cá nhân", "đội nhóm", "doanh nghiệp"]
        )
        data["roles"] = _clean_str_list(data.get("roles"), default_roles, limit=3, max_chars=18)
        default_card_title = "Live Workspace" if is_en else "Không gian trực quan"
        data["card_title"] = str(data.get("card_title") or default_card_title).strip()[:28]
        default_bullets = (
            ["Instant setup", "Real-time sync", "Ready to launch"]
            if is_en
            else ["Thiết lập tức thì", "Đồng bộ thời gian thực", "Sẵn sàng triển khai"]
        )
        data["card_bullets"] = _clean_str_list(
            data.get("card_bullets"), default_bullets, limit=3, max_chars=28
        )
    elif st == "pill_portal_burst":
        default_pills = (
            ["fast", "smart", "seamless", "all-in-one"]
            if is_en
            else ["nhanh gọn", "thông minh", "mượt mà", "toàn diện"]
        )
        data["pills"] = _clean_str_list(data.get("pills"), default_pills, limit=4, max_chars=18)
        data["suffix"] = str(data.get("suffix") or ("platform" if is_en else "nền tảng")).strip()[
            :14
        ]
    elif st == "ribbon_wave_stack":
        default_phrases = (
            ["We move ideas", "teams & products", "forward together"]
            if is_en
            else ["Kết nối ý tưởng", "tối ưu đội nhóm", "bứt phá tốc độ"]
        )
        data["wave_phrases"] = _clean_str_list(
            data.get("wave_phrases"), default_phrases, limit=3, max_chars=26
        )
        data["stack_phrase"] = str(
            data.get("stack_phrase") or ("endless possibilities" if is_en else "mở rộng vô hạn")
        ).strip()[:24]
    elif st == "cursor_radius_toast":
        data["toast_title"] = str(data.get("toast_title") or product_name).strip()[:22]
        data["toast_body"] = str(
            data.get("toast_body")
            or (
                "Saved 5+ hours this week. Ready to ship!"
                if is_en
                else "Tiết kiệm hàng giờ mỗi tuần. Sẵn sàng bứt phá!"
            )
        ).strip()[:58]
        data["toast_body_2"] = str(
            data.get("toast_body_2")
            or ("Everything synced automatically." if is_en else "Mọi dữ liệu đã đồng bộ tức thì.")
        ).strip()[:52]
        default_chips = ["Fast", "Clean", "Synced"] if is_en else ["Nhanh", "Gọn", "Đồng bộ"]
        data["chips"] = _clean_str_list(data.get("chips"), default_chips, limit=3, max_chars=14)
    elif st == "ribbon_split_kpi":
        data["headline"] = enforce_text_budget(
            str(data.get("headline") or ("Built for impact" if is_en else "Hiệu quả rõ rệt")),
            slot_role="headline",
            aspect_ratio=aspect_ratio,
            max_words=4,
            max_chars=26,
        )
        default_metrics = (
            [
                {"value": "3x", "label": "Faster delivery"},
                {"value": "100%", "label": "Synced workflow"},
                {"value": "24/7", "label": "Always ready"},
            ]
            if is_en
            else [
                {"value": "3x", "label": "Tốc độ triển khai"},
                {"value": "100%", "label": "Đồng bộ liền mạch"},
                {"value": "24/7", "label": "Vận hành ổn định"},
            ]
        )
        data["metrics"] = _clean_metrics_list(data.get("metrics"), default_metrics, limit=3)
    elif st == "ticker_marquee_showcase":
        data["top_text"] = str(
            data.get("top_text")
            or (
                f"{product_name.upper()} · CRAFTED FOR SPEED"
                if is_en
                else f"{product_name.upper()} · THIẾT KẾ MƯỢT MÀ"
            )
        ).strip()[:36]
        data["bottom_text"] = str(
            data.get("bottom_text")
            or (
                "SMART WORKFLOW · LIVE SYNC · BUILT TO SCALE"
                if is_en
                else "QUY TRÌNH THÔNG MINH · ĐỒNG BỘ TỨC THÌ"
            )
        ).strip()[:40]
        data["badge"] = str(
            data.get("badge") or ("LIVE PREVIEW" if is_en else "TRẢI NGHIỆM THẬT")
        ).strip()[:20]
    elif st == "cursor_checklist_build":
        data["title"] = enforce_text_budget(
            str(
                data.get("title")
                or (f"Everything in {product_name}" if is_en else f"Trọn bộ cùng {product_name}")
            ),
            slot_role="headline",
            aspect_ratio=aspect_ratio,
            max_words=5,
            max_chars=28,
        )
        default_items = (
            ["Instant setup", "Smart automation", "Team collaboration"]
            if is_en
            else ["Khởi tạo tức thì", "Tự động hóa thông minh", "Cộng tác mượt mà"]
        )
        data["items"] = _clean_str_list(data.get("items"), default_items, limit=3, max_chars=28)
    elif st == "heart_ribbon_mosaic":
        data["headline"] = enforce_text_budget(
            str(
                data.get("headline")
                or ("Crafted for real teams" if is_en else "Chạm tới từng trải nghiệm")
            ),
            slot_role="headline",
            aspect_ratio=aspect_ratio,
            max_words=5,
            max_chars=28,
        )
        default_tags = (
            ["Intuitive", "Reliable", "Unified"] if is_en else ["Trực quan", "Tin cậy", "Đồng nhất"]
        )
        data["tags"] = _clean_str_list(data.get("tags"), default_tags, limit=3, max_chars=16)
    elif st == "complex_to_simple_outro":
        data["word_before"] = str(
            data.get("word_before") or ("complex" if is_en else "phức tạp")
        ).strip()[:16]
        data["word_after"] = str(
            data.get("word_after") or ("simple" if is_en else "đơn giản")
        ).strip()[:16]
        data["closing_line"] = str(
            data.get("closing_line")
            or (f"{product_name.upper()} CONNECTS" if is_en else f"{product_name.upper()} KẾT NỐI")
        ).strip()[:28]
        data["domain"] = str(data.get("domain") or domain).strip()[:36]

    if not narration:
        narration = f"Khám phá {product_name}." if not is_en else f"Discover {product_name}."

    return {
        "scene_id": str(scene.get("scene_id") or f"br{index:02d}_{st}"),
        "scene_type": st,
        "narration": narration,
        "duration_s": dur,
        "data": data,
    }


def build_fallback_ribbon_scenes(
    *,
    compact_pkb: dict[str, Any],
    domain: str,
    format_length: str = "standard",
    language: str = "vi",
    aspect_ratio: str = "16:9",
    blueprint: tuple[str, ...] | list[str] | None = None,
) -> list[dict[str, Any]]:
    """Tạo kịch bản dự phòng 100% bám dữ liệu PKB thật khi LLM không khả dụng."""
    name = str(compact_pkb.get("name") or domain or "Sản phẩm").strip()
    tagline = str(compact_pkb.get("tagline") or "").strip()
    feats = [
        str(f.get("name") or "").strip()
        for f in (compact_pkb.get("features") or [])
        if isinstance(f, dict) and str(f.get("name") or "").strip()
    ]
    audiences = [str(a).strip() for a in (compact_pkb.get("audiences") or []) if str(a).strip()]
    usps = [str(u).strip() for u in (compact_pkb.get("usp") or []) if str(u).strip()]

    is_en = language == "en"
    resolved_bp = (
        tuple(blueprint)
        if blueprint
        else BRAND_RIBBON_BLUEPRINTS.get(format_length, BRAND_RIBBON_BLUEPRINTS["standard"])
    )

    f1 = feats[0] if len(feats) > 0 else ("Smart Flow" if is_en else "Quy trình mượt")
    f2 = feats[1] if len(feats) > 1 else ("Live Sync" if is_en else "Đồng bộ nhanh")
    f3 = feats[2] if len(feats) > 2 else ("Clean UI" if is_en else "Giao diện gọn")
    f4 = feats[3] if len(feats) > 3 else ("All-in-one" if is_en else "Tất cả trong một")

    a1 = audiences[0] if len(audiences) > 0 else ("creators" if is_en else "cá nhân")
    a2 = audiences[1] if len(audiences) > 1 else ("teams" if is_en else "đội nhóm")
    a3 = audiences[2] if len(audiences) > 2 else ("businesses" if is_en else "doanh nghiệp")

    bank_vi: dict[str, dict[str, Any]] = {
        "ribbon_wipe_intro": {
            "narration": f"Tại {name}, thiết kế không chỉ đẹp mà còn kết nối mọi trải nghiệm.",
            "data": {
                "kicker": f"Tại {name}",
                "word_lead": name.upper()[:16],
                "word_sweep": "KẾT NỐI",
            },
        },
        "ribbon_nodes": {
            "narration": (
                f"Kết nối con người, {f1} và mở ra những khả năng mới cho công việc mỗi ngày."
            ),
            "data": {"nodes": ["con người", f1[:20], "tiềm năng vô hạn"]},
        },
        "quad_mask_gallery": {
            "narration": (
                f"Nơi trải nghiệm người dùng luôn được đặt lên hàng đầu cùng {tagline or f2}."
            ),
            "data": {"corners": ["trải nghiệm", "luôn đặt", "lên hàng đầu"]},
        },
        "dark_ui_strip": {
            "narration": (
                f"{name} trao quyền cho {a1}, {a2} và {a3} với quy trình liền mạch không gián đoạn."
            ),
            "data": {
                "headline": f"{name} · nâng tầm",
                "roles": [a1[:16], a2[:16], a3[:16]],
                "card_title": f"{name} Workspace",
                "card_bullets": [f1[:26], f2[:26], f3[:26]],
            },
        },
        "pill_portal_burst": {
            "narration": (
                f"Không chỉ là một công cụ đơn lẻ. {name} gom gọn {f1}, {f2} và {f3} vào một nơi."
            ),
            "data": {
                "pills": [f1[:16], f2[:16], f3[:16], f4[:16]],
                "suffix": "trọn gói",
            },
        },
        "ribbon_wave_stack": {
            "narration": (
                "Biến những nhu cầu thường ngày thành kết quả bứt phá và mở rộng không giới hạn."
            ),
            "data": {
                "wave_phrases": ["Đưa ý tưởng", "vào vận hành", "mượt mà tức thì"],
                "stack_phrase": "tiềm năng vô hạn",
            },
        },
        "cursor_radius_toast": {
            "narration": (
                f"Từng chi tiết giao diện được trau chuốt để mang lại giá trị thật: "
                f"{usps[0] if usps else f1}."
            ),
            "data": {
                "toast_title": name,
                "toast_body": (usps[0] if usps else f"Hoàn thành {f1} nhanh gọn tức thì!")[:56],
                "toast_body_2": f"{f2} đã sẵn sàng trên toàn hệ thống."[:50],
                "chips": [f1[:12], f2[:12], f3[:12]],
            },
        },
        "ribbon_split_kpi": {
            "narration": (
                f"{name} tối ưu tốc độ vận hành giúp {a1} và {a2} đạt kết quả vượt trội mỗi ngày."
            ),
            "data": {
                "headline": f"Sức mạnh {name}",
                "metrics": [
                    {"value": "3x", "label": f1[:22]},
                    {"value": "100%", "label": f2[:22]},
                    {"value": "24/7", "label": f3[:22]},
                ],
            },
        },
        "ticker_marquee_showcase": {
            "narration": (
                f"Trải nghiệm giao diện trực quan của {name}, nơi mọi thao tác đều gọn và mượt."
            ),
            "data": {
                "top_text": f"{name.upper()} · {f1.upper()[:18]}",
                "bottom_text": f"{f2.upper()[:18]} · {f3.upper()[:18]}",
                "badge": "TRỰC QUAN",
            },
        },
        "cursor_checklist_build": {
            "narration": (
                f"Từ {f1}, {f2} cho đến {f3}, mọi mảnh ghép đều được sắp xếp ngăn nắp sẵn sàng."
            ),
            "data": {
                "title": f"Trọn bộ cùng {name}",
                "items": [f1[:26], f2[:26], f3[:26]],
            },
        },
        "heart_ribbon_mosaic": {
            "narration": (
                f"Một hệ sinh thái gắn kết giúp {a1} tập trung vào điều thực sự quan trọng."
            ),
            "data": {
                "headline": f"Gắn kết cùng {name}",
                "tags": [f1[:14], f2[:14], f4[:14]],
            },
        },
        "complex_to_simple_outro": {
            "narration": (
                f"Biến điều phức tạp thành đơn giản. Kết nối tương lai cùng {name} tại {domain}."
            ),
            "data": {
                "word_before": "phức tạp",
                "word_after": "đơn giản",
                "closing_line": f"{name.upper()} KẾT NỐI",
                "domain": domain,
            },
        },
    }

    bank_en: dict[str, dict[str, Any]] = {
        "ribbon_wipe_intro": {
            "narration": f"At {name}, great design connects every moment of your workflow.",
            "data": {
                "kicker": f"At {name}",
                "word_lead": name.upper()[:16],
                "word_sweep": "CONNECTS",
            },
        },
        "ribbon_nodes": {
            "narration": f"Connecting people, {f1}, and endless possibilities every single day.",
            "data": {"nodes": ["people", f1[:20], "endless possibilities"]},
        },
        "quad_mask_gallery": {
            "narration": "Built with purpose, where clarity and real users always come first.",
            "data": {"corners": ["people", "always", "come first"]},
        },
        "dark_ui_strip": {
            "narration": (
                f"{name} empowers {a1}, {a2}, and {a3} to create effortless experiences."
            ),
            "data": {
                "headline": f"{name} · empowers",
                "roles": [a1[:16], a2[:16], a3[:16]],
                "card_title": f"{name} Workspace",
                "card_bullets": [f1[:26], f2[:26], f3[:26]],
            },
        },
        "pill_portal_burst": {
            "narration": (
                f"More than a single tool — {name} brings {f1}, {f2}, and {f3} together."
            ),
            "data": {
                "pills": [f1[:16], f2[:16], f3[:16], f4[:16]],
                "suffix": "app",
            },
        },
        "ribbon_wave_stack": {
            "narration": (
                "Turning everyday needs into effortless momentum and endless possibilities."
            ),
            "data": {
                "wave_phrases": ["We move ideas", "teams & craft", "forward together"],
                "stack_phrase": "endless possibilities",
            },
        },
        "cursor_radius_toast": {
            "narration": (
                f"Every pixel is crafted for real-world impact: {usps[0] if usps else f1}."
            ),
            "data": {
                "toast_title": name,
                "toast_body": (usps[0] if usps else f"{f1} completed seamlessly!")[:56],
                "toast_body_2": f"{f2} synced across your workspace."[:50],
                "chips": [f1[:12], f2[:12], f3[:12]],
            },
        },
        "ribbon_split_kpi": {
            "narration": (
                f"{name} delivers measurable momentum for {a1} and {a2} across every milestone."
            ),
            "data": {
                "headline": f"{name} Impact",
                "metrics": [
                    {"value": "3x", "label": f1[:22]},
                    {"value": "100%", "label": f2[:22]},
                    {"value": "24/7", "label": f3[:22]},
                ],
            },
        },
        "ticker_marquee_showcase": {
            "narration": (
                f"See {name} in action — crisp interfaces engineered for effortless daily flow."
            ),
            "data": {
                "top_text": f"{name.upper()} · {f1.upper()[:18]}",
                "bottom_text": f"{f2.upper()[:18]} · {f3.upper()[:18]}",
                "badge": "LIVE PREVIEW",
            },
        },
        "cursor_checklist_build": {
            "narration": (
                f"From {f1} and {f2} to {f3}, every building block clicks right into place."
            ),
            "data": {
                "title": f"Built into {name}",
                "items": [f1[:26], f2[:26], f3[:26]],
            },
        },
        "heart_ribbon_mosaic": {
            "narration": (
                f"One cohesive system that brings {a1} and {a2} closer to what matters most."
            ),
            "data": {
                "headline": f"Unified with {name}",
                "tags": [f1[:14], f2[:14], f4[:14]],
            },
        },
        "complex_to_simple_outro": {
            "narration": (
                f"Design makes the complex simple. Connect what is next with {name} at {domain}."
            ),
            "data": {
                "word_before": "complex",
                "word_after": "simple",
                "closing_line": f"{name.upper()} CONNECTS",
                "domain": domain,
            },
        },
    }

    bank = bank_en if is_en else bank_vi
    out: list[dict[str, Any]] = []
    for idx, st in enumerate(resolved_bp, start=1):
        raw = dict(bank[st])
        raw["scene_id"] = f"br{idx:02d}_{st}"
        raw["scene_type"] = st
        if format_length == "full":
            raw["duration_s"] = round(DEFAULT_DURATION_BY_SCENE.get(st, 4.2) * 1.18, 2)
        out.append(
            sanitize_ribbon_scene(
                raw,
                index=idx,
                expected_type=st,
                product_name=name,
                domain=domain,
                language=language,
                aspect_ratio=aspect_ratio,
            )
        )
    return out


async def generate_brand_ribbon_script(
    *,
    pkb: dict[str, Any],
    product: dict[str, Any],
    format_length: str = "standard",
    aspect_ratio: str = "16:9",
    language: str = "vi",
    palette_id: str = "auto",
    variation_seed: int = 1,
    detected_brand_color: str | None = None,
    previous_summary: str | None = None,
    recent_history: Sequence[dict[str, Any] | str] | None = None,
) -> dict[str, Any]:
    """Gọi LLM sinh kịch bản Brand Ribbon Anthem + phối 4 lớp biến thể thị giác tự động."""
    fmt = format_length if format_length in BRAND_RIBBON_BLUEPRINTS else "standard"
    lang = normalize_language(language, default="vi")
    ratio = "9:16" if str(aspect_ratio or "16:9").strip() == "9:16" else "16:9"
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

    blueprint = pick_ribbon_scene_blueprint(
        fmt,
        variation_seed=seed,
        recent_history=recent_history,
    )
    bp_key = _blueprint_key(blueprint)

    visual_pack = pick_ribbon_visual_style(
        detected_brand_color,
        palette_id=palette_id,
        variation_seed=seed,
        recent_history=recent_history,
        salt=f"{product.get('id') or domain}:{fmt}:{ratio}",
    )
    palette = visual_pack["palette"]
    visual_style = {
        "palette_id": visual_pack["palette_id"],
        "bg_pattern": visual_pack["bg_pattern"],
        "card_style": visual_pack["card_style"],
        "layout_variant": visual_pack["layout_variant"],
        "blueprint_key": bp_key,
        "fingerprint": visual_pack["fingerprint"],
    }

    fallback_scenes = build_fallback_ribbon_scenes(
        compact_pkb=compact,
        domain=domain,
        format_length=fmt,
        language=lang,
        aspect_ratio=ratio,
        blueprint=blueprint,
    )

    if lang == "vi":
        lang_instruction = (
            "Viết bằng Tiếng Việt tinh tế, giàu nhịp điệu như phim thương hiệu hiện đại."
        )
    elif lang == "en":
        lang_instruction = (
            "Write in crisp, rhythmic brand-film English inspired by modern design anthems."
        )
    else:
        lang_instruction = script_language_prompt_rule(lang)
    scene_guide = "\n".join(
        f"  {i + 1}. scene_id='br{i + 1:02d}_{st}', scene_type='{st}'"
        for i, st in enumerate(blueprint)
    )
    system_prompt = (
        "Bạn là Giám đốc Sáng tạo viết kịch bản phim thương hiệu 'Brand Ribbon Anthem' "
        "(ruy-băng đa sắc, con trỏ thiết kế, thẻ UI nổi). Chỉ dùng sự thật từ PKB.\n"
        f"{lang_instruction}\n"
        "Quy tắc cứng:\n"
        "- Trả về đúng danh sách scenes theo thứ tự scene_type được chỉ định.\n"
        "- `narration`: 1 câu gọn giàu nhạc tính (10-22 từ) cho 1 giọng đọc duy nhất.\n"
        "- Cấu trúc `data` siêu ngắn gọn chống tràn khung:\n"
        "  * ribbon_wipe_intro: {kicker, word_lead (<=16 ký tự IN HOA), word_sweep (<=14 ký tự)}\n"
        "  * ribbon_nodes: {nodes: [3 cụm từ ngắn <=22 ký tự]}\n"
        "  * quad_mask_gallery: {corners: [3 cụm từ ngắn <=18 ký tự ghép thành 1 câu]}\n"
        "  * dark_ui_strip: {headline, roles: [3 nhóm người dùng], card_title, "
        "card_bullets: [3 tính năng PKB]}\n"
        "  * pill_portal_burst: {pills: [4 nhãn <=16 ký tự], suffix: 'từ đuôi ngắn'}\n"
        "  * ribbon_wave_stack: {wave_phrases: [3 cụm <=24 ký tự], "
        "stack_phrase: 'cụm <=22 ký tự'}\n"
        "  * cursor_radius_toast: {toast_title, toast_body (<=54 ký tự), "
        "toast_body_2 (<=48 ký tự), chips: [3 từ ngắn]}\n"
        "  * ribbon_split_kpi: {headline (<=24 ký tự), "
        "metrics: [{value (<=10 ký tự), label (<=20 ký tự)} x3]}\n"
        "  * ticker_marquee_showcase: {top_text (<=34 ký tự IN HOA), "
        "bottom_text (<=38 ký tự IN HOA), badge (<=18 ký tự)}\n"
        "  * cursor_checklist_build: {title (<=26 ký tự), items: [3 tính năng <=26 ký tự]}\n"
        "  * heart_ribbon_mosaic: {headline (<=26 ký tự), tags: [3 từ ngắn <=14 ký tự]}\n"
        "  * complex_to_simple_outro: {word_before, word_after, closing_line, domain}\n"
    )
    user_prompt = (
        f"Sản phẩm: {product_name} ({domain})\n"
        f"PKB: {json.dumps(compact, ensure_ascii=False)}\n"
        f"Tỷ lệ: {ratio} · Seed #{seed} · Visual: {visual_style['fingerprint']}\n"
        + (f"Tránh lặp lại góc cũ: {previous_summary}\n" if previous_summary else "")
        + f"Danh sách {len(blueprint)} cảnh:\n{scene_guide}"
    )

    scenes = fallback_scenes
    summary = (
        f"Brand Ribbon Anthem ({palette['id']} · {visual_style['bg_pattern']}) cho {product_name}."
        if lang == "vi"
        else (
            f"Brand Ribbon Anthem ({palette['id']} · {visual_style['bg_pattern']}) "
            f"for {product_name}."
        )
    )
    used_llm = False

    try:
        llm = make_llm()
        resp = await llm.generate_json(
            step="brand_ribbon_script",
            system=system_prompt,
            prompt=user_prompt,
            response_schema=RIBBON_RESPONSE_SCHEMA,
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
                        sanitize_ribbon_scene(
                            src,
                            index=idx,
                            expected_type=st,
                            product_name=product_name,
                            domain=domain,
                            language=lang,
                            aspect_ratio=ratio,
                        )
                    )
                scenes = assembled
                used_llm = True
                if isinstance(raw_obj.get("summary"), str) and raw_obj["summary"].strip():
                    summary = raw_obj["summary"].strip()[:240]
    except Exception as exc:  # noqa: BLE001
        log.warning("brand-ribbon LLM fallback sang PKB: %s", exc)

    return {
        "template": "brand-ribbon",
        "product_name": product_name,
        "domain": domain,
        "language": lang,
        "format_length": fmt,
        "aspect_ratio": ratio,
        "detected_brand_color": palette["accent"],
        "palette": palette,
        "visual_style": visual_style,
        "summary": summary,
        "used_llm": used_llm,
        "scenes": scenes,
    }
