"""Bộ lập kế hoạch bố cục đa dạng theo cảnh (Multi-Layout Scene Engine) cho 4 template P1.

Giải quyết tình trạng mọi cảnh trong cùng 1 video trông giống hệt nhau chỉ đổi chữ:
- Mỗi template dùng chung ngôn ngữ thiết kế nhưng luân phiên 6 kiểu bố cục cảnh (`layout_variant`).
- Tự gắn bố cục theo vai trò kịch bản (`role`), chủ đề (`pricing`/`demo`/`features`), số liệu thật
  và có clip quay màn hình hay không.
- Luật chống lặp cứng: không bao giờ dùng cùng `layout_variant` cho 2 cảnh liền kề.
- Nhịp đảo cực màu (`surface`: `base` | `tinted` | `inverted`) tạo cảm giác chuyển chương rõ rệt
  nhưng vẫn bám sát đúng bảng màu thương hiệu.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from worker.m2.assets_match import classify_scene_topic
from worker.render.design import normalize_hex, relative_luminance

VALID_SCENE_LAYOUTS: tuple[str, ...] = (
    "hero-hook",
    "browser-focus",
    "split-checklist",
    "stat-callout",
    "compare-pricing",
    "cta-closer",
)

_VIDEO_SUFFIXES = {".mp4", ".webm", ".mov", ".mkv"}

# Bắt các con số / chỉ số thật có sẵn trong lời đọc hoặc claim (tuyệt đối không bịa số).
_STAT_RE = re.compile(
    r"(?<!\w)("
    r"\$\s*\d+(?:[.,]\d+)?(?:\s*(?:/\s*(?:tháng|năm|mo|month|yr|year))?)?"
    r"|\d+(?:[.,]\d+)?\s*(?:M|K|B)\+"
    r"|\d+(?:[.,]\d+)?\s*(?:triệu|nghìn|tỷ|tỉ)\+?"
    r"|\d+(?:[.,]\d+)?\s*%"
    r"|\d+\s*(?:ngày|giây|phút|giờ|mẫu|tính năng|ngôn ngữ|gói|ứng dụng)\+?"
    r"|\d+\+"
    r"|24/7"
    r"|0\s*(?:đ|vnđ|vnd)"
    r")(?!\w)",
    re.IGNORECASE,
)

_COMPARE_RE = re.compile(
    r"\b(vs|versus|so sánh|trước|sau|thay vì|miễn phí|gói pro|"
    r"bảng giá|chi phí|nâng cấp|pricing|free)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SceneLayoutPlan:
    layout: str
    surface: str  # "base" | "swap" | "tinted" | "inverted"
    stat_value: str | None = None
    stat_label: str | None = None
    compare_items: tuple[tuple[str, str], tuple[str, str]] | None = None
    media_crop: str = "contain"  # "contain" | "focus-top" | "focus-center"
    bg_pattern: str = (
        "dots-classic"  # "dots-classic" | "blueprint-grid" | "diagonal-stripes" | "clean-framed"
    )
    card_style: str = "balanced"  # "balanced" | "sharp" | "soft"
    badge_tilt_sign: int = 1  # 1 | -1
    shadow_dir: str = "br"  # "br" | "bl"
    icon_offset: int = 0


def _hex_to_rgb(hex_color: str, fallback: str = "111827") -> tuple[int, int, int]:
    clean = normalize_hex(hex_color, f"#{fallback}")[1:]
    return (int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16))


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb)
    return f"{r:02x}{g:02x}{b:02x}"


def _mix_rgb(
    c1: tuple[int, int, int], c2: tuple[int, int, int], weight: float
) -> tuple[int, int, int]:
    return (
        round(c1[0] * (1.0 - weight) + c2[0] * weight),
        round(c1[1] * (1.0 - weight) + c2[1] * weight),
        round(c1[2] * (1.0 - weight) + c2[2] * weight),
    )


def _color_distance(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
    return ((c1[0] - c2[0]) ** 2 + (c1[1] - c2[1]) ** 2 + (c1[2] - c2[2]) ** 2) ** 0.5


def contrast_ratio_hex(hex_a: str, hex_b: str) -> float:
    """Tính tỷ lệ tương phản WCAG (1.0 -> 21.0) giữa 2 mã màu hex."""
    la = relative_luminance(normalize_hex(hex_a, "#000000"))
    lb = relative_luminance(normalize_hex(hex_b, "#FFFFFF"))
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def resolve_surface_palette(
    bg_hex: str,
    accent_hex: str,
    card_hex: str,
    surface: str,
    *,
    template: str = "",
) -> tuple[str, str, str]:
    """Giữ màu nền trong bảng màu chính đã chọn; chỉ đổi màu các thẻ bên trong theo nhịp cảnh.

    Không bịa màu tối/xanh lạ ngoài 3 màu người dùng chọn (`base_bg`, `base_accent`, `base_card`):
    - `base`: giữ nguyên 100% `(base_bg, base_accent, base_card)`.
    - `tinted`: giữ nền chính `base_bg`, đổi các thẻ div bên trong sang tông pha `base_accent`.
    - `swap`: luân phiên nền giữa `base_card` <-> `base_bg` (nếu khác nhau rõ), đảo thẻ tương ứng.
    - `inverted`: nhấn cảnh cao trào (Stat / CTA) bằng cách đưa thẻ bên trong sang `base_accent`
      trong khi nền vẫn giữ `base_bg` hoặc `base_card` đã chọn.
    """
    del template
    base_bg = normalize_hex(bg_hex, "#FAF3EC")[1:].lower()
    base_acc = normalize_hex(accent_hex, "#E44332")[1:].lower()
    base_card = normalize_hex(card_hex, "#FFFFFF")[1:].lower()
    if surface == "base":
        return base_bg, base_acc, base_card

    bg_rgb = _hex_to_rgb(base_bg)
    acc_rgb = _hex_to_rgb(base_acc)
    card_rgb = _hex_to_rgb(base_card)
    is_light_card = relative_luminance(f"#{base_card}") > 0.42
    bg_card_distinct = _color_distance(bg_rgb, card_rgb) >= 20.0

    if surface == "tinted":
        # Giữ nguyên màu nền chính, đổi màu các thẻ bên trong sang sắc thái màu nhấn dịu
        tinted_card = _mix_rgb(card_rgb, acc_rgb, 0.16 if is_light_card else 0.24)
        return base_bg, base_acc, _rgb_to_hex(tinted_card)

    if surface == "swap":
        # Nền qua lại giữa 2 màu đã chọn (base_bg <-> base_card) và đảo màu thẻ bên trong
        if bg_card_distinct:
            return base_card, base_acc, base_bg
        # Khi nền == thẻ, giữ nguyên nền và tăng sắc độ thẻ bên trong theo màu nhấn
        deeper_card = _mix_rgb(card_rgb, acc_rgb, 0.25 if is_light_card else 0.32)
        return base_bg, base_acc, _rgb_to_hex(deeper_card)

    # surface == "inverted": giữ nền trong bảng màu chính và đưa thẻ bên trong sang màu nhấn
    chosen_bg = base_bg
    bg_acc_dist = _color_distance(bg_rgb, acc_rgb)
    card_acc_dist = _color_distance(card_rgb, acc_rgb)
    if bg_acc_dist < 55.0 and card_acc_dist > bg_acc_dist:
        chosen_bg = base_card
    elif bg_card_distinct and card_acc_dist >= 55.0:
        # Cảnh cao trào luân phiên nền sang base_card (chính màu đã chọn) khi khác màu nhấn đủ rõ
        chosen_bg = base_card

    # Nếu màu nền đã lỡ trùng màu nhấn, giữ thẻ là base_bg/base_card để luôn tương phản rõ
    if _color_distance(_hex_to_rgb(chosen_bg), acc_rgb) < 40.0:
        fallback_card = base_bg if chosen_bg == base_card else base_card
        return chosen_bg, base_acc, fallback_card

    return chosen_bg, base_acc, base_acc


def extract_real_stat(
    *,
    override: dict[str, Any],
    headline: str,
    narration: str,
    scene: dict[str, Any],
) -> tuple[str | None, str | None]:
    """Trích chỉ số thật có trong dữ liệu cảnh (ưu tiên override từ AI/owner, không bịa số)."""
    explicit = str(override.get("stat_value") or "").strip()
    if explicit:
        lbl = str(override.get("stat_label") or headline).strip()[:64]
        return explicit[:16], lbl

    claims = scene.get("claims") or []
    claim_texts = [
        str(c.get("text") or "").strip()
        for c in claims
        if isinstance(c, dict) and str(c.get("text") or "").strip()
    ]
    sources = [headline, *claim_texts, narration]
    for src in sources:
        match = _STAT_RE.search(src)
        if match:
            token = re.sub(r"\s+", " ", match.group(1)).strip()
            # Chuẩn hóa gọn cho hiển thị cỡ lớn (vd "50 triệu" -> "50M+" nếu có dấu/từ)
            token_up = token.replace("triệu", "M").replace("nghìn", "K")
            label = claim_texts[0] if claim_texts else headline
            return token_up[:14], label[:68]
    return None, None


def extract_compare_pair(
    *,
    role: str,
    topic: str,
    headline: str,
    highlights: list[str],
    narration: str,
) -> tuple[tuple[str, str], tuple[str, str]]:
    """Tạo 2 cột so sánh từ chính highlights/claims của cảnh (giữ đúng dữ kiện thật)."""
    pts = [p.strip() for p in highlights if p and p.strip()]
    if len(pts) < 2:
        # Tách 2 vế từ câu lời đọc nếu chỉ có 1 highlight
        clauses = [
            c.strip(" ,.;:!?")
            for c in re.split(r"[,;.]|\bvà\b|\bnhưng\b", narration)
            if len(c.strip()) >= 10
        ]
        for clause in clauses:
            if clause not in pts:
                pts.append(clause[:62])
            if len(pts) >= 2:
                break
    from worker.render.canvas import ui_label

    while len(pts) < 2:
        pts.append(headline[:58] if len(pts) == 0 else ui_label("web_experience"))

    if topic == "pricing" or any(
        k in f"{headline} {narration}".lower() for k in ("giá", "miễn phí", "free", "pro", "gói")
    ):
        return ((ui_label("starter"), pts[0][:64]), (ui_label("pro"), pts[1][:64]))
    if role == "problem":
        return ((ui_label("before"), pts[0][:64]), (ui_label("with_product"), pts[1][:64]))
    return ((ui_label("highlight_01"), pts[0][:64]), (ui_label("highlight_02"), pts[1][:64]))


def _extract_scene_highlights(item: dict[str, Any]) -> list[str]:
    override = item.get("override") or {}
    raw = override.get("highlights")
    pts: list[str] = []
    if isinstance(raw, list):
        pts = [str(x).strip() for x in raw if str(x or "").strip()]
    if not pts:
        scene = item.get("scene") or {}
        for claim in scene.get("claims") or []:
            if isinstance(claim, dict) and str(claim.get("text") or "").strip():
                pts.append(str(claim["text"]).strip())
    return pts[:2]


def _pick_non_repeating(candidates: list[str], prev_layout: str | None) -> str:
    for cand in candidates:
        if cand != prev_layout:
            return cand
    return candidates[0]


def _rotate_surface_for_polarity(base_surface: str, polarity: str, prev_surface: str | None) -> str:
    if polarity == "base-first" or base_surface == "inverted":
        return base_surface
    remap_swap = {"base": "swap", "swap": "tinted", "tinted": "base"}
    remap_tinted = {"base": "tinted", "tinted": "swap", "swap": "base"}
    mapped = (remap_swap if polarity == "swap-first" else remap_tinted).get(
        base_surface, base_surface
    )
    if mapped == prev_surface:
        for alt in ("base", "swap", "tinted"):
            if alt != prev_surface:
                return alt
    return mapped


def plan_scene_layouts(
    prepared: list[dict[str, Any]],
    *,
    template: str,
    variation_plan: Any | None = None,
) -> list[SceneLayoutPlan]:
    """Lập lịch layout, surface và Visual DNA theo Slot-Based Pool, không lặp 2 cảnh kề."""
    total = len(prepared)
    plans: list[SceneLayoutPlan] = []
    prev_layout: str | None = None
    prev_surface: str | None = None

    slot_pools: dict[str, tuple[str, ...]] = (
        dict(getattr(variation_plan, "slot_pools", {}) or {}) if variation_plan is not None else {}
    )
    bg_pattern = str(getattr(variation_plan, "bg_pattern", "dots-classic") or "dots-classic")
    card_style = str(getattr(variation_plan, "card_style", "balanced") or "balanced")
    polarity = str(getattr(variation_plan, "surface_polarity", "base-first") or "base-first")
    badge_tilt_sign = int(getattr(variation_plan, "badge_tilt_sign", 1) or 1)
    shadow_dir = str(getattr(variation_plan, "shadow_dir", "br") or "br")
    icon_offset = int(getattr(variation_plan, "icon_offset", 0) or 0)
    media_offset = int(getattr(variation_plan, "media_offset", 0) or 0)

    for idx, item in enumerate(prepared):
        override = item.get("override") or {}
        scene = item.get("scene") or {}
        role = str(item.get("role") or "feature").strip().lower()
        headline = str(item.get("headline") or "").strip()
        narration = str(item.get("narration") or "").strip()
        asset: Path | None = item.get("asset")
        is_video = asset is not None and asset.suffix.lower() in _VIDEO_SUFFIXES
        topic = classify_scene_topic(scene)
        highlights = _extract_scene_highlights(item)
        stat_val, stat_lbl = extract_real_stat(
            override=override, headline=headline, narration=narration, scene=scene
        )
        compare_pair = extract_compare_pair(
            role=role, topic=topic, headline=headline, highlights=highlights, narration=narration
        )

        # 1. Tôn trọng lựa chọn layout thủ công; nếu không thì bốc từ Slot-Based Pool theo vai trò
        explicit_layout = str(override.get("layout") or "").strip().lower()
        is_last = total > 1 and idx == total - 1
        is_cta = role == "cta" or (is_last and asset is None)

        if explicit_layout in VALID_SCENE_LAYOUTS:
            layout = explicit_layout
        elif idx == 0:
            hook_pool = list(slot_pools.get("hook", ("hero-hook", "browser-focus", "stat-callout")))
            if asset is None:
                hook_pool = [c for c in hook_pool if c not in {"hero-hook", "browser-focus"}] or [
                    "stat-callout",
                    "split-checklist",
                ]
            layout = _pick_non_repeating(hook_pool, prev_layout)
        elif is_cta:
            layout = "cta-closer"
        elif topic == "pricing" or _COMPARE_RE.search(f"{headline} {narration}"):
            pricing_pool = list(
                slot_pools.get("pricing", ("compare-pricing", "split-checklist", "stat-callout"))
            )
            layout = _pick_non_repeating(pricing_pool, prev_layout)
        elif stat_val is not None and prev_layout != "stat-callout":
            stat_pool = list(
                slot_pools.get("stat", ("stat-callout", "compare-pricing", "split-checklist"))
            )
            layout = _pick_non_repeating(stat_pool, prev_layout)
        elif is_video or role == "demo":
            demo_pool = list(
                slot_pools.get("demo", ("browser-focus", "split-checklist", "hero-hook"))
            )
            layout = _pick_non_repeating(demo_pool, prev_layout)
        elif role == "problem":
            prob_pool = list(
                slot_pools.get("problem", ("split-checklist", "compare-pricing", "hero-hook"))
            )
            layout = _pick_non_repeating(prob_pool, prev_layout)
        elif asset is None:
            layout = _pick_non_repeating(
                ["stat-callout", "compare-pricing", "split-checklist"], prev_layout
            )
        else:
            cycle = slot_pools.get(
                "feature", ("browser-focus", "split-checklist", "compare-pricing", "stat-callout")
            )
            preferred = cycle[(idx - 1) % len(cycle)]
            ordered = [preferred, *(c for c in cycle if c != preferred)]
            layout = _pick_non_repeating(ordered, prev_layout)

        # 2. Nhịp màu: nền chỉ qua lại trong bảng màu chính, xoay theo surface_polarity của biến thể
        if layout == "cta-closer":
            surface = "inverted"
        elif layout == "stat-callout":
            surface = "inverted" if prev_surface != "inverted" else "tinted"
        elif layout == "hero-hook":
            surface = "base"
        elif layout == "compare-pricing":
            surface = "swap" if prev_surface != "swap" else "tinted"
        elif layout == "split-checklist":
            surface = "tinted" if prev_surface != "tinted" else "swap"
        else:
            if prev_surface == "base":
                surface = "swap"
            elif prev_surface == "swap":
                surface = "tinted"
            else:
                surface = "base"
        surface = _rotate_surface_for_polarity(surface, polarity, prev_surface)

        # 3. Framing đa dạng cho ảnh tĩnh (xoay theo media_offset để cùng ảnh vẫn có góc nhìn khác)
        crop_cycle = ("focus-top", "focus-center", "contain")
        if media_offset == 0:
            if layout == "hero-hook":
                media_crop = "focus-top"
            elif layout == "browser-focus":
                media_crop = "focus-center"
            else:
                media_crop = "contain"
        else:
            media_crop = crop_cycle[(idx + media_offset) % len(crop_cycle)]

        plans.append(
            SceneLayoutPlan(
                layout=layout,
                surface=surface,
                stat_value=stat_val,
                stat_label=stat_lbl,
                compare_items=compare_pair if layout == "compare-pricing" else None,
                media_crop=media_crop,
                bg_pattern=bg_pattern,
                card_style=card_style,
                badge_tilt_sign=badge_tilt_sign,
                shadow_dir=shadow_dir,
                icon_offset=icon_offset,
            )
        )
        prev_layout = layout
        prev_surface = surface

    # Tránh cảnh cuối dùng `cta-closer` trùng layout với cảnh áp chót
    if len(plans) >= 2 and plans[-1].layout == plans[-2].layout:
        last = plans[-1]
        plans[-1] = SceneLayoutPlan(
            layout="cta-closer",
            surface="inverted",
            stat_value=last.stat_value,
            stat_label=last.stat_label,
            compare_items=last.compare_items,
            media_crop=last.media_crop,
            bg_pattern=last.bg_pattern,
            card_style=last.card_style,
            badge_tilt_sign=last.badge_tilt_sign,
            shadow_dir=last.shadow_dir,
            icon_offset=last.icon_offset,
        )
    del template
    return plans
