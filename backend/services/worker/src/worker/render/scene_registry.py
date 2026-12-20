"""Kho Scene Component dùng chung & Thuật toán chọn xoay vòng không hoàn lại 2 tầng.

Giải quyết triệt để vấn đề "render nhiều video bị giống nhau":
- 14 `template_id` độc lập chia theo 4 slot kể chuyện (`hook`, `showcase`, `proof`, `cta`)
  và 6 nhóm thị giác (`typo`, `ui`, `grid`, `chart`, `clip`, `cta`).
- Tầng 1 (trong cùng 1 video): xoay vòng không hoàn lại — cấm 2 cảnh liền kề trùng
  `template_id` hoặc trùng `visual_family`.
- Tầng 2 (xuyên nhiều video): đọc lịch sử 20 video gần nhất để né trùng tổ hợp layout,
  theme_mode (`brand-light`, `brand-dark`, `editorial-warm`, `neo-brutal`), texture và
  motion_profile.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from worker.render.design import contrast_text_for, normalize_hex


@dataclass(frozen=True)
class SceneTemplateSpec:
    template_id: str
    slot: str  # hook | showcase | proof | cta
    visual_family: str  # typo | ui | grid | chart | clip | cta
    default_duration_s: float
    needs_image: bool = False
    supports_bg_video: bool = False
    library_only: bool = False
    supports_window_video: bool = False


SCENE_CATALOG: dict[str, SceneTemplateSpec] = {
    # HOOK
    "text_punch": SceneTemplateSpec("text_punch", "hook", "typo", 2.8),
    "cursor_pill": SceneTemplateSpec("cursor_pill", "hook", "typo", 2.8),
    "split_reveal": SceneTemplateSpec(
        "split_reveal",
        "hook",
        "ui",
        3.2,
        needs_image=True,
        supports_window_video=True,
    ),
    "clip_hero_overlay": SceneTemplateSpec(
        "clip_hero_overlay",
        "hook",
        "clip",
        3.4,
        needs_image=True,
        supports_bg_video=True,
    ),
    # SHOWCASE
    "ui_showcase": SceneTemplateSpec(
        "ui_showcase",
        "showcase",
        "ui",
        3.6,
        needs_image=True,
        supports_window_video=True,
    ),
    "bento_grid": SceneTemplateSpec("bento_grid", "showcase", "grid", 3.8),
    "typing_box": SceneTemplateSpec("typing_box", "showcase", "typo", 3.6),
    "feature_steps": SceneTemplateSpec("feature_steps", "showcase", "grid", 3.8),
    "clip_demo_overlay": SceneTemplateSpec(
        "clip_demo_overlay",
        "showcase",
        "clip",
        3.6,
        needs_image=True,
        supports_bg_video=True,
    ),
    # PROOF / PRICING
    "bar_chart_pricing": SceneTemplateSpec("bar_chart_pricing", "proof", "chart", 3.8),
    "wave_metrics": SceneTemplateSpec("wave_metrics", "proof", "chart", 3.4),
    "stat_counter_cards": SceneTemplateSpec("stat_counter_cards", "proof", "grid", 3.4),
    # CTA
    "cta_pulse": SceneTemplateSpec("cta_pulse", "cta", "cta", 3.0),
    "minimal_domain_outro": SceneTemplateSpec("minimal_domain_outro", "cta", "cta", 3.0),
    "creative_bento": SceneTemplateSpec(
        "creative_bento", "showcase", "grid", 4, needs_image=True, library_only=True
    ),
    "creative_screen": SceneTemplateSpec(
        "creative_screen", "showcase", "ui", 3, needs_image=True, library_only=True
    ),
    "creative_cinema": SceneTemplateSpec(
        "creative_cinema", "hook", "ui", 4, needs_image=True, library_only=True
    ),
    "creative_compare": SceneTemplateSpec(
        "creative_compare", "proof", "ui", 4, needs_image=True, library_only=True
    ),
    "creative_editorial": SceneTemplateSpec(
        "creative_editorial", "showcase", "ui", 5, needs_image=True, library_only=True
    ),
    "creative_prompt": SceneTemplateSpec(
        "creative_prompt", "showcase", "typo", 4, needs_image=True, library_only=True
    ),
}

THEME_MODES: tuple[str, ...] = (
    "brand-light",
    "brand-dark",
    "editorial-warm",
    "neo-brutal",
)
TEXTURES: tuple[str, ...] = ("grid", "dots", "mesh", "clean")
MOTION_PROFILES: tuple[str, ...] = ("snappy", "smooth", "elastic")
STORY_ANGLES: tuple[str, ...] = (
    "product-launch",
    "pain-to-payoff",
    "feature-showcase",
    "pricing-proof",
)

FORMAT_SLOT_BLUEPRINTS: dict[str, tuple[str, ...]] = {
    "short": ("hook", "showcase", "proof", "cta"),
    "standard": ("hook", "showcase", "showcase", "proof", "cta"),
    "full": ("hook", "showcase", "showcase", "proof", "showcase", "cta"),
}


def _hex_to_rgba(hex_color: str, alpha: float) -> str:
    clean = normalize_hex(hex_color, "#16A85C")[1:]
    r = int(clean[0:2], 16)
    g = int(clean[2:4], 16)
    b = int(clean[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


def resolve_composer_theme(
    brand_accent: str | None,
    *,
    theme_mode: str = "brand-light",
    texture: str = "grid",
) -> dict[str, str]:
    """Sinh bộ CSS Variables đồng bộ từ màu thương hiệu `--accent-color` + biến thể chủ đề."""
    accent = normalize_hex(brand_accent or "#16A85C", "#16A85C")
    accent_ink = contrast_text_for(accent)
    mode = theme_mode if theme_mode in THEME_MODES else "brand-light"
    tex = texture if texture in TEXTURES else "grid"

    if mode == "brand-dark":
        return {
            "mode": mode,
            "texture": tex,
            "accent_color": accent,
            "accent_soft": _hex_to_rgba(accent, 0.22),
            "accent_ink": accent_ink,
            "bg": "#0b101b",
            "surface": "#151d2e",
            "ink": "#f8fafc",
            "muted": "#94a3b8",
            "line": "rgba(248, 250, 252, 0.14)",
            "radius": "22px",
            "border_w": "2px",
            "shadow": "0 24px 60px rgba(0, 0, 0, 0.45)",
        }
    if mode == "editorial-warm":
        return {
            "mode": mode,
            "texture": tex,
            "accent_color": accent,
            "accent_soft": _hex_to_rgba(accent, 0.14),
            "accent_ink": accent_ink,
            "bg": "#f7f1e6",
            "surface": "#fffdf8",
            "ink": "#1c1917",
            "muted": "#57534e",
            "line": "rgba(28, 25, 23, 0.14)",
            "radius": "14px",
            "border_w": "2px",
            "shadow": "0 18px 44px rgba(28, 25, 23, 0.10)",
        }
    if mode == "neo-brutal":
        return {
            "mode": mode,
            "texture": tex,
            "accent_color": accent,
            "accent_soft": _hex_to_rgba(accent, 0.18),
            "accent_ink": accent_ink,
            "bg": "#faf5ee",
            "surface": "#ffffff",
            "ink": "#111111",
            "muted": "#3f3f46",
            "line": "#111111",
            "radius": "10px",
            "border_w": "4px",
            "shadow": "12px 12px 0px #111111",
        }
    return {
        "mode": "brand-light",
        "texture": tex,
        "accent_color": accent,
        "accent_soft": _hex_to_rgba(accent, 0.14),
        "accent_ink": accent_ink,
        "bg": "#f4f6fa",
        "surface": "#ffffff",
        "ink": "#0f172a",
        "muted": "#475569",
        "line": "rgba(15, 23, 42, 0.11)",
        "radius": "24px",
        "border_w": "2px",
        "shadow": "0 20px 50px rgba(15, 23, 42, 0.10)",
    }


@dataclass(frozen=True)
class ComposerPlan:
    fingerprint: str
    scene_sequence: tuple[str, ...]
    theme_mode: str
    texture: str
    motion_profile: str
    story_angle: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "fingerprint": self.fingerprint,
            "template": "modular-composer",
            "scene_sequence": list(self.scene_sequence),
            "theme_mode": self.theme_mode,
            "texture": self.texture,
            "motion_profile": self.motion_profile,
            "story_angle": self.story_angle,
        }


def pick_non_repeating_scenes(
    *,
    format_length: str = "standard",
    variation_seed: int = 1,
    has_video_clip: bool = False,
    has_images: bool = True,
    recent_history: list[dict[str, Any]] | None = None,
) -> ComposerPlan:
    """Thuật toán xoay vòng không hoàn lại 2 tầng (trong 1 video + né lịch sử nhiều video)."""
    slots = FORMAT_SLOT_BLUEPRINTS.get(format_length, FORMAT_SLOT_BLUEPRINTS["standard"])
    hist = list(recent_history or [])

    used_modes = [str(h.get("theme_mode") or "") for h in hist[:3]]
    used_textures = [str(h.get("texture") or "") for h in hist[:3]]
    used_motions = [str(h.get("motion_profile") or "") for h in hist[:2]]
    used_angles = [str(h.get("story_angle") or "") for h in hist[:3]]
    recent_tpl_counts: dict[str, int] = {}
    for recency_idx, h in enumerate(hist[:8]):
        weight = max(1, 5 - recency_idx)
        seq = h.get("scene_sequence")
        if isinstance(seq, list):
            for tid in seq:
                key = str(tid)
                recent_tpl_counts[key] = recent_tpl_counts.get(key, 0) + weight

    seed = max(1, int(variation_seed))

    def _pick_axis(pool: tuple[str, ...], recent: list[str], offset: int) -> str:
        rotated = [pool[(seed - 1 + offset + i) % len(pool)] for i in range(len(pool))]
        for cand in rotated:
            if cand not in recent:
                return cand
        return rotated[0]

    theme_mode = _pick_axis(THEME_MODES, used_modes, 0)
    texture = _pick_axis(TEXTURES, used_textures, 1)
    motion_profile = _pick_axis(MOTION_PROFILES, used_motions, 2)
    story_angle = _pick_axis(STORY_ANGLES, used_angles, 3)

    picked: list[str] = []
    used_in_video: set[str] = set()
    prev_family = ""

    for slot_idx, slot in enumerate(slots):
        candidates = [
            spec
            for spec in SCENE_CATALOG.values()
            if spec.slot == slot
            and not spec.library_only
            and (has_video_clip or not spec.supports_bg_video)
            and (has_images or not spec.needs_image)
        ]
        if not candidates:
            candidates = [spec for spec in SCENE_CATALOG.values() if spec.slot == slot]

        # Không hoàn lại trong cùng video + né trùng visual_family với cảnh liền kề
        strict = [
            c
            for c in candidates
            if c.template_id not in used_in_video and c.visual_family != prev_family
        ]
        if not strict:
            strict = [c for c in candidates if c.template_id not in used_in_video]
        if not strict:
            strict = [c for c in candidates if c.visual_family != prev_family] or candidates

        # Xếp hạng theo điểm phạt lịch sử + độ xoay theo seed để đảm bảo đa dạng
        video_capable_count = sum(
            1
            for t in picked
            if SCENE_CATALOG[t].supports_bg_video or SCENE_CATALOG[t].supports_window_video
        )
        slot_has_video_option = any(c.supports_bg_video or c.supports_window_video for c in strict)
        need_video_slot = has_video_clip and slot_has_video_option and video_capable_count < 2

        def _rank(
            spec: SceneTemplateSpec,
            _sidx: int = slot_idx,
            _need_vid: bool = need_video_slot,
        ) -> tuple[int, int, int]:
            penalty = recent_tpl_counts.get(spec.template_id, 0)
            is_video_spec = spec.supports_bg_video or spec.supports_window_video
            video_priority = 0 if (_need_vid and is_video_spec) else (1 if _need_vid else 0)
            tie_break = int(
                hashlib.sha256(f"{seed}:{_sidx}:{spec.template_id}".encode()).hexdigest()[:8],
                16,
            )
            return (video_priority, penalty, tie_break)

        chosen = min(strict, key=_rank)
        picked.append(chosen.template_id)
        used_in_video.add(chosen.template_id)
        prev_family = chosen.visual_family

    fp_raw = json.dumps(
        {
            "seq": picked,
            "mode": theme_mode,
            "tex": texture,
            "motion": motion_profile,
            "angle": story_angle,
        },
        sort_keys=True,
    )
    fingerprint = hashlib.sha256(fp_raw.encode("utf-8")).hexdigest()[:16]
    return ComposerPlan(
        fingerprint=fingerprint,
        scene_sequence=tuple(picked),
        theme_mode=theme_mode,
        texture=texture,
        motion_profile=motion_profile,
        story_angle=story_angle,
    )


def extract_composer_history_from_jobs(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in jobs:
        if not isinstance(row, dict):
            continue
        manifest = row.get("result_manifest")
        if not isinstance(manifest, dict) or manifest.get("template") != "modular-composer":
            continue
        var = manifest.get("template_variation")
        if isinstance(var, dict) and var.get("fingerprint"):
            out.append(var)
    return out


def _history_path(store_dir: Path) -> Path:
    return store_dir / "_variation_history" / "modular_composer.json"


def load_local_composer_history(product_key: str, *, store_dir: Path) -> list[dict[str, Any]]:
    path = _history_path(store_dir)
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        items = raw.get(product_key) if isinstance(raw, dict) else []
        return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def record_local_composer_history(
    product_key: str,
    entry: dict[str, Any],
    *,
    store_dir: Path,
) -> None:
    path = _history_path(store_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, json.JSONDecodeError):
            data = {}
    cur = data.get(product_key)
    lst = [x for x in cur if isinstance(x, dict)] if isinstance(cur, list) else []
    lst.insert(0, entry)
    data[product_key] = lst[:20]
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
