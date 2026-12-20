"""Phân loại ngữ nghĩa tư liệu crawl và khớp cảnh kịch bản M2 với đúng ảnh/clip.

Giải quyết lỗi lời–hình lệch nhau (vd. cảnh nói về chi phí nhưng khung video/ảnh lại hiển thị
footer hoặc trang chủ) mà không làm thay đổi schema contract `p1-ac-03-input.v1`.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlparse

_PRICING_RE = re.compile(
    r"\b(pricing|price|prices|plan|plans|billing|cost|subscription|tiers?)\b"
    r"|bảng giá|chi phí|gói dịch vụ|gói pro|gói miễn phí|miễn phí|trả phí|thuê bao"
    r"|/tháng|/năm|/month|/year|\$\s*\d|vnđ|vnd",
    re.IGNORECASE,
)
_FAQ_RE = re.compile(
    r"\b(faq|faqs|questions?)\b|hỏi đáp|câu hỏi thường gặp|thắc mắc",
    re.IGNORECASE,
)
_DEMO_RE = re.compile(
    r"\b(demo|dashboard|workspace|studio|playground|sandbox|editor|app)\b"
    r"|thao tác|trải nghiệm|hướng dẫn|giao diện",
    re.IGNORECASE,
)
_FEATURES_RE = re.compile(
    r"\b(features?|products?|solutions?|capabilit(?:y|ies)|workflows?|tools?|how it works)\b"
    r"|tính năng|sản phẩm|công cụ|giải pháp|cách hoạt động",
    re.IGNORECASE,
)
_ABOUT_RE = re.compile(
    r"\b(about|company|team|story)\b|về chúng tôi|giới thiệu",
    re.IGNORECASE,
)

SECTION_LABELS: dict[str, str] = {
    "hero": "Trang chủ (phần đầu)",
    "features": "Tính năng sản phẩm",
    "pricing": "Bảng giá & chi phí",
    "demo": "Giao diện thao tác",
    "faq": "Câu hỏi thường gặp",
    "about": "Giới thiệu thương hiệu",
    "footer": "Chân trang / Footer",
    "overview": "Tổng quan trang chủ",
}


def classify_section(
    url: str = "",
    label: str = "",
    visible_text: str = "",
    position_hint: str = "",
) -> tuple[str, str]:
    """Suy luận `(section_type, friendly_label)` từ URL, nhãn, chữ đang thấy và vị trí chụp."""
    hint = position_hint.strip().lower()
    if hint in {"bottom", "footer"}:
        return "footer", SECTION_LABELS["footer"]

    path = urlparse(url).path if url else ""
    primary = f"{path} {label}".strip()
    secondary = visible_text.strip()

    for haystack in (primary, secondary):
        if not haystack:
            continue
        if _PRICING_RE.search(haystack):
            return "pricing", SECTION_LABELS["pricing"]
        if _FAQ_RE.search(haystack):
            return "faq", SECTION_LABELS["faq"]
        if _DEMO_RE.search(haystack):
            return "demo", SECTION_LABELS["demo"]
        if _FEATURES_RE.search(haystack):
            return "features", SECTION_LABELS["features"]
        if _ABOUT_RE.search(haystack):
            return "about", SECTION_LABELS["about"]

    if hint in {"top", "hero", "guided"}:
        return "hero", SECTION_LABELS["hero"]
    return "overview", SECTION_LABELS["overview"]


def infer_asset_metadata(asset: Mapping[str, Any]) -> dict[str, str]:
    """Chuẩn hóa metadata ngữ nghĩa cho cả asset mới (đã có nhãn) lẫn asset crawl cũ."""
    asset_id = str(asset.get("asset_id") or "").strip()
    kind = str(asset.get("kind") or "screenshot").strip()
    page_url = str(asset.get("page_url") or "").strip()
    visible_text = " ".join(str(asset.get("visible_text") or "").split())[:220]
    existing_section = str(asset.get("section_type") or "").strip().lower()
    existing_label = str(asset.get("label") or "").strip()

    slug = asset_id.split(":")[-1] if ":" in asset_id else asset_id
    position_hint = slug if slug in {"top", "middle", "bottom", "footer", "hero", "guided"} else ""
    inferred_section, inferred_label = classify_section(
        url=page_url,
        label=existing_label or slug.replace("-", " "),
        visible_text=visible_text,
        position_hint=position_hint,
    )
    section_type = existing_section if existing_section in SECTION_LABELS else inferred_section
    label = existing_label or SECTION_LABELS.get(section_type, inferred_label)
    if kind == "screen_recording" and not existing_label:
        label = f"Clip thao tác ({label})"

    return {
        "asset_id": asset_id,
        "kind": kind,
        "section_type": section_type,
        "label": label,
        "page_url": page_url,
        "visible_text": visible_text,
    }


def build_asset_catalog(
    permitted_assets: Sequence[Mapping[str, Any]],
    crawl_assets: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, dict[str, str]]:
    """Ghép allowlist `permitted_assets` với metadata từ crawl job (nếu có)."""
    by_id: dict[str, Mapping[str, Any]] = {}
    for item in crawl_assets or ():
        aid = str(item.get("asset_id") or "").strip()
        if aid:
            by_id[aid] = item

    catalog: dict[str, dict[str, str]] = {}
    for permitted in permitted_assets:
        aid = str(permitted.get("asset_id") or "").strip()
        if not aid:
            continue
        merged: dict[str, Any] = {**by_id.get(aid, {}), **permitted}
        catalog[aid] = infer_asset_metadata(merged)
    return catalog


def format_asset_catalog_prompt(asset_catalog: Mapping[str, Mapping[str, Any]]) -> str:
    """Khối hướng dẫn bản đồ tư liệu gắn vào system prompt M2 để AI ghép đúng lời–hình."""
    if not asset_catalog:
        return ""
    lines = ["\n\nBẢN ĐỒ NỘI DUNG TƯ LIỆU HÌNH ẢNH / CLIP (BẮT BUỘC ĐỐI CHIẾU KHỚP LỜI – HÌNH):"]
    for aid, meta in asset_catalog.items():
        kind = str(meta.get("kind") or "screenshot")
        section = str(meta.get("section_type") or "overview")
        label = str(meta.get("label") or "")
        page_url = str(meta.get("page_url") or "")
        snippet = str(meta.get("visible_text") or "").strip()
        parts = [f"- `{aid}` ({kind}) | mục: `{section}` — {label}"]
        if page_url:
            parts.append(f"| trang: {page_url}")
        if snippet:
            parts.append(f'| nội dung hiển thị: "{snippet[:140]}"')
        lines.append(" ".join(parts))

    lines.extend(
        [
            "QUY TẮC GHÉP HÌNH ĐÚNG CHỦ ĐỀ (CẤM LỆCH LỜI – HÌNH):",
            (
                "1. Cảnh nói về CHI PHÍ / BẢNG GIÁ / GÓI DỊCH VỤ / MIỄN PHÍ: BẮT BUỘC chọn tư "
                "liệu có mục `pricing` (nếu có trong danh sách trên). TUYỆT ĐỐI KHÔNG chọn tư "
                "liệu mục `footer` cho cảnh chi phí. Nếu không có tư liệu `pricing`, hãy dùng "
                "`text_card` (`generated_text`) hoặc tư liệu `hero`/`overview`."
            ),
            (
                "2. Cảnh nói về TÍNH NĂNG / THAO TÁC / DEMO: chọn tư liệu có mục `features`, "
                "`demo`, hoặc `hero` khớp với nội dung đang hiển thị; KHÔNG gán tư liệu `footer`."
            ),
            (
                "3. Tư liệu mục `footer` (chân trang / `bottom`): CHỈ được dùng cho cảnh kết "
                "(`cta`) hoặc khi lời thoại nhắc thông tin liên hệ/thương hiệu cuối trang."
            ),
            (
                "4. Mỗi cảnh dùng `existing_asset` phải đặt `visual_plan.asset_id` khớp đúng "
                "nội dung lời thoại của chính cảnh đó. Nếu có nhiều clip thao tác đã tách "
                "(`screen_recording` dạng `:clip-*`), ưu tiên phân bổ mỗi cảnh `hook`/`demo`/"
                "`feature` dùng một clip khác nhau khớp chủ đề; nếu chỉ có 1 video tổng, chỉ "
                "dùng cho cảnh mở đầu (`hook`) và dùng ảnh chụp (`screenshot`) hoặc thẻ chữ "
                "`text_card` (`generated_text`) cho các cảnh giữa & CTA."
            ),
        ]
    )
    return "\n".join(lines)


def classify_scene_topic(scene: Mapping[str, Any]) -> str:
    """Xác định chủ đề chính của một cảnh kịch bản để kiểm soát khớp lời–hình."""
    role = str(scene.get("role") or "").strip().lower()
    claims = scene.get("claims") or []
    for claim in claims:
        if not isinstance(claim, Mapping):
            continue
        for ref in claim.get("fact_refs") or ():
            if not isinstance(ref, Mapping):
                continue
            fpath = str(ref.get("field_path") or "").lower()
            if "pricing" in fpath or "plans" in fpath:
                return "pricing"

    narration = " ".join(
        str(seg.get("text") or "")
        for seg in (scene.get("narration_segments") or ())
        if isinstance(seg, Mapping)
    )
    claim_text = " ".join(str(c.get("text") or "") for c in claims if isinstance(c, Mapping))
    subtitle = str(scene.get("subtitle_text") or "")
    combined = f"{narration} {claim_text} {subtitle}".strip()

    if _PRICING_RE.search(combined):
        return "pricing"
    if role == "cta":
        return "cta"
    if role == "hook":
        return "hero"
    if role in {"demo", "product_demo"}:
        return "demo"
    if _FAQ_RE.search(combined):
        return "faq"
    return "features"


def _pick_best_asset(
    candidates: list[tuple[str, dict[str, str]]],
    preferred_sections: tuple[str, ...],
    used_ids: set[str],
    *,
    prefer_video: bool = False,
) -> tuple[str, dict[str, str]] | None:
    if not candidates:
        return None
    rank_map = {sec: idx for idx, sec in enumerate(preferred_sections)}

    def _score(item: tuple[str, dict[str, str]]) -> tuple[int, int, int]:
        aid, meta = item
        sec = meta.get("section_type", "overview")
        sec_rank = rank_map.get(sec, len(preferred_sections) + (5 if sec == "footer" else 1))
        already_used = 1 if aid in used_ids else 0
        kind_rank = 0
        if prefer_video:
            kind_rank = 0 if meta.get("kind") == "screen_recording" else 1
        return (sec_rank, already_used, kind_rank)

    return min(candidates, key=_score)


def align_scene_assets(
    script: dict[str, Any],
    inp: Mapping[str, Any],
    asset_catalog: Mapping[str, Mapping[str, Any]],
) -> tuple[dict[str, Any], list[str]]:
    """Hậu kiểm & tự sửa ghép nhầm tư liệu rõ ràng (vd. cảnh chi phí bị gán footer/hero)."""
    if not asset_catalog:
        return script, []

    product_id = str(inp.get("product_id") or "")
    permitted_kinds: dict[str, str] = {
        str(a["asset_id"]): str(a["kind"])
        for a in inp.get("permitted_assets", [])
        if a.get("product_id") == product_id and a.get("asset_id") and a.get("kind")
    }
    if not permitted_kinds:
        return script, []

    normalized: dict[str, dict[str, str]] = {}
    for aid, kind in permitted_kinds.items():
        raw_meta = asset_catalog.get(aid) or {"asset_id": aid, "kind": kind}
        meta = infer_asset_metadata({**raw_meta, "asset_id": aid, "kind": kind})
        normalized[aid] = meta

    pricing_assets = [(aid, m) for aid, m in normalized.items() if m["section_type"] == "pricing"]
    non_footer_assets = [(aid, m) for aid, m in normalized.items() if m["section_type"] != "footer"]
    non_pricing_non_footer = [
        (aid, m) for aid, m in non_footer_assets if m["section_type"] != "pricing"
    ]

    out = copy.deepcopy(script)
    warnings: list[str] = []
    used_ids: set[str] = set()

    for scene in out.get("scenes", []):
        if not isinstance(scene, dict):
            continue
        visual = scene.get("visual_plan")
        if not isinstance(visual, dict) or visual.get("source_type") != "existing_asset":
            continue
        current_id = str(visual.get("asset_id") or "")
        if current_id not in normalized:
            continue

        current_section = normalized[current_id]["section_type"]
        topic = classify_scene_topic(scene)
        scene_id = str(scene.get("scene_id") or "")
        replacement: tuple[str, dict[str, str]] | None = None

        if topic == "pricing":
            if current_section != "pricing" and pricing_assets:
                replacement = _pick_best_asset(
                    pricing_assets, ("pricing",), used_ids, prefer_video=True
                )
            elif current_section == "footer" and non_footer_assets:
                replacement = _pick_best_asset(
                    non_footer_assets, ("pricing", "overview", "features", "hero"), used_ids
                )
        elif topic == "hero":
            if current_section in {"footer", "pricing"} and non_pricing_non_footer:
                replacement = _pick_best_asset(
                    non_pricing_non_footer,
                    ("hero", "overview", "demo", "features"),
                    used_ids,
                    prefer_video=True,
                )
        elif topic in {"features", "demo", "faq"}:
            if current_section == "footer" and non_footer_assets:
                prefs = (
                    ("demo", "features", "hero", "overview")
                    if topic == "demo"
                    else ("faq", "features", "overview", "hero")
                    if topic == "faq"
                    else ("features", "demo", "hero", "overview")
                )
                pool = non_pricing_non_footer or non_footer_assets
                replacement = _pick_best_asset(pool, prefs, used_ids)

        if replacement is not None and replacement[0] != current_id:
            new_id, new_meta = replacement
            visual["asset_id"] = new_id
            visual["kind"] = permitted_kinds[new_id]
            warnings.append(
                f"visual_realigned:{scene_id}:{current_id}({current_section})"
                f"->{new_id}({new_meta['section_type']})"
            )
            used_ids.add(new_id)
        else:
            used_ids.add(current_id)

    return out, warnings
