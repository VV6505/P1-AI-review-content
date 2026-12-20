"""AI tạo kịch bản riêng & bộ biến thể cho template `modular-saas` trực tiếp từ PKB đã cào.

Không phụ thuộc kịch bản voiceover TTS chung ở Step 4: mỗi lần gọi tạo mới theo
`story_angle`, `format_length` và `variation_seed` (có thể nhận `previous_summary`
để đổi hẳn góc kể chuyện, câu chữ và thứ tự nhấn mạnh cho các lần xuất video tiếp theo).
"""

from __future__ import annotations

import colorsys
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

log = logging.getLogger("worker.render.modular_script_gen")

STORY_ANGLES: tuple[str, ...] = (
    "launch",
    "pain-solution",
    "feature-deepdive",
    "proof-pricing",
)

FORMAT_LENGTHS: dict[str, tuple[str, ...]] = {
    "short": (
        "minimal_story",
        "brand_intro",
        "hero_modal",
        "bento_showcase",
        "one_click_ripple",
        "skyline_outro",
    ),
    "standard": (
        "minimal_story",
        "brand_intro",
        "hero_modal",
        "bento_showcase",
        "ai_prompt_modal",
        "ai_tree_builder",
        "bauhaus_trio",
        "skyline_outro",
    ),
    "full": (
        "minimal_story",
        "brand_intro",
        "hero_modal",
        "bento_showcase",
        "ai_prompt_modal",
        "venn_chart_split",
        "ai_tree_builder",
        "one_click_ripple",
        "bauhaus_trio",
        "persona_roller",
        "skyline_outro",
    ),
}

SCENE_DEFAULT_DURATIONS: dict[str, float] = {
    "minimal_story": 4.5,
    "brand_intro": 5.0,
    "hero_modal": 3.0,
    "bento_showcase": 4.5,
    "ai_prompt_modal": 4.5,
    "venn_chart_split": 4.5,
    "ai_tree_builder": 5.0,
    "one_click_ripple": 3.5,
    "bauhaus_trio": 4.5,
    "persona_roller": 4.0,
    "skyline_outro": 5.0,
}

SCENE_TYPE_ID_PREFIX: dict[str, str] = {
    "minimal_story": "m01_story",
    "brand_intro": "m02_intro",
    "hero_modal": "m03_modal",
    "bento_showcase": "m04_bento",
    "ai_prompt_modal": "m05_prompt",
    "venn_chart_split": "m06_venn",
    "ai_tree_builder": "m07_tree",
    "one_click_ripple": "m08_click",
    "bauhaus_trio": "m09_trio",
    "persona_roller": "m10_persona",
    "skyline_outro": "m11_outro",
}

MODULAR_PALETTE_PRESETS: dict[str, dict[str, Any]] = {
    "swiss-classic": {
        "paper": "#f3f4f4",
        "ink": "#111315",
        "surface": "#ffffff",
        "muted": "#475569",
        "forest": "#113523",
        "cyan": "#1eb8f5",
        "green": "#16a85c",
        "pink": "#ff9ee2",
        "amber": "#ffae2b",
        "violet": "#b482ff",
        "coral": "#f4431e",
        "magenta": "#ff2e88",
        "dark": False,
    },
    "midnight-neon": {
        "paper": "#0c1017",
        "ink": "#f8fafc",
        "surface": "#151c27",
        "muted": "#94a3b8",
        "forest": "#123447",
        "cyan": "#22d3ee",
        "green": "#10b981",
        "pink": "#f472b6",
        "amber": "#fbbf24",
        "violet": "#a78bfa",
        "coral": "#fb7185",
        "magenta": "#e879f9",
        "dark": True,
    },
    "warm-editorial": {
        "paper": "#f7f1e5",
        "ink": "#1c1917",
        "surface": "#fffdf8",
        "muted": "#57534e",
        "forest": "#1e3a5f",
        "cyan": "#0ea5e9",
        "green": "#15803d",
        "pink": "#f9a8d4",
        "amber": "#ea580c",
        "violet": "#7c3aed",
        "coral": "#dc2626",
        "magenta": "#e11d48",
        "dark": False,
    },
    "minimal-mono": {
        "paper": "#fafafa",
        "ink": "#09090b",
        "surface": "#ffffff",
        "muted": "#52525b",
        "forest": "#18181b",
        "cyan": "#d4d4d8",
        "green": "#16a85c",
        "pink": "#e4e4e7",
        "amber": "#a1a1aa",
        "violet": "#71717a",
        "coral": "#16a85c",
        "magenta": "#16a85c",
        "dark": False,
    },
    "nordic-cobalt": {
        "paper": "#eef3fb",
        "ink": "#0f172a",
        "surface": "#ffffff",
        "muted": "#475569",
        "forest": "#172554",
        "cyan": "#38bdf8",
        "green": "#2563eb",
        "pink": "#c4b5fd",
        "amber": "#f59e0b",
        "violet": "#6366f1",
        "coral": "#f43f5e",
        "magenta": "#4f46e5",
        "dark": False,
    },
    "terracotta-studio": {
        "paper": "#fbf3ec",
        "ink": "#1f1612",
        "surface": "#fffcf9",
        "muted": "#6b5448",
        "forest": "#3f1d14",
        "cyan": "#0d9488",
        "green": "#c2410c",
        "pink": "#fda4af",
        "amber": "#f59e0b",
        "violet": "#a855f7",
        "coral": "#e11d48",
        "magenta": "#ea580c",
        "dark": False,
    },
}


