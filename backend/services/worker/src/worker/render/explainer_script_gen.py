"""AI sinh kịch bản & bộ biến hóa nhân vật 2D cho template `explainer-host`.

Phong cách Paper Explainer Host (nâng cấp từ mẫu TallyReel):
- Nền giấy kem hạt tối giản, logo thương hiệu ghim cố định, chữ đậm blur-in + từ khóa nhấn
  serif italic mang màu thương hiệu, chuỗi thẻ UI tương tác nổi phía trên/bên cạnh nhân vật.
- Hỗ trợ cả `9:16` (Reels/Shorts/TikTok) và `16:9` (YouTube/Demo widescreen 2 cột).
- Mỗi lần tạo video tự động xoay vòng nhân vật 2D khác nhau (giới tính nam/nữ/trung tính,
  10 kiểu tóc, 6 kiểu kính, 6 kiểu phụ kiện đầu, 5 kiểu trang phục, 6 phụ kiện kèm theo,
  4 tông da) có lưu lịch sử chống lặp cục bộ.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from worker.language_utils import normalize_language, script_language_prompt_rule
from worker.m1.llm import make_llm
from worker.render.design import normalize_hex
from worker.render.text_budget import enforce_text_budget

log = logging.getLogger("worker.render.explainer_script_gen")

EXPLAINER_SCENE_TYPES: tuple[str, ...] = (
    "comment_pills",
    "chaos_terminal",
    "typing_prompt",
    "checklist_preview",
    "fan_deck",
    "word_flip",
    "chat_demo",
    "platform_checks",
    "metric_cards",
    "versus_compare",
    "steps_flow",
    "quote_spotlight",
    "cta_outro",
)

EXPLAINER_POSES: tuple[str, ...] = (
    "rest_smile",
    "chest_hand",
    "head_scratch",
    "open_both",
    "point_up",
    "wave_hi",
)

EXPLAINER_FORMAT_BLUEPRINTS: dict[str, tuple[str, ...]] = {
    "short": (
        "comment_pills",
        "chaos_terminal",
        "typing_prompt",
        "checklist_preview",
        "fan_deck",
        "cta_outro",
    ),
    "standard": (
        "comment_pills",
        "chaos_terminal",
        "typing_prompt",
        "checklist_preview",
        "fan_deck",
        "chat_demo",
        "platform_checks",
        "cta_outro",
    ),
    "full": (
        "comment_pills",
        "chaos_terminal",
        "typing_prompt",
        "checklist_preview",
        "fan_deck",
        "word_flip",
        "chat_demo",
        "platform_checks",
        "cta_outro",
    ),
}

# Các kịch bản bố cục phần tử xoay vòng để mỗi video đổi hẳn tổ hợp thẻ UI & nhịp kể chuyện
EXPLAINER_ROTATING_BLUEPRINTS: dict[str, tuple[tuple[str, ...], ...]] = {
    "short": (
        (
            "comment_pills",
            "chaos_terminal",
            "typing_prompt",
            "checklist_preview",
            "fan_deck",
            "cta_outro",
        ),
        (
            "versus_compare",
            "steps_flow",
            "fan_deck",
            "metric_cards",
            "quote_spotlight",
            "cta_outro",
        ),
        (
            "word_flip",
            "chaos_terminal",
            "checklist_preview",
            "chat_demo",
            "metric_cards",
            "cta_outro",
        ),
        (
            "comment_pills",
            "versus_compare",
            "typing_prompt",
            "steps_flow",
            "platform_checks",
            "cta_outro",
        ),
    ),
    "standard": (
        (
            "comment_pills",
            "chaos_terminal",
            "typing_prompt",
            "checklist_preview",
            "fan_deck",
            "chat_demo",
            "platform_checks",
            "cta_outro",
        ),
        (
            "versus_compare",
            "steps_flow",
            "fan_deck",
            "metric_cards",
            "chat_demo",
            "quote_spotlight",
            "platform_checks",
            "cta_outro",
        ),
        (
            "word_flip",
            "chaos_terminal",
            "typing_prompt",
            "metric_cards",
            "checklist_preview",
            "versus_compare",
            "quote_spotlight",
            "cta_outro",
        ),
        (
            "comment_pills",
            "versus_compare",
            "steps_flow",
            "fan_deck",
            "word_flip",
            "metric_cards",
            "platform_checks",
            "cta_outro",
        ),
    ),
    "full": (
        (
            "comment_pills",
            "chaos_terminal",
            "typing_prompt",
            "checklist_preview",
            "fan_deck",
            "word_flip",
            "chat_demo",
            "platform_checks",
            "cta_outro",
        ),
        (
            "versus_compare",
            "chaos_terminal",
            "steps_flow",
            "fan_deck",
            "metric_cards",
            "chat_demo",
            "quote_spotlight",
            "platform_checks",
            "cta_outro",
        ),
        (
            "word_flip",
            "versus_compare",
            "typing_prompt",
            "checklist_preview",
            "metric_cards",
            "steps_flow",
            "fan_deck",
            "quote_spotlight",
            "cta_outro",
        ),
    ),
}

DEFAULT_POSE_BY_SCENE: dict[str, str] = {
    "comment_pills": "chest_hand",
    "chaos_terminal": "head_scratch",
    "typing_prompt": "point_up",
    "checklist_preview": "point_up",
    "fan_deck": "open_both",
    "word_flip": "wave_hi",
    "chat_demo": "chest_hand",
    "platform_checks": "open_both",
    "metric_cards": "open_both",
    "versus_compare": "head_scratch",
    "steps_flow": "point_up",
    "quote_spotlight": "chest_hand",
    "cta_outro": "wave_hi",
}

DEFAULT_DURATION_BY_SCENE: dict[str, float] = {
    "comment_pills": 3.2,
    "chaos_terminal": 4.2,
    "typing_prompt": 3.8,
    "checklist_preview": 4.8,
    "fan_deck": 4.8,
    "word_flip": 3.0,
    "chat_demo": 4.0,
    "platform_checks": 4.2,
    "metric_cards": 3.8,
    "versus_compare": 4.2,
    "steps_flow": 4.2,
    "quote_spotlight": 3.8,
    "cta_outro": 3.4,
}

# ── Bộ biến hóa nhân vật 2D SVG (mỗi video 1 diện mạo riêng) ──────────────────

CHAR_GENDERS: tuple[str, ...] = ("female", "male", "neutral")

HAIR_BY_GENDER: dict[str, tuple[str, ...]] = {
    "female": (
        "sleek_bob",
        "high_ponytail",
        "long_waves",
        "space_buns",
        "curtain_bangs",
        "braid_side",
    ),
    "male": ("curly_fluff", "side_part", "spiky_crop", "buzz_fade", "curtain_bangs"),
    "neutral": ("curly_fluff", "curtain_bangs", "sleek_bob", "spiky_crop", "side_part"),
}

ALL_HAIR_STYLES: tuple[str, ...] = (
    "curly_fluff",
    "sleek_bob",
    "high_ponytail",
    "long_waves",
    "space_buns",
    "side_part",
    "spiky_crop",
    "buzz_fade",
    "curtain_bangs",
    "braid_side",
)

HAIR_COLORS: tuple[str, ...] = ("#15151A", "#2D211B", "#3F2B21", "#1E293B")
SKIN_TONES: tuple[str, ...] = ("#FFFBF5", "#FFF0E2", "#F7DCC4", "#E6BE9A")
EYEWEAR_STYLES: tuple[str, ...] = (
    "square_glasses",
    "round_glasses",
    "cat_eye",
    "half_rim",
    "tinted_shades",
    "none",
)
HEADWEAR_STYLES: tuple[str, ...] = (
    "headphones",
    "beanie",
    "cap",
    "earbuds",
    "headband",
    "none",
)
OUTFIT_STYLES: tuple[str, ...] = (
    "hoodie",
    "sweater",
    "jacket_tee",
    "collared_shirt",
    "turtleneck",
)
ACCESSORY_STYLES: tuple[str, ...] = (
    "wrist_bands",
    "lanyard",
    "scarf",
    "pin_badge",
    "earrings",
    "watch",
)
FACIAL_DETAILS_BY_GENDER: dict[str, tuple[str, ...]] = {
    "female": ("blush", "freckles", "clean"),
    "male": ("blush", "stubble", "clean", "freckles"),
    "neutral": ("blush", "freckles", "clean"),
}
# 6 hệ màu & chế độ Sáng/Tối rõ rệt để mỗi video có diện mạo riêng biệt
PAPER_THEMES: tuple[dict[str, Any], ...] = (
    {
        "id": "warm-paper",
        "bg": "#F9F7F2",
        "dot": "#E4DDD0",
        "ink": "#141418",
        "muted": "#66645F",
        "card": "#FFFFFF",
        "card_ink": "#141418",
        "accent_alt": "#E85D2A",
        "is_dark": False,
    },
    {
        "id": "dark-studio",
        "bg": "#11131C",
        "dot": "#262B3D",
        "ink": "#F8FAFC",
        "muted": "#A3ADC2",
        "card": "#1B2030",
        "card_ink": "#F8FAFC",
        "accent_alt": "#FF6B4A",
        "is_dark": True,
    },
    {
        "id": "sunset-editorial",
        "bg": "#FDEEE4",
        "dot": "#F1D2BE",
        "ink": "#25140C",
        "muted": "#7C523D",
        "card": "#FFFFFF",
        "card_ink": "#25140C",
        "accent_alt": "#D9481E",
        "is_dark": False,
    },
    {
        "id": "mint-grid",
        "bg": "#EAF7F0",
        "dot": "#C5E4D4",
        "ink": "#0E291F",
        "muted": "#3F6B5B",
        "card": "#FFFFFF",
        "card_ink": "#0E291F",
        "accent_alt": "#0F9D68",
        "is_dark": False,
    },
    {
        "id": "lavender-pop",
        "bg": "#F2EEFC",
        "dot": "#D8CEF3",
        "ink": "#1D1336",
        "muted": "#5E5080",
        "card": "#FFFFFF",
        "card_ink": "#1D1336",
        "accent_alt": "#7C3AED",
        "is_dark": False,
    },
    {
        "id": "slate-blueprint",
        "bg": "#EBF2FC",
        "dot": "#C7D8F2",
        "ink": "#0F1D3A",
        "muted": "#496088",
        "card": "#FFFFFF",
        "card_ink": "#0F1D3A",
        "accent_alt": "#2563EB",
        "is_dark": False,
    },
)

BG_PATTERNS: tuple[str, ...] = ("dots", "grid", "diagonal", "clean-glow")
CARD_STYLES: tuple[str, ...] = ("soft-float", "neo-brutal", "editorial-outline")
LAYOUT_VARIANTS: tuple[str, ...] = ("classic", "editorial-alt")

EXPLAINER_HISTORY_FILENAME = "_explainer_host_history.json"


def load_local_explainer_history(
    history_key: str, *, store_dir: Path | None = None
) -> list[dict[str, Any]]:
    if store_dir is None:
        return []
    path = store_dir / EXPLAINER_HISTORY_FILENAME
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            rows = raw.get(history_key) or []
            if isinstance(rows, list):
                return [r for r in rows if isinstance(r, dict)][-20:]
    except Exception:  # noqa: BLE001
        return []
    return []


def record_local_explainer_history(
    history_key: str, entry: dict[str, Any], *, store_dir: Path | None = None
) -> None:
    if store_dir is None:
        return
    try:
        store_dir.mkdir(parents=True, exist_ok=True)
        path = store_dir / EXPLAINER_HISTORY_FILENAME
        data: dict[str, Any] = {}
        if path.is_file():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        rows = data.get(history_key)
        seq = list(rows) if isinstance(rows, list) else []
        seq.append(entry)
        data[history_key] = seq[-20:]
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def extract_explainer_history_from_jobs(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    for row in jobs:
        if not isinstance(row, dict):
            continue
        manifest = row.get("result_manifest")
        if not isinstance(manifest, dict):
            continue
        ch = manifest.get("character")
        if isinstance(ch, dict) and ch.get("fingerprint"):
            history.append(ch)
    return history[:20]


def _pick_from_pool(pool: tuple[str, ...], digest: bytes, offset: int) -> str:
    idx = int.from_bytes(digest[offset : offset + 2], "big") % len(pool)
    return pool[idx]


def pick_explainer_scene_blueprint(
    *,
    format_length: str = "standard",
    variation_seed: int = 1,
    recent_history: list[dict[str, Any]] | None = None,
) -> tuple[str, ...]:
    """Chọn tổ hợp phân cảnh (micro-scenes) khác video liền trước để đổi phần tử rõ rệt."""
    fmt = format_length if format_length in EXPLAINER_ROTATING_BLUEPRINTS else "standard"
    variants = EXPLAINER_ROTATING_BLUEPRINTS[fmt]
    recent = [r for r in (recent_history or []) if isinstance(r, dict)]
    last_bp = str((recent[-1] if recent else {}).get("blueprint_key") or "")
    recent_bps = {str(r.get("blueprint_key") or "") for r in recent[-3:]}

    start_idx = (max(1, int(variation_seed)) - 1 + len(recent)) % len(variants)
    for offset in range(len(variants)):
        cand = variants[(start_idx + offset) % len(variants)]
        bp_key = ",".join(cand)
        if bp_key != last_bp and bp_key not in recent_bps:
            return cand
    for offset in range(len(variants)):
        cand = variants[(start_idx + offset) % len(variants)]
        if ",".join(cand) != last_bp:
            return cand
    return variants[start_idx]


def generate_character_profile(
    *,
    variation_seed: int = 1,
    host_gender: str = "auto",
    brand_accent: str = "#E85D2A",
    recent_history: list[dict[str, Any]] | None = None,
    salt: str = "",
) -> dict[str, Any]:
    """Sinh trọn gói nhân vật 2D + phong cách màu/nền/khung thẻ/bố cục độc nhất mỗi video."""
    recent = [r for r in (recent_history or []) if isinstance(r, dict)]
    recent_fps = {str(r.get("fingerprint") or "") for r in recent[-12:]}
    recent_themes = {
        str((r.get("paper_theme") or {}).get("id") or r.get("theme_id") or "") for r in recent[-4:]
    }
    last_char = recent[-1] if recent else {}
    last_theme_id = str(
        (last_char.get("paper_theme") or {}).get("id") or last_char.get("theme_id") or ""
    )

    gender_pref = str(host_gender or "auto").strip().lower()
    if gender_pref not in {"auto", "female", "male", "neutral"}:
        gender_pref = "auto"

    best_profile: dict[str, Any] | None = None
    best_score = -10_000

    for attempt in range(32):
        raw_key = f"explainer-char:{variation_seed}:{attempt}:{salt}:{len(recent)}"
        digest = hashlib.sha256(raw_key.encode("utf-8")).digest()

        if gender_pref == "auto":
            last_g = str(last_char.get("gender") or "")
            if last_g == "female":
                g_pool: tuple[str, ...] = ("male", "neutral", "male")
            elif last_g == "male":
                g_pool = ("female", "neutral", "female")
            else:
                g_pool = ("female", "male", "female", "male", "neutral")
            gender = _pick_from_pool(g_pool, digest, 0)
        else:
            gender = gender_pref

        hair_pool = HAIR_BY_GENDER[gender]
        hair_style = _pick_from_pool(hair_pool, digest, 2)
        hair_color = _pick_from_pool(HAIR_COLORS, digest, 4)
        skin_tone = _pick_from_pool(SKIN_TONES, digest, 6)

        if gender == "male":
            eye_pool: tuple[str, ...] = (
                "square_glasses",
                "round_glasses",
                "half_rim",
                "tinted_shades",
                "none",
            )
        else:
            eye_pool = EYEWEAR_STYLES
        eyewear = _pick_from_pool(eye_pool, digest, 8)

        if hair_style in {"space_buns", "high_ponytail"}:
            hw_pool: tuple[str, ...] = ("headphones", "earbuds", "headband", "none")
        elif gender == "male":
            hw_pool = ("headphones", "beanie", "cap", "earbuds", "none")
        else:
            hw_pool = HEADWEAR_STYLES
        headwear = _pick_from_pool(hw_pool, digest, 10)

        outfit = _pick_from_pool(OUTFIT_STYLES, digest, 12)

        if gender == "male":
            acc_pool: tuple[str, ...] = ("wrist_bands", "lanyard", "scarf", "pin_badge", "watch")
        else:
            acc_pool = ACCESSORY_STYLES
        accessory = _pick_from_pool(acc_pool, digest, 14)

        facial_detail = _pick_from_pool(FACIAL_DETAILS_BY_GENDER[gender], digest, 16)
        paper_theme = PAPER_THEMES[int.from_bytes(digest[18:20], "big") % len(PAPER_THEMES)]
        bg_pattern = _pick_from_pool(BG_PATTERNS, digest, 20)
        card_style = _pick_from_pool(CARD_STYLES, digest, 22)
        layout_variant = _pick_from_pool(LAYOUT_VARIANTS, digest, 24)

        # Kết hợp màu thương hiệu gốc (lần đầu/theme giấy ấm) với điểm nhấn hài hòa của từng theme
        resolved_accent = (
            normalize_hex(brand_accent, "#E85D2A")
            if paper_theme["id"] == "warm-paper"
            else normalize_hex(str(paper_theme.get("accent_alt") or brand_accent), "#E85D2A")
        )

        theme_id = str(paper_theme["id"])
        fingerprint = (
            f"{gender}|{hair_style}|{eyewear}|{headwear}|{outfit}|{accessory}"
            f"@{theme_id}|{bg_pattern}|{card_style}|{layout_variant}"
        )
        score = 0
        if fingerprint not in recent_fps:
            score += 50
        if theme_id != last_theme_id:
            score += 45
        if theme_id not in recent_themes:
            score += 25
        if bg_pattern != last_char.get("bg_pattern"):
            score += 25
        if card_style != last_char.get("card_style"):
            score += 25
        if layout_variant != last_char.get("layout_variant"):
            score += 25
        if gender != last_char.get("gender"):
            score += 20
        if hair_style != last_char.get("hair_style"):
            score += 22
        if eyewear != last_char.get("eyewear"):
            score += 14
        if headwear != last_char.get("headwear"):
            score += 16
        if outfit != last_char.get("outfit"):
            score += 14
        if accessory != last_char.get("accessory"):
            score += 10

        candidate = {
            "gender": gender,
            "hair_style": hair_style,
            "hair_color": hair_color,
            "skin_tone": skin_tone,
            "eyewear": eyewear,
            "headwear": headwear,
            "outfit": outfit,
            "accessory": accessory,
            "facial_detail": facial_detail,
            "accent_color": resolved_accent,
            "paper_theme": paper_theme,
            "theme_id": theme_id,
            "bg_pattern": bg_pattern,
            "card_style": card_style,
            "layout_variant": layout_variant,
            "fingerprint": fingerprint,
            "variation_seed": variation_seed,
        }
        if score > best_score:
            best_score = score
            best_profile = candidate
        if score >= 255:
            break

    assert best_profile is not None
    return best_profile


def describe_character_vi(profile: dict[str, Any]) -> str:
    g_map = {"female": "Nữ", "male": "Nam", "neutral": "Trung tính"}
    h_map = {
        "curly_fluff": "tóc xoăn xù",
        "sleek_bob": "tóc bob ngắn",
        "high_ponytail": "tóc buộc đuôi ngựa",
        "long_waves": "tóc dài uốn sóng",
        "space_buns": "tóc búi đôi",
        "side_part": "tóc rẽ ngôi gọn",
        "spiky_crop": "tóc ngắn layer",
        "buzz_fade": "tóc buzz gọn",
        "curtain_bangs": "tóc mái rẽ",
        "braid_side": "tóc tết lệch",
    }
    e_map = {
        "square_glasses": "kính vuông",
        "round_glasses": "kính tròn",
        "cat_eye": "kính mắt mèo",
        "half_rim": "kính nửa gọng",
        "tinted_shades": "kính râm nhẹ",
        "none": "không kính",
    }
    hw_map = {
        "headphones": "tai nghe chụp tai",
        "beanie": "mũ len beanie",
        "cap": "mũ lưỡi trai",
        "earbuds": "tai nghe in-ear",
        "headband": "băng đô vải",
        "none": "đầu trần",
    }
    o_map = {
        "hoodie": "áo hoodie",
        "sweater": "áo len cổ tròn",
        "jacket_tee": "áo khoác ngoài",
        "collared_shirt": "áo sơ mi cổ bẻ",
        "turtleneck": "áo cổ lọ",
    }
    g = g_map.get(str(profile.get("gender") or ""), "Host")
    h = h_map.get(str(profile.get("hair_style") or ""), "tóc hiện đại")
    e = e_map.get(str(profile.get("eyewear") or ""), "")
    hw = hw_map.get(str(profile.get("headwear") or ""), "")
    o = o_map.get(str(profile.get("outfit") or ""), "áo thường ngày")
    t_map = {
        "warm-paper": "Giấy kem",
        "dark-studio": "Nền tối Studio",
        "sunset-editorial": "Đào ấm",
        "mint-grid": "Xanh bạc hà",
        "lavender-pop": "Tím oải hương",
        "slate-blueprint": "Xanh Blueprint",
    }
    th = t_map.get(str(profile.get("theme_id") or ""), "")
    parts = [p for p in (g, h, e, hw, o, th) if p]
    return " · ".join(parts)


# ── Sinh kịch bản AI JSON Schema + Fallback PKB ───────────────────────────────

EXPLAINER_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["summary", "scenes"],
    "properties": {
        "summary": {"type": "string"},
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "scene_id",
                    "scene_type",
                    "headline",
                    "accent_word",
                    "narration",
                    "pose",
                    "data",
                ],
                "properties": {
                    "scene_id": {"type": "string"},
                    "scene_type": {"type": "string"},
                    "headline": {"type": "string"},
                    "accent_word": {"type": "string"},
                    "narration": {"type": "string"},
                    "pose": {"type": "string"},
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
    id_desc = identity.get("description")
    features = [
        {
            "name": str(item.get("name") or "").strip()[:56],
            "description": str(item.get("description") or "").strip()[:130],
        }
        for item in (pkb.get("features") or [])[:8]
        if isinstance(item, dict) and str(item.get("name") or "").strip()
    ]
    use_cases = [
        str(u.get("text") or u.get("name") or "").strip()[:70]
        for u in (pkb.get("use_cases") or [])[:6]
        if isinstance(u, dict) and str(u.get("text") or u.get("name") or "").strip()
    ]
    usps = [
        str(u.get("text") or "").strip()[:110]
        for u in (pkb.get("usp") or [])[:4]
        if isinstance(u, dict) and str(u.get("text") or "").strip()
    ]
    pr_raw = pkb.get("pricing")
    pricing: dict[str, Any] = pr_raw if isinstance(pr_raw, dict) else {}
    plans = [
        {
            "name": str(p.get("name") or "").strip()[:36],
            "price": p.get("list_price"),
            "currency": p.get("currency"),
            "unit": p.get("price_unit"),
        }
        for p in (pricing.get("plans") or [])[:4]
        if isinstance(p, dict)
    ]
    return {
        "name": (id_name.get("value") if isinstance(id_name, dict) else "") or "",
        "tagline": (
            (id_tag.get("value") or id_tag.get("evidence")) if isinstance(id_tag, dict) else ""
        )
        or "",
        "description": (
            (id_desc.get("value") or id_desc.get("evidence")) if isinstance(id_desc, dict) else ""
        )
        or "",
        "features": features,
        "use_cases": use_cases,
        "usp": usps,
        "pricing_plans": plans,
        "has_free_tier": bool(pricing.get("has_free_tier")),
    }


def _clean_list_str(raw: Any, fallback: list[str], *, limit: int, max_chars: int) -> list[str]:
    out: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            txt = str(item or "").strip()
            if txt:
                out.append(txt[:max_chars])
            if len(out) >= limit:
                break
    return out or [x[:max_chars] for x in fallback[:limit]]


def sanitize_explainer_scene(
    scene: dict[str, Any],
    *,
    index: int,
    expected_type: str,
    product_name: str,
    domain: str,
    language: str,
    aspect_ratio: str,
) -> dict[str, Any]:
    """Chuẩn hóa dữ liệu từng scene để đảm bảo không tràn chữ và đúng schema của stage HTML."""
    st = str(scene.get("scene_type") or expected_type).strip()
    if st not in EXPLAINER_SCENE_TYPES:
        st = expected_type

    pose = str(scene.get("pose") or DEFAULT_POSE_BY_SCENE.get(st, "open_both")).strip()
    if pose not in EXPLAINER_POSES:
        pose = DEFAULT_POSE_BY_SCENE.get(st, "open_both")

    headline = enforce_text_budget(
        str(scene.get("headline") or product_name).strip(),
        slot_role="headline",
        aspect_ratio=aspect_ratio,
        max_words=7,
        max_chars=48,
    )
    accent_word = str(scene.get("accent_word") or "").strip()[:22]
    narration = str(scene.get("narration") or headline).strip()[:240]
    dur = float(scene.get("duration_s") or DEFAULT_DURATION_BY_SCENE.get(st, 3.8))
    dur = max(2.2, min(8.5, round(dur, 2)))

    raw_data = scene.get("data")
    data: dict[str, Any] = dict(raw_data) if isinstance(raw_data, dict) else {}

    is_en = language == "en"
    if st == "comment_pills":
        default_pills = (
            ["link pls 🙏", "what tool is this?", "need this 🔥", "send it!"]
            if is_en
            else ["xin link với 🙏", "app gì thế ạ?", "cần gấp luôn 🔥", "gửi mình với"]
        )
        data["pills"] = _clean_list_str(data.get("pills"), default_pills, limit=4, max_chars=26)
    elif st == "chaos_terminal":
        default_chips = (
            ["20 tabs", "manual copy", "config.yaml", "plugin v2", "spreadsheet", "retrying"]
            if is_en
            else [
                "20 tab mở",
                "copy tay",
                "file rời rạc",
                "lỗi đồng bộ",
                "mất 3 tiếng",
                "quên deadline",
            ]
        )
        data["chips"] = _clean_list_str(data.get("chips"), default_chips, limit=6, max_chars=20)
        default_cmd = "$ setup-old-workflow" if is_en else "$ quy-trinh-cu --manual"
        data["terminal_cmd"] = str(data.get("terminal_cmd") or default_cmd).strip()[:36]
        default_errs = (
            ["error: too many manual steps", "error: hours wasted on setup", "retrying (3 of 9)..."]
            if is_en
            else [
                "lỗi: quá nhiều thao tác thủ công",
                "lỗi: tốn cả buổi để cấu hình",
                "đang thử lại (3/9)...",
            ]
        )
        data["terminal_errors"] = _clean_list_str(
            data.get("terminal_errors"), default_errs, limit=3, max_chars=42
        )
    elif st == "typing_prompt":
        default_prompt = (
            f"Launch everything faster with {product_name} in one click"
            if is_en
            else f"Tự động hóa toàn bộ công việc cùng {product_name} chỉ 1 bước"
        )
        data["prompt_text"] = str(data.get("prompt_text") or default_prompt).strip()[:86]
        data["badge"] = str(data.get("badge") or product_name).strip()[:24]
    elif st == "checklist_preview":
        default_items = (
            ["Instant setup", "Smart automation", "Clean interface", "Ready to share"]
            if is_en
            else [
                "Thiết lập tức thì",
                "Tự động thông minh",
                "Giao diện trực quan",
                "Sẵn sàng dùng ngay",
            ]
        )
        data["items"] = _clean_list_str(data.get("items"), default_items, limit=4, max_chars=28)
        data["preview_label"] = str(
            data.get("preview_label")
            or ("Working for you..." if is_en else f"{product_name} đang xử lý...")
        ).strip()[:30]
    elif st == "fan_deck":
        raw_cards = data.get("cards")
        cards: list[dict[str, str]] = []
        if isinstance(raw_cards, list):
            for c in raw_cards[:5]:
                if isinstance(c, dict):
                    t = str(c.get("title") or "").strip()[:24]
                    sub = str(c.get("subtitle") or "").strip()[:36]
                    if t:
                        cards.append({"title": t, "subtitle": sub})
                elif isinstance(c, str) and c.strip():
                    cards.append({"title": c.strip()[:24], "subtitle": ""})
        if len(cards) < 4:
            fallback_cards = (
                [
                    {"title": "Teams", "subtitle": "Collaborate live"},
                    {"title": "Creators", "subtitle": "Ship faster"},
                    {"title": "Workflows", "subtitle": "Zero friction"},
                    {"title": "Insights", "subtitle": "Track results"},
                ]
                if is_en
                else [
                    {"title": "Cá nhân", "subtitle": "Gọn gàng mỗi ngày"},
                    {"title": "Đội nhóm", "subtitle": "Phối hợp tức thì"},
                    {"title": "Quy trình", "subtitle": "Tự động mượt mà"},
                    {"title": "Báo cáo", "subtitle": "Rõ số liệu thật"},
                ]
            )
            while len(cards) < 4:
                cards.append(fallback_cards[len(cards) % len(fallback_cards)])
        data["cards"] = cards[:5]
    elif st == "word_flip":
        default_words = (
            ["Fast", "Simple", "Accurate", "Free to start"]
            if is_en
            else ["Nhanh gọn", "Trực quan", "Chính xác", "Dùng miễn phí"]
        )
        data["words"] = _clean_list_str(data.get("words"), default_words, limit=4, max_chars=20)
    elif st == "chat_demo":
        data["user_msg"] = str(
            data.get("user_msg")
            or (
                f"Can {product_name} handle this automatically?"
                if is_en
                else f"Nhờ {product_name} xử lý gọn việc này giúp mình"
            )
        ).strip()[:58]
        data["reply_sender"] = str(data.get("reply_sender") or product_name).strip()[:20]
        data["reply_msg"] = str(
            data.get("reply_msg")
            or ("Done. Take a look." if is_en else "Xong ngay rồi. Xem thử nhé!")
        ).strip()[:56]
    elif st == "platform_checks":
        data["card_title"] = str(
            data.get("card_title")
            or (f"{product_name} Ready" if is_en else f"Sẵn sàng cùng {product_name}")
        ).strip()[:34]
        data["card_sub"] = str(
            data.get("card_sub")
            or ("Synced & live everywhere" if is_en else "Đồng bộ mượt trên mọi thiết bị")
        ).strip()[:40]
        default_tiles = (
            ["Web App", "Mobile", "Team Sync"] if is_en else ["Web App", "Di động", "Nhóm"]
        )
        data["tiles"] = _clean_list_str(data.get("tiles"), default_tiles, limit=3, max_chars=16)
    elif st == "metric_cards":
        raw_metrics = data.get("metrics")
        metrics: list[dict[str, str]] = []
        if isinstance(raw_metrics, list):
            for m in raw_metrics[:3]:
                if isinstance(m, dict):
                    val = str(m.get("value") or "").strip()[:12]
                    lbl = str(m.get("label") or "").strip()[:22]
                    if val or lbl:
                        metrics.append({"value": val or "10x", "label": lbl or product_name})
        if len(metrics) < 3:
            fb_m = (
                [
                    {"value": "3x", "label": "Faster setup"},
                    {"value": "100%", "label": "Synced live"},
                    {"value": "1-Click", "label": "Ready to use"},
                ]
                if is_en
                else [
                    {"value": "3x", "label": "Nhanh hơn"},
                    {"value": "100%", "label": "Đồng bộ mượt"},
                    {"value": "1 Bước", "label": "Sẵn sàng ngay"},
                ]
            )
            while len(metrics) < 3:
                metrics.append(fb_m[len(metrics) % len(fb_m)])
        data["metrics"] = metrics[:3]
    elif st == "versus_compare":
        data["old_title"] = str(
            data.get("old_title") or ("Old Way" if is_en else "Cách làm cũ")
        ).strip()[:20]
        data["new_title"] = str(
            data.get("new_title") or (f"With {product_name}" if is_en else f"Với {product_name}")
        ).strip()[:22]
        default_old = (
            ["Scattered tools", "Manual copy-paste", "Hours wasted"]
            if is_en
            else ["Công cụ rời rạc", "Thao tác thủ công", "Tốn nhiều giờ"]
        )
        default_new = (
            ["All in one place", "Automated flow", "Done in minutes"]
            if is_en
            else ["Gọn trong 1 nơi", "Tự động mượt mà", "Xong trong vài phút"]
        )
        data["old_items"] = _clean_list_str(
            data.get("old_items"), default_old, limit=3, max_chars=24
        )
        data["new_items"] = _clean_list_str(
            data.get("new_items"), default_new, limit=3, max_chars=24
        )
    elif st == "steps_flow":
        raw_steps = data.get("steps")
        steps: list[dict[str, str]] = []
        if isinstance(raw_steps, list):
            for idx_s, s_item in enumerate(raw_steps[:3], start=1):
                if isinstance(s_item, dict):
                    t = str(s_item.get("title") or "").strip()[:24]
                    b = str(s_item.get("body") or "").strip()[:36]
                    if t:
                        steps.append({"num": f"0{idx_s}", "title": t, "body": b})
        if len(steps) < 3:
            fb_s = (
                [
                    {"num": "01", "title": "Connect", "body": "Start in seconds"},
                    {"num": "02", "title": "Customize", "body": "Tailor to your needs"},
                    {"num": "03", "title": "Launch", "body": "Share & scale fast"},
                ]
                if is_en
                else [
                    {"num": "01", "title": "Bắt đầu", "body": "Thiết lập trong vài giây"},
                    {"num": "02", "title": "Tùy chỉnh", "body": "Khớp đúng nhu cầu thật"},
                    {"num": "03", "title": "Hoàn tất", "body": "Chia sẻ và tăng tốc ngay"},
                ]
            )
            while len(steps) < 3:
                steps.append(fb_s[len(steps) % len(fb_s)])
        data["steps"] = steps[:3]
    elif st == "quote_spotlight":
        data["quote"] = str(
            data.get("quote")
            or (
                f"{product_name} turns hours of busywork into one clean flow."
                if is_en
                else f"{product_name} biến hàng giờ việc rườm rà thành một quy trình siêu gọn."
            )
        ).strip()[:96]
        data["author"] = str(
            data.get("author")
            or (f"Verified · {product_name}" if is_en else f"Điểm nổi bật · {product_name}")
        ).strip()[:32]
    elif st == "cta_outro":
        data["domain"] = str(data.get("domain") or domain).strip()[:36]
        data["cta_badge"] = str(
            data.get("cta_badge") or ("Try free today" if is_en else "Trải nghiệm miễn phí ngay")
        ).strip()[:32]

    return {
        "scene_id": str(scene.get("scene_id") or f"eh{index:02d}_{st}"),
        "scene_type": st,
        "headline": headline,
        "accent_word": accent_word,
        "narration": narration,
        "pose": pose,
        "duration_s": dur,
        "data": data,
    }


def build_fallback_explainer_scenes(
    *,
    compact_pkb: dict[str, Any],
    domain: str,
    format_length: str = "standard",
    language: str = "vi",
    aspect_ratio: str = "9:16",
    blueprint: tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    """Tạo kịch bản dự phòng chất lượng cao 100% bám dữ liệu PKB thật khi LLM không khả dụng."""
    name = str(compact_pkb.get("name") or domain or "Sản phẩm").strip()
    tagline = str(compact_pkb.get("tagline") or "").strip()
    feats = [
        str(f.get("name") or "").strip()
        for f in (compact_pkb.get("features") or [])
        if isinstance(f, dict) and str(f.get("name") or "").strip()
    ]
    use_cases = [str(u).strip() for u in (compact_pkb.get("use_cases") or []) if str(u).strip()]
    usps = [str(u).strip() for u in (compact_pkb.get("usp") or []) if str(u).strip()]
    plans = [p for p in (compact_pkb.get("pricing_plans") or []) if isinstance(p, dict)]
    has_free = bool(compact_pkb.get("has_free_tier"))

    is_en = language == "en"
    resolved_blueprint = blueprint or EXPLAINER_FORMAT_BLUEPRINTS.get(
        format_length, EXPLAINER_FORMAT_BLUEPRINTS["standard"]
    )

    f1 = feats[0] if len(feats) > 0 else ("Smart Workflow" if is_en else "Quy trình thông minh")
    f2 = feats[1] if len(feats) > 1 else ("Instant Sync" if is_en else "Đồng bộ tức thì")
    f3 = feats[2] if len(feats) > 2 else ("Clean Dashboard" if is_en else "Giao diện trực quan")
    f4 = feats[3] if len(feats) > 3 else ("Fast Export" if is_en else "Xuất kết quả nhanh")

    fan_cards: list[dict[str, str]] = []
    for idx, src in enumerate((feats + use_cases)[:5]):
        fan_cards.append(
            {
                "title": src[:22],
                "subtitle": (
                    usps[idx][:34]
                    if idx < len(usps)
                    else ("Built-in ready" if is_en else "Tích hợp sẵn")
                ),
            }
        )

    plan_words = [str(p.get("name") or "").strip() for p in plans if p.get("name")]
    if has_free and ("Free" not in plan_words and "Miễn phí" not in plan_words):
        plan_words.insert(0, "Free" if is_en else "Miễn phí")
    flip_words = (plan_words + feats)[:4] or (
        ["Fast", "Simple", "Smart", "Free"]
        if is_en
        else ["Nhanh gọn", "Thông minh", "Tiện lợi", "Miễn phí"]
    )

    templates_vi: dict[str, dict[str, Any]] = {
        "comment_pills": {
            "headline": f"Ai cũng đang hỏi về {name}?",
            "accent_word": name,
            "narration": (
                f"Dạo gần đây ai cũng nhắc tới {name}. "
                "Mọi người hỏi rất nhiều xem công cụ này làm được gì."
            ),
            "pose": "chest_hand",
            "data": {
                "pills": [
                    "xin link với 🙏",
                    "dùng dễ không?",
                    "cần gấp luôn 🔥",
                    f"{name} đỉnh thật",
                ]
            },
        },
        "chaos_terminal": {
            "headline": "Đừng mất cả buổi loay hoay nữa",
            "accent_word": "loay hoay",
            "narration": (
                "Cách làm cũ phải mở hàng chục công cụ rời rạc, "
                "thao tác thủ công vừa chậm vừa dễ sót việc."
            ),
            "pose": "head_scratch",
            "data": {
                "chips": [
                    "20 tab mở",
                    "copy tay",
                    "file rời rạc",
                    "thiếu đồng bộ",
                    "trễ tiến độ",
                    "rối cấu hình",
                ],
                "terminal_cmd": "$ cach-lam-cu --thu-cong",
                "terminal_errors": [
                    "lỗi: quá nhiều bước lặp lại",
                    "lỗi: tốn hàng giờ mỗi tuần",
                    "đang thử lại (3/9)...",
                ],
            },
        },
        "typing_prompt": {
            "headline": "Chỉ cần MỘT bước gọn gàng",
            "accent_word": "MỘT",
            "narration": (
                f"Với {name}, bạn chỉ cần bắt đầu đúng một chỗ duy nhất: {tagline or f1}."
            ),
            "pose": "point_up",
            "data": {
                "prompt_text": (tagline or f"Bắt đầu {f1} cùng {name} nhanh hơn gấp nhiều lần")[
                    :84
                ],
                "badge": name,
            },
        },
        "checklist_preview": {
            "headline": f"{name} lo trọn mọi thứ",
            "accent_word": "trọn",
            "narration": (
                f"Hệ thống xử lý gọn từ {f1}, {f2}, {f3} cho tới {f4} hoàn toàn mạch lạc."
            ),
            "pose": "point_up",
            "data": {
                "preview_label": f"{name} đang vận hành...",
                "items": [f1[:26], f2[:26], f3[:26], f4[:26]],
            },
        },
        "fan_deck": {
            "headline": "Đủ mọi nhu cầu thực tế",
            "accent_word": "thực tế",
            "narration": (
                f"Dù bạn cần {f1} hay {f2}, mọi không gian làm việc "
                "đều đã sẵn sàng ngay trên giao diện chính."
            ),
            "pose": "open_both",
            "data": {"cards": fan_cards},
        },
        "word_flip": {
            "headline": "Linh hoạt theo đúng cách bạn cần",
            "accent_word": "bạn cần",
            "narration": (
                f"Từ cá nhân đến đội nhóm, {name} thích nghi linh hoạt theo nhịp làm việc của bạn."
            ),
            "pose": "wave_hi",
            "data": {"words": flip_words},
        },
        "chat_demo": {
            "headline": "Muốn chỉnh gì? Chỉ cần nói",
            "accent_word": "nói",
            "narration": (
                f"Cần tinh chỉnh nhanh hay kiểm tra kết quả? "
                f"{name} phản hồi trực quan ngay lập tức."
            ),
            "pose": "chest_hand",
            "data": {
                "user_msg": f"Giúp mình tối ưu {f1[:28]} ngay nhé",
                "reply_sender": name,
                "reply_msg": "Xong ngay rồi! Mời bạn xem kết quả.",
            },
        },
        "platform_checks": {
            "headline": "Đồng bộ mượt trên mọi nơi",
            "accent_word": "mọi nơi",
            "narration": (
                "Dữ liệu luôn cập nhật xuyên suốt, sẵn sàng chia sẻ và triển khai bất cứ lúc nào."
            ),
            "pose": "open_both",
            "data": {
                "card_title": f"{name} · Đã đồng bộ",
                "card_sub": (usps[0] if usps else "Hoạt động mượt mà tức thì")[:40],
                "tiles": ["Web", "Di động", "Đội nhóm"],
            },
        },
        "metric_cards": {
            "headline": f"Điểm sáng nổi bật của {name}",
            "accent_word": name,
            "narration": f"{name} giúp rút gọn thao tác, đồng bộ mượt và sẵn sàng dùng ngay.",
            "pose": "open_both",
            "data": {
                "metrics": [
                    {"value": f"{max(3, len(feats))}+", "label": "Tính năng lõi"},
                    {
                        "value": "0đ" if has_free else "Nhanh",
                        "label": "Gói khởi đầu" if has_free else "Thiết lập tức thì",
                    },
                    {"value": "100%", "label": "Trực quan dễ dùng"},
                ]
            },
        },
        "versus_compare": {
            "headline": f"Khác biệt rõ rệt với {name}",
            "accent_word": "rõ rệt",
            "narration": (
                f"Thay vì thao tác thủ công rời rạc, "
                f"{name} gom gọn {f1} và {f2} vào một luồng mượt."
            ),
            "pose": "head_scratch",
            "data": {
                "old_title": "Cách cũ",
                "new_title": name,
                "old_items": ["Công cụ rời rạc", "Lặp lại thủ công", "Dễ trễ tiến độ"],
                "new_items": [f1[:22], f2[:22], f3[:22]],
            },
        },
        "steps_flow": {
            "headline": "Chỉ 3 bước để bắt đầu",
            "accent_word": "3 bước",
            "narration": (
                f"Bạn chỉ cần mở {name}, chọn {f1} và để hệ thống xử lý gọn phần còn lại."
            ),
            "pose": "point_up",
            "data": {
                "steps": [
                    {"num": "01", "title": f1[:22], "body": "Bắt đầu nhanh trong vài giây"},
                    {"num": "02", "title": f2[:22], "body": "Tùy chỉnh theo đúng nhu cầu"},
                    {"num": "03", "title": f3[:22], "body": "Hoàn tất và chia sẻ ngay"},
                ]
            },
        },
        "quote_spotlight": {
            "headline": "Vì sao người dùng thích ngay?",
            "accent_word": "thích ngay",
            "narration": (
                usps[0]
                if usps
                else (tagline or f"{name} giúp công việc hằng ngày nhẹ nhàng hơn hẳn.")
            ),
            "pose": "chest_hand",
            "data": {
                "quote": (
                    usps[0]
                    if usps
                    else (tagline or f"{name} giúp tối ưu {f1} nhanh gọn và trực quan.")
                )[:92],
                "author": f"Điểm nhấn · {name}",
            },
        },
        "cta_outro": {
            "headline": "Bắt đầu miễn phí ngay hôm nay" if has_free else f"Trải nghiệm {name} ngay",
            "accent_word": "miễn phí" if has_free else "ngay",
            "narration": (
                f"Không cần cài đặt phức tạp. Truy cập {domain} để dùng thử {name} ngay hôm nay."
            ),
            "pose": "wave_hi",
            "data": {
                "domain": domain,
                "cta_badge": "Dùng thử miễn phí" if has_free else "Khám phá ngay",
            },
        },
    }

    templates_en: dict[str, dict[str, Any]] = {
        "comment_pills": {
            "headline": f"Everyone keeps asking about {name}?",
            "accent_word": name,
            "narration": (
                f"Everyone is talking about {name} lately — "
                "and asking how it makes daily work this effortless."
            ),
            "pose": "chest_hand",
            "data": {"pills": ["link pls 🙏", "what app is this?", "need this 🔥", "send it bro"]},
        },
        "chaos_terminal": {
            "headline": "Skip the messy manual setup",
            "accent_word": "messy",
            "narration": (
                "You do not need ten disconnected tools and a whole weekend "
                "of manual setup just to get started."
            ),
            "pose": "head_scratch",
            "data": {
                "chips": [
                    "20 tabs",
                    "manual copy",
                    "config.yaml",
                    "broken sync",
                    "slow tools",
                    "retrying",
                ],
                "terminal_cmd": "$ legacy-workflow --manual",
                "terminal_errors": [
                    "error: too many manual steps",
                    "error: hours lost on setup",
                    "retrying (3 of 9)...",
                ],
            },
        },
        "typing_prompt": {
            "headline": "Just start with ONE step",
            "accent_word": "ONE",
            "narration": (f"With {name}, you kick things off in one clean place: {tagline or f1}."),
            "pose": "point_up",
            "data": {
                "prompt_text": (tagline or f"Streamline {f1} with {name} in seconds")[:84],
                "badge": name,
            },
        },
        "checklist_preview": {
            "headline": f"{name} handles it all",
            "accent_word": "all",
            "narration": (
                f"It brings {f1}, {f2}, {f3}, and {f4} together automatically in one smooth flow."
            ),
            "pose": "point_up",
            "data": {
                "preview_label": f"{name} in action...",
                "items": [f1[:26], f2[:26], f3[:26], f4[:26]],
            },
        },
        "fan_deck": {
            "headline": "Built for every workflow",
            "accent_word": "every",
            "narration": (
                f"From {f1} to {f2}, every workflow stays sharp, fast, and ready inside {name}."
            ),
            "pose": "open_both",
            "data": {"cards": fan_cards},
        },
        "word_flip": {
            "headline": "Adapts right to your style",
            "accent_word": "your style",
            "narration": (
                f"Whether solo or with a team, {name} scales cleanly around how you work."
            ),
            "pose": "wave_hi",
            "data": {"words": flip_words},
        },
        "chat_demo": {
            "headline": "Want to tweak it? Just ask",
            "accent_word": "ask",
            "narration": (
                f"Need a quick change or instant update? {name} keeps everything effortless."
            ),
            "pose": "chest_hand",
            "data": {
                "user_msg": f"Optimize {f1[:28]} right now",
                "reply_sender": name,
                "reply_msg": "Done. Take a look.",
            },
        },
        "platform_checks": {
            "headline": "Synced everywhere on schedule",
            "accent_word": "schedule",
            "narration": (
                "Everything stays synced across your favorite platforms without lifting a finger."
            ),
            "pose": "open_both",
            "data": {
                "card_title": f"{name} · Live & Synced",
                "card_sub": (usps[0] if usps else "Ready across every device")[:40],
                "tiles": ["Web", "Mobile", "Team"],
            },
        },
        "metric_cards": {
            "headline": f"Why teams switch to {name}",
            "accent_word": name,
            "narration": f"{name} packs core workflows into one fast, clean experience.",
            "pose": "open_both",
            "data": {
                "metrics": [
                    {"value": f"{max(3, len(feats))}+", "label": "Core features"},
                    {
                        "value": "Free" if has_free else "Fast",
                        "label": "Starter tier" if has_free else "Instant setup",
                    },
                    {"value": "100%", "label": "Ready to scale"},
                ]
            },
        },
        "versus_compare": {
            "headline": f"See the shift with {name}",
            "accent_word": "shift",
            "narration": (
                f"Instead of juggling disconnected apps, {name} unifies {f1} and {f2} seamlessly."
            ),
            "pose": "head_scratch",
            "data": {
                "old_title": "Old Way",
                "new_title": name,
                "old_items": ["Scattered tools", "Manual handoffs", "Hours wasted"],
                "new_items": [f1[:22], f2[:22], f3[:22]],
            },
        },
        "steps_flow": {
            "headline": "Up and running in 3 steps",
            "accent_word": "3 steps",
            "narration": (
                f"Open {name}, set up {f1}, and let everything stay organized automatically."
            ),
            "pose": "point_up",
            "data": {
                "steps": [
                    {"num": "01", "title": f1[:22], "body": "Get started in seconds"},
                    {"num": "02", "title": f2[:22], "body": "Adapt to your workflow"},
                    {"num": "03", "title": f3[:22], "body": "Ship results faster"},
                ]
            },
        },
        "quote_spotlight": {
            "headline": "Built to feel effortless",
            "accent_word": "effortless",
            "narration": (
                usps[0]
                if usps
                else (tagline or f"{name} keeps every project clear and effortless.")
            ),
            "pose": "chest_hand",
            "data": {
                "quote": (
                    usps[0] if usps else (tagline or f"{name} turns {f1} into one effortless flow.")
                )[:92],
                "author": f"Highlight · {name}",
            },
        },
        "cta_outro": {
            "headline": "Start free today" if has_free else f"Try {name} today",
            "accent_word": "free" if has_free else name,
            "narration": (
                f"No messy setup, no wasted hours. Visit {domain} to get started with {name} today."
            ),
            "pose": "wave_hi",
            "data": {
                "domain": domain,
                "cta_badge": "Start free today" if has_free else "Explore now",
            },
        },
    }

    bank = templates_en if is_en else templates_vi
    out: list[dict[str, Any]] = []
    for idx, st in enumerate(resolved_blueprint, start=1):
        raw = dict(bank[st])
        raw["scene_id"] = f"eh{idx:02d}_{st}"
        raw["scene_type"] = st
        out.append(
            sanitize_explainer_scene(
                raw,
                index=idx,
                expected_type=st,
                product_name=name,
                domain=domain,
                language=language,
                aspect_ratio=aspect_ratio,
            )
        )
    return out


async def generate_explainer_host_script(
    *,
    pkb: dict[str, Any],
    product: dict[str, Any],
    format_length: str = "standard",
    aspect_ratio: str = "9:16",
    language: str = "vi",
    host_gender: str = "auto",
    variation_seed: int = 1,
    detected_brand_color: str | None = None,
    previous_summary: str | None = None,
    recent_history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Gọi LLM sinh kịch bản Explainer Host + cấu hình nhân vật 2D biến hóa độc nhất."""
    fmt = format_length if format_length in EXPLAINER_FORMAT_BLUEPRINTS else "standard"
    lang = normalize_language(language, default="vi")
    ratio = "16:9" if str(aspect_ratio or "9:16").strip() == "16:9" else "9:16"
    blueprint = pick_explainer_scene_blueprint(
        format_length=fmt,
        variation_seed=max(1, int(variation_seed)),
        recent_history=recent_history,
    )

    compact = _compact_pkb(pkb)
    product_name = (
        str(compact.get("name") or "").strip()
        or str(product.get("name") or "").strip()
        or "Sản phẩm"
    )
    compact["name"] = product_name
    website_url = str(product.get("website_url") or "").strip()
    domain = _host_from_url(website_url, product_name.lower().replace(" ", "") + ".com")
    accent = normalize_hex(detected_brand_color or "#E85D2A", "#E85D2A")

    character = generate_character_profile(
        variation_seed=max(1, int(variation_seed)),
        host_gender=host_gender,
        brand_accent=accent,
        recent_history=recent_history,
        salt=f"{product.get('id') or product_name}:{fmt}:{lang}",
    )
    character["blueprint_key"] = ",".join(blueprint)

    fallback_scenes = build_fallback_explainer_scenes(
        compact_pkb=compact,
        domain=domain,
        format_length=fmt,
        language=lang,
        aspect_ratio=ratio,
        blueprint=blueprint,
    )

    if lang == "vi":
        lang_instruction = "Viết toàn bộ bằng Tiếng Việt tự nhiên, gần gũi như reviewer công nghệ."
    elif lang == "en":
        lang_instruction = "Write entirely in crisp, natural conversational English."
    else:
        lang_instruction = script_language_prompt_rule(lang)
    scene_guide = "\n".join(
        f"  {i + 1}. scene_id='eh{i + 1:02d}_{st}', scene_type='{st}', "
        f"pose='{DEFAULT_POSE_BY_SCENE[st]}'"
        for i, st in enumerate(blueprint)
    )
    system_prompt = (
        "Bạn là đạo diễn kịch bản video ngắn phong cách 'Paper Explainer Host' "
        "(nhân vật 2D trò chuyện kết hợp thẻ UI nổi). Chỉ dùng sự thật từ PKB.\n"
        f"{lang_instruction}\n"
        "Quy tắc cứng:\n"
        "- Trả về đúng danh sách scenes theo đúng thứ tự scene_type được chỉ định.\n"
        "- `headline`: cực gọn (tối đa 6-7 từ, <= 44 ký tự). "
        "`accent_word`: 1-2 từ trong `headline` để nhấn nghiêng.\n"
        "- `narration`: 1-2 câu ngắn (14-26 từ) đọc tự nhiên, mạch lạc.\n"
        "- `pose` chọn trong: rest_smile, chest_hand, head_scratch, "
        "open_both, point_up, wave_hi.\n"
        "- Cấu trúc `data` theo từng `scene_type`:\n"
        "  * comment_pills: {pills: [4 bình luận ngắn <=24 ký tự]}\n"
        "  * chaos_terminal: {chips: [6 thẻ <=18 ký tự], terminal_cmd: '$ ...', "
        "terminal_errors: [3 dòng lỗi]}\n"
        "  * typing_prompt: {prompt_text: '1 câu mẫu <=80 ký tự', badge: 'tên'}\n"
        "  * checklist_preview: {preview_label: 'nhãn', items: [4 tính năng PKB]}\n"
        "  * fan_deck: {cards: [4-5 object {title, subtitle} từ PKB]}\n"
        "  * word_flip: {words: [4 từ khóa ngắn <=18 ký tự]}\n"
        "  * chat_demo: {user_msg: 'yêu cầu', reply_sender: 'tên', reply_msg: 'đáp'}\n"
        "  * platform_checks: {card_title: 'tiêu đề', card_sub: 'mô tả', "
        "tiles: [3 nền tảng]}\n"
        "  * metric_cards: {metrics: [3 object {value, label} nêu lợi ích/số liệu thật]}\n"
        "  * versus_compare: {old_title, new_title, old_items: [3 ý], new_items: [3 ý]}\n"
        "  * steps_flow: {steps: [3 object {num, title, body} mô tả 3 bước dùng]}\n"
        "  * quote_spotlight: {quote: '1 câu USP đắt giá <=92 ký tự', author: 'nhãn ngắn'}\n"
        "  * cta_outro: {domain: 'tên miền', cta_badge: 'lời kêu gọi ngắn'}\n"
    )
    user_prompt = (
        f"Sản phẩm: {product_name} ({domain})\n"
        f"PKB: {json.dumps(compact, ensure_ascii=False)}\n"
        f"Tỷ lệ khung hình: {ratio} · Seed biến thể: #{variation_seed}\n"
        + (f"Tránh lặp lại góc tiếp cận cũ: {previous_summary}\n" if previous_summary else "")
        + f"Danh sách {len(blueprint)} scene bắt buộc:\n{scene_guide}"
    )

    scenes = fallback_scenes
    summary = (
        f"Explainer Host ({describe_character_vi(character)}) giới thiệu {product_name}."
        if lang == "vi"
        else f"Explainer Host presenting {product_name} in {len(blueprint)} beats."
    )
    used_llm = False

    try:
        llm = make_llm()
        resp = await llm.generate_json(
            step="explainer_host_script",
            system=system_prompt,
            prompt=user_prompt,
            response_schema=EXPLAINER_RESPONSE_SCHEMA,
        )
        raw_obj = resp.data if isinstance(resp.data, dict) else None
        if isinstance(raw_obj, dict) and isinstance(raw_obj.get("scenes"), list):
            raw_scenes = [s for s in raw_obj["scenes"] if isinstance(s, dict)]
            if raw_scenes:
                assembled: list[dict[str, Any]] = []
                for idx, st in enumerate(blueprint, start=1):
                    src = (
                        raw_scenes[idx - 1]
                        if idx - 1 < len(raw_scenes)
                        else fallback_scenes[idx - 1]
                    )
                    assembled.append(
                        sanitize_explainer_scene(
                            src,
                            index=idx,
                            expected_type=st,
                            product_name=product_name,
                            domain=domain,
                            language=lang,
                            aspect_ratio=ratio,
                        )
                    )
                scenes = assembled
                used_llm = True
                if isinstance(raw_obj.get("summary"), str) and raw_obj["summary"].strip():
                    summary = raw_obj["summary"].strip()[:240]
    except Exception as exc:  # noqa: BLE001
        log.warning("explainer-host LLM fallback sang PKB: %s", exc)

    return {
        "template": "explainer-host",
        "product_name": product_name,
        "domain": domain,
        "language": lang,
        "format_length": fmt,
        "aspect_ratio": ratio,
        "detected_brand_color": accent,
        "character": character,
        "character_label": describe_character_vi(character),
        "summary": summary,
        "used_llm": used_llm,
        "scenes": scenes,
    }
