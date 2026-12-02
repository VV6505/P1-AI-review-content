"""Slot-Based Pool, Color Rotation, Inner-Component DNA & Anti-Repetition History
cho 3 template Motion Graphics còn lại: `kinetic-promo`, `modular-saas`, và `swiss-lab`.

Mỗi lần render mới (đặc biệt ở chế độ Automation):
- Đổi đồng bộ **bảng màu** hài hòa theo từng template (lần 1 ưu tiên màu thương hiệu web nếu có,
  lần 2+ xoay sang các bảng màu curated có độ tương phản cao).
- Đổi **góc kể chuyện (`story_angle`)** và **thứ tự mô-đun giữa** theo Slot-Based Pool trong khi
  vẫn giữ nguyên cấu trúc Mở đầu -> Thân bài -> Kết CTA hợp lý.
- Đổi **họa tiết nền & thành phần bên trong**:
  - `kinetic-promo`: `mesh_mode`, `pill_style`, `accent_shape`, `flash_polarity`.
  - `modular-saas`: `grid_texture`, `intro_style`, `outro_style`, `card_radius`, `transition_pack`.
  - `swiss-lab`: `grid_style`, `hud_style`, `particle_shape`, `carousel_tilt`, `surface_cycle`.
- Lưu & đọc lịch sử từ Supabase `generation_jobs` (+ file JSON cục bộ fallback) để không lặp.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MOTION_VARIATION_TEMPLATES: tuple[str, ...] = (
    "kinetic-promo",
    "modular-saas",
    "swiss-lab",
)

# ---------------------------------------------------------------------------
# 1. Kinetic Promo — Archetypes & Color/Component Pools
# ---------------------------------------------------------------------------
KINETIC_COLOR_POOL: tuple[str, ...] = (
    "crimson-agency",
    "electric-violet",
    "emerald-pulse",
    "amber-flame",
    "cobalt-surge",
    "rose-kinetic",
)
KINETIC_ANGLES: tuple[str, ...] = (
    "brand-impact",
    "pain-relief",
    "feature-punch",
    "proof-boost",
)
KINETIC_MESH_MODES: tuple[str, ...] = (
    "liquid-blobs",
    "aurora-ribbons",
    "orbital-rings",
    "grid-pulse",
)
KINETIC_PILL_STYLES: tuple[str, ...] = ("rounded", "sharp-tag", "outline-glow")
KINETIC_ACCENT_SHAPES: tuple[str, ...] = ("cursor", "crosshair", "spark")

KINETIC_ARCHETYPES: tuple[dict[str, Any], ...] = (
    {
        "id": "agency-classic",
        "label": "Agency Classic",
        "color_preset": "crimson-agency",
        "story_angle": "brand-impact",
        "scene_order_mode": "classic",
        "visual_style": {
            "mesh_mode": "liquid-blobs",
            "pill_style": "rounded",
            "accent_shape": "cursor",
            "flash_polarity": "white-flash",
        },
    },
    {
        "id": "aurora-punch",
        "label": "Aurora Feature Punch",
        "color_preset": "electric-violet",
        "story_angle": "feature-punch",
        "scene_order_mode": "pillars-first",
        "visual_style": {
            "mesh_mode": "aurora-ribbons",
            "pill_style": "sharp-tag",
            "accent_shape": "crosshair",
            "flash_polarity": "tinted-flash",
        },
    },
    {
        "id": "orbital-proof",
        "label": "Orbital Proof Boost",
        "color_preset": "emerald-pulse",
        "story_angle": "proof-boost",
        "scene_order_mode": "proof-early",
        "visual_style": {
            "mesh_mode": "orbital-rings",
            "pill_style": "outline-glow",
            "accent_shape": "spark",
            "flash_polarity": "white-flash",
        },
    },
    {
        "id": "flame-relief",
        "label": "Flame Pain Relief",
        "color_preset": "amber-flame",
        "story_angle": "pain-relief",
        "scene_order_mode": "punch-reorder",
        "visual_style": {
            "mesh_mode": "grid-pulse",
            "pill_style": "sharp-tag",
            "accent_shape": "cursor",
            "flash_polarity": "tinted-flash",
        },
    },
    {
        "id": "cobalt-kinetic",
        "label": "Cobalt Surge",
        "color_preset": "cobalt-surge",
        "story_angle": "feature-punch",
        "scene_order_mode": "proof-early",
        "visual_style": {
            "mesh_mode": "aurora-ribbons",
            "pill_style": "outline-glow",
            "accent_shape": "crosshair",
            "flash_polarity": "white-flash",
        },
    },
    {
        "id": "rose-spotlight",
        "label": "Rose Spotlight",
        "color_preset": "rose-kinetic",
        "story_angle": "brand-impact",
        "scene_order_mode": "pillars-first",
        "visual_style": {
            "mesh_mode": "orbital-rings",
            "pill_style": "rounded",
            "accent_shape": "spark",
            "flash_polarity": "tinted-flash",
        },
    },
)

# ---------------------------------------------------------------------------
# 2. Modular SaaS — Archetypes & Color/Component Pools
# ---------------------------------------------------------------------------
MODULAR_COLOR_POOL: tuple[str, ...] = (
    "swiss-classic",
    "midnight-neon",
    "warm-editorial",
    "nordic-cobalt",
    "terracotta-studio",
    "minimal-mono",
)
MODULAR_ANGLES: tuple[str, ...] = (
    "launch",
    "pain-solution",
    "feature-deepdive",
    "proof-pricing",
)
MODULAR_TEXTURES: tuple[str, ...] = ("grid", "dots", "clean", "blueprint")
MODULAR_TUNNEL_VARIANTS: tuple[str, ...] = ("bauhaus-classic", "prism-vortex", "geo-kaleidoscope")
MODULAR_OUTROS: tuple[str, ...] = ("skyline", "logo-card")
MODULAR_CARD_RADII: tuple[str, ...] = ("bauhaus-sharp", "modern-soft", "pill-tech")
MODULAR_TRANSITION_PACKS: tuple[str, ...] = ("classic", "kinetic-slide", "iris-curtain")

MODULAR_ARCHETYPES: tuple[dict[str, Any], ...] = (
    {
        "id": "bauhaus-classic",
        "label": "Bauhaus Classic",
        "color_preset": "swiss-classic",
        "story_angle": "launch",
        "scene_order_mode": "classic",
        "visual_style": {
            "grid_texture": "grid",
            "intro_style": "tunnel",
            "tunnel_variant": "bauhaus-classic",
            "outro_style": "skyline",
            "card_radius": "bauhaus-sharp",
            "transition_pack": "classic",
        },
    },
    {
        "id": "midnight-mosaic",
        "label": "Midnight Vortex",
        "color_preset": "midnight-neon",
        "story_angle": "feature-deepdive",
        "scene_order_mode": "ai-first",
        "visual_style": {
            "grid_texture": "dots",
            "intro_style": "tunnel",
            "tunnel_variant": "prism-vortex",
            "outro_style": "logo-card",
            "card_radius": "modern-soft",
            "transition_pack": "iris-curtain",
        },
    },
    {
        "id": "editorial-stamp",
        "label": "Warm Kaleidoscope",
        "color_preset": "warm-editorial",
        "story_angle": "pain-solution",
        "scene_order_mode": "proof-lead",
        "visual_style": {
            "grid_texture": "blueprint",
            "intro_style": "tunnel",
            "tunnel_variant": "geo-kaleidoscope",
            "outro_style": "skyline",
            "card_radius": "pill-tech",
            "transition_pack": "kinetic-slide",
        },
    },
    {
        "id": "nordic-system",
        "label": "Nordic Cobalt Tunnel",
        "color_preset": "nordic-cobalt",
        "story_angle": "proof-pricing",
        "scene_order_mode": "compact-flow",
        "visual_style": {
            "grid_texture": "clean",
            "intro_style": "tunnel",
            "tunnel_variant": "prism-vortex",
            "outro_style": "logo-card",
            "card_radius": "modern-soft",
            "transition_pack": "classic",
        },
    },
    {
        "id": "terracotta-craft",
        "label": "Terracotta Prism",
        "color_preset": "terracotta-studio",
        "story_angle": "feature-deepdive",
        "scene_order_mode": "ai-first",
        "visual_style": {
            "grid_texture": "dots",
            "intro_style": "tunnel",
            "tunnel_variant": "geo-kaleidoscope",
            "outro_style": "skyline",
            "card_radius": "bauhaus-sharp",
            "transition_pack": "iris-curtain",
        },
    },
    {
        "id": "mono-precision",
        "label": "Minimal Mono Precision",
        "color_preset": "minimal-mono",
        "story_angle": "launch",
        "scene_order_mode": "proof-lead",
        "visual_style": {
            "grid_texture": "blueprint",
            "intro_style": "tunnel",
            "tunnel_variant": "bauhaus-classic",
            "outro_style": "logo-card",
            "card_radius": "pill-tech",
            "transition_pack": "kinetic-slide",
        },
    },
)

# ---------------------------------------------------------------------------
# 3. Swiss Motion Lab — Archetypes & Color/Component Pools
# ---------------------------------------------------------------------------
SWISS_COLOR_POOL: tuple[str, ...] = (
    "vermilion-carbon",
    "cobalt-paper",
    "emerald-noir",
    "amber-studio",
    "magenta-slate",
    "acid-graphite",
)
SWISS_ANGLES: tuple[str, ...] = (
    "product-showreel",
    "tech-deepdive",
    "problem-system",
    "launch-metrics",
)
SWISS_GRID_STYLES: tuple[str, ...] = (
    "plus-grid",
    "hairline-grid",
    "dot-matrix",
    "minimal-frame",
)
SWISS_HUD_STYLES: tuple[str, ...] = ("viewfinder", "editorial-bar", "minimal-cross")
SWISS_PARTICLE_SHAPES: tuple[str, ...] = ("sphere", "torus", "helix")
SWISS_SURFACE_CYCLES: tuple[str, ...] = (
    "dark-accent-paper",
    "dark-paper-accent",
    "paper-dark-accent",
)

SWISS_ARCHETYPES: tuple[dict[str, Any], ...] = (
    {
        "id": "vermilion-showreel",
        "label": "Vermilion Showreel",
        "color_preset": "vermilion-carbon",
        "story_angle": "product-showreel",
        "scene_order_mode": "classic",
        "visual_style": {
            "grid_style": "plus-grid",
            "hud_style": "viewfinder",
            "particle_shape": "sphere",
            "carousel_tilt": 1,
            "surface_cycle": "dark-accent-paper",
        },
    },
    {
        "id": "cobalt-architecture",
        "label": "Cobalt Architecture",
        "color_preset": "cobalt-paper",
        "story_angle": "tech-deepdive",
        "scene_order_mode": "carousel-early",
        "visual_style": {
            "grid_style": "hairline-grid",
            "hud_style": "editorial-bar",
            "particle_shape": "torus",
            "carousel_tilt": -1,
            "surface_cycle": "dark-paper-accent",
        },
    },
    {
        "id": "emerald-metrics",
        "label": "Emerald Metrics Lab",
        "color_preset": "emerald-noir",
        "story_angle": "launch-metrics",
        "scene_order_mode": "bento-lead",
        "visual_style": {
            "grid_style": "dot-matrix",
            "hud_style": "minimal-cross",
            "particle_shape": "helix",
            "carousel_tilt": 1,
            "surface_cycle": "paper-dark-accent",
        },
    },
    {
        "id": "amber-editorial",
        "label": "Amber Editorial Flow",
        "color_preset": "amber-studio",
        "story_angle": "problem-system",
        "scene_order_mode": "fluid-first",
        "visual_style": {
            "grid_style": "minimal-frame",
            "hud_style": "editorial-bar",
            "particle_shape": "torus",
            "carousel_tilt": -1,
            "surface_cycle": "dark-accent-paper",
        },
    },
    {
        "id": "magenta-pulse",
        "label": "Magenta Studio Pulse",
        "color_preset": "magenta-slate",
        "story_angle": "product-showreel",
        "scene_order_mode": "carousel-early",
        "visual_style": {
            "grid_style": "hairline-grid",
            "hud_style": "minimal-cross",
            "particle_shape": "helix",
            "carousel_tilt": 1,
            "surface_cycle": "dark-paper-accent",
        },
    },
    {
        "id": "acid-precision",
        "label": "Acid Graphite Lab",
        "color_preset": "acid-graphite",
        "story_angle": "tech-deepdive",
        "scene_order_mode": "bento-lead",
        "visual_style": {
            "grid_style": "dot-matrix",
            "hud_style": "viewfinder",
            "particle_shape": "sphere",
            "carousel_tilt": -1,
            "surface_cycle": "paper-dark-accent",
        },
    },
)

BRAND_PRESET_FOR_TEMPLATE: dict[str, str] = {
    "kinetic-promo": "brand-glow",
    "modular-saas": "brand-adaptive",
    "swiss-lab": "brand-lab",
}


@dataclass(frozen=True)
class MotionVariationPlan:
    fingerprint: str
    template: str
    archetype: str
    archetype_label: str
    color_preset: str
    story_angle: str
    scene_order_mode: str
    visual_style: dict[str, Any]
    avoided_history_count: int = 0

    def to_dict(self, *, scene_sequence: list[str] | None = None) -> dict[str, Any]:
        return {
            "fingerprint": self.fingerprint,
            "template": self.template,
            "archetype": self.archetype,
            "archetype_label": self.archetype_label,
            "color_preset": self.color_preset,
            "story_angle": self.story_angle,
            "scene_order_mode": self.scene_order_mode,
            "visual_style": dict(self.visual_style),
            "scene_sequence": list(scene_sequence) if scene_sequence is not None else [],
            "avoided_history_count": self.avoided_history_count,
        }


def compute_motion_fingerprint(
    *,
    template: str,
    archetype: str,
    color_preset: str,
    story_angle: str,
    scene_order_mode: str,
    visual_style: dict[str, Any],
) -> str:
    style_key = "|".join(f"{k}={visual_style[k]}" for k in sorted(visual_style))
    raw = "|".join([template, archetype, color_preset, story_angle, scene_order_mode, style_key])
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    return f"mv1:{template}:{archetype}:{color_preset}:{digest}"


def _normalize_motion_history_entry(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, str) and raw.strip():
        return {"fingerprint": raw.strip()}
    if not isinstance(raw, dict):
        return None
    fp = str(raw.get("fingerprint") or "").strip()
    archetype = str(raw.get("archetype") or "").strip()
    color_preset = str(
        raw.get("color_preset") or raw.get("palette_preset") or raw.get("theme_preset") or ""
    ).strip()
    story_angle = str(raw.get("story_angle") or "").strip()
    scene_order_mode = str(raw.get("scene_order_mode") or "").strip()
    raw_vs = raw.get("visual_style")
    vs: dict[str, Any] = dict(raw_vs) if isinstance(raw_vs, dict) else {}
    if not any([fp, archetype, color_preset, story_angle, vs]):
        return None
    return {
        "fingerprint": fp,
        "archetype": archetype,
        "color_preset": color_preset,
        "story_angle": story_angle,
        "scene_order_mode": scene_order_mode,
        "visual_style": vs,
    }


def extract_motion_history_from_jobs(
    jobs: list[dict[str, Any]],
    *,
    template: str,
) -> list[dict[str, Any]]:
    """Đọc lịch sử biến thể đã render của `(product, template)` từ `generation_jobs`."""
    history: list[dict[str, Any]] = []
    seen_fp: set[str] = set()
    for job in jobs:
        if not isinstance(job, dict):
            continue
        if str(job.get("status") or "").lower() not in {"completed", ""}:
            continue
        manifest = job.get("result_manifest")
        if not isinstance(manifest, dict):
            continue
        tpl = str(manifest.get("template") or job.get("render_profile") or "").strip()
        if tpl != template:
            continue
        var = manifest.get("template_variation")
        entry = _normalize_motion_history_entry(var) if isinstance(var, dict) else None
        if entry is None:
            # Tương thích ngược với các job cũ chưa lưu `template_variation`
            mod_opts = manifest.get("modular_options")
            if isinstance(mod_opts, dict):
                entry = _normalize_motion_history_entry(
                    {
                        "color_preset": mod_opts.get("palette_preset"),
                        "visual_style": {
                            "grid_texture": mod_opts.get("grid_texture"),
                            "intro_style": mod_opts.get("intro_style"),
                            "outro_style": mod_opts.get("outro_style"),
                        },
                    }
                )
            else:
                entry = _normalize_motion_history_entry(
                    {
                        "color_preset": (
                            manifest.get("theme_preset") or manifest.get("palette_preset") or ""
                        )
                    }
                )
        if entry is None:
            continue
        fp = str(entry.get("fingerprint") or "")
        if fp and fp in seen_fp:
            continue
        if fp:
            seen_fp.add(fp)
        history.append(entry)
    return history


def _history_store_path(store_dir: str | Path, template: str) -> Path:
    safe_tpl = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in template)
    return Path(store_dir) / f"_{safe_tpl}_variation_history.json"


def load_local_motion_history(
    product_key: str,
    *,
    template: str,
    store_dir: str | Path,
    limit: int = 20,
) -> list[dict[str, Any]]:
    path = _history_store_path(store_dir, template)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, dict):
        return []
    rows = data.get(product_key)
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for raw in rows[:limit]:
        norm = _normalize_motion_history_entry(raw)
        if norm is not None:
            out.append(norm)
    return out


def record_local_motion_history(
    product_key: str,
    entry: dict[str, Any],
    *,
    template: str,
    store_dir: str | Path,
    max_entries: int = 24,
) -> None:
    norm = _normalize_motion_history_entry(entry)
    if norm is None or not product_key:
        return
    path = _history_store_path(store_dir, template)
    data: dict[str, Any] = {}
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data = raw
        except (OSError, json.JSONDecodeError):
            data = {}
    prev = data.get(product_key)
    items: list[dict[str, Any]] = (
        [x for x in prev if isinstance(x, dict)] if isinstance(prev, list) else []
    )
    fp = str(norm.get("fingerprint") or "")
    filtered = [x for x in items if not fp or str(x.get("fingerprint") or "") != fp]
    data[product_key] = [norm, *filtered][:max_entries]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _build_motion_candidate_pool(
    template: str,
    *,
    has_brand_color: bool,
) -> list[MotionVariationPlan]:
    candidates: list[MotionVariationPlan] = []
    seen_fp: set[str] = set()

    def _add(
        *,
        arch_id: str,
        arch_label: str,
        color_preset: str,
        story_angle: str,
        scene_order_mode: str,
        visual_style: dict[str, Any],
    ) -> None:
        fp = compute_motion_fingerprint(
            template=template,
            archetype=arch_id,
            color_preset=color_preset,
            story_angle=story_angle,
            scene_order_mode=scene_order_mode,
            visual_style=visual_style,
        )
        if fp in seen_fp:
            return
        seen_fp.add(fp)
        candidates.append(
            MotionVariationPlan(
                fingerprint=fp,
                template=template,
                archetype=arch_id,
                archetype_label=arch_label,
                color_preset=color_preset,
                story_angle=story_angle,
                scene_order_mode=scene_order_mode,
                visual_style=dict(visual_style),
            )
        )

    brand_preset = BRAND_PRESET_FOR_TEMPLATE.get(template, "")

    if template == "kinetic-promo":
        base_archs = KINETIC_ARCHETYPES
        colors = KINETIC_COLOR_POOL
        angles = KINETIC_ANGLES
        for idx, arch in enumerate(base_archs):
            col = (
                brand_preset
                if (idx == 0 and has_brand_color and brand_preset)
                else str(arch["color_preset"])
            )
            _add(
                arch_id=str(arch["id"]),
                arch_label=str(arch["label"]),
                color_preset=col,
                story_angle=str(arch["story_angle"]),
                scene_order_mode=str(arch["scene_order_mode"]),
                visual_style=dict(arch["visual_style"]),
            )
        for r in range(1, 5):
            for idx, arch in enumerate(base_archs):
                vs = dict(arch["visual_style"])
                vs["mesh_mode"] = KINETIC_MESH_MODES[
                    (KINETIC_MESH_MODES.index(str(vs["mesh_mode"])) + r) % len(KINETIC_MESH_MODES)
                ]
                vs["pill_style"] = KINETIC_PILL_STYLES[
                    (KINETIC_PILL_STYLES.index(str(vs["pill_style"])) + r)
                    % len(KINETIC_PILL_STYLES)
                ]
                vs["accent_shape"] = KINETIC_ACCENT_SHAPES[
                    (KINETIC_ACCENT_SHAPES.index(str(vs["accent_shape"])) + r)
                    % len(KINETIC_ACCENT_SHAPES)
                ]
                vs["flash_polarity"] = (
                    "tinted-flash"
                    if (vs["flash_polarity"] == "white-flash") ^ (r % 2 == 0)
                    else "white-flash"
                )
                _add(
                    arch_id=f"{arch['id']}-r{r}",
                    arch_label=f"{arch['label']} Remix {r}",
                    color_preset=colors[(idx + r) % len(colors)],
                    story_angle=angles[(idx + r) % len(angles)],
                    scene_order_mode=str(
                        base_archs[(idx + r) % len(base_archs)]["scene_order_mode"]
                    ),
                    visual_style=vs,
                )
        return candidates

    if template == "modular-saas":
        base_archs = MODULAR_ARCHETYPES
        colors = MODULAR_COLOR_POOL
        angles = MODULAR_ANGLES
        for idx, arch in enumerate(base_archs):
            col = (
                brand_preset
                if (idx == 0 and has_brand_color and brand_preset)
                else str(arch["color_preset"])
            )
            _add(
                arch_id=str(arch["id"]),
                arch_label=str(arch["label"]),
                color_preset=col,
                story_angle=str(arch["story_angle"]),
                scene_order_mode=str(arch["scene_order_mode"]),
                visual_style=dict(arch["visual_style"]),
            )
        for r in range(1, 5):
            for idx, arch in enumerate(base_archs):
                vs = dict(arch["visual_style"])
                vs["grid_texture"] = MODULAR_TEXTURES[
                    (MODULAR_TEXTURES.index(str(vs["grid_texture"])) + r) % len(MODULAR_TEXTURES)
                ]
                vs["intro_style"] = "tunnel"
                vs["tunnel_variant"] = MODULAR_TUNNEL_VARIANTS[
                    (MODULAR_TUNNEL_VARIANTS.index(str(vs["tunnel_variant"])) + r)
                    % len(MODULAR_TUNNEL_VARIANTS)
                ]
                vs["outro_style"] = MODULAR_OUTROS[
                    (MODULAR_OUTROS.index(str(vs["outro_style"])) + r) % len(MODULAR_OUTROS)
                ]
                vs["card_radius"] = MODULAR_CARD_RADII[
                    (MODULAR_CARD_RADII.index(str(vs["card_radius"])) + r) % len(MODULAR_CARD_RADII)
                ]
                vs["transition_pack"] = MODULAR_TRANSITION_PACKS[
                    (MODULAR_TRANSITION_PACKS.index(str(vs["transition_pack"])) + r)
                    % len(MODULAR_TRANSITION_PACKS)
                ]
                _add(
                    arch_id=f"{arch['id']}-r{r}",
                    arch_label=f"{arch['label']} Remix {r}",
                    color_preset=colors[(idx + r) % len(colors)],
                    story_angle=angles[(idx + r) % len(angles)],
                    scene_order_mode=str(
                        base_archs[(idx + r) % len(base_archs)]["scene_order_mode"]
                    ),
                    visual_style=vs,
                )
        return candidates

    # swiss-lab
    base_archs = SWISS_ARCHETYPES
    colors = SWISS_COLOR_POOL
    angles = SWISS_ANGLES
    for idx, arch in enumerate(base_archs):
        col = (
            brand_preset
            if (idx == 0 and has_brand_color and brand_preset)
            else str(arch["color_preset"])
        )
        _add(
            arch_id=str(arch["id"]),
            arch_label=str(arch["label"]),
            color_preset=col,
            story_angle=str(arch["story_angle"]),
            scene_order_mode=str(arch["scene_order_mode"]),
            visual_style=dict(arch["visual_style"]),
        )
    for r in range(1, 5):
        for idx, arch in enumerate(base_archs):
            vs = dict(arch["visual_style"])
            vs["grid_style"] = SWISS_GRID_STYLES[
                (SWISS_GRID_STYLES.index(str(vs["grid_style"])) + r) % len(SWISS_GRID_STYLES)
            ]
            vs["hud_style"] = SWISS_HUD_STYLES[
                (SWISS_HUD_STYLES.index(str(vs["hud_style"])) + r) % len(SWISS_HUD_STYLES)
            ]
            vs["particle_shape"] = SWISS_PARTICLE_SHAPES[
                (SWISS_PARTICLE_SHAPES.index(str(vs["particle_shape"])) + r)
                % len(SWISS_PARTICLE_SHAPES)
            ]
            vs["carousel_tilt"] = (
                -int(vs["carousel_tilt"]) if r % 2 == 1 else int(vs["carousel_tilt"])
            )
            vs["surface_cycle"] = SWISS_SURFACE_CYCLES[
                (SWISS_SURFACE_CYCLES.index(str(vs["surface_cycle"])) + r)
                % len(SWISS_SURFACE_CYCLES)
            ]
            _add(
                arch_id=f"{arch['id']}-r{r}",
                arch_label=f"{arch['label']} Remix {r}",
                color_preset=colors[(idx + r) % len(colors)],
                story_angle=angles[(idx + r) % len(angles)],
                scene_order_mode=str(base_archs[(idx + r) % len(base_archs)]["scene_order_mode"]),
                visual_style=vs,
            )
    return candidates


def pick_motion_variation(
    *,
    template: str,
    variation_seed: int = 1,
    has_brand_color: bool = False,
    recent_history: list[dict[str, Any]] | None = None,
    exclude_fingerprints: list[str] | None = None,
) -> MotionVariationPlan:
    """Chọn tổ hợp màu + góc kể + cấu trúc + đồ họa nội bộ không lặp cho 3 template Motion."""
    tpl = template if template in MOTION_VARIATION_TEMPLATES else "kinetic-promo"
    seed = max(1, int(variation_seed or 1))
    candidates = _build_motion_candidate_pool(tpl, has_brand_color=has_brand_color)

    norm_history = [
        h
        for h in (_normalize_motion_history_entry(r) for r in (recent_history or []))
        if h is not None
    ]
    excluded_fps = {str(fp).strip() for fp in (exclude_fingerprints or []) if str(fp or "").strip()}
    history_fps = [str(item["fingerprint"]) for item in norm_history if item.get("fingerprint")]
    all_seen_fps = excluded_fps | set(history_fps)
    avoided_count = len(all_seen_fps)

    if not norm_history and not excluded_fps:
        return candidates[(seed - 1) % len(candidates)]

    latest = norm_history[0] if norm_history else {}
    raw_latest_vs = latest.get("visual_style")
    latest_vs: dict[str, Any] = dict(raw_latest_vs) if isinstance(raw_latest_vs, dict) else {}
    recent_colors = {
        str(h.get("color_preset") or "") for h in norm_history[:3] if h.get("color_preset")
    }
    recent_archs = {
        str(h.get("archetype") or "").split("-r")[0] for h in norm_history[:3] if h.get("archetype")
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

        if latest.get("color_preset") and cand.color_preset == latest.get("color_preset"):
            penalty += 160.0
        elif cand.color_preset in recent_colors:
            penalty += 55.0

        base_arch = cand.archetype.split("-r")[0]
        latest_arch = str(latest.get("archetype") or "").split("-r")[0]
        if latest_arch and base_arch == latest_arch:
            penalty += 120.0
        elif base_arch in recent_archs:
            penalty += 40.0

        if latest.get("story_angle") and cand.story_angle == latest.get("story_angle"):
            penalty += 55.0

        if latest.get("scene_order_mode") and cand.scene_order_mode == latest.get(
            "scene_order_mode"
        ):
            penalty += 45.0

        for k, v in cand.visual_style.items():
            if k in latest_vs and latest_vs[k] == v:
                penalty += 28.0

        if "-r" in cand.archetype:
            penalty += 4.0

        score = (penalty, offset)
        if best_score is None or score < best_score:
            best_score = score
            best_plan = cand

    return MotionVariationPlan(
        fingerprint=best_plan.fingerprint,
        template=best_plan.template,
        archetype=best_plan.archetype,
        archetype_label=best_plan.archetype_label,
        color_preset=best_plan.color_preset,
        story_angle=best_plan.story_angle,
        scene_order_mode=best_plan.scene_order_mode,
        visual_style=dict(best_plan.visual_style),
        avoided_history_count=avoided_count,
    )


# ---------------------------------------------------------------------------
# 4. Coherent Slot-Based Scene Reordering Helpers (giữ vững mạch Mở -> Thân -> Kết)
# ---------------------------------------------------------------------------
def _reorder_by_preferred_types(
    scenes: list[dict[str, Any]],
    preferred_order: tuple[str, ...],
) -> list[dict[str, Any]]:
    by_type: dict[str, list[dict[str, Any]]] = {}
    for sc in scenes:
        by_type.setdefault(str(sc.get("type") or ""), []).append(sc)
    out: list[dict[str, Any]] = []
    used_ids: set[int] = set()
    for stype in preferred_order:
        for sc in by_type.get(stype, []):
            if id(sc) not in used_ids:
                used_ids.add(id(sc))
                out.append(sc)
    for sc in scenes:
        if id(sc) not in used_ids:
            out.append(sc)
    return out


def apply_kinetic_variation_to_scenes(
    scenes: list[dict[str, Any]],
    plan: MotionVariationPlan,
) -> list[dict[str, Any]]:
    """Sắp lại các beat giữa theo `scene_order_mode` (giữ Hook đầu & CTA/Outro cuối)."""
    if len(scenes) <= 3 or plan.scene_order_mode == "classic":
        return list(scenes)
    orders: dict[str, tuple[str, ...]] = {
        "pillars-first": (
            "cursor_pill_headline",
            "blank_flash",
            "eye_pillars",
            "cursor_select_zoom",
            "trash_painpoints",
            "kinetic_pan_trio",
            "portfolio_flash",
            "kinetic_beats",
            "wave_metrics",
            "cta_move",
            "outro_cursor",
        ),
        "proof-early": (
            "cursor_pill_headline",
            "blank_flash",
            "trash_painpoints",
            "cursor_select_zoom",
            "wave_metrics",
            "portfolio_flash",
            "eye_pillars",
            "kinetic_pan_trio",
            "kinetic_beats",
            "cta_move",
            "outro_cursor",
        ),
        "punch-reorder": (
            "cursor_pill_headline",
            "blank_flash",
            "trash_painpoints",
            "cursor_select_zoom",
            "kinetic_beats",
            "kinetic_pan_trio",
            "eye_pillars",
            "portfolio_flash",
            "wave_metrics",
            "cta_move",
            "outro_cursor",
        ),
    }
    pref = orders.get(plan.scene_order_mode)
    return _reorder_by_preferred_types(scenes, pref) if pref else list(scenes)


def apply_modular_variation_to_scenes(
    scenes: list[dict[str, Any]],
    plan: MotionVariationPlan,
) -> list[dict[str, Any]]:
    """Hoán đổi hợp lý các mô-đun thân bài (giữ minimal_story, brand_intro, hero_modal & outro)."""
    if len(scenes) <= 4 or plan.scene_order_mode == "classic":
        return list(scenes)
    orders: dict[str, tuple[str, ...]] = {
        "ai-first": (
            "minimal_story",
            "brand_intro",
            "hero_modal",
            "ai_prompt_modal",
            "bento_showcase",
            "ai_tree_builder",
            "venn_chart_split",
            "bauhaus_trio",
            "one_click_ripple",
            "persona_roller",
            "skyline_outro",
        ),
        "proof-lead": (
            "minimal_story",
            "brand_intro",
            "hero_modal",
            "venn_chart_split",
            "bento_showcase",
            "persona_roller",
            "ai_prompt_modal",
            "ai_tree_builder",
            "bauhaus_trio",
            "one_click_ripple",
            "skyline_outro",
        ),
        "compact-flow": (
            "minimal_story",
            "brand_intro",
            "hero_modal",
            "bento_showcase",
            "bauhaus_trio",
            "ai_tree_builder",
            "ai_prompt_modal",
            "one_click_ripple",
            "venn_chart_split",
            "persona_roller",
            "skyline_outro",
        ),
    }
    pref = orders.get(plan.scene_order_mode)
    return _reorder_by_preferred_types(scenes, pref) if pref else list(scenes)


def apply_swiss_variation_to_scenes(
    scenes: list[dict[str, Any]],
    plan: MotionVariationPlan,
) -> list[dict[str, Any]]:
    """Hoán đổi hợp lý các phân cảnh giữa (giữ `init_radar` đầu, `editorial_outro` cuối)."""
    reordered = list(scenes)
    if len(reordered) > 3 and plan.scene_order_mode != "classic":
        orders: dict[str, tuple[str, ...]] = {
            "carousel-early": (
                "init_radar",
                "type_verbs",
                "form_geometry",
                "depth_carousel",
                "particle_system",
                "bento_interface",
                "rhythm_marquee",
                "fluid_metaball",
                "editorial_outro",
            ),
            "bento-lead": (
                "init_radar",
                "form_geometry",
                "type_verbs",
                "bento_interface",
                "particle_system",
                "depth_carousel",
                "fluid_metaball",
                "rhythm_marquee",
                "editorial_outro",
            ),
            "fluid-first": (
                "init_radar",
                "type_verbs",
                "bento_interface",
                "fluid_metaball",
                "depth_carousel",
                "form_geometry",
                "particle_system",
                "rhythm_marquee",
                "editorial_outro",
            ),
        }
        pref = orders.get(plan.scene_order_mode)
        if pref:
            reordered = _reorder_by_preferred_types(reordered, pref)
    return reordered