def _shift_hue_hex(base_hex: str, hue_delta: float, sat_mul: float = 1.0, val: float = 0.90) -> str:
    clean = normalize_hex(base_hex, "#16A85C")[1:]
    r, g, b = (int(clean[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    h, s, _ = colorsys.rgb_to_hsv(r, g, b)
    nh = (h + hue_delta) % 1.0
    ns = max(0.35, min(0.92, s * sat_mul))
    nr, ng, nb = colorsys.hsv_to_rgb(nh, ns, max(0.30, min(0.98, val)))
    return f"#{round(nr * 255):02x}{round(ng * 255):02x}{round(nb * 255):02x}"


def resolve_modular_palette(
    preset: str | None,
    brand_accent: str | None = None,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Sinh bảng màu Bauhaus đầy đủ theo preset (và màu thương hiệu nếu là brand-adaptive/mono)."""
    key = (preset or "swiss-classic").strip().lower()
    accent = normalize_hex(brand_accent or "#16A85C", "#16A85C").lower()
    if key == "brand-adaptive":
        pal: dict[str, Any] = {
            "paper": "#f5f5f4",
            "ink": "#111315",
            "surface": "#ffffff",
            "muted": "#475569",
            "forest": _shift_hue_hex(accent, 0.0, 0.85, 0.28),
            "green": accent,
            "cyan": _shift_hue_hex(accent, 0.14, 0.92, 0.93),
            "amber": _shift_hue_hex(accent, 0.34, 0.95, 0.96),
            "pink": _shift_hue_hex(accent, 0.56, 0.55, 0.98),
            "violet": _shift_hue_hex(accent, 0.72, 0.72, 0.94),
            "coral": _shift_hue_hex(accent, 0.86, 0.92, 0.92),
            "magenta": accent,
            "dark": False,
        }
    elif key == "minimal-mono":
        pal = dict(MODULAR_PALETTE_PRESETS["minimal-mono"])
        pal["green"] = accent
        pal["coral"] = accent
        pal["magenta"] = accent
    else:
        pal = dict(MODULAR_PALETTE_PRESETS.get(key, MODULAR_PALETTE_PRESETS["swiss-classic"]))

    if isinstance(overrides, dict):
        for k, v in overrides.items():
            if k == "dark":
                pal["dark"] = bool(v)
            elif isinstance(v, str) and v.strip():
                pal[k] = v.strip()
    return pal


MODULAR_SCRIPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": [
        "summary",
        "recommended_palette_preset",
        "recommended_intro_style",
        "recommended_outro_style",
        "minimal_story_lines",
        "brand_kicker",
        "hero_title",
        "bento_top_left",
        "bento_center",
        "bento_bottom_right",
        "prompt_label",
        "prompt_phrase1",
        "prompt_phrase2",
        "venn_line1",
        "venn_line2",
        "tree_header",
        "tree_prompt",
        "tree_tag1",
        "tree_tag2",
        "tree_nodes",
        "click_pre",
        "click_button",
        "trio_words",
        "persona_prefix",
        "personas",
        "skyline1",
        "skyline2",
        "tagline1",
        "tagline2",
    ],
    "properties": {
        "summary": {"type": "string"},
        "recommended_palette_preset": {
            "type": "string",
            "enum": [
                "swiss-classic",
                "brand-adaptive",
                "midnight-neon",
                "warm-editorial",
                "minimal-mono",
            ],
        },
        "recommended_intro_style": {
            "type": "string",
            "enum": ["tunnel", "mosaic-split", "kinetic-stamp"],
        },
        "recommended_outro_style": {
            "type": "string",
            "enum": ["skyline", "logo-card"],
        },
        "minimal_story_lines": {"type": "array", "items": {"type": "string"}},
        "brand_kicker": {"type": "string"},
        "hero_title": {"type": "string"},
        "bento_top_left": {"type": "string"},
        "bento_center": {"type": "string"},
        "bento_bottom_right": {"type": "string"},
        "prompt_label": {"type": "string"},
        "prompt_phrase1": {"type": "string"},
        "prompt_phrase2": {"type": "string"},
        "venn_line1": {"type": "string"},
        "venn_line2": {"type": "string"},
        "tree_header": {"type": "string"},
        "tree_prompt": {"type": "string"},
        "tree_tag1": {"type": "string"},
        "tree_tag2": {"type": "string"},
        "tree_nodes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["code", "title"],
                "properties": {
                    "code": {"type": "string"},
                    "title": {"type": "string"},
                },
            },
        },
        "click_pre": {"type": "string"},
        "click_button": {"type": "string"},
        "trio_words": {"type": "array", "items": {"type": "string"}},
        "persona_prefix": {"type": "string"},
        "personas": {"type": "array", "items": {"type": "string"}},
        "skyline1": {"type": "string"},
        "skyline2": {"type": "string"},
        "tagline1": {"type": "string"},
        "tagline2": {"type": "string"},
    },
}


apply_schema_max_lengths(
    MODULAR_SCRIPT_SCHEMA,
    {
        "minimal_story_lines": "subtitle",
        "brand_kicker": "kicker",
        "hero_title": "title",
        "bento_top_left": "badge",
        "bento_center": "headline",
        "bento_bottom_right": "title",
        "prompt_label": "badge",
        "prompt_phrase1": "subtitle",
        "prompt_phrase2": "subtitle",
        "venn_line1": "prompt_line",
        "venn_line2": "prompt_line",
        "tree_header": "subtitle",
        "tree_prompt": "subtitle",
        "tree_tag1": "badge",
        "tree_tag2": "badge",
        "click_pre": "badge",
        "click_button": "badge",
        "trio_words": "badge",
        "persona_prefix": "badge",
        "personas": "badge",
        "skyline1": "title",
        "skyline2": "title",
        "tagline1": "title",
        "tagline2": "title",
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


def _compact_pkb_for_prompt(pkb: dict[str, Any]) -> dict[str, Any]:
    """Rút gọn PKB v0.3 giữ đủ sự thật cốt lõi để AI viết kịch bản chuẩn xác, không bịa."""
    identity = pkb.get("identity") if isinstance(pkb.get("identity"), dict) else {}
    id_name = identity.get("name") if isinstance(identity, dict) else {}
    id_tag = identity.get("tagline") if isinstance(identity, dict) else {}

    features: list[dict[str, str]] = []
    for item in (pkb.get("features") or [])[:8]:
        if isinstance(item, dict):
            features.append(
                {
                    "name": str(item.get("name") or "").strip()[:80],
                    "description": str(item.get("description") or "").strip()[:160],
                }
            )

    plans: list[dict[str, Any]] = []
    pricing_raw = pkb.get("pricing")
    pricing: dict[str, Any] = pricing_raw if isinstance(pricing_raw, dict) else {}
    for plan in (pricing.get("plans") or [])[:4]:
        if isinstance(plan, dict):
            plans.append(
                {
                    "name": plan.get("name"),
                    "price": plan.get("list_price"),
                    "currency": plan.get("currency"),
                    "unit": plan.get("price_unit"),
                    "billing": plan.get("billing_cycle"),
                    "limits": (plan.get("limits") or [])[:3],
                }
            )

    audiences: list[str] = []
    for aud in (pkb.get("audiences") or [])[:6]:
        if isinstance(aud, dict) and aud.get("segment"):
            audiences.append(str(aud["segment"]).strip())

    usps: list[str] = []
    for u in (pkb.get("usp") or [])[:4]:
        if isinstance(u, dict) and u.get("text"):
            usps.append(str(u["text"]).strip()[:140])

    use_cases: list[str] = []
    for uc in (pkb.get("use_cases") or [])[:4]:
        if isinstance(uc, dict) and uc.get("title"):
            use_cases.append(str(uc["title"]).strip()[:120])

    return {
        "name": id_name.get("value") if isinstance(id_name, dict) else "",
        "tagline": (
            id_tag.get("value") or id_tag.get("evidence") if isinstance(id_tag, dict) else ""
        ),
        "features": features,
        "pricing_plans": plans,
        "audiences": audiences,
        "usp": usps,
        "use_cases": use_cases,
    }


def _str_list(raw: Any, limit: int, max_len: int) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        s = enforce_text_budget(
            str(item or ""),
            "subtitle",
            max_words=10,
            max_chars=max_len,
            strip_trailing_punct=False,
        )
        if s:
            out.append(s)
        if len(out) >= limit:
            break
    return out


def _assemble_scenes_from_fields(
    fields: dict[str, Any],
    *,
    product_name: str,
    host: str,
    format_length: str,
) -> list[dict[str, Any]]:
    """Đóng gói 11 cảnh Modular SaaS chuẩn cấu trúc rồi lọc theo `format_length`."""
    lines = _str_list(fields.get("minimal_story_lines"), 3, 56)
    while len(lines) < 3:
        lines.append(
            [
                f"Mọi thứ gọn gàng hơn cùng {product_name}.",
                "Đừng để quy trình rời rạc làm chậm bạn.",
                "Tất cả gói gọn trong một hệ thống.",
            ][len(lines)]
        )

    raw_nodes = fields.get("tree_nodes")
    nodes: list[dict[str, str]] = []
    if isinstance(raw_nodes, list):
        for idx, nd in enumerate(raw_nodes[:3], start=1):
            if isinstance(nd, dict) and str(nd.get("title") or "").strip():
                nodes.append(
                    {
                        "code": str(nd.get("code") or f"0{idx}").strip()[:10],
                        "title": str(nd.get("title") or "").strip()[:60],
                    }
                )
    while len(nodes) < 3:
        nodes.append(
            {
                "code": f"0{len(nodes) + 1}",
                "title": f"Tính năng cốt lõi {len(nodes) + 1} của {product_name}",
            }
        )

    trio = _str_list(fields.get("trio_words"), 3, 20)
    while len(trio) < 3:
        trio.append(["Nhanh gọn,", "trực quan,", "và hiệu quả."][len(trio)])

    personas = _str_list(fields.get("personas"), 5, 20)
    while len(personas) < 5:
        personas.append(
            ["Cá nhân", "Đội nhóm", "Chuyên gia", "Quản lý", "Doanh nghiệp"][len(personas)]
        )

    tag1 = str(fields.get("tree_tag1") or product_name.upper()).strip()[:24]
    tag2 = str(fields.get("tree_tag2") or "ĐIỂM NỔI BẬT").strip()[:24]

    full_map: dict[str, dict[str, Any]] = {
        "minimal_story": {
            "id": SCENE_TYPE_ID_PREFIX["minimal_story"],
            "type": "minimal_story",
            "duration_s": SCENE_DEFAULT_DURATIONS["minimal_story"],
            "data": {"lines": lines},
        },
        "brand_intro": {
            "id": SCENE_TYPE_ID_PREFIX["brand_intro"],
            "type": "brand_intro",
            "duration_s": SCENE_DEFAULT_DURATIONS["brand_intro"],
            "data": {
                "kicker": str(fields.get("brand_kicker") or "Giới thiệu").strip()[:24],
                "brand": product_name[:20],
            },
        },
        "hero_modal": {
            "id": SCENE_TYPE_ID_PREFIX["hero_modal"],
            "type": "hero_modal",
            "duration_s": SCENE_DEFAULT_DURATIONS["hero_modal"],
            "data": {
                "title": str(fields.get("hero_title") or f"Khám phá {product_name}").strip()[:56]
            },
        },
        "bento_showcase": {
            "id": SCENE_TYPE_ID_PREFIX["bento_showcase"],
            "type": "bento_showcase",
            "duration_s": SCENE_DEFAULT_DURATIONS["bento_showcase"],
            "data": {
                "top_left": str(fields.get("bento_top_left") or "Mọi công cụ").strip()[:28],
                "center": str(fields.get("bento_center") or product_name).strip()[:36],
                "bottom_right": str(
                    fields.get("bento_bottom_right") or "ngay trong tầm tay."
                ).strip()[:40],
            },
        },
        "ai_prompt_modal": {
            "id": SCENE_TYPE_ID_PREFIX["ai_prompt_modal"],
            "type": "ai_prompt_modal",
            "duration_s": SCENE_DEFAULT_DURATIONS["ai_prompt_modal"],
            "data": {
                "label": str(
                    fields.get("prompt_label") or f"{product_name} · Trải nghiệm thực tế"
                ).strip()[:42],
                "phrase1": str(
                    fields.get("prompt_phrase1") or f"Bắt đầu nhanh với {product_name}"
                ).strip()[:60],
                "phrase2": str(fields.get("prompt_phrase2") or "Tối ưu thao tác mỗi ngày.").strip()[
                    :64
                ],
            },
        },
        "venn_chart_split": {
            "id": SCENE_TYPE_ID_PREFIX["venn_chart_split"],
            "type": "venn_chart_split",
            "duration_s": SCENE_DEFAULT_DURATIONS["venn_chart_split"],
            "data": {
                "line1": str(fields.get("venn_line1") or "Hiệu quả rõ ràng").strip()[:48],
                "line2": str(
                    fields.get("venn_line2") or f"với dữ liệu thực tế từ {product_name}."
                ).strip()[:52],
            },
        },
        "ai_tree_builder": {
            "id": SCENE_TYPE_ID_PREFIX["ai_tree_builder"],
            "type": "ai_tree_builder",
            "duration_s": SCENE_DEFAULT_DURATIONS["ai_tree_builder"],
            "data": {
                "header": str(
                    fields.get("tree_header") or f"Điểm nổi bật trên {product_name}."
                ).strip()[:68],
                "prompt": str(
                    fields.get("tree_prompt") or f"Trải nghiệm cốt lõi của {product_name}"
                ).strip()[:74],
                "tag1": tag1,
                "tag2": tag2,
                "phase2_tag": f"NỔI BẬT · {product_name[:14].upper()}",
                "phase2_suffix": "",
                "phase2_badges": [tag1[:12], tag2[:12]],
                "nodes": nodes,
            },
        },
        "one_click_ripple": {
            "id": SCENE_TYPE_ID_PREFIX["one_click_ripple"],
            "type": "one_click_ripple",
            "duration_s": SCENE_DEFAULT_DURATIONS["one_click_ripple"],
            "data": {
                "pre": str(
                    fields.get("click_pre") or f"Bắt đầu với {product_name} chỉ bằng một"
                ).strip()[:46],
                "button": str(fields.get("click_button") or "click").strip()[:16],
            },
        },
        "bauhaus_trio": {
            "id": SCENE_TYPE_ID_PREFIX["bauhaus_trio"],
            "type": "bauhaus_trio",
            "duration_s": SCENE_DEFAULT_DURATIONS["bauhaus_trio"],
            "data": {"words": trio},
        },
        "persona_roller": {
            "id": SCENE_TYPE_ID_PREFIX["persona_roller"],
            "type": "persona_roller",
            "duration_s": SCENE_DEFAULT_DURATIONS["persona_roller"],
            "data": {
                "prefix": str(fields.get("persona_prefix") or "Phù hợp cho:").strip()[:24],
                "personas": personas,
            },
        },
        "skyline_outro": {
            "id": SCENE_TYPE_ID_PREFIX["skyline_outro"],
            "type": "skyline_outro",
            "duration_s": SCENE_DEFAULT_DURATIONS["skyline_outro"],
            "data": {
                "skyline1": str(
                    fields.get("skyline1") or f"Trải nghiệm trọn vẹn {product_name}"
                ).strip()[:40],
                "skyline2": str(fields.get("skyline2") or "ngay hôm nay.").strip()[:40],
                "brand": product_name[:20],
                "domain": host[:28],
                "tagline1": str(fields.get("tagline1") or f"Khám phá {product_name}").strip()[:38],
                "tagline2": str(fields.get("tagline2") or f"tại {host}").strip()[:38],
            },
        },
    }

    selected_types = FORMAT_LENGTHS.get(format_length, FORMAT_LENGTHS["standard"])
    return [full_map[stype] for stype in selected_types]


def _fallback_fields_from_pkb(
    compact_pkb: dict[str, Any],
    *,
    product_name: str,
    host: str,
    story_angle: str,
    variation_seed: int,
) -> dict[str, Any]:
    """Fallback xác định từ PKB khi LLM lỗi — vẫn thay đổi theo angle và variation_seed."""
    feats = compact_pkb.get("features") or []
    plans = compact_pkb.get("pricing_plans") or []
    usps = compact_pkb.get("usp") or []
    tagline = str(compact_pkb.get("tagline") or "").strip()

    offset = max(0, variation_seed - 1)
    rotated_feats = feats[offset % len(feats) :] + feats[: offset % len(feats)] if feats else []

    def _feat_name(idx: int, default: str) -> str:
        if idx < len(rotated_feats):
            return str(rotated_feats[idx].get("name") or default).strip()
        return default

    def _feat_desc(idx: int, default: str) -> str:
        if idx < len(rotated_feats):
            return str(
                rotated_feats[idx].get("description") or rotated_feats[idx].get("name") or default
            ).strip()
        return default

    angle_hooks: dict[str, list[str]] = {
        "launch": [
            f"Bạn đã sẵn sàng nâng cấp quy trình với {product_name}?",
            tagline[:52] if tagline else f"Mọi tính năng cốt lõi của {product_name},",
            "đều gọn gàng trong một không gian duy nhất.",
        ],
        "pain-solution": [
            "Công việc rời rạc làm bạn tốn hàng giờ mỗi ngày?",
            f"{product_name} gom toàn bộ thao tác về một chỗ.",
            "Nhanh hơn, rõ ràng hơn, dễ kiểm soát hơn.",
        ],
        "feature-deepdive": [
            f"Bên trong {product_name} có gì nổi bật?",
            f"Từ {_feat_name(0, 'tính năng lõi')} đến {_feat_name(1, 'tự động hóa')},",
            "tất cả sẵn sàng ngay khi bạn cần.",
        ],
        "proof-pricing": [
            usps[0][:52] if usps else f"Hiệu quả đã được kiểm chứng cùng {product_name}.",
            "Minh bạch tính năng, linh hoạt theo nhu cầu.",
            "Bắt đầu miễn phí chỉ trong vài giây.",
        ],
    }

    plan_line1 = "Linh hoạt theo đúng nhu cầu sử dụng"
    plan_line2 = f"Xem chi tiết các gói tại {host}."
    if plans:
        p0 = plans[0]
        p0_price = p0.get("price")
        if p0_price == 0:
            plan_line1 = f"Gói {p0.get('name') or 'Free'} bắt đầu hoàn toàn miễn phí"
        elif p0_price is not None:
            plan_line1 = (
                f"Gói {p0.get('name') or 'Starter'} chỉ từ {p0_price} {p0.get('currency') or ''}"
            ).strip()
        if len(plans) > 1:
            p1 = plans[1]
            p1_price = p1.get("price")
            if p1_price is not None:
                plan_line2 = (
                    f"Nâng cấp {p1.get('name') or 'Pro'} từ {p1_price} "
                    f"{p1.get('currency') or ''}/{p1.get('unit') or 'tháng'}."
                ).strip()

    palette_cycle = [
        "brand-adaptive",
        "swiss-classic",
        "warm-editorial",
        "midnight-neon",
        "minimal-mono",
    ]
    intro_cycle = ["tunnel", "mosaic-split", "kinetic-stamp"]
    outro_cycle = ["skyline", "logo-card"]

    return {
        "summary": (
            f"Kịch bản Modular SaaS ({story_angle}, bản #{variation_seed}) cho {product_name}."
        ),
        "recommended_palette_preset": palette_cycle[(variation_seed - 1) % len(palette_cycle)],
        "recommended_intro_style": intro_cycle[(variation_seed - 1) % len(intro_cycle)],
        "recommended_outro_style": outro_cycle[(variation_seed - 1) % len(outro_cycle)],
        "minimal_story_lines": angle_hooks.get(story_angle, angle_hooks["launch"]),
        "brand_kicker": ["Giới thiệu", "Khám phá", "Trải nghiệm"][(variation_seed - 1) % 3],
        "hero_title": (
            tagline[:52] if tagline else _feat_name(0, f"Giải pháp thông minh cùng {product_name}")
        ),
        "bento_top_left": _feat_name(0, "Tính năng cốt lõi")[:26],
        "bento_center": _feat_name(1, product_name)[:34],
        "bento_bottom_right": _feat_name(2, "gọn gàng trong tầm tay.")[:36],
        "prompt_label": f"{product_name[:18]} · Quy trình thực tế",
        "prompt_phrase1": _feat_desc(0, f"Thao tác trực quan ngay trên {product_name}")[:58],
        "prompt_phrase2": _feat_desc(1, f"Kết nối trơn tru mọi nhu cầu tại {host}.")[:60],
        "venn_line1": plan_line1[:46],
        "venn_line2": plan_line2[:50],
        "tree_header": f"3 điểm đáng giá nhất trên {product_name}.",
        "tree_prompt": _feat_desc(2, f"Khám phá toàn bộ sức mạnh của {product_name}.")[:70],
        "tree_tag1": _feat_name(0, product_name)[:20].upper(),
        "tree_tag2": _feat_name(1, "HIỆU QUẢ")[:20].upper(),
        "tree_nodes": [
            {"code": "01", "title": _feat_desc(0, f"Tối ưu trải nghiệm {product_name}")[:58]},
            {"code": "02", "title": _feat_desc(1, "Quản lý tập trung, dễ theo dõi")[:58]},
            {"code": "03", "title": _feat_desc(2, "Sẵn sàng mở rộng khi cần")[:58]},
        ],
        "click_pre": f"Bắt đầu với {product_name[:18]} chỉ bằng một",
        "click_button": "click",
        "trio_words": [
            f"{_feat_name(0, 'Nhanh gọn')[:15]},",
            f"{_feat_name(1, 'trực quan')[:15].lower()},",
            f"và {_feat_name(2, 'hiệu quả')[:13].lower()}.",
        ],
        "persona_prefix": "Phù hợp cho:",
        "personas": (compact_pkb.get("audiences") or [])[:5]
        or ["Cá nhân", "Đội nhóm", "Chuyên gia", "Quản lý", "Doanh nghiệp"],
        "skyline1": f"Mọi thứ bạn cần cùng {product_name[:18]}",
        "skyline2": "đều sẵn sàng ngay hôm nay.",
        "tagline1": f"Trải nghiệm {product_name[:22]}",
        "tagline2": f"tại {host[:26]}",
    }


async def generate_modular_script(
    *,
    product: dict[str, Any],
    pkb: dict[str, Any],
    story_angle: str = "launch",
    format_length: str = "standard",
    language: str = "vi",
    variation_seed: int = 1,
    previous_summary: str | None = None,
    detected_brand_color: str | None = None,
    recent_history: list[dict[str, Any]] | None = None,
    exclude_fingerprints: list[str] | None = None,
) -> dict[str, Any]:
    """Sinh kịch bản Modular SaaS chuyên biệt trực tiếp từ PKB bằng LLM (có fallback PKB)."""
    from worker.render.motion_variation import (
        apply_modular_variation_to_scenes,
        pick_motion_variation,
    )

    lang = normalize_language(language, default="vi")

    has_brand = bool(detected_brand_color and str(detected_brand_color).strip())
    seed = max(1, min(999, int(variation_seed or 1)))
    variation_plan = pick_motion_variation(
        template="modular-saas",
        variation_seed=seed,
        has_brand_color=has_brand,
        recent_history=recent_history,
        exclude_fingerprints=exclude_fingerprints,
    )
    has_history = bool(recent_history or exclude_fingerprints)
    raw_angle = story_angle if story_angle in STORY_ANGLES else "launch"
    angle = (
        variation_plan.story_angle
        if (has_history and raw_angle == "launch" and variation_plan.story_angle in STORY_ANGLES)
        else raw_angle
    )
    fmt = format_length if format_length in FORMAT_LENGTHS else "standard"

    compact = _compact_pkb_for_prompt(pkb)
    product_name = (
        str(product.get("name") or "").strip() or str(compact.get("name") or "").strip() or "SaaS"
    )
    website_url = str(product.get("website_url") or "").strip()
    host = _host_from_url(website_url, f"{product_name.lower().replace(' ', '')}.app")

    angle_guides = {
        "launch": (
            "Ra mắt sản phẩm tổng quan: mở đầu khơi gợi nhu cầu → giới thiệu thương hiệu "
            "→ nêu bộ tính năng đinh → kết CTA rõ ràng."
        ),
        "pain-solution": (
            "Nỗi đau → Giải pháp: mở đầu đánh thẳng vào vấn đề khó chịu nhất của người dùng "
            "→ lật ngược bằng cách sản phẩm giải quyết dứt điểm."
        ),
        "feature-deepdive": (
            "Xoáy sâu tính năng: làm nổi bật cụ thể 3–4 tính năng thực tế nhất từ PKB, "
            "dùng từ ngữ sắc gọn, trực diện."
        ),
        "proof-pricing": (
            "Bằng chứng & Bảng giá: nhấn mạnh con số thực tế (USP, gói miễn phí, mức giá thật "
            "từ PKB) để thuyết phục chuyển đổi."
        ),
    }

    lang_rule = (
        "1. Toàn bộ nội dung bằng TIẾNG VIỆT tự nhiên, hiện đại, sắc gọn như tiêu đề "
        "quảng cáo Apple/Linear/Composer.\n"
        if lang == "vi"
        else f"1. {script_language_prompt_rule(lang)}\n"
    )
    system_prompt = (
        "Bạn là Creative Director cho video motion graphics SaaS phong cách Bauhaus / Composer "
        "(KHÔNG dùng giọng đọc TTS — người xem đọc chữ trực tiếp trên màn hình theo nhịp "
        "120 BPM).\n"
        "QUY TẮC BẮT BUỘC:\n"
        + lang_rule
        + "2. CHỈ dùng sự thật, tính năng, bảng giá, con số và đối tượng CÓ THẬT trong PKB. "
        "TUYỆT ĐỐI KHÔNG bịa số liệu, KHÔNG nhắc đến Reviewlab hay 'tạo video AI' trừ khi "
        "chính sản phẩm là công cụ video.\n"
        "3. Giới hạn độ dài nghiêm ngặt để không tràn khung chữ lớn:\n"
        "   - minimal_story_lines: đúng 3 câu ngắn, mỗi câu <= 46 ký tự.\n"
        "   - hero_title: 1 câu ấn tượng <= 46 ký tự.\n"
        "   - bento_top_left <= 22 ký tự, bento_center <= 28 ký tự, "
        "bento_bottom_right <= 30 ký tự.\n"
        "   - prompt_phrase1 & prompt_phrase2: mỗi câu <= 52 ký tự.\n"
        "   - venn_line1 & venn_line2: mỗi câu <= 42 ký tự "
        "(ưu tiên số liệu/giá thật nếu PKB có).\n"
        "   - tree_header <= 58 ký tự, tree_prompt <= 64 ký tự, tree_tag1 & tree_tag2 viết HOA "
        "<= 18 ký tự, tree_nodes đúng 3 mục (code '01'/'02'/'03', title <= 52 ký tự).\n"
        "   - trio_words: đúng 3 cụm 2–3 từ thật đắt "
        "(VD ['Ghi nhanh,', 'xếp lịch,', 'và đồng bộ.']).\n"
        "   - personas: đúng 5 đối tượng tiếng Việt ngắn gọn (<= 16 ký tự mỗi mục) khớp PKB.\n"
        "   - skyline1, skyline2, tagline1, tagline2: mỗi dòng <= 34 ký tự.\n"
        "4. Nếu có thông tin 'Phiên bản trước đó', BẮT BUỘC viết câu hook, cách diễn đạt, "
        "thứ tự nhấn mạnh tính năng và gợi ý palette/intro KHÁC HẲN phiên bản trước.\n"
        + prompt_budget_rules("9:16")
    )

    user_prompt = (
        f"Sản phẩm: {product_name} ({website_url or host})\n"
        f"Góc tiếp cận bắt buộc: {angle} — {angle_guides[angle]}\n"
        f"Độ dài video: {fmt} ({len(FORMAT_LENGTHS[fmt])} cảnh)\n"
        f"Mã biến thể (variation_seed): #{seed}\n"
        + (f"Màu thương hiệu đo từ web: {detected_brand_color}\n" if detected_brand_color else "")
        + (
            f"Phiên bản trước đó (hãy viết góc nhìn & câu chữ KHÁC HẲN): {previous_summary}\n"
            if previous_summary
            else ""
        )
        + f"Dữ liệu PKB đã cào:\n{json.dumps(compact, ensure_ascii=False, indent=2)}\n\n"
        "Trả về đúng JSON theo schema."
    )

    source = "ai"
    fields: dict[str, Any] | None = None
    try:
        llm = make_llm()
        result = await llm.generate_json(
            step="modular_script",
            system=system_prompt,
            prompt=user_prompt,
            response_schema=MODULAR_SCRIPT_SCHEMA,
        )
        if isinstance(result.data, dict):
            fields = result.data
    except Exception as exc:  # noqa: BLE001
        log.warning("modular_script LLM fallback (seed=%d): %s", seed, exc)

    if fields is None:
        source = "pkb_fallback"
        fields = _fallback_fields_from_pkb(
            compact,
            product_name=product_name,
            host=host,
            story_angle=angle,
            variation_seed=seed,
        )

    scenes = _assemble_scenes_from_fields(
        fields,
        product_name=product_name,
        host=host,
        format_length=fmt,
    )
    scenes = apply_modular_variation_to_scenes(scenes, variation_plan)

    valid_pals = set(MODULAR_PALETTE_PRESETS.keys()) | {"brand-adaptive"}
    rec_pal = (
        variation_plan.color_preset
        if (has_history or seed > 1) and variation_plan.color_preset in valid_pals
        else str(fields.get("recommended_palette_preset") or variation_plan.color_preset).strip()
    )
    if rec_pal not in valid_pals:
        rec_pal = "swiss-classic"
    if has_brand and seed == 1 and not has_history:
        rec_pal = "brand-adaptive"
    vs = variation_plan.visual_style
    # Luôn giữ hầm zoom 12 tầng (`tunnel`) làm điểm nhấn đặc trưng của Modular SaaS khi tự động
    rec_intro = str(vs.get("intro_style") or "tunnel").strip()
    if rec_intro not in {"tunnel", "mosaic-split", "kinetic-stamp"}:
        rec_intro = "tunnel"
    rec_outro = (
        str(vs.get("outro_style") or "skyline")
        if (has_history or seed > 1)
        else str(fields.get("recommended_outro_style") or "skyline").strip()
    )
    if rec_outro not in {"skyline", "logo-card"}:
        rec_outro = "skyline"
    rec_texture = str(vs.get("grid_texture") or "grid").strip()
    if rec_texture not in {"grid", "dots", "clean", "blueprint"}:
        rec_texture = "grid"

    return {
        "source": source,
        "summary": str(
            fields.get("summary") or f"Kịch bản Modular SaaS ({angle}) #{seed} cho {product_name}"
        ).strip()[:240],
        "story_angle": angle,
        "format_length": fmt,
        "language": lang,
        "variation_seed": seed,
        "detected_brand_color": detected_brand_color or "#16A85C",
        "has_detected_brand_color": has_brand,
        "recommended_palette_preset": rec_pal,
        "recommended_intro_style": rec_intro,
        "recommended_outro_style": rec_outro,
        "recommended_grid_texture": rec_texture,
        "variation": variation_plan.to_dict(
            scene_sequence=[str(s.get("type") or "") for s in scenes]
        ),
        "scenes": scenes,
    }
