"""AI tạo kịch bản Stomp Typography siêu ngắn (1–2 từ IN HOA mỗi beat) trực tiếp từ PKB.

Lấy cảm hứng từ Envato Stylish Stomp Typo Opener (`jthemesco`):
- Nhịp cắt cực nhanh (0.7s – 2.6s/beat), thuần nhạc trống + ElevenLabs SFX, không TTS.
- Bảng màu 3 khối phẳng tương phản cao: Cyber Mint, Crimson Pop, Electric Lime,
  Cobalt Orange, Brand Stomp.
- 4 góc kể chuyện, 3 độ dài (7/10/13 beats) và `variation_seed` để mỗi lần xuất video khác hẳn nhau.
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
from worker.render.stomp_variation import (
    FORMAT_SLOT_ORDER,
    StompVariationPlan,
    next_color_slot,
    pick_non_repeating_palette,
    pick_stomp_variation,
)
from worker.render.text_budget import apply_schema_max_lengths, enforce_text_budget

log = logging.getLogger("worker.render.stomp_script_gen")

STOMP_STORY_ANGLES: tuple[str, ...] = (
    "launch-punch",
    "pain-fix",
    "feature-stomp",
    "offer-proof",
)

STOMP_FORMAT_LENGTHS: dict[str, str] = {
    "teaser": "Teaser Siêu Nhanh (7 beat · ~12s)",
    "ads": "Chuẩn Ads (10 beat · ~18s)",
    "showcase": "Đầy đủ có Demo (13 beat · ~24s)",
}

STOMP_PALETTE_PRESETS: dict[str, dict[str, str]] = {
    "cyber-mint": {
        "light": "#ffffff",
        "dark": "#1d0e4b",
        "accent": "#3ae873",
        "ink_light": "#0b0b0f",
        "ink_dark": "#3ae873",
        "ink_accent": "#1d0e4b",
        "lockup_bg": "#ffffff",
        "lockup_ink": "#0b0b0f",
    },
    "crimson-pop": {
        "light": "#ffffff",
        "dark": "#09090b",
        "accent": "#e6004c",
        "ink_light": "#e6004c",
        "ink_dark": "#ffffff",
        "ink_accent": "#ffffff",
        "lockup_bg": "#e6004c",
        "lockup_ink": "#ffffff",
    },
    "electric-lime": {
        "light": "#ffffff",
        "dark": "#0a0a0a",
        "accent": "#d9ff00",
        "ink_light": "#0a0a0a",
        "ink_dark": "#d9ff00",
        "ink_accent": "#0a0a0a",
        "lockup_bg": "#0a0a0a",
        "lockup_ink": "#d9ff00",
    },
    "cobalt-orange": {
        "light": "#ffffff",
        "dark": "#102a72",
        "accent": "#ff5500",
        "ink_light": "#102a72",
        "ink_dark": "#ffffff",
        "ink_accent": "#ffffff",
        "lockup_bg": "#ffffff",
        "lockup_ink": "#102a72",
    },
}


def resolve_stomp_palette(
    preset: str | None,
    brand_accent: str | None = None,
    overrides: dict[str, Any] | None = None,
) -> dict[str, str]:
    key = (preset or "cyber-mint").strip().lower()
    if key == "brand-stomp":
        accent = normalize_hex(brand_accent or "#E6004C", "#E6004C")
        ink_on_accent = contrast_text_for(accent)
        pal = {
            "light": "#ffffff",
            "dark": "#0b0b0f",
            "accent": accent,
            "ink_light": accent,
            "ink_dark": "#ffffff",
            "ink_accent": ink_on_accent,
            "lockup_bg": accent,
            "lockup_ink": ink_on_accent,
        }
    else:
        pal = dict(STOMP_PALETTE_PRESETS.get(key, STOMP_PALETTE_PRESETS["cyber-mint"]))
    if isinstance(overrides, dict):
        for k, v in overrides.items():
            if k in pal and isinstance(v, str) and v.strip():
                pal[k] = normalize_hex(v, pal[k])
    return pal


STOMP_SCRIPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": [
        "summary",
        "recommended_palette_preset",
        "hook_words",
        "slash_before",
        "slash_after",
        "micro_word",
        "echo_word",
        "demo_label_1",
        "demo_label_2",
        "offer_before",
        "offer_after",
        "extra_word_1",
        "extra_word_2",
        "hashtag",
    ],
    "properties": {
        "summary": {"type": "string"},
        "recommended_palette_preset": {
            "type": "string",
            "enum": [
                "cyber-mint",
                "crimson-pop",
                "electric-lime",
                "cobalt-orange",
                "brand-stomp",
            ],
        },
        "hook_words": {"type": "array", "items": {"type": "string"}},
        "slash_before": {"type": "string"},
        "slash_after": {"type": "string"},
        "micro_word": {"type": "string"},
        "echo_word": {"type": "string"},
        "demo_label_1": {"type": "string"},
        "demo_label_2": {"type": "string"},
        "offer_before": {"type": "string"},
        "offer_after": {"type": "string"},
        "extra_word_1": {"type": "string"},
        "extra_word_2": {"type": "string"},
        "hashtag": {"type": "string"},
    },
}


apply_schema_max_lengths(
    STOMP_SCRIPT_SCHEMA,
    {
        "hook_words": "word_punch",
        "slash_before": "word_punch",
        "slash_after": "word_punch",
        "micro_word": "word_punch",
        "echo_word": "badge",
        "demo_label_1": "word_punch",
        "demo_label_2": "word_punch",
        "offer_before": "word_punch",
        "offer_after": "word_punch",
        "extra_word_1": "word_punch",
        "extra_word_2": "word_punch",
        "hashtag": "badge",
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


_BANNED_META_LABELS: frozenset[str] = frozenset(
    {
        "NHÁ ẢNH",
        "NHA ANH",
        "ẢNH CHỤP",
        "ANH CHUP",
        "ẢNH DEMO",
        "ANH DEMO",
        "HÌNH ẢNH",
        "HINH ANH",
        "MÀN HÌNH",
        "MAN HINH",
        "DEMO",
        "DEMO 1",
        "DEMO 2",
        "BEAT DEMO",
        "SCREENSHOT",
        "PLACEHOLDER",
        "IMAGE",
        "PREVIEW",
    }
)


def _sanitize_demo_label(raw: Any, fallback: str) -> str:
    label = _stomp_word(str(raw or ""), 2, 14)
    if not label or label in _BANNED_META_LABELS:
        return _stomp_word(fallback, 2, 14)
    return label


def _stomp_word(text: str, max_words: int = 2, max_chars: int = 14) -> str:
    return enforce_text_budget(
        text,
        "word_punch",
        max_words=max_words,
        max_chars=max_chars,
        strip_trailing_punct=True,
    ).upper()


def _compact_pkb(pkb: dict[str, Any]) -> dict[str, Any]:
    id_raw = pkb.get("identity")
    identity: dict[str, Any] = id_raw if isinstance(id_raw, dict) else {}
    id_name = identity.get("name")
    id_tag = identity.get("tagline")
    features = [
        {
            "name": str(item.get("name") or "").strip()[:50],
            "description": str(item.get("description") or "").strip()[:120],
        }
        for item in (pkb.get("features") or [])[:6]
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


def _build_slot_scene(
    *,
    scene_id: str,
    scene_type: str,
    duration_s: float,
    color_slot: str,
    word: str,
    secondary: str = "",
    tag: str = "",
    wipe_dir: str = "down",
    mirror: bool = False,
    media_frame_style: str = "classic",
    lockup_variant: str = "flash",
    brand: str = "",
    domain: str = "",
    split_axis: str = "horizontal",
) -> dict[str, Any]:
    if scene_type == "curtain_word":
        data: dict[str, Any] = {"word": word, "color_slot": color_slot, "wipe_dir": wipe_dir}
        if tag:
            data["tag"] = tag
        return {"id": scene_id, "type": scene_type, "duration_s": duration_s, "data": data}
    if scene_type == "slash_swap":
        return {
            "id": scene_id,
            "type": scene_type,
            "duration_s": duration_s,
            "data": {
                "word_before": word,
                "word_after": secondary or word,
                "color_slot": color_slot,
                "mirror": mirror,
            },
        }
    if scene_type == "micro_echo_word":
        return {
            "id": scene_id,
            "type": scene_type,
            "duration_s": duration_s,
            "data": {"word": word, "color_slot": color_slot},
        }
    if scene_type == "echo_stack":
        return {
            "id": scene_id,
            "type": scene_type,
            "duration_s": duration_s,
            "data": {"word": word, "color_slot": color_slot},
        }
    if scene_type == "media_stomp":
        return {
            "id": scene_id,
            "type": scene_type,
            "duration_s": duration_s,
            "data": {
                "label": word,
                "tag": tag,
                "color_slot": color_slot,
                "frame_style": media_frame_style,
            },
        }
    if scene_type == "frame_split_media":
        return {
            "id": scene_id,
            "type": scene_type,
            "duration_s": duration_s,
            "data": {
                "label": word,
                "tag": tag,
                "color_slot": color_slot,
                "mirror": mirror,
            },
        }
    if scene_type == "split_clap":
        alt_slot = "accent" if color_slot != "accent" else "dark"
        return {
            "id": scene_id,
            "type": scene_type,
            "duration_s": duration_s,
            "data": {
                "word_before": word,
                "word_after": secondary or word,
                "color_slot": color_slot,
                "alt_color_slot": alt_slot,
                "split_axis": split_axis,
            },
        }
    if scene_type == "ticker_slam":
        return {
            "id": scene_id,
            "type": scene_type,
            "duration_s": duration_s,
            "data": {
                "word": word,
                "marquee_word": secondary or word,
                "sub": tag if tag else "",
                "color_slot": color_slot,
                "mirror": mirror,
            },
        }
    if scene_type == "grid_flash":
        return {
            "id": scene_id,
            "type": scene_type,
            "duration_s": duration_s,
            "data": {
                "word": word,
                "tag": tag,
                "grid_cols": 3 if mirror else 2,
                "color_slot": color_slot,
                "mirror": mirror,
            },
        }
    if scene_type == "zoom_punch":
        return {
            "id": scene_id,
            "type": scene_type,
            "duration_s": duration_s,
            "data": {
                "word": word,
                "tag": tag,
                "color_slot": color_slot,
                "invert_flash": True,
            },
        }
    # black_flash_lockup
    return {
        "id": scene_id,
        "type": "black_flash_lockup",
        "duration_s": duration_s,
        "data": {
            "brand": brand or word,
            "domain": domain,
            "tag": tag,
            "lockup_variant": lockup_variant,
        },
    }


def _assemble_stomp_scenes(
    fields: dict[str, Any],
    *,
    product_name: str,
    host: str,
    format_length: str,
    language: str = "en",
    variation_plan: StompVariationPlan | None = None,
) -> list[dict[str, Any]]:
    is_en = language != "vi"
    fmt = format_length if format_length in FORMAT_SLOT_ORDER else "ads"
    plan = variation_plan or pick_stomp_variation(format_length=fmt, variation_seed=1)

    raw_hooks = fields.get("hook_words")
    hooks = [
        _stomp_word(str(w), 2, 13)
        for w in (raw_hooks if isinstance(raw_hooks, list) else [])
        if str(w or "").strip()
    ][:3]
    default_hooks = ("FAST", "BOLD", "SMART") if is_en else ("NHANH", "GỌN", "RÕ RÀNG")
    for fb in default_hooks:
        if len(hooks) < 3:
            hooks.append(fb)

    brand = product_name.strip().upper()[:18] or "BRAND"
    domain = (host if host.lower().startswith("www.") else f"WWW.{host}").upper()[:28]
    tag = str(fields.get("hashtag") or f"#{re.sub(r'[^A-Za-z0-9]+', '', brand)[:10]}").strip()
    if not tag.startswith("#"):
        tag = f"#{tag}"
    tag = tag.upper()[:14]

    slash_before = _stomp_word(
        str(fields.get("slash_before") or ("CHAOS" if is_en else "RỐI LOẠN")), 2, 13
    )
    slash_after = _stomp_word(
        str(fields.get("slash_after") or ("CLARITY" if is_en else brand)), 2, 13
    )
    micro_word = _stomp_word(
        str(fields.get("micro_word") or ("AUTOMATE" if is_en else "TỰ ĐỘNG")), 2, 13
    )
    # Khung cao trào thương hiệu (`brand_climax`) luôn tôn vinh TÊN SẢN PHẨM / WEB!
    echo_word = brand
    demo1 = _sanitize_demo_label(
        fields.get("demo_label_1"),
        "LIVE VIEW" if is_en else "TÍNH NĂNG",
    )
    demo2 = _sanitize_demo_label(
        fields.get("demo_label_2"),
        "WORKSPACE" if is_en else "TRỰC QUAN",
    )
    offer_before = _stomp_word(
        str(fields.get("offer_before") or ("FREE" if is_en else "MIỄN PHÍ")), 2, 13
    )
    offer_after = _stomp_word(
        str(fields.get("offer_after") or ("START NOW" if is_en else "BẮT ĐẦU")), 2, 13
    )
    extra1 = _stomp_word(
        str(fields.get("extra_word_1") or ("EFFORTLESS" if is_en else "LINH HOẠT")), 2, 13
    )
    extra2 = _stomp_word(
        str(fields.get("extra_word_2") or ("INSTANT" if is_en else "ĐỒNG BỘ")), 2, 13
    )

    # Khóa cứng độ dài từng Slot theo bội số chính xác của 128 BPM (1 beat = 0.46875s):
    # 2 beats = 0.9375s, 3 beats = 1.40625s, 4 beats = 1.875s, 6 beats = 2.8125s!
    slot_specs: dict[str, dict[str, Any]] = {
        "hook_1": {"dur": 0.9375, "word": hooks[0], "secondary": hooks[1], "tag": tag},
        "hook_2": {"dur": 0.9375, "word": hooks[1], "secondary": hooks[2], "tag": ""},
        "hook_3": {"dur": 0.9375, "word": hooks[2], "secondary": brand, "tag": ""},
        "contrast": {
            "dur": 1.875,
            "word": slash_before,
            "secondary": slash_after,
            "tag": "",
            "split_axis": "vertical",
        },
        "feature_punch": {"dur": 1.40625, "word": micro_word, "secondary": brand, "tag": tag},
        "demo_1": {"dur": 1.875, "word": demo1, "secondary": brand, "tag": tag},
        "extra_1": {"dur": 0.9375, "word": extra1, "secondary": extra2, "tag": ""},
        "extra_2": {"dur": 0.9375, "word": extra2, "secondary": brand, "tag": ""},
        "demo_2": {
            "dur": 1.875,
            "word": demo2,
            "secondary": brand,
            "tag": tag,
            "flip_mirror": True,
        },
        "brand_climax": {"dur": 1.875, "word": echo_word, "secondary": tag, "tag": tag},
        "offer_contrast": {
            "dur": 1.875,
            "word": offer_before,
            "secondary": offer_after,
            "tag": "",
            "split_axis": "horizontal",
        },
        "brand_echo_2": {"dur": 1.40625, "word": brand, "secondary": tag, "tag": tag},
        "outro_lockup": {"dur": 2.8125, "word": brand, "secondary": domain, "tag": tag},
    }

    slot_order = FORMAT_SLOT_ORDER[fmt]
    scenes: list[dict[str, Any]] = []
    prev_color: str | None = None
    wipe_idx = 0

    for idx, slot_name in enumerate(slot_order, start=1):
        spec = slot_specs[slot_name]
        scene_type = plan.slot_types.get(slot_name, "curtain_word")
        # Giữ phân bố màu chuẩn ở `classic-stomp` (seed=1); archetype khác xoay theo polarity.
        color_slot = next_color_slot(idx - 1, polarity=plan.color_polarity, prev_slot=prev_color)
        if plan.archetype == "classic-stomp":
            classic_colors = {
                "hook_1": "light",
                "hook_2": "dark",
                "hook_3": "accent",
                "contrast": "dark",
                "feature_punch": "accent",
                "demo_1": "light",
                "extra_1": "dark" if fmt == "showcase" else "accent",
                "extra_2": "accent",
                "demo_2": "dark",
                "brand_climax": "dark",
                "offer_contrast": "accent" if fmt == "showcase" else "dark",
                "brand_echo_2": "light",
                "outro_lockup": "black",
            }
            color_slot = classic_colors.get(slot_name, color_slot)

        wipe_dir = plan.wipe_dirs[wipe_idx % len(plan.wipe_dirs)]
        if scene_type == "curtain_word":
            wipe_idx += 1

        scene_mirror = plan.mirror ^ bool(spec.get("flip_mirror"))
        scenes.append(
            _build_slot_scene(
                scene_id=f"st{idx:02d}_{slot_name}",
                scene_type=scene_type,
                duration_s=float(spec["dur"]),
                color_slot=color_slot,
                word=str(spec["word"]),
                secondary=str(spec.get("secondary") or ""),
                tag=str(spec.get("tag") or ""),
                wipe_dir=wipe_dir,
                mirror=scene_mirror,
                media_frame_style=plan.media_frame_style,
                lockup_variant=plan.lockup_variant,
                brand=brand,
                domain=domain,
                split_axis=str(
                    spec.get("split_axis") or ("vertical" if idx % 2 == 0 else "horizontal")
                ),
            )
        )
        prev_color = color_slot
    return scenes


def _fallback_stomp_fields(
    compact: dict[str, Any],
    *,
    product_name: str,
    story_angle: str,
    variation_seed: int,
    language: str = "en",
) -> dict[str, Any]:
    is_en = language != "vi"
    feats = compact.get("features") or []
    offset = max(0, variation_seed - 1)
    rotated = feats[offset % len(feats) :] + feats[: offset % len(feats)] if feats else []
    words = [_stomp_word(str(f.get("name") or ""), 2, 13) for f in rotated]
    words = [w for w in words if w]
    en_defaults = ["SPEED", "SMART", "CLARITY", "SYNC", "POWER"]
    vi_defaults = ["TỐC ĐỘ", "GỌN GÀNG", "RÕ NÉT", "ĐỒNG BỘ", "HIỆU QUẢ"]
    defaults = en_defaults if is_en else vi_defaults
    while len(words) < 5:
        words.append(defaults[len(words)])

    plans = compact.get("pricing_plans") or []
    offer_b = "FREE PLAN" if is_en else "MIỄN PHÍ"
    offer_a = "START NOW" if is_en else "DÙNG NGAY"
    if plans:
        p0 = plans[0]
        if p0.get("price") == 0:
            offer_b = "FREE $0" if is_en else "0Đ FREE"
        if len(plans) > 1 and plans[1].get("price") is not None:
            cur = "$" if str(plans[1].get("currency") or "").upper() == "USD" else ""
            offer_a = f"PRO {cur}{plans[1]['price']}"

    if is_en:
        angle_hooks = {
            "launch-punch": ["STYLISH", "FAST", "ORIGINAL"],
            "pain-fix": ["NO CHAOS", "NO LIMITS", "PURE FOCUS"],
            "feature-stomp": words[:3],
            "offer-proof": ["REAL SPEED", "ZERO FRICTION", offer_b],
        }
        slash_b = "CHAOS" if story_angle != "offer-proof" else "MANUAL"
        summary = f"English Stomp Typo ({story_angle}, v#{variation_seed}) for {product_name}."
    else:
        angle_hooks = {
            "launch-punch": ["NHANH", "GỌN", "SẮC NÉT"],
            "pain-fix": ["BỎ RỐI", "BỎ CHẬM", "TỐI ƯU"],
            "feature-stomp": words[:3],
            "offer-proof": ["THỰC TẾ", "RÕ RÀNG", offer_b],
        }
        slash_b = "RỐI LOẠN" if story_angle != "offer-proof" else "THỦ CÔNG"
        summary = f"Stomp Typo ({story_angle}, bản #{variation_seed}) cho {product_name}."

    pal_cycle = ["cyber-mint", "crimson-pop", "electric-lime", "cobalt-orange", "brand-stomp"]
    tag = "#" + (re.sub(r"[^A-Za-z0-9]+", "", product_name)[:10] or "LAUNCH").upper()

    return {
        "summary": summary,
        "recommended_palette_preset": pal_cycle[(variation_seed - 1) % len(pal_cycle)],
        "hook_words": angle_hooks.get(story_angle, angle_hooks["launch-punch"]),
        "slash_before": slash_b,
        "slash_after": "CLARITY" if is_en else product_name.upper()[:12],
        "micro_word": words[0],
        "echo_word": product_name.strip().upper()[:18] or "BRAND",
        "demo_label_1": "LIVE DEMO" if is_en else words[2],
        "demo_label_2": "WORKSPACE" if is_en else words[3],
        "offer_before": offer_b,
        "offer_after": offer_a,
        "extra_word_1": words[3],
        "extra_word_2": words[4],
        "hashtag": tag,
    }


async def generate_stomp_script(
    *,
    product: dict[str, Any],
    pkb: dict[str, Any],
    story_angle: str = "launch-punch",
    format_length: str = "ads",
    variation_seed: int = 1,
    previous_summary: str | None = None,
    detected_brand_color: str | None = None,
    language: str = "en",
    recent_history: list[dict[str, Any]] | None = None,
    exclude_fingerprints: list[str] | None = None,
) -> dict[str, Any]:
    angle = story_angle if story_angle in STOMP_STORY_ANGLES else "launch-punch"
    fmt = format_length if format_length in STOMP_FORMAT_LENGTHS else "ads"
    lang = normalize_language(language, default="en")
    seed = max(1, min(999, int(variation_seed or 1)))

    variation_plan = pick_stomp_variation(
        format_length=fmt,
        variation_seed=seed,
        recent_history=recent_history,
        exclude_fingerprints=exclude_fingerprints,
    )

    compact = _compact_pkb(pkb)
    product_name = (
        str(product.get("name") or "").strip() or str(compact.get("name") or "").strip() or "Brand"
    )
    website_url = str(product.get("website_url") or "").strip()
    host = _host_from_url(website_url, f"{product_name.lower().replace(' ', '')}.app")

    history_summaries = [
        str(item.get("summary") or "").strip()
        for item in (recent_history or [])[:3]
        if isinstance(item, dict) and str(item.get("summary") or "").strip()
    ]
    prev_context_parts = [p for p in [previous_summary, *history_summaries] if p]
    prev_context = " | ".join(dict.fromkeys(prev_context_parts))[:420]

    if lang != "vi":
        target_lang_name = language_display_name(lang)
        lang_override = (
            ""
            if lang == "en"
            else (
                f"\n4. {script_language_prompt_rule(lang)} "
                f"Every beat keyword MUST be 1–2 ultra-short punchy words in {target_lang_name} "
                "(<= 13 characters)."
            )
        )
        system_prompt = (
            "You are a Motion Typography Director for a high-energy Stomp Opener video "
            "(inspired by Envato Stylish Stomp Typo Opener: ultra-fast 0.8–1.8s beats over "
            "3-color flat blocking).\n"
            f"STRICT RULES — EVERY FIELD MUST BE 1–2 PUNCHY WORDS IN "
            f"{target_lang_name.upper()} (<= 13 CHARS):\n"
            f"1. ALL copy MUST be sharp, punchy commercial {target_lang_name} "
            "(even if the PKB facts are in "
            f"another language, translate the core value into crisp {target_lang_name} words). "
            "Keep the exact brand/product name and real verified numbers/prices.\n"
            "2. NO LONG SENTENCES. Every beat is a bold poster keyword:\n"
            "   - hook_words: exactly 3 ultra-punchy 1–2 word hooks (e.g. 'FAST', 'BOLD', "
            "'EFFORTLESS').\n"
            "   - slash_before (1–2 word pain, e.g. 'CHAOS') -> slash_after (1–2 word payoff, "
            "e.g. 'CLARITY' or 'DONE FAST').\n"
            "   - micro_word: 1–2 word hero feature from PKB (shown center + 3 screen edges).\n"
            "   - echo_word: MUST be the exact product/website brand name in UPPERCASE.\n"
            "   - demo_label_1, demo_label_2: 1–2 word specific feature/screen titles for the 2 "
            "real product screenshots (e.g. 'CALENDAR', 'TODAY VIEW', 'PRICING'); NEVER output "
            "meta placeholders like 'SCREENSHOT', 'IMAGE', 'DEMO', or 'PLACEHOLDER'.\n"
            "   - offer_before, offer_after: REAL pricing/offer from PKB (e.g. 'FREE $0' -> "
            "'PRO $5' or 'TRY FREE' -> 'START NOW'), never invent fake prices.\n"
            "   - extra_word_1, extra_word_2: 2 high-impact verified PKB highlights or metrics "
            "(e.g. '50M+ USERS', '50K TEAMS', 'AUTO SYNC').\n"
            "   - hashtag: 1 short uppercase hashtag (e.g. '#NOTION').\n"
            "3. If 'Previous version' is given, pick a COMPLETELY FRESH set of keywords and angle."
            + lang_override
        )
        user_prompt = (
            f"Product: {product_name} ({website_url or host})\n"
            f"Story angle: {angle} · Length: {fmt} · Archetype: {variation_plan.archetype_label} "
            f"· Variation #{seed}\n"
            + (
                f"Previous versions (write something distinctly different): {prev_context}\n"
                if prev_context
                else ""
            )
            + f"PKB Data:\n{json.dumps(compact, ensure_ascii=False, indent=2)}\n\n"
            "Return valid JSON matching the schema."
        )
    else:
        system_prompt = (
            "Bạn là Motion Typography Director cho video Stomp Opener tốc độ cao (giống Envato "
            "Stylish Stomp Typo Opener: cắt cực nhanh 0.8–1.8s/beat trên 3 khối màu phẳng).\n"
            "LUẬT BẮT BUỘC — MỖI Ô CHỈ 1–2 TỪ TIẾNG VIỆT IN HOA TỰ NHIÊN, DỄ HIỂU (<= 13 KÝ TỰ):\n"
            "1. KHÔNG VIẾT CÂU DÀI, KHÔNG TỰ CHẾ TỪ GHÉP TỐI NGHĨA (cấm 'ĐẦU NÉN', 'AI GỌN'). "
            "Mọi cụm từ phải chuẩn tiếng Việt tự nhiên hoặc thuật ngữ/số liệu thật từ PKB:\n"
            "   - hook_words: đúng 3 từ/cụm 1–2 từ mở đầu đánh trúng nỗi đau hoặc số liệu thật từ "
            "PKB (VD 'QUÁ TẢI', 'NGỘP VIỆC', '50M+ DÙNG').\n"
            "   - slash_before (nỗi đau 1–2 từ tự nhiên, VD 'QUÁ TẢI') -> slash_after (giải pháp "
            "1–2 từ tự nhiên, VD 'GỌN GÀNG', 'NHẸ ĐẦU').\n"
            "   - micro_word: 1–2 từ tính năng cốt lõi nhất từ PKB (VD 'LỊCH TUẦN', 'HÔM NAY', "
            "'NHẬP NHANH') sẽ hiện tâm + 3 góc màn hình.\n"
            "   - echo_word: BẮT BUỘC là tên thương hiệu/sản phẩm IN HOA.\n"
            "   - demo_label_1, demo_label_2: tên 2 tính năng hoặc màn hình CỤ THỂ của sản phẩm "
            "hiển thị kèm ảnh web thật (VD 'HÔM NAY', 'LỊCH TUẦN', 'BẢNG GIÁ', 'NHÓM CHUNG'). "
            "TUYỆT ĐỐI KHÔNG viết chữ mô tả meta như 'NHÁ ẢNH', 'ẢNH CHỤP', 'DEMO', 'MÀN HÌNH'.\n"
            "   - offer_before, offer_after: giá/ưu đãi CÓ THẬT từ PKB (VD '0Đ FREE' -> 'PRO $5'), "
            "không bịa con số.\n"
            "   - extra_word_1, extra_word_2: 2 điểm mạnh hoặc số liệu xác thực đắt giá nhất từ "
            "PKB (`usp` hoặc `features` chính, VD '50M+ DÙNG', '50K NHÓM', 'LẶP LỊCH').\n"
            "   - hashtag: 1 hashtag ngắn gọn (VD '#TODOIST').\n"
            "2. Nếu có 'Phiên bản trước đó', chọn bộ từ khóa & góc đánh KHÁC HẲN nhưng vẫn bám sát "
            "sản phẩm thật trong PKB."
        )
        user_prompt = (
            f"Sản phẩm: {product_name} ({website_url or host})\n"
            f"Góc đánh: {angle} · Độ dài: {fmt} · Bố cục: {variation_plan.archetype_label} "
            f"· Biến thể #{seed}\n"
            + (f"Phiên bản trước đó (hãy viết khác hẳn): {prev_context}\n" if prev_context else "")
            + f"Dữ liệu PKB:\n{json.dumps(compact, ensure_ascii=False, indent=2)}\n\n"
            "Trả về JSON theo đúng schema."
        )

    source = "ai"
    fields: dict[str, Any] | None = None
    try:
        llm = make_llm()
        res = await llm.generate_json(
            step="stomp_script",
            system=system_prompt,
            prompt=user_prompt,
            response_schema=STOMP_SCRIPT_SCHEMA,
        )
        if isinstance(res.data, dict):
            fields = res.data
    except Exception as exc:  # noqa: BLE001
        log.warning("stomp_script LLM fallback (seed=%d): %s", seed, exc)

    if fields is None:
        source = "pkb_fallback"
        fields = _fallback_stomp_fields(
            compact,
            product_name=product_name,
            story_angle=angle,
            variation_seed=seed,
            language=lang,
        )

    scenes = _assemble_stomp_scenes(
        fields,
        product_name=product_name,
        host=host,
        format_length=fmt,
        language=lang,
        variation_plan=variation_plan,
    )

    rec_pal_raw = str(fields.get("recommended_palette_preset") or "cyber-mint").strip()
    has_brand = bool(detected_brand_color and str(detected_brand_color).strip())
    rec_pal = pick_non_repeating_palette(
        rec_pal_raw,
        variation_seed=seed,
        has_brand_color=has_brand,
        recent_history=recent_history,
    )

    variation_dict = variation_plan.to_dict()
    variation_dict["palette_preset"] = rec_pal

    return {
        "source": source,
        "summary": str(
            fields.get("summary")
            or (
                f"Stomp Typo ({angle}, {variation_plan.archetype_label}, {lang.upper()}) "
                f"#{seed} — {product_name}"
            )
        ).strip()[:240],
        "story_angle": angle,
        "format_length": fmt,
        "language": lang,
        "variation_seed": seed,
        "detected_brand_color": detected_brand_color or "#3AE873",
        "has_detected_brand_color": has_brand,
        "recommended_palette_preset": rec_pal,
        "variation": variation_dict,
        "scenes": scenes,
    }
