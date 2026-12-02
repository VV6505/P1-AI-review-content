"""Slot-Based Pool, Visual DNA & Anti-Repetition History cho 3 template P1 Canvas:
`offset-shadow`, `offset-shadow-lite`, và `social-media`.

Giải quyết tình trạng các video tạo cùng 1 template bị lặp y hệt nhau:
- Giữ vững mạch kể chuyện theo vai trò cảnh (`hook`, `problem`, `demo`, `feature`, `pricing`,
  `proof`, `cta`), nhưng mỗi vai trò chọn bố cục từ Slot-Based Pool riêng (6 Archetype chuẩn +
  các vòng Remix tổ hợp).
- Kết hợp 4 Visual Background DNA (`dots-classic`, `blueprint-grid`, `diagonal-stripes`,
  `clean-framed`), 3 Card Geometry (`balanced`, `sharp`, `soft`), đảo hướng bóng lệch (`br`/`bl`),
  đảo cực màu theo cảnh (`base-first` / `swap-first` / `tinted-first`), 4 Motion Profile camera,
  xoay bộ icon/minh họa (`icon_offset`) và chuyển cảnh/phụ đề phù hợp từng template.
- Đọc lịch sử render gần nhất từ Supabase `generation_jobs` (+ file JSON cục bộ fallback +
  `exclude_fingerprints`) để mỗi lần xuất video mới tự né tổ hợp vừa dùng.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

P1_VARIATION_TEMPLATES: tuple[str, ...] = (
    "offset-shadow",
    "offset-shadow-lite",
    "social-media",
    "review-pro",
)

VALID_P1_BG_PATTERNS: tuple[str, ...] = (
    "dots-classic",
    "blueprint-grid",
    "diagonal-stripes",
    "clean-framed",
)

VALID_P1_CARD_STYLES: tuple[str, ...] = (
    "balanced",
    "sharp",
    "soft",
)

VALID_P1_SURFACE_POLARITIES: tuple[str, ...] = (
    "base-first",
    "swap-first",
    "tinted-first",
)

P1_MOTION_PROFILES: dict[str, tuple[str, str, str, str]] = {
    "classic-push": ("zoom_in", "pan_right", "zoom_out", "pan_left"),
    "reverse-pull": ("zoom_out", "pan_left", "zoom_in", "pan_right"),
    "cinematic-pan": ("pan_right", "zoom_in", "pan_left", "zoom_out"),
    "dynamic-zoom": ("zoom_in", "zoom_out", "pan_left", "pan_right"),
}
VALID_P1_MOTION_PROFILES: tuple[str, ...] = tuple(P1_MOTION_PROFILES.keys())

TEMPLATE_TRANSITION_POOLS: dict[str, tuple[str, ...]] = {
    "offset-shadow": ("slide", "wipeup", "fadewhite", "zoomin"),
    "offset-shadow-lite": ("wipeup", "smoothup", "slide", "fadewhite"),
    "social-media": ("smoothup", "wipeup", "zoomin", "fadewhite"),
    "review-pro": ("zoomin", "smoothup", "slide", "fadewhite"),
}

TEMPLATE_CAPTION_POOLS: dict[str, tuple[str, ...]] = {
    "offset-shadow": ("highlight-box", "karaoke-pop", "clean-minimal"),
    "offset-shadow-lite": ("highlight-box", "clean-minimal", "karaoke-pop"),
    "social-media": ("karaoke-pop", "highlight-box", "clean-minimal"),
    "review-pro": ("clean-minimal", "highlight-box", "karaoke-pop"),
}

# Bảng màu chuẩn thẩm mỹ & độ tương phản cao riêng cho từng template P1 Canvas.
# Index 0 khớp màu mặc định cổ điển; các lần Automation sau tự xoay vòng màu hài hòa.
TEMPLATE_COLOR_PALETTES: dict[str, tuple[dict[str, str], ...]] = {
    "offset-shadow": (
        {
            "id": "os-editorial-cream",
            "name": "Giấy Kem Editorial",
            "reason": "Nền kem ấm kinh điển làm nổi viền đen cứng và màu nhấn đỏ cam.",
            "bg_color": "#FAF3EC",
            "accent_color": "#E44332",
            "card_color": "#FFFFFF",
        },
        {
            "id": "os-cobalt-paper",
            "name": "Xanh Cobalt Giấy Sáng",
            "reason": "Tông xanh dương công nghệ sạch sẽ, sắc nét cho SaaS và app hiện đại.",
            "bg_color": "#EEF4FF",
            "accent_color": "#2563EB",
            "card_color": "#FFFFFF",
        },
        {
            "id": "os-mint-studio",
            "name": "Bạc Hà Studio",
            "reason": "Nền xanh bạc hà dịu mắt kết hợp nhấn ngọc bích giàu năng lượng.",
            "bg_color": "#ECFDF5",
            "accent_color": "#059669",
            "card_color": "#FFFFFF",
        },
        {
            "id": "os-neo-amber",
            "name": "Hổ Phách Neo-Pop",
            "reason": "Nền vàng kem ấm nổi bật kết hợp nhấn cam cháy thu hút 3 giây đầu.",
            "bg_color": "#FEF3C7",
            "accent_color": "#EA580C",
            "card_color": "#FFFFFF",
        },
        {
            "id": "os-lavender-ink",
            "name": "Oải Hương Hiện Đại",
            "reason": "Tông tím phấn nhẹ tạo cảm giác sáng tạo, nổi khối bóng cứng.",
            "bg_color": "#F3E8FF",
            "accent_color": "#7C3AED",
            "card_color": "#FFFFFF",
        },
        {
            "id": "os-rose-poster",
            "name": "Hồng San Hô Poster",
            "reason": "Nền hồng nhạt tạp chí phối điểm nhấn đỏ hồng tương phản mạnh.",
            "bg_color": "#FFF1F2",
            "accent_color": "#E11D48",
            "card_color": "#FFFFFF",
        },
    ),
    "offset-shadow-lite": (
        {
            "id": "ol-teal-gold",
            "name": "Xanh Cổ Vịt & Vàng",
            "reason": "Tông xanh ngọc đậm kinh điển làm bật thẻ trắng và điểm nhấn vàng rực.",
            "bg_color": "#0F766E",
            "accent_color": "#FACC15",
            "card_color": "#FFFFFF",
        },
        {
            "id": "ol-indigo-lime",
            "name": "Chàm Sâu & Xanh Chanh",
            "reason": "Nền chàm đậm hiện đại tương phản cao với điểm nhấn xanh neon sáng.",
            "bg_color": "#1E1B4B",
            "accent_color": "#A3E635",
            "card_color": "#FFFFFF",
        },
        {
            "id": "ol-crimson-cream",
            "name": "Đỏ Đô & Vàng Kem",
            "reason": "Tông đỏ rượu đậm tạo cảm giác cao cấp, nổi bật số đếm lớn.",
            "bg_color": "#7F1D1D",
            "accent_color": "#FDE047",
            "card_color": "#FFFFFF",
        },
        {
            "id": "ol-slate-cyan",
            "name": "Xám Đá & Xanh Cyan",
            "reason": "Nền tối công nghệ sạch gọn, làm sáng rõ ảnh giao diện sản phẩm.",
            "bg_color": "#0F172A",
            "accent_color": "#38BDF8",
            "card_color": "#FFFFFF",
        },
        {
            "id": "ol-forest-amber",
            "name": "Rừng Sâu & Cam Hổ Phách",
            "reason": "Xanh lá đậm vững chắc phối nhấn cam ấm cực ăn hình trên Reels.",
            "bg_color": "#14532D",
            "accent_color": "#FB923C",
            "card_color": "#FFFFFF",
        },
        {
            "id": "ol-plum-coral",
            "name": "Tím Mận & San Hô",
            "reason": "Nền tím trầm thời thượng giúp thẻ trắng và chữ nổi bật tức thì.",
            "bg_color": "#4C1D95",
            "accent_color": "#FB7185",
            "card_color": "#FFFFFF",
        },
    ),
    "social-media": (
        {
            "id": "sm-insta-rose",
            "name": "Story Hồng Instagram",
            "reason": "Tông giấy trắng sạch phối hồng đậm đặc trưng poster mạng xã hội.",
            "bg_color": "#FFF5F7",
            "accent_color": "#E1306C",
            "card_color": "#FFFFFF",
        },
        {
            "id": "sm-sunset-coral",
            "name": "Hoàng Hôn San Hô",
            "reason": "Nền đào ấm năng động phối cam đỏ tươi bắt mắt trên TikTok/Reels.",
            "bg_color": "#FFF7ED",
            "accent_color": "#F97316",
            "card_color": "#FFFFFF",
        },
        {
            "id": "sm-electric-indigo",
            "name": "Chàm Sáng Creator",
            "reason": "Nền trắng xanh hiện đại phối chàm nổi bật cho nội dung tech/AI.",
            "bg_color": "#EEF2FF",
            "accent_color": "#4F46E5",
            "card_color": "#FFFFFF",
        },
        {
            "id": "sm-emerald-fresh",
            "name": "Ngọc Tươi Lifestyle",
            "reason": "Tông sáng trong trẻo phối xanh lục tươi tạo cảm giác tin cậy.",
            "bg_color": "#ECFDF5",
            "accent_color": "#10B981",
            "card_color": "#FFFFFF",
        },
        {
            "id": "sm-lilac-pop",
            "name": "Tím Lilac Nổi Bật",
            "reason": "Phong cách creator trẻ trung với nền tím nhạt và sticker tím đậm.",
            "bg_color": "#FAF5FF",
            "accent_color": "#9333EA",
            "card_color": "#FFFFFF",
        },
        {
            "id": "sm-sky-editorial",
            "name": "Xanh Trời Editorial",
            "reason": "Nền xanh da trời dịu nhẹ kết hợp nhấn xanh dương đậm sắc nét.",
            "bg_color": "#F0F9FF",
            "accent_color": "#0284C7",
            "card_color": "#FFFFFF",
        },
    ),
    "review-pro": (
        {
            "id": "rp-emerald-glass",
            "name": "Kính Ngọc Keynote",
            "reason": "Nền kính tối xanh lục sâu với ánh sáng ngọc mint chuẩn demo SaaS.",
            "bg_color": "#07110D",
            "accent_color": "#8EE8BC",
            "card_color": "#15231D",
        },
        {
            "id": "rp-cobalt-midnight",
            "name": "Xanh Đêm Keynote",
            "reason": "Nền xanh đen sâu sang trọng phối xanh da trời sáng sắc nét.",
            "bg_color": "#070D19",
            "accent_color": "#60A5FA",
            "card_color": "#111C30",
        },
        {
            "id": "rp-violet-obsidian",
            "name": "Obsidian Tím Ánh Sáng",
            "reason": "Tông đen tím hiện đại làm nổi bật cửa sổ trình duyệt demo.",
            "bg_color": "#0C0817",
            "accent_color": "#C084FC",
            "card_color": "#1A132B",
        },
        {
            "id": "rp-amber-carbon",
            "name": "Carbon Vàng Hổ Phách",
            "reason": "Nền carbon ấm tinh tế kết hợp điểm nhấn vàng hổ phách cao cấp.",
            "bg_color": "#120E08",
            "accent_color": "#FBBF24",
            "card_color": "#211A10",
        },
        {
            "id": "rp-cyan-arctic",
            "name": "Bắc Cực Xanh Cyan",
            "reason": "Nền tối lạnh hiện đại với dải sáng cyan mượt cho sản phẩm AI/dev.",
            "bg_color": "#061318",
            "accent_color": "#22D3EE",
            "card_color": "#0F242C",
        },
        {
            "id": "rp-ivory-daylight",
            "name": "Keynote Sáng Tinh Gọn",
            "reason": "Phiên bản sáng kiểu Apple Keynote nền ngà sạch với điểm nhấn chàm.",
            "bg_color": "#F4F6FA",
            "accent_color": "#2563EB",
            "card_color": "#FFFFFF",
        },
    ),
}

# 6 Archetype chuẩn chỉnh: Archetype #0 giữ mặc định kinh điển (tương thích ngược seed=1).
P1_ARCHETYPES: tuple[dict[str, Any], ...] = (
    {
        "id": "editorial-classic",
        "label": "Editorial Classic",
        "bg_pattern": "dots-classic",
        "card_style": "balanced",
        "surface_polarity": "base-first",
        "motion_profile": "classic-push",
        "badge_tilt_sign": 1,
        "shadow_dir": "br",
        "icon_offset": 0,
        "media_offset": 0,
        "slot_pools": {
            "hook": ("hero-hook", "browser-focus", "stat-callout"),
            "problem": ("split-checklist", "compare-pricing", "hero-hook"),
            "demo": ("browser-focus", "split-checklist", "hero-hook"),
            "pricing": ("compare-pricing", "split-checklist", "stat-callout"),
            "stat": ("stat-callout", "compare-pricing", "split-checklist"),
            "feature": ("browser-focus", "split-checklist", "compare-pricing", "stat-callout"),
            "cta": ("cta-closer",),
        },
    },
    {
        "id": "blueprint-showcase",
        "label": "Blueprint Showcase",
        "bg_pattern": "blueprint-grid",
        "card_style": "sharp",
        "surface_polarity": "swap-first",
        "motion_profile": "cinematic-pan",
        "badge_tilt_sign": -1,
        "shadow_dir": "bl",
        "icon_offset": 1,
        "media_offset": 1,
        "slot_pools": {
            "hook": ("browser-focus", "hero-hook", "split-checklist"),
            "problem": ("compare-pricing", "split-checklist", "stat-callout"),
            "demo": ("split-checklist", "browser-focus", "hero-hook"),
            "pricing": ("compare-pricing", "stat-callout", "split-checklist"),
            "stat": ("stat-callout", "hero-hook", "compare-pricing"),
            "feature": ("split-checklist", "compare-pricing", "browser-focus", "stat-callout"),
            "cta": ("cta-closer",),
        },
    },
    {
        "id": "kinetic-stripe",
        "label": "Diagonal Poster",
        "bg_pattern": "diagonal-stripes",
        "card_style": "soft",
        "surface_polarity": "tinted-first",
        "motion_profile": "reverse-pull",
        "badge_tilt_sign": -1,
        "shadow_dir": "br",
        "icon_offset": 2,
        "media_offset": 2,
        "slot_pools": {
            "hook": ("split-checklist", "hero-hook", "browser-focus"),
            "problem": ("stat-callout", "compare-pricing", "split-checklist"),
            "demo": ("hero-hook", "browser-focus", "split-checklist"),
            "pricing": ("stat-callout", "compare-pricing", "split-checklist"),
            "stat": ("stat-callout", "split-checklist", "browser-focus"),
            "feature": ("compare-pricing", "browser-focus", "stat-callout", "split-checklist"),
            "cta": ("cta-closer",),
        },
    },
    {
        "id": "clean-metric",
        "label": "Clean Metric Lead",
        "bg_pattern": "clean-framed",
        "card_style": "sharp",
        "surface_polarity": "swap-first",
        "motion_profile": "dynamic-zoom",
        "badge_tilt_sign": 1,
        "shadow_dir": "bl",
        "icon_offset": 3,
        "media_offset": 1,
        "slot_pools": {
            "hook": ("stat-callout", "hero-hook", "browser-focus"),
            "problem": ("split-checklist", "hero-hook", "compare-pricing"),
            "demo": ("browser-focus", "hero-hook", "split-checklist"),
            "pricing": ("compare-pricing", "split-checklist", "stat-callout"),
            "stat": ("stat-callout", "compare-pricing", "browser-focus"),
            "feature": ("hero-hook", "stat-callout", "split-checklist", "browser-focus"),
            "cta": ("cta-closer",),
        },
    },
    {
        "id": "story-cards",
        "label": "Soft Story Cards",
        "bg_pattern": "blueprint-grid",
        "card_style": "soft",
        "surface_polarity": "tinted-first",
        "motion_profile": "classic-push",
        "badge_tilt_sign": 1,
        "shadow_dir": "br",
        "icon_offset": 4,
        "media_offset": 2,
        "slot_pools": {
            "hook": ("hero-hook", "split-checklist", "browser-focus"),
            "problem": ("compare-pricing", "stat-callout", "split-checklist"),
            "demo": ("split-checklist", "hero-hook", "browser-focus"),
            "pricing": ("compare-pricing", "stat-callout", "split-checklist"),
            "stat": ("stat-callout", "split-checklist", "compare-pricing"),
            "feature": ("stat-callout", "browser-focus", "split-checklist", "compare-pricing"),
            "cta": ("cta-closer",),
        },
    },
    {
        "id": "spotlight-contrast",
        "label": "Spotlight Contrast",
        "bg_pattern": "diagonal-stripes",
        "card_style": "sharp",
        "surface_polarity": "base-first",
        "motion_profile": "cinematic-pan",
        "badge_tilt_sign": -1,
        "shadow_dir": "bl",
        "icon_offset": 5,
        "media_offset": 3,
        "slot_pools": {
            "hook": ("browser-focus", "stat-callout", "hero-hook"),
            "problem": ("split-checklist", "compare-pricing", "browser-focus"),
            "demo": ("hero-hook", "split-checklist", "browser-focus"),
            "pricing": ("compare-pricing", "split-checklist", "stat-callout"),
            "stat": ("stat-callout", "browser-focus", "compare-pricing"),
            "feature": ("split-checklist", "hero-hook", "compare-pricing", "stat-callout"),
            "cta": ("cta-closer",),
        },
    },
)


@dataclass(frozen=True)
class P1VariationPlan:
    fingerprint: str
    template: str
    archetype: str
    archetype_label: str
    bg_pattern: str
    card_style: str
    surface_polarity: str
    motion_profile: str
    transition_hint: str
    caption_style_hint: str
    badge_tilt_sign: int
    shadow_dir: str
    icon_offset: int
    media_offset: int
    slot_pools: dict[str, tuple[str, ...]]
    palette_id: str = ""
    palette: dict[str, str] | None = None
    avoided_history_count: int = 0

    def motion_cycle(self) -> tuple[str, str, str, str]:
        return P1_MOTION_PROFILES.get(self.motion_profile, P1_MOTION_PROFILES["classic-push"])

    def to_dict(self, *, layout_sequence: list[str] | None = None) -> dict[str, Any]:
        return {
            "fingerprint": self.fingerprint,
            "template": self.template,
            "archetype": self.archetype,
            "archetype_label": self.archetype_label,
            "bg_pattern": self.bg_pattern,
            "card_style": self.card_style,
            "surface_polarity": self.surface_polarity,
            "motion_profile": self.motion_profile,
            "transition_hint": self.transition_hint,
            "caption_style_hint": self.caption_style_hint,
            "badge_tilt_sign": self.badge_tilt_sign,
            "shadow_dir": self.shadow_dir,
            "icon_offset": self.icon_offset,
            "media_offset": self.media_offset,
            "palette_id": self.palette_id,
            "palette": dict(self.palette) if isinstance(self.palette, dict) else None,
            "layout_sequence": list(layout_sequence) if layout_sequence is not None else [],
            "avoided_history_count": self.avoided_history_count,
        }


def compute_p1_fingerprint(
    *,
    template: str,
    archetype: str,
    bg_pattern: str,
    card_style: str,
    surface_polarity: str,
    motion_profile: str,
    transition_hint: str,
    shadow_dir: str,
    icon_offset: int,
) -> str:
    raw = "|".join(
        [
            template,
            archetype,
            bg_pattern,
            card_style,
            surface_polarity,
            motion_profile,
            transition_hint,
            shadow_dir,
            str(icon_offset),
        ]
    )
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    return f"p1-v2:{template}:{archetype}:{bg_pattern}:{digest}"


def _normalize_history_entry(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, str) and raw.strip():
        return {"fingerprint": raw.strip()}
    if not isinstance(raw, dict):
        return None
    fp = str(raw.get("fingerprint") or "").strip()
    archetype = str(raw.get("archetype") or "").strip()
    bg_pattern = str(raw.get("bg_pattern") or "").strip()
    card_style = str(raw.get("card_style") or "").strip()
    surface_polarity = str(raw.get("surface_polarity") or "").strip()
    motion_profile = str(raw.get("motion_profile") or "").strip()
    transition_hint = str(raw.get("transition_hint") or raw.get("transition") or "").strip()
    palette_id = str(raw.get("palette_id") or "").strip()
    raw_seq = raw.get("layout_sequence")
    layout_seq = (
        [str(s).strip() for s in raw_seq if str(s or "").strip()]
        if isinstance(raw_seq, list)
        else []
    )
    if not any([fp, archetype, bg_pattern, motion_profile, palette_id, layout_seq]):
        return None
    return {
        "fingerprint": fp,
        "archetype": archetype,
        "bg_pattern": bg_pattern,
        "card_style": card_style,
        "surface_polarity": surface_polarity,
        "motion_profile": motion_profile,
        "transition_hint": transition_hint,
        "palette_id": palette_id,
        "layout_sequence": layout_seq,
    }


def extract_p1_history_from_jobs(
    jobs: list[dict[str, Any]],
    *,
    template: str,
) -> list[dict[str, Any]]:
    """Đọc lịch sử biến thể đã render của cùng `(product, template)` từ `generation_jobs`."""
    history: list[dict[str, Any]] = []
    seen_fp: set[str] = set()
    for job in jobs:
        if not isinstance(job, dict):
            continue
        if str(job.get("job_type") or "video") != "video":
            continue
        manifest = job.get("result_manifest")
        manifest_dict = manifest if isinstance(manifest, dict) else {}
        inp = job.get("input_snapshot")
        inp_dict = inp if isinstance(inp, dict) else {}
        opts = inp_dict.get("options")
        opts_dict = opts if isinstance(opts, dict) else {}

        job_tpl = str(
            manifest_dict.get("template")
            or opts_dict.get("template")
            or job.get("render_profile")
            or ""
        ).strip()
        if job_tpl != template:
            continue

        var_raw = manifest_dict.get("template_variation")
        entry: dict[str, Any] = dict(var_raw) if isinstance(var_raw, dict) else {}

        # Hỗ trợ job cũ trước khi có `template_variation`: suy ngược để lần render mới tự né bản cũ
        if not entry.get("fingerprint"):
            sc_list = manifest_dict.get("scenes")
            seq = (
                [
                    str(s.get("layout") or "")
                    for s in sc_list
                    if isinstance(s, dict) and s.get("layout")
                ]
                if isinstance(sc_list, list)
                else []
            )
            tr = str(manifest_dict.get("transition") or TEMPLATE_TRANSITION_POOLS[template][0])
            entry.setdefault("archetype", "editorial-classic")
            entry.setdefault("bg_pattern", "dots-classic")
            entry.setdefault("card_style", "balanced")
            entry.setdefault("surface_polarity", "base-first")
            entry.setdefault("motion_profile", "classic-push")
            entry.setdefault("transition_hint", tr)
            if seq:
                entry.setdefault("layout_sequence", seq)
            entry["fingerprint"] = compute_p1_fingerprint(
                template=template,
                archetype=str(entry["archetype"]),
                bg_pattern=str(entry["bg_pattern"]),
                card_style=str(entry["card_style"]),
                surface_polarity=str(entry["surface_polarity"]),
                motion_profile=str(entry["motion_profile"]),
                transition_hint=str(entry["transition_hint"]),
                shadow_dir="br",
                icon_offset=0,
            )

        norm = _normalize_history_entry(entry)
        if norm is None:
            continue
        fp = norm.get("fingerprint") or ""
        if fp and fp in seen_fp:
            continue
        if fp:
            seen_fp.add(fp)
        history.append(norm)
    return history


def _local_history_path(template: str, store_dir: Path | str | None) -> Path | None:
    if not store_dir:
        return None
    safe = template.replace("-", "_")
    return Path(store_dir).resolve() / "_variation_history" / f"p1_{safe}.json"


def load_local_p1_history(
    product_key: str,
    *,
    template: str,
    store_dir: Path | str | None,
    limit: int = 24,
) -> list[dict[str, Any]]:
    path = _local_history_path(template, store_dir)
    if path is None or not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, dict):
        return []
    items = raw.get(product_key)
    if not isinstance(items, list):
        return []
    out: list[dict[str, Any]] = []
    for item in items[:limit]:
        norm = _normalize_history_entry(item)
        if norm is not None:
            out.append(norm)
    return out


def record_local_p1_history(
    product_key: str,
    entry: dict[str, Any],
    *,
    template: str,
    store_dir: Path | str | None,
    max_entries: int = 30,
) -> None:
    path = _local_history_path(template, store_dir)
    norm = _normalize_history_entry(entry)
    if path is None or norm is None:
        return
    data: dict[str, list[dict[str, Any]]] = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = {str(k): v for k, v in loaded.items() if isinstance(v, list)}
        except (OSError, json.JSONDecodeError):
            data = {}
    existing = data.get(product_key, [])
    fp = norm.get("fingerprint") or ""
    filtered = [
        item
        for item in existing
        if not (fp and isinstance(item, dict) and item.get("fingerprint") == fp)
    ]
    data[product_key] = [norm, *filtered][:max_entries]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _build_candidate_pool(template: str) -> list[P1VariationPlan]:
    tr_pool = TEMPLATE_TRANSITION_POOLS.get(template, ("slide", "wipeup", "fadewhite", "zoomin"))
    cap_pool = TEMPLATE_CAPTION_POOLS.get(
        template, ("highlight-box", "karaoke-pop", "clean-minimal")
    )
    pal_pool = TEMPLATE_COLOR_PALETTES.get(template, TEMPLATE_COLOR_PALETTES["offset-shadow"])
    candidates: list[P1VariationPlan] = []
    seen_fp: set[str] = set()

    def _add(
        *,
        arch_id: str,
        arch_label: str,
        bg_pattern: str,
        card_style: str,
        surface_polarity: str,
        motion_profile: str,
        transition_hint: str,
        caption_style_hint: str,
        badge_tilt_sign: int,
        shadow_dir: str,
        icon_offset: int,
        media_offset: int,
        slot_pools: dict[str, tuple[str, ...]],
        palette_entry: dict[str, str],
    ) -> None:
        fp = compute_p1_fingerprint(
            template=template,
            archetype=arch_id,
            bg_pattern=bg_pattern,
            card_style=card_style,
            surface_polarity=surface_polarity,
            motion_profile=motion_profile,
            transition_hint=transition_hint,
            shadow_dir=shadow_dir,
            icon_offset=icon_offset,
        )
        if fp in seen_fp:
            return
        seen_fp.add(fp)
        candidates.append(
            P1VariationPlan(
                fingerprint=fp,
                template=template,
                archetype=arch_id,
                archetype_label=arch_label,
                bg_pattern=bg_pattern,
                card_style=card_style,
                surface_polarity=surface_polarity,
                motion_profile=motion_profile,
                transition_hint=transition_hint,
                caption_style_hint=caption_style_hint,
                badge_tilt_sign=badge_tilt_sign,
                shadow_dir=shadow_dir,
                icon_offset=icon_offset,
                media_offset=media_offset,
                slot_pools=slot_pools,
                palette_id=str(palette_entry.get("id") or ""),
                palette=dict(palette_entry),
            )
        )

    # Tầng 1: 6 Archetype chuẩn chỉnh nhất (mỗi Archetype gắn 1 bảng màu riêng hài hòa)
    for idx, arch in enumerate(P1_ARCHETYPES):
        _add(
            arch_id=str(arch["id"]),
            arch_label=str(arch["label"]),
            bg_pattern=str(arch["bg_pattern"]),
            card_style=str(arch["card_style"]),
            surface_polarity=str(arch["surface_polarity"]),
            motion_profile=str(arch["motion_profile"]),
            transition_hint=tr_pool[idx % len(tr_pool)],
            caption_style_hint=cap_pool[idx % len(cap_pool)],
            badge_tilt_sign=int(arch["badge_tilt_sign"]),
            shadow_dir=str(arch["shadow_dir"]),
            icon_offset=int(arch["icon_offset"]),
            media_offset=int(arch["media_offset"]),
            slot_pools={
                k: tuple(v)
                for k, v in dict(arch["slots" if "slots" in arch else "slot_pools"]).items()
            },
            palette_entry=pal_pool[idx % len(pal_pool)],
        )

    # Tầng 2: Remix đa chiều cho render thứ 7..36 (xoay nền, card, polarity, motion, màu, slot pool)
    for round_idx in range(1, 5):
        for arch_idx, arch in enumerate(P1_ARCHETYPES):
            base_pools = dict(arch["slot_pools"])
            rotated_pools: dict[str, tuple[str, ...]] = {}
            for role, pool in base_pools.items():
                items = tuple(pool)
                if len(items) <= 1:
                    rotated_pools[role] = items
                else:
                    shift = round_idx % len(items)
                    rotated_pools[role] = items[shift:] + items[:shift]

            bg_pat = VALID_P1_BG_PATTERNS[
                (VALID_P1_BG_PATTERNS.index(str(arch["bg_pattern"])) + round_idx)
                % len(VALID_P1_BG_PATTERNS)
            ]
            c_style = VALID_P1_CARD_STYLES[
                (VALID_P1_CARD_STYLES.index(str(arch["card_style"])) + round_idx)
                % len(VALID_P1_CARD_STYLES)
            ]
            pol = VALID_P1_SURFACE_POLARITIES[
                (VALID_P1_SURFACE_POLARITIES.index(str(arch["surface_polarity"])) + round_idx)
                % len(VALID_P1_SURFACE_POLARITIES)
            ]
            mot = VALID_P1_MOTION_PROFILES[
                (VALID_P1_MOTION_PROFILES.index(str(arch["motion_profile"])) + round_idx)
                % len(VALID_P1_MOTION_PROFILES)
            ]
            sh_dir = "bl" if (str(arch["shadow_dir"]) == "br") ^ (round_idx % 2 == 0) else "br"
            tilt = (
                -int(arch["badge_tilt_sign"])
                if round_idx % 2 == 1
                else int(arch["badge_tilt_sign"])
            )
            _add(
                arch_id=f"{arch['id']}-r{round_idx}",
                arch_label=f"{arch['label']} Remix {round_idx}",
                bg_pattern=bg_pat,
                card_style=c_style,
                surface_polarity=pol,
                motion_profile=mot,
                transition_hint=tr_pool[(arch_idx + round_idx) % len(tr_pool)],
                caption_style_hint=cap_pool[(arch_idx + round_idx) % len(cap_pool)],
                badge_tilt_sign=tilt,
                shadow_dir=sh_dir,
                icon_offset=(int(arch["icon_offset"]) + round_idx * 2) % 6,
                media_offset=(int(arch["media_offset"]) + round_idx) % 4,
                slot_pools=rotated_pools,
                palette_entry=pal_pool[(arch_idx + round_idx) % len(pal_pool)],
            )

    return candidates


def pick_p1_variation(
    *,
    template: str,
    variation_seed: int = 1,
    recent_history: list[dict[str, Any]] | None = None,
    exclude_fingerprints: list[str] | None = None,
) -> P1VariationPlan:
    """Chọn tổ hợp Slot-Pool + Visual DNA cho 3 template P1 canvas."""
    tpl = template if template in P1_VARIATION_TEMPLATES else "offset-shadow"
    seed = max(1, int(variation_seed or 1))
    candidates = _build_candidate_pool(tpl)

    norm_history = [
        h for h in (_normalize_history_entry(r) for r in (recent_history or [])) if h is not None
    ]
    excluded_fps = {str(fp).strip() for fp in (exclude_fingerprints or []) if str(fp or "").strip()}
    history_fps = [str(item["fingerprint"]) for item in norm_history if item.get("fingerprint")]
    all_seen_fps = excluded_fps | set(history_fps)
    avoided_count = len(all_seen_fps)

    if not norm_history and not excluded_fps:
        return candidates[(seed - 1) % len(candidates)]

    latest = norm_history[0] if norm_history else {}
    recent_archetypes = {
        str(h.get("archetype") or "").split("-r")[0] for h in norm_history[:3] if h.get("archetype")
    }
    recent_patterns = {
        str(h.get("bg_pattern") or "") for h in norm_history[:2] if h.get("bg_pattern")
    }

    best_plan = candidates[0]
    best_score: tuple[float, int] | None = None
    n = len(candidates)
    start_idx = (seed - 1) % n

    for offset in range(n):
        idx = (start_idx + offset) % n
        cand = candidates[idx]
        penalty = 0.0

        if cand.fingerprint in all_seen_fps:
            recency_rank = (
                history_fps.index(cand.fingerprint) if cand.fingerprint in history_fps else 0
            )
            penalty += 1000.0 + max(0.0, 100.0 - recency_rank * 4.0)

        base_arch = cand.archetype.split("-r")[0]
        latest_arch = str(latest.get("archetype") or "").split("-r")[0]
        if latest_arch and base_arch == latest_arch:
            penalty += 130.0
        elif base_arch in recent_archetypes:
            penalty += 45.0

        if latest.get("bg_pattern") and cand.bg_pattern == latest.get("bg_pattern"):
            penalty += 90.0
        elif cand.bg_pattern in recent_patterns:
            penalty += 30.0

        if latest.get("card_style") and cand.card_style == latest.get("card_style"):
            penalty += 45.0

        if latest.get("surface_polarity") and cand.surface_polarity == latest.get(
            "surface_polarity"
        ):
            penalty += 40.0

        if latest.get("motion_profile") and cand.motion_profile == latest.get("motion_profile"):
            penalty += 40.0

        if latest.get("transition_hint") and cand.transition_hint == latest.get("transition_hint"):
            penalty += 25.0

        if latest.get("palette_id") and cand.palette_id == latest.get("palette_id"):
            penalty += 95.0

        if "-r" in cand.archetype:
            penalty += 4.0

        score = (penalty, offset)
        if best_score is None or score < best_score:
            best_score = score
            best_plan = cand

    return P1VariationPlan(
        fingerprint=best_plan.fingerprint,
        template=best_plan.template,
        archetype=best_plan.archetype,
        archetype_label=best_plan.archetype_label,
        bg_pattern=best_plan.bg_pattern,
        card_style=best_plan.card_style,
        surface_polarity=best_plan.surface_polarity,
        motion_profile=best_plan.motion_profile,
        transition_hint=best_plan.transition_hint,
        caption_style_hint=best_plan.caption_style_hint,
        badge_tilt_sign=best_plan.badge_tilt_sign,
        shadow_dir=best_plan.shadow_dir,
        icon_offset=best_plan.icon_offset,
        media_offset=best_plan.media_offset,
        slot_pools=best_plan.slot_pools,
        palette_id=best_plan.palette_id,
        palette=dict(best_plan.palette) if isinstance(best_plan.palette, dict) else None,
        avoided_history_count=avoided_count,
    )


def choose_p1_design_palette(
    *,
    template: str,
    plan: P1VariationPlan,
    existing_palettes: list[dict[str, Any]],
    has_history: bool,
    current_recommended_id: str,
) -> tuple[list[dict[str, Any]], str]:
    """Gộp bảng màu curated theo template và xoay màu hài hòa trên các lần Automation nối tiếp."""
    from worker.render.design import contrast_text_for

    merged: list[dict[str, Any]] = [dict(p) for p in existing_palettes if isinstance(p, dict)]
    seen_ids = {str(p.get("id") or "") for p in merged}
    curated = TEMPLATE_COLOR_PALETTES.get(template, TEMPLATE_COLOR_PALETTES["offset-shadow"])
    for item in curated:
        pid = str(item.get("id") or "")
        if pid and pid not in seen_ids:
            seen_ids.add(pid)
            merged.append(
                {
                    **item,
                    "text_color": contrast_text_for(str(item.get("bg_color") or "#FFFFFF")),
                }
            )

    # Lần đầu (chưa có lịch sử): giữ màu nhận diện thương hiệu nếu không phải review-pro;
    # từ lần 2 trở đi: đổi sang bảng màu curated của biến thể mới để mỗi video có sắc thái riêng.
    if has_history and plan.palette_id and plan.palette_id in seen_ids:
        return merged, plan.palette_id
    if template == "review-pro" and plan.palette_id and plan.palette_id in seen_ids:
        return merged, plan.palette_id
    return merged, current_recommended_id or plan.palette_id
