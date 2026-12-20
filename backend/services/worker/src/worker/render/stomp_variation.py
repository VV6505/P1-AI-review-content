"""Slot-Based Pool & Anti-Repetition History cho template `stomp-typo`.

Giải quyết tình trạng các video Stomp Typo cùng template bị lặp hoàn toàn nhau:
- Giữ vững mạch kể chuyện theo Slot (Hook 1-3 -> Contrast -> Feature Punch -> Demo -> Extra ->
  Brand Climax -> Offer -> Outro), nhưng mỗi Slot có nhiều component motion thay thế nhau
  (11 loại cảnh thay vì 6 loại cố định).
- Kết hợp Visual Style DNA (`clean-flat`, `editorial-grid`, `street-halftone`, `kinetic-stripe`),
  3 khuôn nhịp trống (`classic-stomp`, `syncopated-clap`, `double-kick`), 3 kiểu đóng kết
  (`flash`, `split-reveal`, `frame-stamp`) và đảo cực màu (`light-first` / `dark-first` /
  `accent-first`).
- Chấm điểm & loại trừ theo lịch sử render gần nhất (từ Supabase `generation_jobs` +
  `exclude_fingerprints` từ FE + file cache cục bộ fallback) để mỗi lần tạo video mới chọn
  tổ hợp hoàn toàn khác, không trùng fingerprint hoặc archetype vừa xuất.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

VALID_STOMP_SCENE_TYPES: frozenset[str] = frozenset(
    {
        # 6 cảnh Stomp cổ điển
        "curtain_word",
        "slash_swap",
        "micro_echo_word",
        "echo_stack",
        "media_stomp",
        "black_flash_lockup",
        # 5 cảnh Slot-Pool mới giàu biến thiên bố cục & chuyển động
        "split_clap",
        "ticker_slam",
        "grid_flash",
        "zoom_punch",
        "frame_split_media",
        # Cảnh cắt lát video thao tác sản phẩm (opt-in khi bật include_product_demo)
        "video_stomp",
    }
)

VALID_STOMP_VISUAL_STYLES: tuple[str, ...] = (
    "clean-flat",
    "editorial-grid",
    "street-halftone",
    "kinetic-stripe",
)

VALID_STOMP_GROOVE_PATTERNS: tuple[str, ...] = (
    "classic-stomp",
    "syncopated-clap",
    "double-kick",
)

VALID_STOMP_LOCKUP_VARIANTS: tuple[str, ...] = (
    "flash",
    "split-reveal",
    "frame-stamp",
)

VALID_STOMP_POLARITIES: tuple[str, ...] = (
    "light-first",
    "dark-first",
    "accent-first",
)

STOMP_PALETTE_ORDER: tuple[str, ...] = (
    "cyber-mint",
    "crimson-pop",
    "electric-lime",
    "cobalt-orange",
    "brand-stomp",
)

_POLARITY_CYCLES: dict[str, tuple[str, str, str]] = {
    "light-first": ("light", "dark", "accent"),
    "dark-first": ("dark", "accent", "light"),
    "accent-first": ("accent", "light", "dark"),
}

# Slot-Based Pool: mỗi vai trò kể chuyện có pool component riêng thay vì xáo ngẫu nhiên mất mạch.
STOMP_SLOT_POOLS: dict[str, tuple[str, ...]] = {
    "hook_1": ("curtain_word", "zoom_punch", "ticker_slam", "grid_flash", "split_clap"),
    "hook_2": ("curtain_word", "grid_flash", "zoom_punch", "ticker_slam", "split_clap"),
    "hook_3": ("curtain_word", "split_clap", "zoom_punch", "grid_flash", "ticker_slam"),
    "contrast": ("slash_swap", "split_clap"),
    "feature_punch": ("micro_echo_word", "ticker_slam", "grid_flash", "zoom_punch", "split_clap"),
    "demo_1": ("media_stomp", "frame_split_media"),
    "extra_1": ("curtain_word", "grid_flash", "zoom_punch", "ticker_slam", "split_clap"),
    "extra_2": ("curtain_word", "zoom_punch", "ticker_slam", "grid_flash", "split_clap"),
    "demo_2": ("frame_split_media", "media_stomp"),
    "brand_climax": ("echo_stack", "grid_flash", "ticker_slam"),
    "offer_contrast": ("slash_swap", "split_clap"),
    "brand_echo_2": ("micro_echo_word", "zoom_punch", "ticker_slam"),
    "outro_lockup": ("black_flash_lockup",),
}

# 6 Archetype chuẩn chỉnh tạo khác biệt tức thì từ lần render 1 -> 6.
# Archetype #0 (`classic-stomp`) giữ nguyên cấu trúc kinh điển để tương thích ngược seed=1.
STOMP_ARCHETYPES: tuple[dict[str, Any], ...] = (
    {
        "id": "classic-stomp",
        "label": "Classic Stomp",
        "visual_style": "clean-flat",
        "groove_pattern": "classic-stomp",
        "lockup_variant": "flash",
        "color_polarity": "light-first",
        "mirror": False,
        "wipe_dirs": ("down", "down", "up", "left", "right"),
        "media_frame_style": "classic",
        "slots": {
            "hook_1": "curtain_word",
            "hook_2": "curtain_word",
            "hook_3": "curtain_word",
            "contrast": "slash_swap",
            "feature_punch": "micro_echo_word",
            "demo_1": "media_stomp",
            "extra_1": "curtain_word",
            "extra_2": "curtain_word",
            "demo_2": "media_stomp",
            "brand_climax": "echo_stack",
            "offer_contrast": "slash_swap",
            "brand_echo_2": "micro_echo_word",
            "outro_lockup": "black_flash_lockup",
        },
    },
    {
        "id": "grid-slam",
        "label": "Grid Slam",
        "visual_style": "editorial-grid",
        "groove_pattern": "syncopated-clap",
        "lockup_variant": "split-reveal",
        "color_polarity": "dark-first",
        "mirror": False,
        "wipe_dirs": ("left", "up", "right", "down", "left"),
        "media_frame_style": "brutalist",
        "slots": {
            "hook_1": "zoom_punch",
            "hook_2": "grid_flash",
            "hook_3": "split_clap",
            "contrast": "slash_swap",
            "feature_punch": "ticker_slam",
            "demo_1": "media_stomp",
            "extra_1": "grid_flash",
            "extra_2": "zoom_punch",
            "demo_2": "frame_split_media",
            "brand_climax": "echo_stack",
            "offer_contrast": "split_clap",
            "brand_echo_2": "zoom_punch",
            "outro_lockup": "black_flash_lockup",
        },
    },
    {
        "id": "street-pulse",
        "label": "Street Pulse",
        "visual_style": "street-halftone",
        "groove_pattern": "double-kick",
        "lockup_variant": "frame-stamp",
        "color_polarity": "accent-first",
        "mirror": True,
        "wipe_dirs": ("right", "left", "down", "up", "right"),
        "media_frame_style": "tilt",
        "slots": {
            "hook_1": "ticker_slam",
            "hook_2": "zoom_punch",
            "hook_3": "curtain_word",
            "contrast": "split_clap",
            "feature_punch": "micro_echo_word",
            "demo_1": "frame_split_media",
            "extra_1": "zoom_punch",
            "extra_2": "ticker_slam",
            "demo_2": "media_stomp",
            "brand_climax": "grid_flash",
            "offer_contrast": "slash_swap",
            "brand_echo_2": "ticker_slam",
            "outro_lockup": "black_flash_lockup",
        },
    },
    {
        "id": "kinetic-clash",
        "label": "Kinetic Clash",
        "visual_style": "kinetic-stripe",
        "groove_pattern": "syncopated-clap",
        "lockup_variant": "split-reveal",
        "color_polarity": "dark-first",
        "mirror": True,
        "wipe_dirs": ("up", "right", "left", "down", "up"),
        "media_frame_style": "brutalist",
        "slots": {
            "hook_1": "grid_flash",
            "hook_2": "curtain_word",
            "hook_3": "zoom_punch",
            "contrast": "slash_swap",
            "feature_punch": "split_clap",
            "demo_1": "frame_split_media",
            "extra_1": "ticker_slam",
            "extra_2": "grid_flash",
            "demo_2": "media_stomp",
            "brand_climax": "echo_stack",
            "offer_contrast": "split_clap",
            "brand_echo_2": "micro_echo_word",
            "outro_lockup": "black_flash_lockup",
        },
    },
    {
        "id": "brutalist-cut",
        "label": "Brutalist Cut",
        "visual_style": "street-halftone",
        "groove_pattern": "classic-stomp",
        "lockup_variant": "flash",
        "color_polarity": "light-first",
        "mirror": True,
        "wipe_dirs": ("left", "down", "right", "up", "left"),
        "media_frame_style": "tilt",
        "slots": {
            "hook_1": "split_clap",
            "hook_2": "ticker_slam",
            "hook_3": "grid_flash",
            "contrast": "slash_swap",
            "feature_punch": "zoom_punch",
            "demo_1": "media_stomp",
            "extra_1": "split_clap",
            "extra_2": "curtain_word",
            "demo_2": "frame_split_media",
            "brand_climax": "ticker_slam",
            "offer_contrast": "slash_swap",
            "brand_echo_2": "zoom_punch",
            "outro_lockup": "black_flash_lockup",
        },
    },
    {
        "id": "swiss-flash",
        "label": "Swiss Flash",
        "visual_style": "editorial-grid",
        "groove_pattern": "double-kick",
        "lockup_variant": "frame-stamp",
        "color_polarity": "accent-first",
        "mirror": False,
        "wipe_dirs": ("right", "up", "left", "down", "right"),
        "media_frame_style": "classic",
        "slots": {
            "hook_1": "curtain_word",
            "hook_2": "zoom_punch",
            "hook_3": "ticker_slam",
            "contrast": "split_clap",
            "feature_punch": "grid_flash",
            "demo_1": "frame_split_media",
            "extra_1": "curtain_word",
            "extra_2": "split_clap",
            "demo_2": "media_stomp",
            "brand_climax": "echo_stack",
            "offer_contrast": "slash_swap",
            "brand_echo_2": "micro_echo_word",
            "outro_lockup": "black_flash_lockup",
        },
    },
)

FORMAT_SLOT_ORDER: dict[str, tuple[str, ...]] = {
    "teaser": (
        "hook_1",
        "hook_2",
        "hook_3",
        "contrast",
        "feature_punch",
        "brand_climax",
        "outro_lockup",
    ),
    "ads": (
        "hook_1",
        "hook_2",
        "hook_3",
        "contrast",
        "feature_punch",
        "demo_1",
        "brand_climax",
        "extra_1",
        "offer_contrast",
        "outro_lockup",
    ),
    "showcase": (
        "hook_1",
        "hook_2",
        "hook_3",
        "contrast",
        "feature_punch",
        "demo_1",
        "extra_1",
        "extra_2",
        "demo_2",
        "brand_climax",
        "offer_contrast",
        "brand_echo_2",
        "outro_lockup",
    ),
}


@dataclass(frozen=True)
class StompVariationPlan:
    fingerprint: str
    archetype: str
    archetype_label: str
    visual_style: str
    groove_pattern: str
    lockup_variant: str
    color_polarity: str
    mirror: bool
    media_frame_style: str
    wipe_dirs: tuple[str, ...]
    slot_types: dict[str, str]
    slot_sequence: tuple[str, ...]
    avoided_history_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "fingerprint": self.fingerprint,
            "archetype": self.archetype,
            "archetype_label": self.archetype_label,
            "visual_style": self.visual_style,
            "groove_pattern": self.groove_pattern,
            "lockup_variant": self.lockup_variant,
            "color_polarity": self.color_polarity,
            "mirror": self.mirror,
            "media_frame_style": self.media_frame_style,
            "slot_sequence": list(self.slot_sequence),
            "avoided_history_count": self.avoided_history_count,
        }


def compute_stomp_fingerprint(
    *,
    archetype: str,
    visual_style: str,
    groove_pattern: str,
    lockup_variant: str,
    color_polarity: str,
    mirror: bool,
    slot_sequence: tuple[str, ...] | list[str],
) -> str:
    """Sinh chữ ký gọn & tất định cho một tổ hợp Stomp để đối chiếu chống lặp."""
    raw = "|".join(
        [
            archetype,
            visual_style,
            groove_pattern,
            lockup_variant,
            color_polarity,
            "m1" if mirror else "m0",
            ",".join(slot_sequence),
        ]
    )
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    return f"stomp-v2:{archetype}:{visual_style}:{digest}"


def compute_fingerprint_from_scenes(
    scenes: list[dict[str, Any]],
    *,
    visual_style: str = "clean-flat",
    groove_pattern: str = "classic-stomp",
    archetype: str = "custom",
) -> str:
    slot_seq = [str(sc.get("type") or "") for sc in scenes]
    lockup = "flash"
    for sc in reversed(scenes):
        if sc.get("type") == "black_flash_lockup":
            data = sc.get("data") or {}
            if isinstance(data, dict) and str(data.get("lockup_variant") or "").strip():
                lockup = str(data["lockup_variant"]).strip()
            break
    first_slot = "light"
    if scenes and isinstance(scenes[0].get("data"), dict):
        first_slot = str(scenes[0]["data"].get("color_slot") or "light")
    polarity = f"{first_slot}-first" if first_slot in {"light", "dark", "accent"} else "light-first"
    return compute_stomp_fingerprint(
        archetype=archetype,
        visual_style=visual_style,
        groove_pattern=groove_pattern,
        lockup_variant=lockup,
        color_polarity=polarity,
        mirror=False,
        slot_sequence=slot_seq,
    )


def _normalize_history_entry(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, str) and raw.strip():
        return {"fingerprint": raw.strip()}
    if not isinstance(raw, dict):
        return None
    fp = str(raw.get("fingerprint") or "").strip()
    archetype = str(raw.get("archetype") or "").strip()
    visual_style = str(raw.get("visual_style") or "").strip()
    groove_pattern = str(raw.get("groove_pattern") or "").strip()
    lockup_variant = str(raw.get("lockup_variant") or "").strip()
    color_polarity = str(raw.get("color_polarity") or "").strip()
    palette_preset = str(raw.get("palette_preset") or "").strip()
    summary = str(raw.get("summary") or "").strip()
    raw_seq = raw.get("slot_sequence")
    slot_seq = (
        [str(s).strip() for s in raw_seq if str(s or "").strip()]
        if isinstance(raw_seq, list)
        else []
    )
    if not any([fp, archetype, visual_style, slot_seq, palette_preset]):
        return None
    return {
        "fingerprint": fp,
        "archetype": archetype,
        "visual_style": visual_style,
        "groove_pattern": groove_pattern,
        "lockup_variant": lockup_variant,
        "color_polarity": color_polarity,
        "palette_preset": palette_preset,
        "slot_sequence": slot_seq,
        "summary": summary,
    }


def extract_stomp_history_from_jobs(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Đọc lịch sử biến thể Stomp đã render từ danh sách `generation_jobs` (mới nhất trước)."""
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

        template = str(
            manifest_dict.get("template")
            or opts_dict.get("template")
            or job.get("render_profile")
            or ""
        ).strip()
        if template != "stomp-typo":
            continue

        var_raw = manifest_dict.get("stomp_variation")
        if not isinstance(var_raw, dict):
            stomp_sc = opts_dict.get("stomp_script")
            if isinstance(stomp_sc, dict) and isinstance(stomp_sc.get("variation"), dict):
                var_raw = stomp_sc["variation"]

        entry: dict[str, Any] = dict(var_raw) if isinstance(var_raw, dict) else {}
        pal = manifest_dict.get("palette")
        if isinstance(pal, dict) and pal.get("preset") and not entry.get("palette_preset"):
            entry["palette_preset"] = str(pal["preset"])
        elif opts_dict.get("palette_preset") and not entry.get("palette_preset"):
            entry["palette_preset"] = str(opts_dict["palette_preset"])

        # Hỗ trợ job cũ trước khi có `stomp_variation`: suy ngược fingerprint từ danh sách scenes.
        if not entry.get("fingerprint"):
            sc_list = manifest_dict.get("scenes")
            if isinstance(sc_list, list) and sc_list:
                seq = [
                    str(s.get("layout") or s.get("type") or "")
                    for s in sc_list
                    if isinstance(s, dict)
                ]
                if any(seq):
                    entry.setdefault("slot_sequence", seq)
                    entry.setdefault("archetype", "classic-stomp")
                    entry.setdefault("visual_style", "clean-flat")
                    entry.setdefault("groove_pattern", "classic-stomp")
                    entry.setdefault("lockup_variant", "flash")
                    entry.setdefault("color_polarity", "light-first")
                    entry["fingerprint"] = compute_stomp_fingerprint(
                        archetype=str(entry["archetype"]),
                        visual_style=str(entry["visual_style"]),
                        groove_pattern=str(entry["groove_pattern"]),
                        lockup_variant=str(entry["lockup_variant"]),
                        color_polarity=str(entry["color_polarity"]),
                        mirror=False,
                        slot_sequence=seq,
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


def _local_history_path(store_dir: Path | str | None) -> Path | None:
    if not store_dir:
        return None
    return Path(store_dir).resolve() / "_variation_history" / "stomp_typo.json"


def load_local_stomp_history(
    product_key: str,
    *,
    store_dir: Path | str | None,
    limit: int = 24,
) -> list[dict[str, Any]]:
    """Fallback đọc lịch sử biến thể cục bộ khi chưa có DB jobs (CLI / local fallback)."""
    path = _local_history_path(store_dir)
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


def record_local_stomp_history(
    product_key: str,
    entry: dict[str, Any],
    *,
    store_dir: Path | str | None,
    max_entries: int = 30,
) -> None:
    """Ghi lịch sử biến thể vừa render vào file JSON cục bộ (newest-first, cắt tối đa 30)."""
    path = _local_history_path(store_dir)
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


def _build_candidate_pool(format_length: str) -> list[StompVariationPlan]:
    """Sinh kho ứng viên đa dạng từ 6 Archetype chính + mở rộng tổ hợp Slot-Pool."""
    slot_order = FORMAT_SLOT_ORDER.get(format_length, FORMAT_SLOT_ORDER["ads"])
    candidates: list[StompVariationPlan] = []
    seen_fp: set[str] = set()

    def _add(
        *,
        archetype_id: str,
        archetype_label: str,
        visual_style: str,
        groove_pattern: str,
        lockup_variant: str,
        color_polarity: str,
        mirror: bool,
        media_frame_style: str,
        wipe_dirs: tuple[str, ...],
        slots: dict[str, str],
    ) -> None:
        slot_seq = tuple(slots[name] for name in slot_order)
        fp = compute_stomp_fingerprint(
            archetype=archetype_id,
            visual_style=visual_style,
            groove_pattern=groove_pattern,
            lockup_variant=lockup_variant,
            color_polarity=color_polarity,
            mirror=mirror,
            slot_sequence=slot_seq,
        )
        if fp in seen_fp:
            return
        seen_fp.add(fp)
        candidates.append(
            StompVariationPlan(
                fingerprint=fp,
                archetype=archetype_id,
                archetype_label=archetype_label,
                visual_style=visual_style,
                groove_pattern=groove_pattern,
                lockup_variant=lockup_variant,
                color_polarity=color_polarity,
                mirror=mirror,
                media_frame_style=media_frame_style,
                wipe_dirs=wipe_dirs,
                slot_types=dict(slots),
                slot_sequence=slot_seq,
            )
        )

    # Tầng 1: 6 Archetype chuẩn chỉnh nhất (ưu tiên cao cho 6 lần render đầu).
    for arch in STOMP_ARCHETYPES:
        _add(
            archetype_id=str(arch["id"]),
            archetype_label=str(arch["label"]),
            visual_style=str(arch["visual_style"]),
            groove_pattern=str(arch["groove_pattern"]),
            lockup_variant=str(arch["lockup_variant"]),
            color_polarity=str(arch["color_polarity"]),
            mirror=bool(arch["mirror"]),
            media_frame_style=str(arch["media_frame_style"]),
            wipe_dirs=tuple(arch["wipe_dirs"]),
            slots=dict(arch["slots"]),
        )

    # Tầng 2: Remix đa chiều (xoay visual_style, groove, polarity, lockup, mirror + đổi 1-2 slot)
    # để ngay cả render thứ 7..48 vẫn hoàn toàn khác nhau không lặp lại!
    media_styles = ("classic", "brutalist", "tilt")
    wipe_rotations = (
        ("left", "up", "right", "down", "left"),
        ("up", "right", "down", "left", "up"),
        ("right", "down", "left", "up", "right"),
        ("down", "left", "up", "right", "down"),
    )
    for round_idx in range(1, 6):
        for arch_idx, arch in enumerate(STOMP_ARCHETYPES):
            base_slots = dict(arch["slots"])
            # Xoay chọn component mới trong chính Slot Pool (giữ nguyên vai trò, tránh lặp liền kề)
            prev_type: str | None = None
            mutated: dict[str, str] = {}
            for pos, slot_name in enumerate(slot_order):
                pool = STOMP_SLOT_POOLS[slot_name]
                if not pool:
                    chosen = base_slots[slot_name]
                elif len(pool) == 1:
                    chosen = pool[0]
                else:
                    base_choice = base_slots[slot_name]
                    base_i = pool.index(base_choice) if base_choice in pool else 0
                    chosen = pool[(base_i + round_idx + pos) % len(pool)]
                    if chosen == prev_type:
                        chosen = pool[(pool.index(chosen) + 1) % len(pool)]
                mutated[slot_name] = chosen
                prev_type = chosen
            # Bảo đảm 2 cảnh demo trong showcase luôn khác layout nhau
            if (
                "demo_1" in mutated
                and "demo_2" in mutated
                and mutated["demo_1"] == mutated["demo_2"]
            ):
                mutated["demo_2"] = (
                    "frame_split_media" if mutated["demo_1"] == "media_stomp" else "media_stomp"
                )
            full_slots = {**base_slots, **mutated}
            v_style = VALID_STOMP_VISUAL_STYLES[
                (VALID_STOMP_VISUAL_STYLES.index(str(arch["visual_style"])) + round_idx)
                % len(VALID_STOMP_VISUAL_STYLES)
            ]
            groove = VALID_STOMP_GROOVE_PATTERNS[
                (VALID_STOMP_GROOVE_PATTERNS.index(str(arch["groove_pattern"])) + round_idx)
                % len(VALID_STOMP_GROOVE_PATTERNS)
            ]
            lockup = VALID_STOMP_LOCKUP_VARIANTS[
                (VALID_STOMP_LOCKUP_VARIANTS.index(str(arch["lockup_variant"])) + round_idx)
                % len(VALID_STOMP_LOCKUP_VARIANTS)
            ]
            polarity = VALID_STOMP_POLARITIES[
                (VALID_STOMP_POLARITIES.index(str(arch["color_polarity"])) + round_idx)
                % len(VALID_STOMP_POLARITIES)
            ]
            mirror = bool(arch["mirror"]) ^ (round_idx % 2 == 1)
            _add(
                archetype_id=f"{arch['id']}-r{round_idx}",
                archetype_label=f"{arch['label']} Remix {round_idx}",
                visual_style=v_style,
                groove_pattern=groove,
                lockup_variant=lockup,
                color_polarity=polarity,
                mirror=mirror,
                media_frame_style=media_styles[(arch_idx + round_idx) % len(media_styles)],
                wipe_dirs=wipe_rotations[(arch_idx + round_idx) % len(wipe_rotations)],
                slots=full_slots,
            )

    return candidates


def pick_stomp_variation(
    *,
    format_length: str = "ads",
    variation_seed: int = 1,
    recent_history: list[dict[str, Any]] | None = None,
    exclude_fingerprints: list[str] | None = None,
) -> StompVariationPlan:
    """Chọn tổ hợp Slot-Pool + Visual DNA mới nhất, chủ động né toàn bộ lịch sử gần đây."""
    fmt = format_length if format_length in FORMAT_SLOT_ORDER else "ads"
    seed = max(1, int(variation_seed or 1))
    candidates = _build_candidate_pool(fmt)

    norm_history: list[dict[str, Any]] = []
    for raw in recent_history or []:
        norm = _normalize_history_entry(raw)
        if norm is not None:
            norm_history.append(norm)
    excluded_fps = {str(fp).strip() for fp in (exclude_fingerprints or []) if str(fp or "").strip()}
    history_fps = [str(item["fingerprint"]) for item in norm_history if item.get("fingerprint")]
    all_seen_fps = excluded_fps | set(history_fps)
    avoided_count = len(all_seen_fps)

    # Nếu chưa có lịch sử nào: ánh xạ tất định theo `variation_seed` (seed=1 -> classic-stomp,
    # seed=2 -> grid-slam, seed=3 -> street-pulse, ...).
    if not norm_history and not excluded_fps:
        picked = candidates[(seed - 1) % len(candidates)]
        return picked

    # Có lịch sử: chấm điểm phạt mọi ứng viên trùng fingerprint / archetype / visual_style /
    # groove / lockup / polarity / slot_sequence; ưu tiên ứng viên ít trùng nhất và xoay theo seed.
    latest = norm_history[0] if norm_history else {}
    recent_archetypes = {
        str(h.get("archetype") or "").split("-r")[0] for h in norm_history[:3] if h.get("archetype")
    }
    recent_styles = {
        str(h.get("visual_style") or "") for h in norm_history[:2] if h.get("visual_style")
    }
    recent_seqs = {
        tuple(h.get("slot_sequence") or ()) for h in norm_history[:4] if h.get("slot_sequence")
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
            # Nếu đã dùng rồi: phạt rất nặng; cái dùng gần nhất bị phạt nặng hơn cái dùng lâu nhất
            recency_rank = (
                history_fps.index(cand.fingerprint) if cand.fingerprint in history_fps else 0
            )
            penalty += 1000.0 + max(0.0, 100.0 - recency_rank * 4.0)

        base_arch = cand.archetype.split("-r")[0]
        latest_base_arch = str(latest.get("archetype") or "").split("-r")[0]
        if latest_base_arch and base_arch == latest_base_arch:
            penalty += 130.0
        elif base_arch in recent_archetypes:
            penalty += 45.0

        if latest.get("visual_style") and cand.visual_style == latest.get("visual_style"):
            penalty += 85.0
        elif cand.visual_style in recent_styles:
            penalty += 28.0

        if latest.get("groove_pattern") and cand.groove_pattern == latest.get("groove_pattern"):
            penalty += 45.0

        if latest.get("lockup_variant") and cand.lockup_variant == latest.get("lockup_variant"):
            penalty += 35.0

        if latest.get("color_polarity") and cand.color_polarity == latest.get("color_polarity"):
            penalty += 30.0

        if cand.slot_sequence in recent_seqs:
            penalty += 110.0

        # Ưu tiên nhẹ tầng Archetype chuẩn chỉnh khi cùng mức phạt
        if "-r" in cand.archetype:
            penalty += 4.0

        score = (penalty, offset)
        if best_score is None or score < best_score:
            best_score = score
            best_plan = cand

    return StompVariationPlan(
        fingerprint=best_plan.fingerprint,
        archetype=best_plan.archetype,
        archetype_label=best_plan.archetype_label,
        visual_style=best_plan.visual_style,
        groove_pattern=best_plan.groove_pattern,
        lockup_variant=best_plan.lockup_variant,
        color_polarity=best_plan.color_polarity,
        mirror=best_plan.mirror,
        media_frame_style=best_plan.media_frame_style,
        wipe_dirs=best_plan.wipe_dirs,
        slot_types=best_plan.slot_types,
        slot_sequence=best_plan.slot_sequence,
        avoided_history_count=avoided_count,
    )


def pick_non_repeating_palette(
    recommended: str,
    *,
    variation_seed: int,
    has_brand_color: bool,
    recent_history: list[dict[str, Any]] | None = None,
) -> str:
    """Tránh lặp bảng màu y hệt render gần nhất trong cùng sản phẩm."""
    rec = recommended if recommended in STOMP_PALETTE_ORDER else "cyber-mint"
    norm_history = [
        h for h in (_normalize_history_entry(r) for r in (recent_history or [])) if h is not None
    ]
    if not norm_history:
        if has_brand_color and variation_seed == 1:
            return "brand-stomp"
        return rec

    recent_pals = [
        str(h["palette_preset"])
        for h in norm_history[:3]
        if h.get("palette_preset") in STOMP_PALETTE_ORDER
    ]
    if not recent_pals or rec != recent_pals[0]:
        return rec

    pool = [p for p in STOMP_PALETTE_ORDER if has_brand_color or p != "brand-stomp"]
    fresh = [p for p in pool if p not in recent_pals[:2]]
    if fresh:
        return fresh[(variation_seed - 1) % len(fresh)]
    not_latest = [p for p in pool if p != recent_pals[0]]
    return not_latest[(variation_seed - 1) % len(not_latest)] if not_latest else rec


def next_color_slot(
    step_idx: int,
    *,
    polarity: str,
    prev_slot: str | None,
) -> str:
    """Luân phiên 3 khối màu (light/dark/accent) theo polarity và không bao giờ trùng 2 beat kề."""
    cycle = _POLARITY_CYCLES.get(polarity, _POLARITY_CYCLES["light-first"])
    chosen = cycle[step_idx % len(cycle)]
    if chosen == prev_slot:
        chosen = cycle[(step_idx + 1) % len(cycle)]
    return chosen
