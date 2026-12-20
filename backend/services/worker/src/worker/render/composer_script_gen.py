"""AI sinh kịch bản JSON Schema cho `modular-composer` (Kho Scene dùng chung chống trùng lặp).

Luồng:
1. Nhận PKB + ảnh/clip đã crawl → trích `--accent-color` thương hiệu.
2. Gọi `pick_non_repeating_scenes()` chốt trước danh sách `template_id` xoay vòng không trùng
   layout liền kề và né lịch sử 20 video gần nhất.
3. Gọi LLM điền nội dung `data` + `narration` (khóa số từ chặt qua `text_budget.py`).
4. Hậu kiểm cắt gọn mọi slot text đúng ngân sách ký tự & fallback an toàn từ PKB nếu LLM lỗi.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any
from urllib.parse import urlparse

from worker.language_utils import normalize_language, script_language_prompt_rule
from worker.m1.llm import make_llm
from worker.render.scene_registry import (
    SCENE_CATALOG,
    ComposerPlan,
    pick_non_repeating_scenes,
    resolve_composer_theme,
)
from worker.render.text_budget import enforce_text_budget, prompt_budget_rules

log = logging.getLogger("worker.render.composer_script_gen")

COMPOSER_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["summary", "scenes"],
    "properties": {
        "summary": {"type": "string"},
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["scene_id", "template_id", "narration", "data"],
                "properties": {
                    "scene_id": {"type": "string"},
                    "template_id": {"type": "string"},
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
            "name": str(item.get("name") or "").strip()[:60],
            "description": str(item.get("description") or "").strip()[:140],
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
            "unit": p.get("price_unit"),
        }
        for p in (pricing.get("plans") or [])[:4]
        if isinstance(p, dict)
    ]
    usps = [
        str(u.get("text") or "").strip()[:120]
        for u in (pkb.get("usp") or [])[:4]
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


def _sanitize_scene_data(
    template_id: str,
    raw_data: dict[str, Any],
    *,
    aspect_ratio: str,
    product_name: str,
    host: str,
) -> dict[str, Any]:
    d = dict(raw_data or {})
    out: dict[str, Any] = {
        "kicker": enforce_text_budget(
            str(d.get("kicker") or product_name), "kicker", aspect_ratio=aspect_ratio
        ),
        "headline": enforce_text_budget(
            str(d.get("headline") or product_name), "headline", aspect_ratio=aspect_ratio
        ),
        "subtitle": enforce_text_budget(
            str(d.get("subtitle") or ""), "subtitle", aspect_ratio=aspect_ratio
        ),
        "brand": enforce_text_budget(product_name, "kicker", aspect_ratio=aspect_ratio),
        "domain": host[:32],
    }
    if d.get("badge"):
        out["badge"] = enforce_text_budget(str(d["badge"]), "badge", aspect_ratio=aspect_ratio)
    if d.get("prompt_text"):
        out["prompt_text"] = enforce_text_budget(
            str(d["prompt_text"]), "prompt_line", aspect_ratio=aspect_ratio
        )
    if d.get("cta_label"):
        out["cta_label"] = enforce_text_budget(
            str(d["cta_label"]), "cta", aspect_ratio=aspect_ratio
        )

    if isinstance(d.get("items"), list):
        clean_items: list[dict[str, str]] = []
        for it in d["items"][:4]:
            if isinstance(it, dict):
                t = enforce_text_budget(
                    str(it.get("title") or ""), "card_title", aspect_ratio=aspect_ratio
                )
                b = enforce_text_budget(
                    str(it.get("body") or ""), "card_body", aspect_ratio=aspect_ratio
                )
                if t:
                    clean_items.append({"title": t, "body": b})
            elif str(it or "").strip():
                clean_items.append(
                    {
                        "title": enforce_text_budget(
                            str(it), "card_title", aspect_ratio=aspect_ratio
                        ),
                        "body": "",
                    }
                )
        if clean_items:
            out["items"] = clean_items

    if isinstance(d.get("metrics"), list):
        clean_metrics: list[dict[str, str]] = []
        for m in d["metrics"][:3]:
            if isinstance(m, dict) and str(m.get("value") or "").strip():
                clean_metrics.append(
                    {
                        "value": enforce_text_budget(
                            str(m["value"]), "stat_value", aspect_ratio=aspect_ratio
                        ),
                        "label": enforce_text_budget(
                            str(m.get("label") or "Nổi Bật"),
                            "stat_label",
                            aspect_ratio=aspect_ratio,
                        ),
                    }
                )
        if clean_metrics:
            out["metrics"] = clean_metrics

    if isinstance(d.get("bars"), list):
        clean_bars: list[dict[str, Any]] = []
        for idx, b in enumerate(d["bars"][:4]):
            if isinstance(b, dict) and str(b.get("label") or "").strip():
                clean_bars.append(
                    {
                        "label": enforce_text_budget(
                            str(b["label"]), "badge", aspect_ratio=aspect_ratio
                        ),
                        "value": enforce_text_budget(
                            str(b.get("value") or "0đ"), "stat_value", aspect_ratio=aspect_ratio
                        ),
                        "pct": max(20, min(100, int(b.get("pct") or (38 + idx * 24)))),
                        "highlight": bool(b.get("highlight")),
                    }
                )
        if clean_bars:
            out["bars"] = clean_bars

    if template_id in {"cta_pulse", "minimal_domain_outro"} and not out.get("cta_label"):
        out["cta_label"] = host[:28]
    return out


def build_fallback_composer_scenes(
    compact: dict[str, Any],
    plan: ComposerPlan,
    *,
    product_name: str,
    host: str,
    aspect_ratio: str = "9:16",
) -> list[dict[str, Any]]:
    """Sinh bộ scenes hoàn chỉnh trực tiếp từ PKB (không cần gọi LLM)."""
    feats = compact.get("features") or []
    plans = compact.get("pricing_plans") or []
    tagline = str(compact.get("tagline") or f"Giải pháp thông minh từ {product_name}").strip()

    feat_items = [
        {
            "title": str(f.get("name") or f"Tính năng {i + 1}"),
            "body": str(f.get("description") or ""),
        }
        for i, f in enumerate(feats[:4])
    ] or [
        {"title": "Tự Động Hóa", "body": "Tiết kiệm thời gian thao tác"},
        {"title": "Trực Quan", "body": "Giao diện dễ dùng ngay"},
        {"title": "Đồng Bộ Nhanh", "body": "Làm việc mượt trên mọi thiết bị"},
    ]

    bars: list[dict[str, Any]] = []
    metrics: list[dict[str, str]] = []
    for idx, p in enumerate(plans[:3]):
        price = p.get("price")
        pname = str(p.get("name") or f"Gói {idx + 1}")
        if price == 0:
            val = "0đ"
            pct = 36
        elif price is not None:
            cur = "$" if str(p.get("currency") or "").upper() == "USD" else ""
            val = f"{cur}{price}"
            pct = min(96, 55 + idx * 20)
        else:
            continue
        bars.append({"label": pname, "value": val, "pct": pct, "highlight": idx == 1})
        metrics.append({"value": val, "label": f"Gói {pname}"})

    if not bars:
        bars = [
            {"label": "Miễn Phí", "value": "0đ", "pct": 38, "highlight": False},
            {"label": "Nâng Cao", "value": "Pro", "pct": 76, "highlight": True},
            {"label": "Đội Nhóm", "value": "Team", "pct": 94, "highlight": False},
        ]
    if not metrics:
        metrics = [
            {"value": f"{max(3, len(feats))}+", "label": "Tính Năng Chính"},
            {"value": "0đ", "label": "Dùng Thử Nhanh"},
            {"value": "24/7", "label": "Truy Cập Mọi Lúc"},
        ]

    scenes: list[dict[str, Any]] = []
    feat_cursor = 0
    for idx, tid in enumerate(plan.scene_sequence, start=1):
        spec = SCENE_CATALOG[tid]
        sid = f"c{idx:02d}_{tid}"
        if spec.slot == "hook":
            raw_data: dict[str, Any] = {
                "kicker": product_name,
                "headline": tagline,
                "subtitle": feat_items[0]["title"],
                "badge": "REAL UI",
            }
            nar = f"Khám phá {product_name}, {tagline[:70]}."
        elif spec.slot == "showcase":
            f_cur = feat_items[feat_cursor % len(feat_items)]
            feat_cursor += 1
            raw_data = {
                "kicker": f"Điểm nổi bật {feat_cursor}",
                "headline": f_cur["title"],
                "subtitle": f_cur["body"] or tagline,
                "prompt_text": f_cur["body"] or f"Khởi chạy {f_cur['title']} trên {product_name}",
                "items": feat_items[:3],
                "cta_label": "Chạy Ngay",
            }
            nar = f"{f_cur['title']}: {f_cur['body'][:75] or tagline[:60]}."
        elif spec.slot == "proof":
            raw_data = {
                "kicker": "Chi phí & Hiệu quả",
                "headline": "Minh Bạch Từng Gói",
                "subtitle": f"Trải nghiệm linh hoạt cùng {product_name}",
                "bars": bars,
                "metrics": metrics,
            }
            nar = f"{product_name} hỗ trợ nhiều lựa chọn gói linh hoạt và minh bạch."
        else:
            raw_data = {
                "kicker": "Bắt đầu ngay",
                "headline": f"Thử {product_name} Ngay",
                "subtitle": f"Truy cập trực tiếp tại {host}",
                "cta_label": host,
            }
            nar = f"Truy cập {host} để trải nghiệm {product_name} ngay hôm nay."

        scenes.append(
            {
                "scene_id": sid,
                "template_id": tid,
                "duration_s": spec.default_duration_s,
                "narration": nar,
                "data": _sanitize_scene_data(
                    tid,
                    raw_data,
                    aspect_ratio=aspect_ratio,
                    product_name=product_name,
                    host=host,
                ),
            }
        )
    return scenes


async def generate_composer_script(
    pkb: dict[str, Any],
    product: dict[str, Any],
    *,
    format_length: str = "standard",
    aspect_ratio: str = "9:16",
    language: str = "vi",
    variation_seed: int = 1,
    detected_brand_color: str | None = None,
    has_video_clip: bool = False,
    has_images: bool = True,
    previous_summary: str = "",
    recent_history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Sinh kịch bản Modular Composer chuẩn JSON Schema + Dynamic Theme + Anti-Repetition."""
    lang = normalize_language(language, default="vi")
    compact = _compact_pkb(pkb)
    product_name = str(compact.get("name") or product.get("name") or "").strip() or "Sản phẩm"
    website_url = str(product.get("website_url") or "").strip()
    host = _host_from_url(website_url, f"{product_name.lower().replace(' ', '')}.com")

    plan = pick_non_repeating_scenes(
        format_length=format_length,
        variation_seed=variation_seed,
        has_video_clip=has_video_clip,
        has_images=has_images,
        recent_history=recent_history,
    )
    theme = resolve_composer_theme(
        detected_brand_color,
        theme_mode=plan.theme_mode,
        texture=plan.texture,
    )

    skeleton = [
        {
            "scene_id": f"c{idx:02d}_{tid}",
            "template_id": tid,
            "slot": SCENE_CATALOG[tid].slot,
        }
        for idx, tid in enumerate(plan.scene_sequence, start=1)
    ]

    system_prompt = (
        "Bạn là Giám đốc Sáng tạo viết kịch bản video ngắn dạng Modular Scene cho sản phẩm số.\n"
        "QUY TẮC BẮT BUỘC:\n"
        "1. Trả về đúng số lượng và đúng `scene_id` + `template_id` trong khung `skeleton`.\n"
        "2. CHỈ dùng thông tin, tính năng và mức giá CÓ THẬT từ PKB, tuyệt đối không bịa số liệu.\n"
        "3. Mỗi scene gồm `narration` (1 câu tiếng Việt tự nhiên 8–16 từ để đọc TTS) và `data`:\n"
        "   - Mọi cảnh đều cần `kicker`, `headline`, `subtitle`.\n"
        "   - Cảnh `bento_grid` / `feature_steps`: thêm `items` (3 mục `{title, body}`).\n"
        "   - Cảnh `typing_box`: thêm `prompt_text` (1 dòng lệnh/prompt ngắn).\n"
        "   - Cảnh `bar_chart_pricing`: thêm `bars` (3 gói `{label, value, pct, highlight}`).\n"
        "   - Cảnh `wave_metrics` / `stat_counter_cards`: thêm `metrics` (2–3 `{value, label}`).\n"
        "4. Nếu có phiên bản trước đó, viết câu mở đầu và góc nhấn mạnh khác hẳn.\n"
        + (f"5. {script_language_prompt_rule(lang)}\n" if lang != "vi" else "")
        + prompt_budget_rules(aspect_ratio)
    )
    user_prompt = (
        f"Sản phẩm: {product_name} ({website_url or host})\n"
        f"Góc kể chuyện: {plan.story_angle} · Biến thể #{variation_seed}\n"
        + (f"Phiên bản trước (viết khác hẳn): {previous_summary}\n" if previous_summary else "")
        + f"Khung cảnh bắt buộc (skeleton):\n{json.dumps(skeleton, ensure_ascii=False, indent=2)}\n"
        + f"Dữ liệu PKB:\n{json.dumps(compact, ensure_ascii=False, indent=2)}\n\n"
        "Trả về JSON đúng schema."
    )

    source = "ai"
    summary = f"{product_name} — {plan.story_angle} ({plan.theme_mode})"
    scenes_out: list[dict[str, Any]] | None = None
    try:
        llm = make_llm()
        res = await llm.generate_json(
            step="composer_script",
            system=system_prompt,
            prompt=user_prompt,
            response_schema=COMPOSER_RESPONSE_SCHEMA,
        )
        raw = res.data if isinstance(res.data, dict) else None
        if raw and isinstance(raw.get("scenes"), list) and len(raw["scenes"]) == len(skeleton):
            summary = str(raw.get("summary") or summary).strip()[:220]
            built: list[dict[str, Any]] = []
            for sk, item in zip(skeleton, raw["scenes"], strict=True):
                if not isinstance(item, dict):
                    continue
                tid = sk["template_id"]
                spec = SCENE_CATALOG[tid]
                raw_scene_data = item.get("data")
                scene_data_dict: dict[str, Any] = (
                    raw_scene_data if isinstance(raw_scene_data, dict) else {}
                )
                built.append(
                    {
                        "scene_id": sk["scene_id"],
                        "template_id": tid,
                        "duration_s": spec.default_duration_s,
                        "narration": str(item.get("narration") or "").strip(),
                        "data": _sanitize_scene_data(
                            tid,
                            scene_data_dict,
                            aspect_ratio=aspect_ratio,
                            product_name=product_name,
                            host=host,
                        ),
                    }
                )
            if len(built) == len(skeleton):
                scenes_out = built
    except Exception as exc:  # noqa: BLE001
        log.warning("composer_script LLM fallback (seed=%d): %s", variation_seed, exc)

    if scenes_out is None:
        source = "pkb_fallback"
        scenes_out = build_fallback_composer_scenes(
            compact,
            plan,
            product_name=product_name,
            host=host,
            aspect_ratio=aspect_ratio,
        )

    return {
        "source": source,
        "summary": summary,
        "language": lang,
        "theme": theme,
        "motion_profile": plan.motion_profile,
        "story_angle": plan.story_angle,
        "variation": plan.to_dict(),
        "scenes": scenes_out,
    }
