"""AI tạo kịch bản Swiss Motion Lab (Editorial Tech Showreel 9:16 / 16:9) trực tiếp từ PKB.

Lấy cảm hứng từ phong cách Swiss Editorial Motion Lab (`SHOWREEL '26` — 120 BPM):
- Khung HUD máy quay cố định (4 góc viewfinder, timecode chạy thật, thanh tiến trình BPM).
- 9 phân cảnh chuyên biệt (Radar Init, 4 Verbs Typography, Swiss Form, 3D Particle System,
  3D Rotating Card Carousel gài ảnh web thật, Bento KPI Dashboard, Gooey Fluid Metaball,
  7-Band Rhythm Marquee, Editorial Brand Outro).
- 5 bảng màu 3 tông tối giản kiểu Thụy Sĩ, 4 góc kể chuyện, 3 độ dài & `variation_seed`.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any
from urllib.parse import urlparse

from worker.language_utils import (
    language_display_name,
    normalize_language,
    script_language_prompt_rule,
)
from worker.m1.llm import make_llm
from worker.render.design import contrast_text_for, normalize_hex
from worker.render.text_budget import (
    apply_schema_max_lengths,
    enforce_text_budget,
    prompt_budget_rules,
)

log = logging.getLogger("worker.render.swiss_script_gen")

SWISS_STORY_ANGLES: tuple[str, ...] = (
    "product-showreel",
    "tech-deepdive",
    "problem-system",
    "launch-metrics",
)

SWISS_FORMAT_LENGTHS: dict[str, str] = {
    "fast": "Nhanh gọn · 6 cảnh (~11s)",
    "standard": "Chuẩn Showreel · 9 cảnh (~15s)",
    "full": "Đầy đủ · 10 cảnh (~19s)",
}

SWISS_PALETTE_PRESETS: dict[str, dict[str, str]] = {
    "vermilion-carbon": {
        "dark": "#111111",
        "accent": "#E53E22",
        "paper": "#EAE8E1",
        "ink_dark": "#F3F1EC",
        "ink_accent": "#111111",
        "ink_paper": "#111111",
    },
    "cobalt-paper": {
        "dark": "#0E1320",
        "accent": "#2563EB",
        "paper": "#EFEFE9",
        "ink_dark": "#F4F6FB",
        "ink_accent": "#FFFFFF",
        "ink_paper": "#0E1320",
    },
    "emerald-noir": {
        "dark": "#0C110E",
        "accent": "#10B981",
        "paper": "#EAECE7",
        "ink_dark": "#F2F7F4",
        "ink_accent": "#0C110E",
        "ink_paper": "#0C110E",
    },
    "amber-studio": {
        "dark": "#12100E",
        "accent": "#F59E0B",
        "paper": "#F0ECE3",
        "ink_dark": "#FAF6EE",
        "ink_accent": "#12100E",
        "ink_paper": "#12100E",
    },
    "magenta-slate": {
        "dark": "#120C14",
        "accent": "#E11D84",
        "paper": "#F3EDF1",
        "ink_dark": "#FAF2F7",
        "ink_accent": "#FFFFFF",
        "ink_paper": "#120C14",
    },
    "acid-graphite": {
        "dark": "#0E110C",
        "accent": "#84CC16",
        "paper": "#EEF1E8",
        "ink_dark": "#F4F7EE",
        "ink_accent": "#0E110C",
        "ink_paper": "#0E110C",
    },
}


def resolve_swiss_palette(
    preset: str | None,
    brand_accent: str | None = None,
    overrides: dict[str, Any] | None = None,
) -> dict[str, str]:
    key = (preset or "vermilion-carbon").strip().lower()
    if key == "brand-lab":
        accent = normalize_hex(brand_accent or "#E53E22", "#E53E22")
        pal = {
            "dark": "#111111",
            "accent": accent,
            "paper": "#EAE8E1",
            "ink_dark": "#F3F1EC",
            "ink_accent": contrast_text_for(accent),
            "ink_paper": "#111111",
        }
    else:
        pal = dict(SWISS_PALETTE_PRESETS.get(key, SWISS_PALETTE_PRESETS["vermilion-carbon"]))
    if isinstance(overrides, dict):
        for k, v in overrides.items():
            if k in pal and isinstance(v, str) and v.strip():
                pal[k] = normalize_hex(v, pal[k])
    return pal


SWISS_SCRIPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": [
        "summary",
        "recommended_palette_preset",
        "init_command",
        "init_spec",
        "verbs",
        "verbs_caption",
        "form_word",
        "form_caption",
        "system_word",
        "carousel_titles",
        "bento_status",
        "bento_big_label",
        "bento_big_value",
        "bento_big_sub",
        "bento_card2_label",
        "bento_card2_value",
        "bento_card3_label",
        "bento_card3_value",
        "fluid_word",
        "marquee_word",
        "outro_subtitle",
        "outro_cta",
    ],
    "properties": {
        "summary": {"type": "string"},
        "recommended_palette_preset": {
            "type": "string",
            "enum": [
                "vermilion-carbon",
                "cobalt-paper",
                "emerald-noir",
                "amber-studio",
                "brand-lab",
            ],
        },
        "init_command": {"type": "string"},
        "init_spec": {"type": "string"},
        "verbs": {"type": "array", "items": {"type": "string"}},
        "verbs_caption": {"type": "string"},
        "form_word": {"type": "string"},
        "form_caption": {"type": "string"},
        "system_word": {"type": "string"},
        "carousel_titles": {"type": "array", "items": {"type": "string"}},
        "bento_status": {"type": "string"},
        "bento_big_label": {"type": "string"},
        "bento_big_value": {"type": "string"},
        "bento_big_sub": {"type": "string"},
        "bento_card2_label": {"type": "string"},
        "bento_card2_value": {"type": "string"},
        "bento_card3_label": {"type": "string"},
        "bento_card3_value": {"type": "string"},
        "fluid_word": {"type": "string"},
        "marquee_word": {"type": "string"},
        "outro_subtitle": {"type": "string"},
        "outro_cta": {"type": "string"},
    },
}


apply_schema_max_lengths(
    SWISS_SCRIPT_SCHEMA,
    {
        "init_command": "headline",
        "init_spec": "title",
        "verbs": "word_punch",
        "verbs_caption": "title",
        "form_word": "word_punch",
        "form_caption": "title",
        "system_word": "word_punch",
        "carousel_titles": "badge",
        "bento_status": "badge",
        "bento_big_label": "badge",
        "bento_big_value": "stat_value",
        "bento_big_sub": "stat_label",
        "bento_card2_label": "badge",
        "bento_card2_value": "stat_value",
        "bento_card3_label": "badge",
        "bento_card3_value": "stat_value",
        "fluid_word": "word_punch",
        "marquee_word": "word_punch",
        "outro_subtitle": "cta",
        "outro_cta": "cta",
    },
    aspect_ratio="9:16",
)


def _host_from_url(url: str, fallback: str) -> str:
    try:
        host = urlparse(url).hostname or ""
        host = re.sub(r"^www\.", "", host).strip()
        if host:
            return host
    except ValueError:
        pass
    return fallback


def _clean_short(text: str, max_chars: int = 24) -> str:
    return enforce_text_budget(
        text,
        "headline",
        max_words=8,
        max_chars=max_chars,
        strip_trailing_punct=True,
    )


def _compact_pkb(pkb: dict[str, Any]) -> dict[str, Any]:
    id_raw = pkb.get("identity")
    identity: dict[str, Any] = id_raw if isinstance(id_raw, dict) else {}
    id_name = identity.get("name")
    id_tag = identity.get("tagline")
    features = [
        {
            "name": str(item.get("name") or "").strip()[:48],
            "description": str(item.get("description") or "").strip()[:120],
        }
        for item in (pkb.get("features") or [])[:8]
        if isinstance(item, dict)
    ]
    pr_raw = pkb.get("pricing")
    pricing: dict[str, Any] = pr_raw if isinstance(pr_raw, dict) else {}
    plans = [
        {
            "name": p.get("name"),
            "price": p.get("list_price"),
            "currency": p.get("currency"),
        }
        for p in (pricing.get("plans") or [])[:3]
        if isinstance(p, dict)
    ]
    usps = [
        str(u.get("text") or "").strip()[:100]
        for u in (pkb.get("usp") or [])[:3]
        if isinstance(u, dict) and str(u.get("text") or "").strip()
    ]
    return {
        "name": id_name.get("value") if isinstance(id_name, dict) else "",
        "tagline": (
            id_tag.get("value") or id_tag.get("evidence") if isinstance(id_tag, dict) else ""
        ),
        "features": features,
        "pricing_plans": plans,
        "usp": usps,
    }


def _pricing_summary(plans: list[dict[str, Any]], is_en: bool) -> str:
    if not plans:
        return "FREE TO START" if is_en else "DÙNG THỬ MIỄN PHÍ"
    parts: list[str] = []
    for p in plans[:2]:
        price = p.get("price")
        if price == 0:
            parts.append("FREE $0" if is_en else "MIỄN PHÍ 0Đ")
        elif price is not None:
            cur = "$" if str(p.get("currency") or "").upper() == "USD" else ""
            parts.append(f"{str(p.get('name') or 'PRO').upper()[:8]} {cur}{price}")
    return " · ".join(parts) if parts else ("FREE TO START" if is_en else "DÙNG THỬ MIỄN PHÍ")


def _assemble_swiss_scenes(
    fields: dict[str, Any],
    *,
    product_name: str,
    host: str,
    pricing_line: str,
    format_length: str,
    language: str = "en",
) -> list[dict[str, Any]]:
    is_en = language != "vi"
    brand = product_name.strip().upper()[:16] or "BRAND"
    domain = host.upper()[:28]

    raw_verbs = fields.get("verbs")
    verbs = [
        _clean_short(str(v), 12)
        for v in (raw_verbs if isinstance(raw_verbs, list) else [])
        if str(v or "").strip()
    ][:4]
    default_verbs = (
        ["PLAN", "BUILD", "BEND", "SHIP"] if is_en else ["NHANH", "GỌN", "MƯỢT", "CHUẨN"]
    )
    for fb in default_verbs:
        if len(verbs) < 4:
            verbs.append(fb)

    raw_cards = fields.get("carousel_titles")
    card_titles = [
        _clean_short(str(c), 18).upper()
        for c in (raw_cards if isinstance(raw_cards, list) else [])
        if str(c or "").strip()
    ][:8]
    default_cards = (
        ["WORKSPACE", "AUTOMATION", "ANALYTICS", "SYNC", "TEMPLATES", "SPEED", "TEAM", brand]
        if is_en
        else ["GIAO DIỆN", "TỰ ĐỘNG", "THỐNG KÊ", "ĐỒNG BỘ", "MẪU SẴN", "TỐC ĐỘ", "NHÓM", brand]
    )
    for fb in default_cards:
        if len(card_titles) < 8:
            card_titles.append(fb)

    # Khóa chính xác theo nhịp 120 BPM (1 beat = 0.50s -> tổng chuẩn 15.0s = 30 beats!)
    init_sc = {
        "id": "sw00_init",
        "type": "init_radar",
        "duration_s": 1.5,
        "data": {
            "surface": "dark",
            "hud_label": "INIT",
            "watermark": "'26",
            "command": _clean_short(str(fields.get("init_command") or f"LOADING {brand}"), 28),
            "spec_line": _clean_short(
                str(fields.get("init_spec") or f"120 BPM · 30 FPS · {domain}"), 36
            ),
        },
    }
    verbs_sc = {
        "id": "sw01_verbs",
        "type": "type_verbs",
        "duration_s": 1.5,
        "data": {
            "surface": "accent",
            "hud_label": "TYPE",
            "verbs": verbs,
            "caption": _clean_short(
                str(
                    fields.get("verbs_caption")
                    or ("CORE WORKFLOW VERBS" if is_en else "BỐN GIÁ TRỊ CỐT LÕI")
                ),
                34,
            ),
        },
    }
    form_sc = {
        "id": "sw02_form",
        "type": "form_geometry",
        "duration_s": 1.5,
        "data": {
            "surface": "paper",
            "hud_label": "FORM",
            "word": _clean_short(
                str(fields.get("form_word") or ("clarity." if is_en else "tinh gọn.")), 14
            ),
            "caption": _clean_short(
                str(
                    fields.get("form_caption")
                    or (f"FIG. 02 — BUILT FOR {brand}" if is_en else f"FIG. 02 — THIẾT KẾ {brand}")
                ),
                38,
            ),
        },
    }
    system_sc = {
        "id": "sw03_system",
        "type": "particle_system",
        "duration_s": 1.5,
        "data": {
            "surface": "dark",
            "hud_label": "SYSTEMS",
            "word": _clean_short(
                str(fields.get("system_word") or ("system" if is_en else "hệ thống")), 14
            ),
            "telemetry": [
                ["ENGINE", brand[:12]],
                ["ROT.Y", "076.8°"],
                ["MODE", "CLOUD" if is_en else "TỰ ĐỘNG"],
                ["SYNC", "1.00"],
            ],
        },
    }
    depth_sc = {
        "id": "sw04_depth",
        "type": "depth_carousel",
        "duration_s": 2.0,
        "data": {
            "surface": "accent",
            "hud_label": "DEPTH",
            "marquee": brand,
            "cards": [{"title": t, "image_url": ""} for t in card_titles],
        },
    }
    bento_sc = {
        "id": "sw05_interface",
        "type": "bento_interface",
        "duration_s": 2.0,
        "data": {
            "surface": "paper",
            "hud_label": "INTERFACE",
            "status_pill": _clean_short(
                str(fields.get("bento_status") or f"{brand} LIVE · VERIFIED SPECS"), 42
            ),
            "big_label": _clean_short(
                str(fields.get("bento_big_label") or ("CORE MODULES" if is_en else "TÍNH NĂNG")),
                24,
            ),
            "big_value": _clean_short(str(fields.get("bento_big_value") or "100%"), 10),
            "big_badge": "LIVE",
            "big_sub": _clean_short(str(fields.get("bento_big_sub") or pricing_line), 38),
            "card2_label": _clean_short(
                str(fields.get("bento_card2_label") or ("WORKFLOWS" if is_en else "QUY TRÌNH")),
                18,
            ),
            "card2_value": _clean_short(str(fields.get("bento_card2_value") or "24/7"), 8),
            "card3_label": _clean_short(
                str(fields.get("bento_card3_label") or ("MANUAL WORK" if is_en else "THỦ CÔNG")),
                18,
            ),
            "card3_value": _clean_short(str(fields.get("bento_card3_value") or "0"), 8),
            "toggle_label": "AUTO" if is_en else "TỰ ĐỘNG",
            "chart_label": "VELOCITY · 15S" if is_en else "HIỆU SUẤT · 15S",
        },
    }
    fluid_sc = {
        "id": "sw06_fluid",
        "type": "fluid_metaball",
        "duration_s": 1.5,
        "data": {
            "surface": "dark",
            "hud_label": "FLUID",
            "word": _clean_short(
                str(fields.get("fluid_word") or ("fluid." if is_en else "mượt mà.")), 14
            ),
        },
    }
    rhythm_sc = {
        "id": "sw07_rhythm",
        "type": "rhythm_marquee",
        "duration_s": 1.5,
        "data": {
            "surface": "accent",
            "hud_label": "RHYTHM",
            "word": brand,
            "word_alt": _clean_short(
                str(fields.get("marquee_word") or ("motion" if is_en else brand.lower())), 14
            ),
        },
    }
    outro_sc = {
        "id": "sw08_outro",
        "type": "editorial_outro",
        "duration_s": 2.0,
        "data": {
            "surface": "dark",
            "hud_label": "OUTRO",
            "brand": brand,
            "subtitle": _clean_short(
                str(fields.get("outro_subtitle") or ("built for clarity" if is_en else "tinh gọn")),
                28,
            ),
            "specs": [
                ["PRODUCT", brand],
                ["PLANS", pricing_line[:24]],
                ["DOMAIN", domain],
            ],
            "cta": _clean_short(
                str(fields.get("outro_cta") or (f"TRY {brand} NOW" if is_en else f"DÙNG {brand}")),
                28,
            ),
        },
    }

    if format_length == "fast":
        # 6 cảnh · 10.5s
        return [init_sc, verbs_sc, depth_sc, bento_sc, rhythm_sc, outro_sc]
    if format_length == "full":
        # 10 cảnh · 19.0s (kéo dài nhẹ Depth + Bento + thêm beat Verbs thứ 2)
        depth_long = {**depth_sc, "duration_s": 2.5}
        bento_long = {**bento_sc, "duration_s": 2.5}
        outro_long = {**outro_sc, "duration_s": 2.5}
        extra_fluid = {
            **form_sc,
            "id": "sw09_recap",
            "duration_s": 1.5,
            "data": {
                **form_sc["data"],
                "word": brand.lower() + ".",
                "caption": f"READY AT {domain}",
            },
        }
        return [
            init_sc,
            verbs_sc,
            form_sc,
            system_sc,
            depth_long,
            bento_long,
            fluid_sc,
            rhythm_sc,
            extra_fluid,
            outro_long,
        ]
    # Standard Showreel: 9 cảnh · đúng 15.0s = 30 beats @ 120 BPM!
    return [
        init_sc,
        verbs_sc,
        form_sc,
        system_sc,
        depth_sc,
        bento_sc,
        fluid_sc,
        rhythm_sc,
        outro_sc,
    ]


def _fallback_swiss_fields(
    compact: dict[str, Any],
    *,
    product_name: str,
    host: str,
    story_angle: str,
    variation_seed: int,
    language: str = "en",
) -> dict[str, Any]:
    is_en = language != "vi"
    feats = compact.get("features") or []
    offset = max(0, variation_seed - 1)
    rotated = feats[offset % len(feats) :] + feats[: offset % len(feats)] if feats else []
    feat_names = [_clean_short(str(f.get("name") or ""), 16) for f in rotated if f.get("name")]
    plans = compact.get("pricing_plans") or []
    pricing_line = _pricing_summary(plans, is_en)
    tagline = _clean_short(str(compact.get("tagline") or ""), 28)

    pal_cycle = [
        "vermilion-carbon",
        "cobalt-paper",
        "emerald-noir",
        "amber-studio",
        "brand-lab",
    ]
    brand_up = product_name.strip().upper()[:16] or "BRAND"
    n_feats = max(4, len(feats))

    if is_en:
        angle_verbs = {
            "product-showreel": ["PLAN", "BUILD", "BEND", "SHIP"],
            "tech-deepdive": ["SYNC", "SCALE", "FLOW", "RUN"],
            "problem-system": ["CUT", "FOCUS", "ALIGN", "WIN"],
            "launch-metrics": ["FAST", "CLEAN", "ZERO", "LIVE"],
        }
        return {
            "summary": f"Swiss Motion Lab ({story_angle}, v#{variation_seed}) for {product_name}.",
            "recommended_palette_preset": pal_cycle[(variation_seed - 1) % len(pal_cycle)],
            "init_command": f"INITIALIZING {brand_up}",
            "init_spec": f"120 BPM · 30 FPS · {host.upper()}",
            "verbs": angle_verbs.get(story_angle, angle_verbs["product-showreel"]),
            "verbs_caption": f"BUILT FOR {brand_up} FLOW",
            "form_word": "clarity.",
            "form_caption": f"FIG. 02 — {n_feats} CORE CAPABILITIES",
            "system_word": "system",
            "carousel_titles": feat_names[:8]
            + ["DASHBOARD", "WORKFLOW", "SYNC", "INSIGHTS", "SPEED", "CLOUD"],
            "bento_status": f"{brand_up} READY · {pricing_line}",
            "bento_big_label": "CORE FEATURES",
            "bento_big_value": f"{n_feats}+",
            "bento_big_sub": pricing_line,
            "bento_card2_label": "MODULES",
            "bento_card2_value": str(n_feats),
            "bento_card3_label": "FRICTION",
            "bento_card3_value": "0",
            "fluid_word": "fluid.",
            "marquee_word": "motion",
            "outro_subtitle": tagline.lower()
            if tagline and tagline.isascii()
            else "designed to flow",
            "outro_cta": f"EXPLORE {brand_up}",
        }

    return {
        "summary": f"Swiss Motion Lab ({story_angle}, bản #{variation_seed}) cho {product_name}.",
        "recommended_palette_preset": pal_cycle[(variation_seed - 1) % len(pal_cycle)],
        "init_command": f"KHỞI ĐỘNG {brand_up}",
        "init_spec": f"120 BPM · 30 FPS · {host.upper()}",
        "verbs": ["GỌN", "NHANH", "MƯỢT", "CHUẨN"],
        "verbs_caption": f"NHỊP VẬN HÀNH {brand_up}",
        "form_word": "tinh gọn.",
        "form_caption": f"FIG. 02 — {n_feats} TÍNH NĂNG CỐT LÕI",
        "system_word": "hệ thống",
        "carousel_titles": feat_names[:8]
        + ["GIAO DIỆN", "QUY TRÌNH", "ĐỒNG BỘ", "THỐNG KÊ", "TỐC ĐỘ", "CLOUD"],
        "bento_status": f"{brand_up} · {pricing_line}",
        "bento_big_label": "TÍNH NĂNG CHÍNH",
        "bento_big_value": f"{n_feats}+",
        "bento_big_sub": pricing_line,
        "bento_card2_label": "NHÓM TÍNH NĂNG",
        "bento_card2_value": str(n_feats),
        "bento_card3_label": "THAO TÁC THỪA",
        "bento_card3_value": "0",
        "fluid_word": "mượt mà.",
        "marquee_word": brand_up.lower(),
        "outro_subtitle": tagline.lower() if tagline else "tinh gọn mỗi ngày",
        "outro_cta": f"KHÁM PHÁ {brand_up}",
    }


async def generate_swiss_script(
    *,
    product: dict[str, Any],
    pkb: dict[str, Any],
    story_angle: str = "product-showreel",
    format_length: str = "standard",
    language: str = "en",
    variation_seed: int = 1,
    previous_summary: str | None = None,
    detected_brand_color: str | None = None,
    recent_history: list[dict[str, Any]] | None = None,
    exclude_fingerprints: list[str] | None = None,
) -> dict[str, Any]:
    from worker.render.motion_variation import (
        apply_swiss_variation_to_scenes,
        pick_motion_variation,
    )

    has_brand = bool(detected_brand_color and str(detected_brand_color).strip())
    seed = max(1, min(999, int(variation_seed or 1)))
    variation_plan = pick_motion_variation(
        template="swiss-lab",
        variation_seed=seed,
        has_brand_color=has_brand,
        recent_history=recent_history,
        exclude_fingerprints=exclude_fingerprints,
    )
    has_history = bool(recent_history or exclude_fingerprints)
    raw_angle = story_angle if story_angle in SWISS_STORY_ANGLES else "product-showreel"
    angle = (
        variation_plan.story_angle
        if (
            has_history
            and raw_angle == "product-showreel"
            and variation_plan.story_angle in SWISS_STORY_ANGLES
        )
        else raw_angle
    )
    fmt = format_length if format_length in SWISS_FORMAT_LENGTHS else "standard"
    lang = normalize_language(language, default="en")

    compact = _compact_pkb(pkb)
    product_name = (
        str(product.get("name") or "").strip() or str(compact.get("name") or "").strip() or "Brand"
    )
    website_url = str(product.get("website_url") or "").strip()
    host = _host_from_url(website_url, f"{product_name.lower().replace(' ', '')}.app")
    pricing_line = _pricing_summary(compact.get("pricing_plans") or [], lang != "vi")

    if lang != "vi":
        target_lang_name = language_display_name(lang)
        lang_override = "" if lang == "en" else f"\n5. {script_language_prompt_rule(lang)}"
        system_prompt = (
            "You are a Swiss Editorial Motion Director creating a crisp 15-second 9:16 "
            "technical product showreel (120 BPM, minimalist Swiss typography + Bento KPIs + "
            "3D feature carousel).\n"
            "STRICT RULES:\n"
            f"1. Write ultra-clean, short commercial {target_lang_name} grounded ONLY in "
            "verified PKB facts "
            f"(translate PKB facts into crisp {target_lang_name}; keep real brand name & prices).\n"
            "2. NEVER invent fake user counts, fake ratings, or unverified claims. For Bento "
            "numbers, use real pricing/feature counts or clean labels like '100%', '24/7'.\n"
            "3. Keep every word razor-short for Swiss poster layout:\n"
            "   - verbs: 4 single action words (<= 9 chars, e.g. ['PLAN','SYNC','FOCUS','SHIP']).\n"
            "   - form_word, system_word, fluid_word: 1 elegant lowercase editorial word each.\n"
            "   - carousel_titles: 6–8 short feature names (<= 16 chars) from PKB for 3D cards.\n"
            "   - outro_subtitle: 2–4 word lowercase editorial serif tagline.\n"
            "4. If 'Previous version' is provided, pick a fresh set of words and angle."
            + lang_override
        )
        user_prompt = (
            f"Product: {product_name} ({website_url or host})\n"
            f"Angle: {angle} · Length: {fmt} · Variation #{seed}\n"
            + (
                f"Previous version (make this distinctly different): {previous_summary}\n"
                if previous_summary
                else ""
            )
            + f"PKB Data:\n{json.dumps(compact, ensure_ascii=False, indent=2)}\n\n"
            "Return valid JSON matching the schema."
        )
    else:
        system_prompt = (
            "Bạn là Swiss Editorial Motion Director tạo kịch bản video Showreel kỹ thuật tối giản "
            "15 giây (120 BPM) giới thiệu sản phẩm từ dữ liệu PKB.\n"
            "LUẬT BẮT BUỘC:\n"
            "1. Dùng tiếng Việt ngắn gọn sắc nét (giữ nguyên tên thương hiệu & giá gói thật).\n"
            "2. KHÔNG bịa số liệu hay tính năng ngoài PKB.\n"
            "3. Mỗi nhãn đều cực gọn chuẩn poster Thụy Sĩ (verbs: 4 từ đơn; form_word/system_word/"
            "fluid_word: 1–2 từ thường; carousel_titles: 6–8 tên tính năng thật <= 16 ký tự).\n"
            "4. Nếu có phiên bản trước, đổi bộ từ khóa khác hẳn.\n" + prompt_budget_rules("9:16")
        )
        user_prompt = (
            f"Sản phẩm: {product_name} ({website_url or host})\n"
            f"Góc kể: {angle} · Độ dài: {fmt} · Biến thể #{seed}\n"
            + (f"Phiên bản trước (viết khác hẳn): {previous_summary}\n" if previous_summary else "")
            + f"Dữ liệu PKB:\n{json.dumps(compact, ensure_ascii=False, indent=2)}\n\n"
            "Trả về JSON theo đúng schema."
        )

    source = "ai"
    fields: dict[str, Any] | None = None
    try:
        llm = make_llm()
        res = await llm.generate_json(
            step="swiss_script",
            system=system_prompt,
            prompt=user_prompt,
            response_schema=SWISS_SCRIPT_SCHEMA,
        )
        if isinstance(res.data, dict):
            fields = res.data
    except Exception as exc:  # noqa: BLE001
        log.warning("swiss_script LLM fallback (seed=%d): %s", seed, exc)

    if fields is None:
        source = "pkb_fallback"
        fields = _fallback_swiss_fields(
            compact,
            product_name=product_name,
            host=host,
            story_angle=angle,
            variation_seed=seed,
            language=lang,
        )

    scenes = _assemble_swiss_scenes(
        fields,
        product_name=product_name,
        host=host,
        pricing_line=pricing_line,
        format_length=fmt,
        language=lang,
    )
    scenes = apply_swiss_variation_to_scenes(scenes, variation_plan)

    valid_pals = set(SWISS_PALETTE_PRESETS.keys()) | {"brand-lab"}
    rec_pal = (
        variation_plan.color_preset
        if (has_history or seed > 1) and variation_plan.color_preset in valid_pals
        else str(fields.get("recommended_palette_preset") or variation_plan.color_preset).strip()
    )
    if rec_pal not in valid_pals:
        rec_pal = "vermilion-carbon"
    if has_brand and seed == 1 and not has_history:
        rec_pal = "brand-lab"

    return {
        "source": source,
        "summary": str(
            fields.get("summary")
            or f"Swiss Motion Lab ({angle}, {lang.upper()}) #{seed} — {product_name}"
        ).strip()[:240],
        "story_angle": angle,
        "format_length": fmt,
        "language": lang,
        "variation_seed": seed,
        "detected_brand_color": detected_brand_color or "#E53E22",
        "has_detected_brand_color": has_brand,
        "recommended_palette_preset": rec_pal,
        "variation": variation_plan.to_dict(
            scene_sequence=[str(s.get("type") or "") for s in scenes]
        ),
        "scenes": scenes,
    }
