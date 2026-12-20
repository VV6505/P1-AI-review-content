"""AI tạo kịch bản bài hát + storyboard hoạt hình 2D cho template `music-mv` (Music MV).

Lấy cảm hứng từ phong cách Music Edutainment / Rap-Pop Video (Trip.AI):
- Sinh cấu trúc bài hát (`composition_plan`) sẵn sàng gọi ElevenLabs Music API (vocal + lời)
  hoặc đồng bộ với file nhạc `.mp3`/`.wav` người dùng upload.
- Hỗ trợ 3 ngôn ngữ lời (`bilingual` Anh–Việt mặc định, `en`, `vi`), 5 thể loại nhạc + prompt tùy
  chỉnh, 2 độ dài (`short` ~32s và `full` ~60s), nhúng ảnh chụp sản phẩm thật vào thẻ flashcard.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any
from urllib.parse import urlparse

from worker.language_utils import language_display_name, normalize_language
from worker.m1.llm import make_llm
from worker.render.design import normalize_hex

log = logging.getLogger("worker.render.music_mv_script_gen")

MUSIC_MV_GENRES: dict[str, dict[str, Any]] = {
    "street-pop-rap": {
        "label": "Street Pop Rap (như video mẫu · 120 BPM)",
        "bpm": 120,
        "positive_global_styles": [
            "upbeat pop hip-hop",
            "catchy female lead vocals",
            "playful rap delivery",
            "call and response group chants",
            "bright plucked Asian string riff",
            "punchy 120 BPM trap pop beat",
            "modern viral TikTok jingle production",
        ],
        "negative_global_styles": [
            "slow ballad",
            "sad",
            "ambient",
            "heavy metal",
            "muddy mix",
        ],
    },
    "lofi-chill-rap": {
        "label": "Lo-fi Chill Rap (96 BPM)",
        "bpm": 96,
        "positive_global_styles": [
            "chill lo-fi hip-hop",
            "warm Rhodes electric piano chords",
            "smooth melodic rap vocals",
            "crisp dusty boom-bap snare",
            "96 BPM laid-back groove",
            "clean studio vocals",
        ],
        "negative_global_styles": [
            "screaming",
            "heavy distortion",
            "aggressive EDM",
            "muffled vocals",
        ],
    },
    "edm-hype": {
        "label": "EDM Electro-Pop Hype (126 BPM)",
        "bpm": 126,
        "positive_global_styles": [
            "high-energy electro-pop dance",
            "bright catchy synth lead",
            "energetic female pop vocals",
            "punchy four-on-the-floor kick",
            "126 BPM upbeat commercial anthem",
            "crowd chant hook",
        ],
        "negative_global_styles": [
            "slow tempo",
            "acoustic folk",
            "dark horror",
            "ambient drone",
        ],
    },
    "acoustic-jingle": {
        "label": "Acoustic Pop Jingle (114 BPM)",
        "bpm": 114,
        "positive_global_styles": [
            "cheerful indie acoustic pop jingle",
            "bright strummed acoustic guitar",
            "handclaps and upbeat shaker",
            "warm clear commercial pop vocals",
            "114 BPM feel-good sing-along chorus",
        ],
        "negative_global_styles": [
            "heavy bass trap",
            "sad minor ballad",
            "metal distortion",
        ],
    },
    "kpop-bounce": {
        "label": "K-Pop Synth Bounce (124 BPM)",
        "bpm": 124,
        "positive_global_styles": [
            "bouncy K-pop dance pop",
            "funky synth bassline",
            "playful rhythmic pop-rap vocals",
            "sparkling synth stabs and claps",
            "124 BPM high-energy hook",
        ],
        "negative_global_styles": [
            "slow ballad",
            "lo-fi noise",
            "heavy metal",
        ],
    },
}

VALID_BG_SCENES: tuple[str, ...] = (
    "cafe-street",
    "crosswalk-city",
    "park-corner",
    "neon-studio",
)
VALID_CHARACTER_MODES: tuple[str, ...] = (
    "solo-host",
    "duo-chat",
    "crowd-party",
    "outro-recap",
)

MUSIC_MV_FORMAT_LENGTHS: dict[str, dict[str, Any]] = {
    "short": {
        "label": "Nhanh 30s (~480 credits)",
        "sections": [
            ("intro", "Intro", 6000, "cafe-street", "crowd-party"),
            ("chorus", "Chorus", 14000, "crosswalk-city", "duo-chat"),
            ("verse", "Verse", 12000, "park-corner", "solo-host"),
        ],
    },
    "full": {
        "label": "Đầy đủ 60s (~900 credits)",
        "sections": [
            ("intro", "Intro", 6000, "cafe-street", "crowd-party"),
            ("chorus_1", "Chorus", 13000, "crosswalk-city", "duo-chat"),
            ("verse_1", "Verse", 15000, "park-corner", "solo-host"),
            ("chorus_2", "Chorus 2", 13000, "cafe-street", "crowd-party"),
            ("outro", "Outro", 13000, "neon-studio", "outro-recap"),
        ],
    },
}

MUSIC_MV_SCRIPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["song_title", "summary", "sections", "recap_items"],
    "properties": {
        "song_title": {"type": "string", "maxLength": 64},
        "summary": {"type": "string", "maxLength": 220},
        "sections": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["section_name", "lines", "flashcard", "speech_bubbles"],
                "properties": {
                    "section_name": {"type": "string", "maxLength": 24},
                    "lines": {
                        "type": "array",
                        "items": {"type": "string", "maxLength": 90},
                    },
                    "flashcard": {
                        "type": "object",
                        "required": ["title", "subtitle", "highlight"],
                        "properties": {
                            "title": {"type": "string", "maxLength": 42},
                            "subtitle": {"type": "string", "maxLength": 72},
                            "highlight": {"type": "string", "maxLength": 28},
                        },
                    },
                    "speech_bubbles": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["speaker", "text"],
                            "properties": {
                                "speaker": {"type": "string", "enum": ["left", "right"]},
                                "text": {"type": "string", "maxLength": 30},
                            },
                        },
                    },
                },
            },
        },
        "recap_items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["label", "detail"],
                "properties": {
                    "label": {"type": "string", "maxLength": 36},
                    "detail": {"type": "string", "maxLength": 70},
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


def _compact_pkb_for_song(pkb: dict[str, Any]) -> dict[str, Any]:
    raw_identity = pkb.get("identity")
    identity: dict[str, Any] = raw_identity if isinstance(raw_identity, dict) else {}
    id_name = identity.get("name")
    id_tag = identity.get("tagline")
    features = [
        {
            "name": str(f.get("name") or "").strip()[:48],
            "description": str(f.get("description") or "").strip()[:120],
        }
        for f in (pkb.get("features") or [])[:6]
        if isinstance(f, dict) and str(f.get("name") or f.get("description") or "").strip()
    ]
    raw_pricing = pkb.get("pricing")
    pricing: dict[str, Any] = raw_pricing if isinstance(raw_pricing, dict) else {}
    plans = [
        {
            "name": str(p.get("name") or "").strip()[:28],
            "price": p.get("list_price"),
            "currency": p.get("currency"),
        }
        for p in (pricing.get("plans") or [])[:4]
        if isinstance(p, dict)
    ]
    usps = [
        str(u.get("text") or "").strip()[:100]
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


def _extract_price_summary(compact: dict[str, Any]) -> tuple[str, str]:
    plans = compact.get("pricing_plans") or []
    free_txt = "Free plan"
    paid_txt = "Pro upgrade"
    for p in plans:
        price = p.get("price")
        name = str(p.get("name") or "").strip()
        cur = "$" if str(p.get("currency") or "").upper() == "USD" else ""
        if price == 0:
            free_txt = f"{name or 'Free'} {cur}0".strip()
        elif price is not None and paid_txt == "Pro upgrade":
            paid_txt = f"{name or 'Pro'} {cur}{price}".strip()
    return free_txt, paid_txt


def _local_styles_for_section(section_name: str, genre_key: str) -> tuple[list[str], list[str]]:
    low = section_name.lower()
    if "intro" in low:
        return ["energetic hype intro", "catchy instrumental riff", "clap beat"], ["slow"]
    if "chorus" in low:
        return (
            ["catchy sing-along chorus", "call and response", "crowd backing vocals"],
            ["whisper", "flat"],
        )
    if "outro" in low:
        return ["uplifting vocal finale", "crowd cheer", "clean rhythmic ending"], ["abrupt cut"]
    if genre_key == "lofi-chill-rap":
        return ["smooth melodic rap verse", "warm keys", "relaxed groove"], ["harsh"]
    return ["bouncy rhythmic rap verse", "crisp snare", "playful vocal flow"], ["slow"]


def build_composition_plan(
    sections: list[dict[str, Any]],
    *,
    music_genre: str = "street-pop-rap",
    custom_music_prompt: str | None = None,
) -> dict[str, Any]:
    """Tạo `composition_plan` hợp lệ cho ElevenLabs `POST /v1/music` từ danh sách section."""
    genre_key = music_genre if music_genre in MUSIC_MV_GENRES else "street-pop-rap"
    genre_cfg = MUSIC_MV_GENRES[genre_key]
    pos_global = list(genre_cfg["positive_global_styles"])
    neg_global = list(genre_cfg["negative_global_styles"])
    if custom_music_prompt and custom_music_prompt.strip():
        pos_global = [custom_music_prompt.strip()[:120], *pos_global[:5]]

    plan_sections: list[dict[str, Any]] = []
    for sc in sections:
        sec_name = str(sc.get("section_name") or "Section").strip()[:28]
        dur_ms = max(4000, min(25000, int(sc.get("duration_ms") or 10000)))
        raw_lines = sc.get("lines")
        lines = [
            " ".join(str(line or "").strip().split())[:100]
            for line in (raw_lines if isinstance(raw_lines, list) else [])
            if str(line or "").strip()
        ]
        if not lines:
            lines = [f"{sec_name}! Let's go!"]
        pos_loc, neg_loc = _local_styles_for_section(sec_name, genre_key)
        plan_sections.append(
            {
                "section_name": sec_name,
                "duration_ms": dur_ms,
                "positive_local_styles": pos_loc,
                "negative_local_styles": neg_loc,
                "lines": lines,
            }
        )
    return {
        "positive_global_styles": pos_global,
        "negative_global_styles": neg_global,
        "sections": plan_sections,
    }


def build_music_prompt_fallback(
    sections: list[dict[str, Any]],
    *,
    music_genre: str = "street-pop-rap",
    custom_music_prompt: str | None = None,
) -> str:
    """Tạo text prompt fallback cho ElevenLabs `/v1/music` nếu cần chạy chế độ prompt đơn."""
    genre_key = music_genre if music_genre in MUSIC_MV_GENRES else "street-pop-rap"
    genre_cfg = MUSIC_MV_GENRES[genre_key]
    style_str = (
        custom_music_prompt.strip()[:140]
        if custom_music_prompt and custom_music_prompt.strip()
        else ", ".join(genre_cfg["positive_global_styles"][:5])
    )
    chunks: list[str] = [style_str + "."]
    for sc in sections:
        name = str(sc.get("section_name") or "Verse").strip()
        lines = [str(x).strip() for x in (sc.get("lines") or []) if str(x).strip()]
        if lines:
            chunks.append(f"[{name}] " + " ".join(lines))
    return " ".join(chunks)[:1800]


def _fallback_music_mv_fields(
    compact: dict[str, Any],
    *,
    product_name: str,
    host: str,
    format_length: str,
    language: str,
) -> dict[str, Any]:
    feats = compact.get("features") or []
    f1 = str(feats[0].get("name") or "Smart workflow") if len(feats) > 0 else "Smart workflow"
    f2 = str(feats[1].get("name") or "Team sync") if len(feats) > 1 else "Team sync"
    f3 = str(feats[2].get("name") or "Daily view") if len(feats) > 2 else "Daily view"
    free_txt, paid_txt = _extract_price_summary(compact)
    usps = compact.get("usp") or []
    usp_short = str(usps[0])[:48] if usps else f"Built for speed with {product_name}"

    if language == "vi":
        sec_map = {
            "Intro": [
                f"Yo! {product_name} tới rồi! Bật beat lên! Let's go!",
            ],
            "Chorus": [
                f"Việc chất đống? Mở {product_name} lên ngay!",
                f"{f1}, gọn gàng trong một chạm!",
                f"{free_txt} để thử, {paid_txt} cực đã!",
                f"Hey! Hey! Nhẹ đầu cùng {product_name}!",
            ],
            "Verse": [
                f"Sáng mở máy xem {f1}, chẳng còn sợ quên việc",
                f"Thêm {f2} cùng cả team, lịch trình luôn rõ nét",
                f"Đổi ngay sang {f3}, việc khó hóa nhẹ tênh",
                f"{product_name} chuẩn gu, làm việc cực nhanh!",
            ],
            "Chorus 2": [
                f"Việc chất đống? Mở {product_name} lên ngay!",
                f"{f1}, gọn gàng trong một chạm!",
                f"{free_txt} để thử, {paid_txt} cực đã!",
                f"Hey! Hey! Nhẹ đầu cùng {product_name}!",
            ],
            "Outro": [
                f"Ba điểm chất từ {product_name}: nhanh, gọn, rõ ràng!",
                f"Vào ngay {host}, trải nghiệm hôm nay!",
                "Let's go!",
            ],
        }
        recap = [
            {"label": f1[:32], "detail": f"Tính năng trọng tâm trên {product_name}"},
            {"label": f2[:32], "detail": "Giữ nhịp công việc mượt mà mỗi ngày"},
            {"label": f"{free_txt} · {paid_txt}"[:34], "detail": f"Xem chi tiết tại {host}"},
        ]
    elif language == "en":
        sec_map = {
            "Intro": [
                f"Yo! Meet {product_name}! Turn it up! Let's go!",
            ],
            "Chorus": [
                f"Too many tasks? We say {product_name}!",
                f"Clean and fast with {f1}!",
                f"Start with {free_txt}, level up with {paid_txt}!",
                "Hey! Hey! Clear your mind today!",
            ],
            "Verse": [
                f"Open up the screen, {f1} locks it in tight",
                f"Switch to {f2}, yeah the whole week feels right",
                f"Keep the team aligned with {f3} every day",
                f"{product_name} keeps the chaos far away!",
            ],
            "Chorus 2": [
                f"Too many tasks? We say {product_name}!",
                f"Clean and fast with {f1}!",
                f"Start with {free_txt}, level up with {paid_txt}!",
                "Hey! Hey! Clear your mind today!",
            ],
            "Outro": [
                f"{product_name}! Fast, clean, ready to roll!",
                f"Check out {host} right now! Let's go!",
            ],
        }
        recap = [
            {"label": f1[:32], "detail": f"Core workflow inside {product_name}"},
            {"label": f2[:32], "detail": usp_short[:64]},
            {"label": f"{free_txt} · {paid_txt}"[:34], "detail": f"Try it at {host}"},
        ]
    else:  # bilingual EN-VI (default Trip.AI vibe)
        sec_map = {
            "Intro": [
                f"Yo! {product_name} review! Turn it up! Let's go!",
            ],
            "Chorus": [
                f"Too many tasks? We say {product_name}!",
                f"Gọn gàng ngay! With {f1}!",
                f"Start with {free_txt}, upgrade {paid_txt}!",
                "Hey! Hey! Nhẹ đầu mỗi ngày!",
            ],
            "Verse": [
                f"Open up the app, {f1} hits right on time",
                f"Keep your week clean with {f2}, bottom line",
                f"Share the board, {f3} keeps the whole team tight",
                f"{product_name} on deck, làm việc thật chill tonight!",
            ],
            "Chorus 2": [
                f"Too many tasks? We say {product_name}!",
                f"Gọn gàng ngay! With {f1}!",
                f"Start with {free_txt}, upgrade {paid_txt}!",
                "Hey! Hey! Nhẹ đầu mỗi ngày!",
            ],
            "Outro": [
                f"{product_name}! Nhanh, gọn, rõ ràng!",
                f"Try it at {host}! Peace out! Let's go!",
            ],
        }
        recap = [
            {"label": f1[:32], "detail": f"Điểm nhấn nổi bật của {product_name}"},
            {"label": f2[:32], "detail": usp_short[:64]},
            {"label": f"{free_txt} · {paid_txt}"[:34], "detail": f"Khám phá ngay tại {host}"},
        ]

    layout = MUSIC_MV_FORMAT_LENGTHS.get(format_length, MUSIC_MV_FORMAT_LENGTHS["short"])
    sections: list[dict[str, Any]] = []
    for _, sec_name, _, _, _ in layout["sections"]:
        fc_title = f1 if sec_name in {"Intro", "Chorus"} else (f2 if "Verse" in sec_name else host)
        fc_sub = (
            usp_short
            if sec_name in {"Intro", "Chorus"}
            else (f"{free_txt} · {paid_txt}" if "Outro" in sec_name else f3)
        )
        bubbles = (
            [{"speaker": "left", "text": f"{free_txt}?"}, {"speaker": "right", "text": paid_txt}]
            if "Chorus" in sec_name
            else [{"speaker": "left", "text": f"{product_name}!"}]
        )
        sections.append(
            {
                "section_name": sec_name,
                "lines": sec_map.get(sec_name, sec_map["Chorus"]),
                "flashcard": {
                    "title": fc_title[:40],
                    "subtitle": fc_sub[:68],
                    "highlight": (paid_txt if "Chorus" in sec_name else product_name)[:26],
                },
                "speech_bubbles": bubbles,
            }
        )

    return {
        "song_title": f"{product_name} · Review Anthem",
        "summary": f"Music MV ({format_length}, {language}) review {product_name}.",
        "sections": sections,
        "recap_items": recap,
    }


def _assemble_music_mv_sections(
    raw_fields: dict[str, Any],
    *,
    fallback_fields: dict[str, Any],
    format_length: str,
) -> list[dict[str, Any]]:
    layout = MUSIC_MV_FORMAT_LENGTHS.get(format_length, MUSIC_MV_FORMAT_LENGTHS["short"])
    raw_secs_val = raw_fields.get("sections")
    raw_secs: list[Any] = raw_secs_val if isinstance(raw_secs_val, list) else []
    fb_secs_val = fallback_fields.get("sections")
    fb_secs: list[Any] = fb_secs_val if isinstance(fb_secs_val, list) else []
    assembled: list[dict[str, Any]] = []
    for idx, (sec_id, sec_name, dur_ms, bg_scene, char_mode) in enumerate(layout["sections"]):
        src = raw_secs[idx] if idx < len(raw_secs) and isinstance(raw_secs[idx], dict) else None
        fb: dict[str, Any] = (
            fb_secs[idx] if idx < len(fb_secs) and isinstance(fb_secs[idx], dict) else {}
        )
        src_lines = src.get("lines") if isinstance(src, dict) else None
        lines = [
            " ".join(str(x or "").strip().split())[:95]
            for x in (src_lines if isinstance(src_lines, list) else [])
            if str(x or "").strip()
        ]
        if not lines:
            lines = [str(x) for x in (fb.get("lines") or []) if str(x).strip()] or [
                f"{sec_name}! Let's go!"
            ]
        raw_fc = src.get("flashcard") if isinstance(src, dict) else None
        raw_fb_fc = fb.get("flashcard")
        fb_fc: dict[str, Any] = raw_fb_fc if isinstance(raw_fb_fc, dict) else {}
        fc_dict: dict[str, Any] = raw_fc if isinstance(raw_fc, dict) else fb_fc
        flashcard = {
            "title": str(fc_dict.get("title") or fb_fc.get("title") or sec_name).strip()[:42],
            "subtitle": str(fc_dict.get("subtitle") or fb_fc.get("subtitle") or "").strip()[:72],
            "highlight": str(fc_dict.get("highlight") or fb_fc.get("highlight") or "").strip()[:28],
            "show_product_image": sec_id not in {"intro", "outro"},
        }
        raw_bubbles = src.get("speech_bubbles") if isinstance(src, dict) else None
        bubbles: list[dict[str, str]] = []
        for b in raw_bubbles if isinstance(raw_bubbles, list) else []:
            if isinstance(b, dict) and str(b.get("text") or "").strip():
                speaker = "right" if str(b.get("speaker") or "").lower() == "right" else "left"
                bubbles.append({"speaker": speaker, "text": str(b["text"]).strip()[:30]})
        if not bubbles and isinstance(fb.get("speech_bubbles"), list):
            bubbles = list(fb["speech_bubbles"])[:2]

        assembled.append(
            {
                "id": f"mv{idx + 1:02d}_{sec_id}",
                "section_name": str(
                    (src.get("section_name") if isinstance(src, dict) else None) or sec_name
                ).strip()[:24],
                "duration_ms": dur_ms,
                "bg_scene": bg_scene,
                "character_mode": char_mode,
                "lines": lines[:5],
                "flashcard": flashcard,
                "speech_bubbles": bubbles[:2],
            }
        )
    return assembled


async def generate_music_mv_script(
    *,
    product: dict[str, Any],
    pkb: dict[str, Any],
    music_genre: str = "street-pop-rap",
    custom_music_prompt: str | None = None,
    format_length: str = "short",
    language: str = "bilingual",
    variation_seed: int = 1,
    previous_summary: str | None = None,
    detected_brand_color: str | None = None,
) -> dict[str, Any]:
    """Sinh kịch bản bài hát Music MV (`composition_plan` + `sections` + `recap_items`) từ PKB."""
    genre_key = music_genre if music_genre in MUSIC_MV_GENRES else "street-pop-rap"
    fmt = format_length if format_length in MUSIC_MV_FORMAT_LENGTHS else "short"
    raw_lang = str(language or "bilingual").strip().lower()
    lang = "bilingual" if raw_lang == "bilingual" else normalize_language(raw_lang, default="en")
    seed = max(1, min(999, int(variation_seed or 1)))

    compact = _compact_pkb_for_song(pkb)
    product_name = (
        str(product.get("name") or "").strip() or str(compact.get("name") or "").strip() or "Brand"
    )
    website_url = str(product.get("website_url") or "").strip()
    host = _host_from_url(website_url, f"{product_name.lower().replace(' ', '')}.app")

    fallback_fields = _fallback_music_mv_fields(
        compact,
        product_name=product_name,
        host=host,
        format_length=fmt,
        language=lang,
    )

    section_spec_text = "\n".join(
        f"  {i}. {sec_name} ({dur_ms // 1000}s) — "
        + (
            "1–2 punchy hype lines"
            if sec_id == "intro"
            else (
                "3–4 catchy sing-along hook lines with real product proof/price"
                if "chorus" in sec_id
                else (
                    "2–3 closing recap & CTA lines mentioning website"
                    if sec_id == "outro"
                    else "3–4 rhythmic rap lines showcasing real product features from PKB"
                )
            )
        )
        for i, (sec_id, sec_name, dur_ms, _, _) in enumerate(
            MUSIC_MV_FORMAT_LENGTHS[fmt]["sections"], start=1
        )
    )

    if lang == "bilingual":
        lang_rule = (
            "BILINGUAL EN-VI STYLE (like viral Trip.AI Vietnam Playbook): write ~75-80% crisp, "
            "rhythmic English pop-rap lyrics so AI vocals flow effortlessly, and weave short "
            "catchy Vietnamese phrases (2–4 words like 'Gọn gàng ngay!', 'Nhẹ đầu luôn!', "
            "'Cực nhanh!') into hooks and punchlines."
        )
    elif lang == "vi":
        lang_rule = (
            "100% VIETNAMESE LYRICS: write natural, rhyming, singable Vietnamese pop-rap lines "
            "with short punchy syllables (keep exact product/feature names & real prices)."
        )
    elif lang == "en":
        lang_rule = (
            "100% ENGLISH LYRICS: write sharp, rhythmic, singable commercial pop-rap English "
            "lyrics grounded in the PKB facts."
        )
    else:
        target_name = language_display_name(lang)
        lang_rule = (
            f"100% {target_name.upper()} LYRICS: write natural, rhyming, singable pop-rap lyrics, "
            f"flashcard text, speech bubbles, and recap items strictly in {target_name} "
            "(keep exact product/brand names, URLs, and verified prices)."
        )

    system_prompt = (
        "You are a Viral Music Video Songwriter & Creative Director (Trip.AI / Duolingo TikTok "
        "Music Edutainment style).\n"
        "Turn verified product facts (PKB) into an ultra-catchy rhythmic song + animated 2D MV "
        "storyboard.\n"
        f"LANGUAGE RULE: {lang_rule}\n"
        "STRICT RULES:\n"
        "1. Every fact, feature, user count, and price MUST come strictly from PKB (never invent "
        "fake prices or fake user numbers).\n"
        "2. Keep each lyric line short & rhythmic (5–11 words max) so it fits karaoke captions "
        "cleanly and sings smoothly within the section duration.\n"
        "3. Return EXACTLY the requested number of sections in order:\n"
        f"{section_spec_text}\n"
        "4. Each section includes:\n"
        "   - `flashcard`: crisp bottom UI card (`title`, `subtitle`, `highlight`) summarizing the "
        "real feature/price shown with the product screenshot.\n"
        "   - `speech_bubbles`: 1–2 short comic callouts (`left` / `right`, <= 24 chars, e.g. "
        "'Free $0?', '50M+ users!').\n"
        "5. `recap_items`: exactly 3 short verified product takeaways for the ending card.\n"
    )
    user_prompt = (
        f"Product: {product_name} ({website_url or host})\n"
        f"Music Genre: {MUSIC_MV_GENRES[genre_key]['label']} · Length: {fmt} · Variation #{seed}\n"
        + (f"Custom Music Direction: {custom_music_prompt}\n" if custom_music_prompt else "")
        + (
            f"Previous version (make a fresh angle): {previous_summary}\n"
            if previous_summary
            else ""
        )
        + f"PKB Data:\n{json.dumps(compact, ensure_ascii=False, indent=2)}\n\n"
        "Return valid JSON matching the schema."
    )

    source = "ai"
    raw_fields: dict[str, Any] = fallback_fields
    try:
        llm = make_llm()
        res = await llm.generate_json(
            step="music_mv_script",
            system=system_prompt,
            prompt=user_prompt,
            response_schema=MUSIC_MV_SCRIPT_SCHEMA,
        )
        if isinstance(res.data, dict) and isinstance(res.data.get("sections"), list):
            raw_fields = res.data
    except Exception as exc:  # noqa: BLE001
        log.warning("music_mv_script LLM fallback (seed=%d): %s", seed, exc)
        source = "pkb_fallback"

    sections = _assemble_music_mv_sections(
        raw_fields,
        fallback_fields=fallback_fields,
        format_length=fmt,
    )
    raw_recap = raw_fields.get("recap_items")
    recap_items: list[dict[str, str]] = []
    for item in raw_recap if isinstance(raw_recap, list) else []:
        if isinstance(item, dict) and str(item.get("label") or "").strip():
            recap_items.append(
                {
                    "label": str(item["label"]).strip()[:36],
                    "detail": str(item.get("detail") or "").strip()[:70],
                }
            )
    if len(recap_items) < 3:
        recap_items = list(fallback_fields["recap_items"])[:3]

    composition_plan = build_composition_plan(
        sections,
        music_genre=genre_key,
        custom_music_prompt=custom_music_prompt,
    )
    music_prompt = build_music_prompt_fallback(
        sections,
        music_genre=genre_key,
        custom_music_prompt=custom_music_prompt,
    )
    brand_hex = normalize_hex(detected_brand_color or "#FF5733", "#FF5733")
    total_ms = sum(int(sc["duration_ms"]) for sc in sections)

    return {
        "source": source,
        "song_title": str(raw_fields.get("song_title") or fallback_fields["song_title"]).strip()[
            :64
        ],
        "summary": str(raw_fields.get("summary") or fallback_fields["summary"]).strip()[:220],
        "music_genre": genre_key,
        "custom_music_prompt": (custom_music_prompt or "").strip()[:200],
        "bpm": int(MUSIC_MV_GENRES[genre_key]["bpm"]),
        "format_length": fmt,
        "language": lang,
        "duration_ms": total_ms,
        "variation_seed": seed,
        "detected_brand_color": brand_hex,
        "has_detected_brand_color": bool(detected_brand_color and detected_brand_color.strip()),
        "music_prompt": music_prompt,
        "composition_plan": composition_plan,
        "sections": sections,
        "recap_items": recap_items[:3],
    }
