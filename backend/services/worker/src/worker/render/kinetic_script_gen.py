"""AI tạo kịch bản từ ngắn (short-word power beats) cho template `kinetic-promo` từ PKB.

Bám sát đúng nhịp phim gốc kiểu agency reels (Cynosure):
- Luân phiên mạnh giữa nền Đỏ/Mesh tối và màn TRẮNG flash sắc nét.
- Mỗi beat chỉ hiển thị 1–3 từ ngắn cực đắt (không nhồi câu dài, không cắt cụt chữ).
- Hỗ trợ 4 góc kể chuyện, 3 độ dài (7/9/11 beats), 5 bộ màu mesh và `variation_seed`
  để mỗi lần xuất video tạo ra một biến thể khác hẳn.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any
from urllib.parse import urlparse

from worker.language_utils import normalize_language, script_language_prompt_rule
from worker.m1.llm import make_llm
from worker.render.design import normalize_hex
from worker.render.text_budget import (
    apply_schema_max_lengths,
    enforce_text_budget,
    prompt_budget_rules,
)

log = logging.getLogger("worker.render.kinetic_script_gen")

KINETIC_STORY_ANGLES: tuple[str, ...] = (
    "brand-impact",
    "pain-relief",
    "feature-punch",
    "proof-boost",
)

KINETIC_FORMAT_LENGTHS: dict[str, tuple[str, ...]] = {
    "fast": (
        "cursor_pill_headline",
        "blank_flash",
        "trash_painpoints",
        "cursor_select_zoom",
        "eye_pillars",
        "cta_move",
        "outro_cursor",
    ),
    "standard": (
        "cursor_pill_headline",
        "blank_flash",
        "trash_painpoints",
        "cursor_select_zoom",
        "eye_pillars",
        "kinetic_beats",
        "kinetic_pan_trio",
        "cta_move",
        "outro_cursor",
    ),
    "full": (
        "cursor_pill_headline",
        "blank_flash",
        "trash_painpoints",
        "cursor_select_zoom",
        "eye_pillars",
        "kinetic_beats",
        "portfolio_flash",
        "wave_metrics",
        "kinetic_pan_trio",
        "cta_move",
        "outro_cursor",
    ),
}

KINETIC_THEME_PRESETS: dict[str, dict[str, str]] = {
    "crimson-agency": {
        "primary": "#DC0A14",
        "primary_dark": "#6B0206",
        "dark": "#070102",
        "light": "#FFFFFF",
    },
    "electric-violet": {
        "primary": "#7C3AED",
        "primary_dark": "#3B0764",
        "dark": "#090212",
        "light": "#FFFFFF",
    },
    "emerald-pulse": {
        "primary": "#059669",
        "primary_dark": "#064E3B",
        "dark": "#020F0A",
        "light": "#FFFFFF",
    },
    "amber-flame": {
        "primary": "#EA580C",
        "primary_dark": "#7C2D12",
        "dark": "#100501",
        "light": "#FFFFFF",
    },
    "cobalt-surge": {
        "primary": "#2563EB",
        "primary_dark": "#1E3A8A",
        "dark": "#030917",
        "light": "#FFFFFF",
    },
    "rose-kinetic": {
        "primary": "#E11D48",
        "primary_dark": "#881337",
        "dark": "#100208",
        "light": "#FFFFFF",
    },
}


def _darken(hex_color: str, factor: float = 0.46) -> str:
    clean = normalize_hex(hex_color, "#DC0A14")[1:]
    r = max(0, min(255, int(round(int(clean[0:2], 16) * factor))))
    g = max(0, min(255, int(round(int(clean[2:4], 16) * factor))))
    b = max(0, min(255, int(round(int(clean[4:6], 16) * factor))))
    return f"#{r:02X}{g:02X}{b:02X}"


def resolve_kinetic_theme(
    preset: str | None,
    brand_accent: str | None = None,
    overrides: dict[str, Any] | None = None,
) -> dict[str, str]:
    key = (preset or "crimson-agency").strip().lower()
    if key == "brand-glow":
        primary = normalize_hex(brand_accent or "#DC0A14", "#DC0A14")
        theme = {
            "primary": primary,
            "primary_dark": _darken(primary, 0.46),
            "dark": _darken(primary, 0.06),
            "light": "#FFFFFF",
        }
    else:
        theme = dict(KINETIC_THEME_PRESETS.get(key, KINETIC_THEME_PRESETS["crimson-agency"]))
    if isinstance(overrides, dict):
        for k in ("primary", "primary_dark", "dark", "light"):
            if isinstance(overrides.get(k), str) and overrides[k].strip():
                theme[k] = normalize_hex(overrides[k], theme[k])
    theme["ink"] = "#161616"
    return theme


KINETIC_SCRIPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": [
        "summary",
        "recommended_theme_preset",
        "pill_prefix",
        "pill_highlight",
        "pill_narration",
        "blank_line1",
        "blank_line2",
        "blank_narration",
        "pain_items",
        "pain_narration",
        "select_before",
        "select_word",
        "select_after",
        "select_narration",
        "pillar_labels",
        "pillar_narration",
        "beat_top",
        "beat_mega",
        "beat_bottom",
        "beat_narration",
        "metrics",
        "metrics_narration",
        "trio_prefix",
        "trio_words",
        "trio_narration",
        "cta_line1_pre",
        "cta_line1_bold",
        "cta_line2",
        "cta_prompt_pre",
        "cta_prompt_bold",
        "cta_giant_top",
        "cta_giant_bottom",
        "cta_narration",
    ],
    "properties": {
        "summary": {"type": "string"},
        "recommended_theme_preset": {
            "type": "string",
            "enum": [
                "crimson-agency",
                "brand-glow",
                "electric-violet",
                "emerald-pulse",
                "amber-flame",
            ],
        },
        "pill_prefix": {"type": "string"},
        "pill_highlight": {"type": "string"},
        "pill_narration": {"type": "string"},
        "blank_line1": {"type": "string"},
        "blank_line2": {"type": "string"},
        "blank_narration": {"type": "string"},
        "pain_items": {"type": "array", "items": {"type": "string"}},
        "pain_narration": {"type": "string"},
        "select_before": {"type": "string"},
        "select_word": {"type": "string"},
        "select_after": {"type": "string"},
        "select_narration": {"type": "string"},
        "pillar_labels": {"type": "array", "items": {"type": "string"}},
        "pillar_narration": {"type": "string"},
        "beat_top": {"type": "string"},
        "beat_mega": {"type": "string"},
        "beat_bottom": {"type": "string"},
        "beat_narration": {"type": "string"},
        "metrics": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["value", "label"],
                "properties": {
                    "value": {"type": "string"},
                    "label": {"type": "string"},
                },
            },
        },
        "metrics_narration": {"type": "string"},
        "trio_prefix": {"type": "string"},
        "trio_words": {"type": "array", "items": {"type": "string"}},
        "trio_narration": {"type": "string"},
        "cta_line1_pre": {"type": "string"},
        "cta_line1_bold": {"type": "string"},
        "cta_line2": {"type": "string"},
        "cta_prompt_pre": {"type": "string"},
        "cta_prompt_bold": {"type": "string"},
        "cta_giant_top": {"type": "string"},
        "cta_giant_bottom": {"type": "string"},
        "cta_narration": {"type": "string"},
    },
}


apply_schema_max_lengths(
    KINETIC_SCRIPT_SCHEMA,
    {
        "pill_prefix": "headline",
        "pill_highlight": "badge",
        "blank_line1": "headline",
        "blank_line2": "headline",
        "pain_items": "badge",
        "select_before": "word_punch",
        "select_word": "badge",
        "select_after": "badge",
        "pillar_labels": "badge",
        "beat_top": "badge",
        "beat_mega": "word_punch",
        "beat_bottom": "badge",
        "trio_prefix": "word_punch",
        "trio_words": "badge",
        "cta_line1_pre": "badge",
        "cta_line1_bold": "badge",
        "cta_line2": "headline",
        "cta_prompt_pre": "badge",
        "cta_prompt_bold": "badge",
        "cta_giant_top": "word_punch",
        "cta_giant_bottom": "word_punch",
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


def _split_brand_outro(product_name: str, host: str) -> tuple[str, str, str]:
    clean = re.sub(r"\s+", " ", product_name).strip() or host.split(".")[0]
    parts = [p for p in re.split(r"[\s\-_]+", clean) if p]
    if len(parts) >= 2:
        return parts[0].upper()[:10], parts[1].upper()[:10], host[:26]
    word = parts[0].upper() if parts else "BRAND"
    if len(word) >= 6:
        mid = len(word) // 2
        return word[:mid], word[mid:], host[:26]
    return word, "APP", host[:26]


def _trim_words(text: str, max_words: int, max_chars: int) -> str:
    return enforce_text_budget(
        text,
        "headline",
        max_words=max_words,
        max_chars=max_chars,
        strip_trailing_punct=True,
    )


def _compact_pkb(pkb: dict[str, Any]) -> dict[str, Any]:
    id_raw = pkb.get("identity")
    identity: dict[str, Any] = id_raw if isinstance(id_raw, dict) else {}
    id_name = identity.get("name")
    id_tag = identity.get("tagline")

    features: list[dict[str, str]] = []
    for item in (pkb.get("features") or [])[:8]:
        if isinstance(item, dict):
            features.append(
                {
                    "name": str(item.get("name") or "").strip()[:60],
                    "description": str(item.get("description") or "").strip()[:140],
                }
            )

    plans: list[dict[str, Any]] = []
    pr_raw = pkb.get("pricing")
    pricing: dict[str, Any] = pr_raw if isinstance(pr_raw, dict) else {}
    for plan in (pricing.get("plans") or [])[:4]:
        if isinstance(plan, dict):
            plans.append(
                {
                    "name": plan.get("name"),
                    "price": plan.get("list_price"),
                    "currency": plan.get("currency"),
                    "unit": plan.get("price_unit"),
                    "limits": (plan.get("limits") or [])[:2],
                }
            )

    usps = [
        str(u.get("text") or "").strip()[:120]
        for u in (pkb.get("usp") or [])[:4]
        if isinstance(u, dict) and str(u.get("text") or "").strip()
    ]
    limitations = [
        str(x.get("text") or "").strip()[:100]
        for x in (pkb.get("limitations") or [])[:3]
        if isinstance(x, dict) and str(x.get("text") or "").strip()
    ]

    return {
        "name": id_name.get("value") if isinstance(id_name, dict) else "",
        "tagline": (
            id_tag.get("value") or id_tag.get("evidence") if isinstance(id_tag, dict) else ""
        ),
        "features": features,
        "pricing_plans": plans,
        "usp": usps,
        "limitations": limitations,
    }


def _extract_pkb_metrics(compact: dict[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for plan in compact.get("pricing_plans") or []:
        price = plan.get("price")
        name = str(plan.get("name") or "").strip()
        if price == 0:
            val = "0đ"
            lbl = f"Gói {name[:10]}" if name else "Miễn Phí"
        elif price is not None:
            cur = str(plan.get("currency") or "USD").strip()
            sym = "$" if cur.upper() == "USD" else cur
            val = f"{sym}{price}" if sym == "$" else f"{price} {sym}"
            lbl = f"Gói {name[:10]}" if name else "Nâng Cấp"
        else:
            continue
        if val not in seen:
            seen.add(val)
            out.append({"value": val[:10], "label": _trim_words(lbl, 3, 18)})
        if len(out) >= 3:
            break

    stat_re = re.compile(r"([+]?\d+(?:[.,]\d+)?\s*(?:%|x|×|K|M|B|\+))(?!\w)", re.IGNORECASE)
    for usp in compact.get("usp") or []:
        m = stat_re.search(usp)
        if m:
            val = m.group(1).replace(" ", "")[:10]
            if val not in seen:
                seen.add(val)
                out.append({"value": val, "label": "Người Dùng"})
        if len(out) >= 3:
            break
    return out


def _assemble_kinetic_scenes(
    fields: dict[str, Any],
    *,
    product_name: str,
    host: str,
    format_length: str,
) -> list[dict[str, Any]]:
    word1, word2, tagline = _split_brand_outro(product_name, host)

    raw_pains = fields.get("pain_items")
    pains = [
        _trim_words(str(x), 3, 22)
        for x in (raw_pains if isinstance(raw_pains, list) else [])
        if str(x or "").strip()
    ][:3]
    for fb in ("Việc Rời Rạc", "Quên Hạn Chót", "Mất Tập Trung"):
        if len(pains) < 3:
            pains.append(fb)

    raw_pillars = fields.get("pillar_labels")
    pillars = [
        _trim_words(str(x), 2, 16)
        for x in (raw_pillars if isinstance(raw_pillars, list) else [])
        if str(x or "").strip()
    ][:4]
    for fb in ("Gọn Nhẹ", "Tốc Độ", "Rõ Ràng", "Đồng Bộ"):
        if len(pillars) < 4:
            pillars.append(fb)
    pillar_icons = ("fingerprint", "move", "book", "award")
    pillar_pos = ("tr", "tl", "bl", "br")

    raw_metrics = fields.get("metrics")
    metric_icons = ("users", "percent", "eye", "sync")
    metrics: list[dict[str, str]] = []
    if isinstance(raw_metrics, list):
        for idx, m in enumerate(raw_metrics[:3]):
            if isinstance(m, dict) and str(m.get("value") or "").strip():
                metrics.append(
                    {
                        "value": str(m["value"]).strip()[:10],
                        "label": _trim_words(str(m.get("label") or "Nổi Bật"), 3, 18),
                        "icon": metric_icons[idx % len(metric_icons)],
                    }
                )
    if not metrics:
        metrics = [
            {"value": "0đ", "label": "Dùng Miễn Phí", "icon": "users"},
            {"value": "1-Click", "label": "Bắt Đầu Ngay", "icon": "percent"},
        ]

    raw_trio = fields.get("trio_words")
    trio = [
        _trim_words(str(x), 2, 14)
        for x in (raw_trio if isinstance(raw_trio, list) else [])
        if str(x or "").strip()
    ][:3]
    for fb in ("Tập Trung", "Nhanh Gọn", "Hiệu Quả"):
        if len(trio) < 3:
            trio.append(fb)

    giant_top = _trim_words(str(fields.get("cta_giant_top") or "BỨT"), 1, 6).upper() or "BỨT"
    giant_bot = _trim_words(str(fields.get("cta_giant_bottom") or "PHÁ"), 1, 6).upper() or "PHÁ"

    full_map: dict[str, dict[str, Any]] = {
        "cursor_pill_headline": {
            "id": "k01_pill",
            "type": "cursor_pill_headline",
            "narration": str(
                fields.get("pill_narration") or f"Mọi ý tưởng với {product_name}"
            ).strip()[:90],
            "min_duration_s": 2.2,
            "pad_after_s": 0.12,
            "data": {
                "prefix": _trim_words(str(fields.get("pill_prefix") or "Mọi công việc"), 3, 22),
                "highlight": _trim_words(str(fields.get("pill_highlight") or "Bắt Đầu"), 2, 14),
            },
        },
        "blank_flash": {
            "id": "k02_blank",
            "type": "blank_flash",
            "narration": str(fields.get("blank_narration") or "Từ một trang giấy trắng.").strip()[
                :70
            ],
            "min_duration_s": 1.5,
            "pad_after_s": 0.10,
            "data": {
                "line1": _trim_words(str(fields.get("blank_line1") or "Trang Giấy"), 2, 16),
                "line2": _trim_words(str(fields.get("blank_line2") or "Trắng"), 2, 16),
            },
        },
        "trash_painpoints": {
            "id": "k03_trash",
            "type": "trash_painpoints",
            "narration": str(fields.get("pain_narration") or ". ".join(pains) + ".").strip()[:100],
            "min_duration_s": 3.5,
            "pad_after_s": 0.12,
            "data": {"items": pains},
        },
        "cursor_select_zoom": {
            "id": "k04_select",
            "type": "cursor_select_zoom",
            "narration": str(
                fields.get("select_narration") or f"Rồi {product_name} xuất hiện."
            ).strip()[:80],
            "min_duration_s": 2.1,
            "pad_after_s": 0.12,
            "data": {
                "before": _trim_words(str(fields.get("select_before") or "Rồi"), 2, 12),
                "selected": _trim_words(str(fields.get("select_word") or product_name), 2, 16),
                "after": _trim_words(str(fields.get("select_after") or "Xuất Hiện"), 2, 14),
            },
        },
        "eye_pillars": {
            "id": "k05_pillars",
            "type": "eye_pillars",
            "narration": str(fields.get("pillar_narration") or ". ".join(pillars) + ".").strip()[
                :100
            ],
            "min_duration_s": 4.0,
            "pad_after_s": 0.12,
            "data": {
                "pillars": [
                    {
                        "label": pillars[i],
                        "icon": pillar_icons[i],
                        "pos": pillar_pos[i],
                    }
                    for i in range(4)
                ]
            },
        },
        "kinetic_beats": {
            "id": "k06_beats",
            "type": "kinetic_beats",
            "narration": str(
                fields.get("beat_narration") or f"Đây là lúc {product_name} tỏa sáng."
            ).strip()[:85],
            "min_duration_s": 2.5,
            "pad_after_s": 0.12,
            "data": {
                "beats": [
                    {
                        "text": _trim_words(str(fields.get("beat_top") or "Đây là lúc"), 3, 18),
                        "style": "sub",
                    },
                    {
                        "text": _trim_words(
                            str(fields.get("beat_mega") or product_name.upper()), 2, 16
                        ).upper(),
                        "style": "mega",
                    },
                    {
                        "text": _trim_words(str(fields.get("beat_bottom") or "Tỏa Sáng"), 3, 18),
                        "style": "sub",
                    },
                ]
            },
        },
        "portfolio_flash": {
            "id": "k07_demo",
            "type": "portfolio_flash",
            "narration": f"Giao diện thực tế trên {product_name}.",
            "min_duration_s": 3.0,
            "pad_after_s": 0.12,
            "data": {
                "slides": [
                    {
                        "kind": "mockup",
                        "bg": "#0e5568",
                        "host": host,
                        "title": _trim_words(
                            str(fields.get("cta_prompt_bold") or product_name), 4, 28
                        ),
                        "tag": "LIVE DEMO",
                        "cta": f"Dùng {product_name[:14]}",
                    }
                ]
            },
        },
        "wave_metrics": {
            "id": "k08_wave",
            "type": "wave_metrics",
            "narration": str(
                fields.get("metrics_narration")
                or " ".join(f"{m['value']} {m['label']}." for m in metrics)
            ).strip()[:100],
            "min_duration_s": 4.2,
            "pad_after_s": 0.12,
            "data": {"metrics": metrics},
        },
        "kinetic_pan_trio": {
            "id": "k09_trio",
            "type": "kinetic_pan_trio",
            "narration": str(
                fields.get("trio_narration")
                or ". ".join(f"{fields.get('trio_prefix') or 'Thêm'} {w}" for w in trio) + "."
            ).strip()[:90],
            "min_duration_s": 2.7,
            "pad_after_s": 0.12,
            "data": {
                "prefix": _trim_words(str(fields.get("trio_prefix") or "Thêm"), 1, 10),
                "words": trio,
            },
        },
        "cta_move": {
            "id": "k10_cta",
            "type": "cta_move",
            "narration": str(
                fields.get("cta_narration") or f"Trải nghiệm {product_name} ngay tại {host}."
            ).strip()[:90],
            "min_duration_s": 3.4,
            "pad_after_s": 0.12,
            "data": {
                "line1_pre": _trim_words(str(fields.get("cta_line1_pre") or "Muốn"), 2, 14),
                "line1_bold": _trim_words(str(fields.get("cta_line1_bold") or "Bứt Phá"), 2, 16),
                "line2": _trim_words(str(fields.get("cta_line2") or "Mỗi Ngày"), 3, 20),
                "prompt_pre": _trim_words(str(fields.get("cta_prompt_pre") or "Hãy để"), 2, 16),
                "prompt_bold": _trim_words(
                    str(fields.get("cta_prompt_bold") or product_name), 2, 18
                ),
                "giant_top": giant_top,
                "giant_bottom": giant_bot,
            },
        },
        "outro_cursor": {
            "id": "k11_outro",
            "type": "outro_cursor",
            "narration": product_name,
            "min_duration_s": 2.1,
            "pad_after_s": 0.35,
            "data": {"word1": word1, "word2": word2, "tagline": tagline},
        },
    }

    selected = KINETIC_FORMAT_LENGTHS.get(format_length, KINETIC_FORMAT_LENGTHS["standard"])
    return [full_map[stype] for stype in selected]


def _fallback_kinetic_fields(
    compact: dict[str, Any],
    *,
    product_name: str,
    host: str,
    story_angle: str,
    variation_seed: int,
) -> dict[str, Any]:
    feats = compact.get("features") or []
    offset = max(0, variation_seed - 1)
    rotated = feats[offset % len(feats) :] + feats[: offset % len(feats)] if feats else []
    feat_names = [_trim_words(str(f.get("name") or ""), 2, 15) for f in rotated]
    feat_names = [f for f in feat_names if f]

    while len(feat_names) < 4:
        feat_names.append(["Nhanh Gọn", "Rõ Nét", "Đồng Bộ", "Thông Minh"][len(feat_names)])

    metrics = _extract_pkb_metrics(compact)
    theme_cycle = [
        "crimson-agency",
        "brand-glow",
        "electric-violet",
        "emerald-pulse",
        "amber-flame",
    ]
    giant_pairs = [("BỨT", "PHÁ"), ("TỐC", "ĐỘ"), ("GỌN", "GÀNG"), ("TỎA", "SÁNG")]
    g_top, g_bot = giant_pairs[(variation_seed - 1) % len(giant_pairs)]

    hook_variants = {
        "brand-impact": ("Mọi Ý Tưởng", "Bắt Đầu", "Trang Giấy", "Trắng"),
        "pain-relief": ("Ngừng Để", "Rối Loạn", "Lãng Phí", "Thời Gian"),
        "feature-punch": ("Tất Cả", "Gọn Gàng", "Trong Một", "Chạm"),
        "proof-boost": ("Con Số", "Lên Tiếng", "Hiệu Quả", "Thật"),
    }
    p_pre, p_hl, b1, b2 = hook_variants.get(story_angle, hook_variants["brand-impact"])

    return {
        "summary": (
            f"Kinetic Promo từ ngắn ({story_angle}, bản #{variation_seed}) cho {product_name}."
        ),
        "recommended_theme_preset": theme_cycle[(variation_seed - 1) % len(theme_cycle)],
        "pill_prefix": p_pre,
        "pill_highlight": p_hl,
        "pill_narration": f"{p_pre} {p_hl.lower()}",
        "blank_line1": b1,
        "blank_line2": b2,
        "blank_narration": f"từ {b1.lower()} {b2.lower()}.",
        "pain_items": ["Việc Rời Rạc", "Quên Hạn Chót", "Mất Tập Trung"],
        "pain_narration": "Việc rời rạc. Quên hạn chót. Mất tập trung.",
        "select_before": "Rồi",
        "select_word": product_name[:14],
        "select_after": "Xuất Hiện",
        "select_narration": f"Rồi {product_name} xuất hiện.",
        "pillar_labels": feat_names[:4],
        "pillar_narration": ". ".join(feat_names[:4]) + ".",
        "beat_top": "Đây là lúc",
        "beat_mega": product_name.upper()[:14],
        "beat_bottom": "Tỏa Sáng",
        "beat_narration": f"Đây là lúc {product_name} tỏa sáng.",
        "metrics": metrics,
        "metrics_narration": " ".join(f"{m['value']} {m['label']}." for m in metrics)
        or f"Dùng thử miễn phí trên {product_name}.",
        "trio_prefix": "Thêm",
        "trio_words": ["Tập Trung", "Nhanh Gọn", "Kiểm Soát"],
        "trio_narration": "Thêm tập trung. Thêm nhanh gọn. Thêm kiểm soát.",
        "cta_line1_pre": "Muốn",
        "cta_line1_bold": "Bứt Phá",
        "cta_line2": "Mỗi Ngày",
        "cta_prompt_pre": "Trải nghiệm",
        "cta_prompt_bold": product_name[:16],
        "cta_giant_top": g_top,
        "cta_giant_bottom": g_bot,
        "cta_narration": f"Trải nghiệm {product_name} ngay tại {host}.",
    }


async def generate_kinetic_script(
    *,
    product: dict[str, Any],
    pkb: dict[str, Any],
    story_angle: str = "brand-impact",
    format_length: str = "standard",
    language: str = "vi",
    variation_seed: int = 1,
    previous_summary: str | None = None,
    detected_brand_color: str | None = None,
    recent_history: list[dict[str, Any]] | None = None,
    exclude_fingerprints: list[str] | None = None,
) -> dict[str, Any]:
    """AI sinh kịch bản Kinetic Promo nhấn mạnh từ ngắn 1–3 từ trực tiếp từ PKB."""
    from worker.render.motion_variation import (
        apply_kinetic_variation_to_scenes,
        pick_motion_variation,
    )

    lang = normalize_language(language, default="vi")

    has_brand = bool(detected_brand_color and str(detected_brand_color).strip())
    seed = max(1, min(999, int(variation_seed or 1)))
    variation_plan = pick_motion_variation(
        template="kinetic-promo",
        variation_seed=seed,
        has_brand_color=has_brand,
        recent_history=recent_history,
        exclude_fingerprints=exclude_fingerprints,
    )
    has_history = bool(recent_history or exclude_fingerprints)
    raw_angle = story_angle if story_angle in KINETIC_STORY_ANGLES else "brand-impact"
    angle = (
        variation_plan.story_angle
        if (
            has_history
            and raw_angle == "brand-impact"
            and variation_plan.story_angle in KINETIC_STORY_ANGLES
        )
        else raw_angle
    )
    fmt = format_length if format_length in KINETIC_FORMAT_LENGTHS else "standard"

    compact = _compact_pkb(pkb)
    product_name = (
        str(product.get("name") or "").strip() or str(compact.get("name") or "").strip() or "Brand"
    )
    website_url = str(product.get("website_url") or "").strip()
    host = _host_from_url(website_url, f"{product_name.lower().replace(' ', '')}.app")

    angle_guides = {
        "brand-impact": (
            "Nhịp agency gốc (Cynosure): mở đầu ngắn 2–3 từ → màn trắng 2 từ → vứt 3 nỗi đau vào "
            "sọt rác → bật tên sản phẩm/giải pháp → 4 từ trụ cột → CTA chữ khổng lồ."
        ),
        "pain-relief": (
            "Đánh thẳng 3 nỗi đau thực tế người dùng gặp phải trước khi dùng sản phẩm, ném gọn vào "
            "thùng rác rồi bật mạnh giá trị giải phóng."
        ),
        "feature-punch": (
            "Bắn liên thanh các từ khóa tính năng đắt nhất từ PKB (mỗi ô chỉ 1–2 từ cực sắc)."
        ),
        "proof-boost": (
            "Đẩy mạnh số liệu, gói miễn phí và giá thật từ PKB (tuyệt đối không bịa con số)."
        ),
    }

    lang_rule = (
        "1. Mọi chữ hiển thị trên màn hình bằng TIẾNG VIỆT có dấu, sắc gọn, tối đa 1–3 từ:\n"
        if lang == "vi"
        else (
            f"1. {script_language_prompt_rule(lang)} "
            "Keep every on-screen text punchy (1–3 short words):\n"
        )
    )
    system_prompt = (
        "Bạn là Motion Copywriter cho video Kinetic Typography tốc độ cao (giống reel Cynosure: "
        "nền Đỏ/Mesh luân phiên màn Trắng flash).\n"
        "NGUYÊN TẮC SỐNG CÒN — CHỈ DÙNG TỪ NGẮN SIÊU ĐẮT (1–3 TỪ), KHÔNG VIẾT CÂU DÀI:\n"
        + lang_rule
        + "   - pill_prefix: 2–3 từ (VD 'Mọi công việc'), pill_highlight: 1–2 từ ('Bắt Đầu').\n"
        "   - blank_line1 & blank_line2 (màn TRẮNG flash): MỖI DÒNG 1–2 từ (VD 'Quá Nhiều' / "
        "'Việc Rời Rạc').\n"
        "   - pain_items (vứt vào THÙNG RÁC): đúng 3 NỖI ĐAU thực tế sản phẩm giải quyết "
        "(mỗi mục 2–3 từ, <= 20 ký tự). TUYỆT ĐỐI KHÔNG ném tính năng của sản phẩm vào thùng rác!\n"
        "   - select_before (1 từ), select_word (1–2 từ khóa đắt nhất), select_after (1–2 từ) "
        "(màn TRẮNG, VD 'Rồi' / 'Rõ Ràng' / 'Lên Ngôi' hoặc 'Khi' / 'Todoist' / 'Xuất Hiện').\n"
        "   - pillar_labels: đúng 4 nhãn trụ cột sản phẩm, MỖI NHÃN 1–2 từ <= 14 ký tự "
        "(VD 'Ghi Nhanh', 'Lịch Tuần', 'Làm Nhóm', '50+ Mẫu').\n"
        "   - beat_top (2–3 từ), beat_mega (1 từ IN HOA cực mạnh), beat_bottom (2 từ).\n"
        "   - metrics: 2–3 chỉ số/giá CÓ THẬT trong PKB (KHÔNG bịa số). value ngắn (VD '0đ', "
        "'$5/th', '50+'), label 2 từ.\n"
        "   - trio_prefix: đúng 1 từ (VD 'Thêm'), trio_words: 3 danh từ/tính từ 1–2 từ "
        "(VD ['Tập Trung', 'Nhanh Gọn', 'Kiểm Soát']).\n"
        "   - cta_giant_top & cta_giant_bottom: 2 từ đơn IN HOA ghép thành khẩu hiệu cực mạnh "
        "(VD 'BỨT' / 'PHÁ' hoặc 'NHANH' / 'GỌN').\n"
        "2. Các trường *_narration viết thật ngắn (3–8 từ) khớp đúng từ hiển thị trên cảnh đó.\n"
        "3. Nếu có 'Phiên bản trước đó', hãy chọn bộ từ khóa & góc đánh KHÁC HẲN.\n"
        + prompt_budget_rules("9:16")
    )

    user_prompt = (
        f"Sản phẩm: {product_name} ({website_url or host})\n"
        f"Góc tiếp cận: {angle} — {angle_guides[angle]}\n"
        f"Độ dài: {fmt} ({len(KINETIC_FORMAT_LENGTHS[fmt])} beats)\n"
        f"Biến thể số: #{seed}\n"
        + (
            f"Phiên bản trước đó (hãy viết khác hẳn): {previous_summary}\n"
            if previous_summary
            else ""
        )
        + f"Dữ liệu PKB:\n{json.dumps(compact, ensure_ascii=False, indent=2)}\n\n"
        "Trả về JSON theo đúng schema."
    )

    source = "ai"
    fields: dict[str, Any] | None = None
    try:
        llm = make_llm()
        res = await llm.generate_json(
            step="kinetic_script",
            system=system_prompt,
            prompt=user_prompt,
            response_schema=KINETIC_SCRIPT_SCHEMA,
        )
        if isinstance(res.data, dict):
            fields = res.data
    except Exception as exc:  # noqa: BLE001
        log.warning("kinetic_script LLM fallback (seed=%d): %s", seed, exc)

    if fields is None:
        source = "pkb_fallback"
        fields = _fallback_kinetic_fields(
            compact,
            product_name=product_name,
            host=host,
            story_angle=angle,
            variation_seed=seed,
        )

    scenes = _assemble_kinetic_scenes(
        fields,
        product_name=product_name,
        host=host,
        format_length=fmt,
    )
    scenes = apply_kinetic_variation_to_scenes(scenes, variation_plan)

    valid_themes = set(KINETIC_THEME_PRESETS.keys()) | {"brand-glow"}
    rec_theme = (
        variation_plan.color_preset
        if (has_history or seed > 1) and variation_plan.color_preset in valid_themes
        else str(fields.get("recommended_theme_preset") or variation_plan.color_preset).strip()
    )
    if rec_theme not in valid_themes:
        rec_theme = "crimson-agency"
    if has_brand and seed == 1 and not has_history:
        rec_theme = "brand-glow"

    return {
        "source": source,
        "summary": str(
            fields.get("summary") or f"Kinetic Promo ({angle}) #{seed} cho {product_name}"
        ).strip()[:240],
        "story_angle": angle,
        "format_length": fmt,
        "language": lang,
        "variation_seed": seed,
        "detected_brand_color": detected_brand_color or "#DC0A14",
        "has_detected_brand_color": has_brand,
        "recommended_theme_preset": rec_theme,
        "variation": variation_plan.to_dict(
            scene_sequence=[str(s.get("type") or "") for s in scenes]
        ),
        "scenes": scenes,
    }
