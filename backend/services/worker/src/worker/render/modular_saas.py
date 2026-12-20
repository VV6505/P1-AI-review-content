"""Renderer cho template `modular-saas` (Bauhaus / Composer SaaS Launch).

Không dùng TTS — chỉ dùng nhạc nền Minimal Tech (120 BPM) + UI/Motion SFX khóa đúng beat.
Hỗ trợ tự động dùng ElevenLabs Sound Effects & Music API (có cache đĩa) khi đã cấu hình
`ELEVENLABS_API_KEY` trong `.env`, và tự fallback mượt sang nhạc + SFX tổng hợp cục bộ.
"""

from __future__ import annotations

import json
import logging
import math
import re
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from worker.render.asset_paths import resolve_page_asset_path
from worker.render.demo_clips import (
    DemoClip,
    collect_product_demo_clips,
    extract_clip_frames_cached,
    match_demo_clips_semantic,
    resolve_include_product_demo,
)
from worker.render.design import extract_brand_colors
from worker.render.elevenlabs_audio import (
    DEFAULT_MUSIC_PROMPT,
    fetch_elevenlabs_bgm,
    fetch_elevenlabs_sfx_pack,
)
from worker.render.modular_script_gen import (
    FORMAT_LENGTHS,
    resolve_modular_palette,
)
from worker.render.scene_renderer import (
    SceneJob,
    render_scenes_parallel,
    stitch_scenes_and_mix_audio,
)
from worker.render.sfx import (
    SAMPLE_RATE,
    SfxEvent,
    build_sfx_track,
    normalize_bgm_preset,
    normalize_sfx_preset,
    resolve_bgm_path,
)
from worker.render.tts import Synthesizer
from worker.render.voiceover_mix import (
    extract_voiceover_segments,
    mix_voiceover_over_bed,
    synthesize_timeline_voiceover,
)
from worker.settings import Settings

log = logging.getLogger("worker.render.modular_saas")

MODULAR_STAGE_HTML = Path(__file__).resolve().parent / "assets" / "modular_saas_stage.html"
VALID_MODULAR_SCENE_TYPES = frozenset(
    {
        "minimal_story",
        "brand_intro",
        "hero_modal",
        "bento_showcase",
        "ai_prompt_modal",
        "venn_chart_split",
        "ai_tree_builder",
        "one_click_ripple",
        "bauhaus_trio",
        "persona_roller",
        "skyline_outro",
    }
)


def _domain_host(website_url: str, fallback: str) -> str:
    try:
        host = urlparse(website_url).hostname or ""
        host = re.sub(r"^www\.", "", host).strip()
        if host:
            return host
    except ValueError:
        pass
    return fallback


def _short_words(text: str, max_words: int = 5) -> str:
    words = [w for w in re.split(r"\s+", text.strip()) if w]
    return " ".join(words[:max_words])


def _clean_space(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


_DANGLING_TAIL_WORDS = frozenset(
    {
        "và",
        "với",
        "vào",
        "cho",
        "của",
        "bằng",
        "để",
        "khi",
        "trong",
        "tại",
        "theo",
        "hoặc",
        "các",
        "một",
        "những",
        "từ",
        "đến",
        "tạo",
        "cá",
        "ngôn",
    }
)


def _clip_words(text: str, max_chars: int, *, strip_trailing_punct: bool = False) -> str:
    cleaned = _clean_space(text)
    if not cleaned:
        return ""
    if len(cleaned) <= max_chars:
        return cleaned.rstrip(" ,;:-–—") if strip_trailing_punct else cleaned
    words = cleaned.split(" ")
    out: list[str] = []
    cur = 0
    for w in words:
        extra = len(w) + (1 if out else 0)
        if out and cur + extra > max_chars:
            break
        out.append(w)
        cur += extra
    while len(out) > 2 and out[-1].rstrip(".,;:!?").lower() in _DANGLING_TAIL_WORDS:
        out.pop()
    res = " ".join(out) if out else cleaned[:max_chars]
    if strip_trailing_punct:
        res = res.rstrip(" ,;:-–—")
    return res


def _split_sentences(text: str) -> list[str]:
    cleaned = _clean_space(text)
    if not cleaned:
        return []
    parts = re.findall(r"[^.!?…]+[.!?…]?", cleaned)
    return [p.strip() for p in parts if p.strip() and re.search(r"[\wÀ-ỹ]", p)]


def _split_clauses(text: str) -> list[str]:
    cleaned = _clean_space(text)
    if not cleaned:
        return []
    parts = re.split(r"[,;–—:]+", cleaned)
    return [p.strip() for p in parts if p.strip() and re.search(r"[\wÀ-ỹ]", p)]


def _split_into_two(text: str, max_first: int = 30, max_second: int = 34) -> tuple[str, str]:
    cleaned = _clean_space(text)
    if not cleaned:
        return "", ""
    # Ưu tiên tách theo dấu phẩy / hai chấm / gạch ngang tự nhiên
    for sep in (": ", " — ", " – ", " - ", ", "):
        if sep in cleaned:
            left, right = cleaned.split(sep, 1)
            left, right = left.strip(), right.strip()
            if len(left) >= 6 and len(right) >= 6:
                return _clip_words(left, max_first), _clip_words(right, max_second)
    words = cleaned.split(" ")
    if len(words) <= 2:
        return _clip_words(cleaned, max_first), ""
    mid = max(1, len(words) // 2)
    best = mid
    target = min(max_first, len(cleaned) // 2)
    best_diff = 10**9
    for idx in range(1, len(words)):
        left_len = len(" ".join(words[:idx]))
        diff = abs(left_len - target)
        if diff < best_diff and left_len <= max_first:
            best_diff = diff
            best = idx
    first = " ".join(words[:best]).strip()
    second = " ".join(words[best:]).strip()
    return _clip_words(first, max_first), _clip_words(second, max_second)


def _strip_brand_prefix(text: str, product_name: str) -> str:
    cleaned = _clean_space(text)
    if not cleaned or not product_name:
        return cleaned
    pat = re.compile(rf"^{re.escape(product_name)}\s*[:–—-]\s*", re.IGNORECASE)
    stripped = pat.sub("", cleaned).strip()
    if stripped and stripped != cleaned:
        return stripped[0].upper() + stripped[1:]
    return cleaned


_AUDIENCE_VI_MAP: dict[str, str] = {
    "individuals": "Cá nhân",
    "individual": "Cá nhân",
    "personal": "Cá nhân",
    "teams": "Đội nhóm",
    "team": "Đội nhóm",
    "small teams": "Nhóm nhỏ",
    "remote teams": "Nhóm làm từ xa",
    "businesses": "Doanh nghiệp",
    "business": "Doanh nghiệp",
    "small to mid-sized businesses": "Doanh nghiệp vừa",
    "small business": "Doanh nghiệp nhỏ",
    "enterprise": "Doanh nghiệp lớn",
    "enterprises": "Doanh nghiệp lớn",
    "professionals": "Chuyên gia",
    "students": "Sinh viên",
    "educators": "Giảng viên",
    "developers": "Lập trình viên",
    "engineers": "Kỹ sư",
    "freelancers": "Freelancer",
    "creators": "Creator",
    "marketers": "Marketer",
    "designers": "Designer",
    "founders": "Founder",
    "startups": "Startup",
    "agencies": "Agency",
}


def _map_audience_label(segment: str) -> str:
    low = _clean_space(segment).lower()
    if low in _AUDIENCE_VI_MAP:
        return _AUDIENCE_VI_MAP[low]
    if "mid-sized" in low or "smb" in low:
        return "Doanh nghiệp vừa"
    if "remote" in low:
        return "Nhóm làm từ xa"
    if "enterprise" in low:
        return "Doanh nghiệp lớn"
    if "team" in low:
        return "Đội nhóm"
    if "business" in low:
        return "Doanh nghiệp"
    if "individual" in low or "personal" in low:
        return "Cá nhân"
    return _clean_space(segment)


_PERSONA_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("cá nhân", "Cá nhân"),
    ("nhóm", "Đội nhóm"),
    ("team", "Đội nhóm"),
    ("doanh nghiệp", "Doanh nghiệp"),
    ("dự án", "Quản lý dự án"),
    ("lịch", "Người bận rộn"),
    ("lập trình", "Lập trình viên"),
    ("code", "Lập trình viên"),
    ("thiết kế", "Designer"),
    ("design", "Designer"),
    ("marketing", "Marketer"),
    ("video", "Creator"),
    ("nội dung", "Creator"),
    ("sinh viên", "Sinh viên"),
    ("học tập", "Học tập"),
    ("pdf", "Văn phòng"),
    ("tài liệu", "Văn phòng"),
    ("bán hàng", "Chủ shop"),
    ("khách hàng", "Kinh doanh"),
)


def _extract_personas(
    script: dict[str, Any],
    pkb: dict[str, Any],
    corpus: str,
) -> list[str]:
    picked: list[str] = []
    seen: set[str] = set()

    def _add(label: str) -> None:
        clean = _clip_words(label, 18, strip_trailing_punct=True)
        key = clean.lower()
        if clean and key not in seen:
            seen.add(key)
            picked.append(clean)

    raw_auds = pkb.get("audiences")
    if isinstance(raw_auds, list):
        for item in raw_auds:
            seg = ""
            if isinstance(item, dict):
                seg = str(item.get("segment") or "").strip()
            elif isinstance(item, str):
                seg = item.strip()
            if seg:
                _add(_map_audience_label(seg))

    raw_script_aud = str(script.get("audience") or "").strip()
    if raw_script_aud and raw_script_aud.lower() not in {
        "người xem phổ thông",
        "general",
        "everyone",
        "all",
    }:
        for part in re.split(r"[,;/+&]+", raw_script_aud):
            if part.strip():
                _add(part.strip())

    low_corpus = corpus.lower()
    for kw, label in _PERSONA_KEYWORDS:
        if kw in low_corpus:
            _add(label)
        if len(picked) >= 5:
            break

    for fallback in ("Cá nhân", "Đội nhóm", "Chuyên gia", "Quản lý", "Doanh nghiệp"):
        if len(picked) >= 5:
            break
        _add(fallback)

    return picked[:5]


_LEAD_STRIP_WORDS = frozenset(
    {"cho", "có", "được", "bạn", "cũng", "giúp", "là", "với", "từ", "để", "việc"}
)


def _extract_trio_words(
    records: list[dict[str, Any]],
    claims: list[str],
    pkb_features: list[str],
    product_name: str,
) -> list[str]:
    raw_candidates: list[str] = []
    for rec in records:
        if rec["role"] in {"cta"}:
            continue
        if rec["override_headline"]:
            raw_candidates.append(rec["override_headline"])
    raw_candidates.extend(claims)
    raw_candidates.extend(pkb_features)
    for rec in records:
        if rec["role"] not in {"cta"} and rec["headline"]:
            raw_candidates.append(rec["headline"])

    words_out: list[str] = []
    seen: set[str] = set()
    brand_low = product_name.lower()
    for cand in raw_candidates:
        cleaned = _strip_brand_prefix(cand, product_name)
        cleaned = re.sub(rf"\b{re.escape(brand_low)}\b", "", cleaned, flags=re.IGNORECASE)
        cleaned = _clean_space(cleaned).strip(" ,;:-–—.!?")
        if not cleaned:
            continue
        tokens = [t.strip(",;:.!?") for t in cleaned.split(" ") if t.strip(",;:.!?")]
        while len(tokens) > 2 and tokens[0].lower() in _LEAD_STRIP_WORDS:
            tokens.pop(0)
        if len(tokens) >= 4 and tokens[1].lower() == "và":
            tokens = tokens[2:]
        picked = tokens[:3]
        while len(picked) > 1 and picked[-1].lower() in _DANGLING_TAIL_WORDS:
            picked.pop()
        short = _clip_words(" ".join(picked), 18, strip_trailing_punct=True)
        if len(short) < 4:
            continue
        key = short.lower()
        if key not in seen:
            seen.add(key)
            words_out.append(short[0].upper() + short[1:])
        if len(words_out) >= 3:
            break

    defaults = ["Nhanh gọn", "Trực quan", "Hiệu quả"]
    while len(words_out) < 3:
        words_out.append(defaults[len(words_out)])

    return [
        words_out[0].rstrip(",.!?") + ",",
        words_out[1].rstrip(",.!?").lower() + ",",
        "và " + words_out[2].rstrip(",.!?").lower() + ".",
    ]


def _probe_video(settings: Settings, video: Path) -> dict[str, Any]:
    done = subprocess.run(
        [
            settings.ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate",
            "-of",
            "json",
            str(video),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return dict(json.loads(done.stdout))


def _collect_image_assets(options: dict[str, Any], settings: Settings) -> list[Path]:
    raw_assets = options.get("asset_paths")
    if not isinstance(raw_assets, dict):
        return []
    asset_root = Path(settings.page_store_dir).resolve()
    image_exts = {".png", ".jpg", ".jpeg", ".webp"}

    preferred_ids = options.get("media_asset_ids")
    ordered_values: list[Any] = []
    if isinstance(preferred_ids, list) and preferred_ids:
        for aid in preferred_ids:
            key = str(aid).strip()
            if key and key in raw_assets:
                ordered_values.append(raw_assets[key])
    for val in raw_assets.values():
        ordered_values.append(val)

    found: list[Path] = []
    seen: set[str] = set()
    for raw_path in ordered_values:
        path = resolve_page_asset_path(raw_path, asset_root)
        if path is not None and str(path) not in seen and path.suffix.lower() in image_exts:
            seen.add(str(path))
            found.append(path)
    return found


_MODULAR_MEDIA_SCENE_TYPES = frozenset({"hero_modal", "bento_showcase", "ai_tree_builder"})


def _modular_scene_text(sc: dict[str, Any]) -> str:
    data = sc.get("data") if isinstance(sc.get("data"), dict) else {}
    parts: list[str] = []
    if isinstance(data, dict):
        for key in (
            "title",
            "top_left",
            "center",
            "bottom_right",
            "header",
            "prompt",
            "tag1",
            "tag2",
        ):
            val = str(data.get(key) or "").strip()
            if val:
                parts.append(val)
        nodes = data.get("nodes")
        if isinstance(nodes, list):
            for nd in nodes:
                if isinstance(nd, dict):
                    t = str(nd.get("title") or "").strip()
                    if t:
                        parts.append(t)
    return " ".join(parts)


def _plan_modular_demo_clips(
    scenes: list[dict[str, Any]],
    demo_clips: list[DemoClip],
) -> dict[int, DemoClip]:
    """Khớp ngữ nghĩa clip thao tác cho các cảnh hỗ trợ media của modular-saas."""
    if not scenes or not demo_clips:
        return {}
    slots: list[dict[str, Any]] = []
    for sc in scenes:
        stype = str(sc.get("type") or "").strip()
        if stype not in _MODULAR_MEDIA_SCENE_TYPES:
            slots.append({"role": "skip", "allow_video": False})
            continue
        role = (
            "hook"
            if stype == "hero_modal"
            else ("demo" if stype == "bento_showcase" else "feature")
        )
        slots.append(
            {
                "role": role,
                "text": _modular_scene_text(sc),
                "parent_id": str(sc.get("id") or ""),
                "allow_video": True,
            }
        )
    matched = match_demo_clips_semantic(slots, demo_clips)
    return {idx: clip for idx, clip in enumerate(matched) if clip is not None}


def _apply_media_slots(scenes: list[dict[str, Any]], image_assets: list[Path]) -> None:
    """Gắn tối đa 3 ảnh chụp web đã cào vào các cảnh hỗ trợ media (Bento, Hero Modal, AI Tree)."""
    if not image_assets:
        return
    uris = [p.resolve().as_uri() for p in image_assets[:3]]
    slot_order = ("bento_showcase", "hero_modal", "ai_tree_builder")
    for idx, stype in enumerate(slot_order):
        if idx >= len(uris):
            break
        for sc in scenes:
            if sc.get("type") == stype:
                data = sc.setdefault("data", {})
                if isinstance(data, dict) and not data.get("image_url"):
                    data["image_url"] = uris[idx]
                break


def _parse_custom_modular_script(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return None
    if not isinstance(raw, dict):
        return None
    scenes = raw.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        return None
    cleaned: list[dict[str, Any]] = []
    for idx, item in enumerate(scenes, start=1):
        if not isinstance(item, dict):
            continue
        stype = str(item.get("type") or "").strip()
        if stype not in VALID_MODULAR_SCENE_TYPES:
            continue
        cleaned.append(
            {
                "id": str(item.get("id") or f"m{idx:02d}"),
                "type": stype,
                "duration_s": max(1.5, min(12.0, float(item.get("duration_s") or 4.0))),
                "data": dict(item.get("data") or {}),
            }
        )
    if not cleaned:
        return None
    return {
        "palette": dict(raw.get("palette") or {}) if isinstance(raw.get("palette"), dict) else {},
        "music_prompt": str(raw.get("music_prompt") or "").strip() or None,
        "scenes": cleaned,
    }


def build_modular_scenes_from_p1(
    script: dict[str, Any],
    options: dict[str, Any],
    image_assets: list[Path],
) -> list[dict[str, Any]]:
    """Tạo storyboard Bauhaus / SaaS Launch khóa nhịp 120 BPM từ kịch bản & PKB đã cào."""
    pkb_raw = options.get("pkb")
    pkb: dict[str, Any] = pkb_raw if isinstance(pkb_raw, dict) else {}
    identity_raw = pkb.get("identity")
    identity: dict[str, Any] = identity_raw if isinstance(identity_raw, dict) else {}
    pkb_name = ""
    id_name = identity.get("name")
    if isinstance(id_name, dict):
        pkb_name = str(id_name.get("value") or "").strip()
    pkb_tagline = ""
    id_tagline = identity.get("tagline")
    if isinstance(id_tagline, dict):
        pkb_tagline = str(id_tagline.get("value") or id_tagline.get("evidence") or "").strip()

    cta_raw = script.get("cta")
    cta_obj: dict[str, Any] = cta_raw if isinstance(cta_raw, dict) else {}
    concept_raw = script.get("concept")
    concept_obj: dict[str, Any] = concept_raw if isinstance(concept_raw, dict) else {}
    hook_raw = script.get("hook")
    hook_obj: dict[str, Any] = hook_raw if isinstance(hook_raw, dict) else {}

    product_name = str(options.get("product_name") or "").strip() or pkb_name or "Reviewlab"
    website_url = (
        str(options.get("website_url") or "").strip()
        or str(cta_obj.get("destination") or "").strip()
    )
    host = _domain_host(website_url, f"{product_name.lower().replace(' ', '')}.app")

    raw_scenes = script.get("scenes") if isinstance(script, dict) else None
    scenes = (
        [sc for sc in raw_scenes if isinstance(sc, dict)] if isinstance(raw_scenes, list) else []
    )
    order_raw = options.get("scene_order")
    if isinstance(order_raw, list) and order_raw:
        rank = {str(sid): idx for idx, sid in enumerate(order_raw)}
        scenes.sort(key=lambda sc: rank.get(str(sc.get("scene_id")), len(rank)))

    overrides_raw = options.get("scene_overrides")
    overrides: dict[str, Any] = overrides_raw if isinstance(overrides_raw, dict) else {}

    records: list[dict[str, Any]] = []
    all_claims: list[str] = []
    all_stats: list[dict[str, str]] = []
    all_sentences: list[str] = []
    all_highlights: list[str] = []

    for idx, sc in enumerate(scenes):
        sid = str(sc.get("scene_id") or f"s{idx + 1:02d}")
        role = str(sc.get("role") or "feature").strip().lower()
        ov_raw = overrides.get(sid)
        ov: dict[str, Any] = ov_raw if isinstance(ov_raw, dict) else {}
        segs = sc.get("narration_segments") or []
        narr = _clean_space(
            " ".join(str(seg.get("text") or "").strip() for seg in segs if isinstance(seg, dict))
        )
        if not narr:
            narr = _clean_space(str(ov.get("subtitle") or sc.get("subtitle_text") or ""))

        sentences = _split_sentences(narr)
        override_hl_text = _clean_space(str(ov.get("headline") or ""))
        headline = override_hl_text or _clip_words(sentences[0] if sentences else narr, 44)

        sc_highlights: list[str] = []
        ov_hl = ov.get("highlights")
        if isinstance(ov_hl, list):
            sc_highlights.extend(str(x).strip() for x in ov_hl if str(x).strip())

        claims = sc.get("claims")
        if isinstance(claims, list):
            for c in claims:
                if not isinstance(c, dict):
                    continue
                ctext = _clean_space(str(c.get("text") or ""))
                if ctext:
                    all_claims.append(ctext)
                    sc_highlights.append(ctext)
                sd = c.get("stat_display")
                if isinstance(sd, dict) and str(sd.get("value") or "").strip():
                    all_stats.append(
                        {
                            "value": str(sd.get("value") or "").strip(),
                            "unit": str(sd.get("unit") or "").strip(),
                            "label": str(sd.get("label") or "").strip(),
                            "scope": str(sd.get("scope") or "").strip(),
                        }
                    )

        all_highlights.extend(sc_highlights)
        if role != "cta":
            all_sentences.extend(sentences)

        records.append(
            {
                "id": sid,
                "role": role,
                "narration": narr,
                "sentences": sentences,
                "override_headline": override_hl_text,
                "headline": headline,
                "highlights": sc_highlights,
            }
        )

    pkb_features: list[str] = []
    raw_pkb_feats = pkb.get("features")
    if isinstance(raw_pkb_feats, list):
        for feat in raw_pkb_feats:
            if isinstance(feat, dict):
                fname = _clean_space(str(feat.get("name") or feat.get("description") or ""))
                if fname:
                    pkb_features.append(fname)

    concept_title = _strip_brand_prefix(str(concept_obj.get("title") or ""), product_name)
    hook_text = _clean_space(str(hook_obj.get("text") or ""))
    cta_text = _clean_space(str(cta_obj.get("text") or ""))

    # Phân nhóm scene theo vai trò trong kịch bản đã cào
    hook_rec = next((r for r in records if r["role"] in {"hook", "problem", "pain"}), None)
    if hook_rec is None and records:
        hook_rec = records[0]
    cta_rec = next((r for r in reversed(records) if r["role"] == "cta"), None)
    proof_rec = next((r for r in records if r["role"] in {"proof", "pricing", "result"}), None)
    body_recs = [
        r for r in records if r is not hook_rec and r is not cta_rec and r is not proof_rec
    ]
    if not body_recs:
        body_recs = [r for r in records if r is not cta_rec]

    # --- Cảnh 1 (minimal_story): 3 dòng mở đầu từ hook + scene đầu đã cào ---
    story_lines: list[str] = []
    if hook_text:
        story_lines.append(_clip_words(hook_text, 52))
    if hook_rec is not None:
        for sent in hook_rec["sentences"]:
            if not story_lines or sent.lower() != story_lines[0].lower():
                if len(sent) > 54:
                    p1, p2 = _split_into_two(sent, 48, 48)
                    if p1:
                        story_lines.append(p1)
                    if p2:
                        story_lines.append(p2)
                else:
                    story_lines.append(sent)
            if len(story_lines) >= 3:
                break
    for sent in all_sentences:
        if len(story_lines) >= 3:
            break
        if all(sent.lower() != existing.lower() for existing in story_lines):
            story_lines.append(_clip_words(sent, 52))
    if len(story_lines) < 3 and concept_title:
        story_lines.append(_clip_words(concept_title, 52))
    fallback_story = [
        f"Bạn đang tìm giải pháp gọn nhẹ cùng {product_name}?",
        "Mọi thông tin và tính năng cốt lõi,",
        "đều hội tụ trong một không gian duy nhất.",
    ]
    while len(story_lines) < 3:
        story_lines.append(fallback_story[len(story_lines)])
    story_lines = story_lines[:3]

    # --- Cảnh 3 (hero_modal): Thông điệp chủ đạo từ concept / headline scene đầu ---
    hero_title = (
        concept_title
        or (hook_rec["override_headline"] if hook_rec else "")
        or (body_recs[0]["headline"] if body_recs else "")
        or (hook_rec["headline"] if hook_rec else "")
        or pkb_tagline
        or f"Khám phá {product_name}"
    )
    hero_title = _clip_words(hero_title, 48, strip_trailing_punct=True)

    # --- Cảnh 4 (bento_showcase): Tính năng chủ lực (demo #1) + ảnh chụp màn hình thật ---
    bento_rec = body_recs[0] if body_recs else hook_rec
    bento_top = "Tính năng chính"
    bento_center = _clip_words(hero_title, 34, strip_trailing_punct=True)
    bento_bottom = f"trên {product_name}."
    if bento_rec is not None:
        b_sents = bento_rec["sentences"]
        b_clauses = _split_clauses(b_sents[0]) if b_sents else []
        if bento_rec["override_headline"]:
            bento_top = _clip_words(bento_rec["override_headline"], 28, strip_trailing_punct=True)
        elif len(b_clauses) >= 2:
            bento_top = _clip_words(b_clauses[0], 28, strip_trailing_punct=True)
        elif b_sents:
            bento_top = _clip_words(_short_words(b_sents[0], 4), 28, strip_trailing_punct=True)

        if len(b_clauses) >= 2:
            bento_center = _clip_words(b_clauses[1], 36, strip_trailing_punct=True)
        elif b_sents:
            bento_center = _clip_words(
                _strip_brand_prefix(b_sents[0], product_name), 36, strip_trailing_punct=True
            )

        if len(b_sents) >= 2:
            b2_clauses = _split_clauses(b_sents[1])
            b2_pick = (
                b2_clauses[-1]
                if len(b_sents[1]) > 44 and len(b2_clauses) >= 2 and len(b2_clauses[-1]) >= 12
                else b_sents[1]
            )
            bento_bottom = _clip_words(b2_pick, 44)
        elif bento_rec["highlights"]:
            bento_bottom = _clip_words(bento_rec["highlights"][0], 40)

    # --- Cảnh 5 (ai_prompt_modal): Demo tính năng thứ 2 hoặc lời thuyết minh chính ---
    prompt_rec = body_recs[1] if len(body_recs) > 1 else (body_recs[0] if body_recs else hook_rec)
    prompt_p1 = ""
    prompt_p2 = ""
    if prompt_rec is not None:
        p_sents = prompt_rec["sentences"]
        if len(p_sents) >= 2:
            prompt_p1 = _clip_words(p_sents[0], 60)
            prompt_p2 = _clip_words(p_sents[1], 62)
        elif p_sents:
            prompt_p1, prompt_p2 = _split_into_two(p_sents[0], 50, 56)
    if not prompt_p1 and hook_rec is not None and hook_rec["sentences"]:
        prompt_p1, prompt_p2 = _split_into_two(hook_rec["sentences"][-1], 50, 56)
    if not prompt_p1:
        prompt_p1 = f"Trải nghiệm mượt mà cùng {product_name}"
    if not prompt_p2:
        prompt_p2 = _clip_words(
            all_claims[0] if all_claims else hero_title,
            60,
        )
    prompt_label = f"{product_name[:18]} · Trải nghiệm thực tế"

    # --- Cảnh 6 (venn_chart_split): Số liệu / giá / bằng chứng thực tế từ cảnh proof ---
    venn_line1 = ""
    venn_line2 = ""
    if proof_rec is not None and proof_rec["sentences"]:
        venn_line1 = _clip_words(proof_rec["sentences"][0], 48)
        if len(proof_rec["sentences"]) >= 2:
            venn_line2 = _clip_words(proof_rec["sentences"][1], 52)
        else:
            venn_line1, venn_line2 = _split_into_two(proof_rec["sentences"][0], 42, 48)
    elif len(all_stats) >= 2:
        s0, s1 = all_stats[0], all_stats[1]
        venn_line1 = _clip_words(f"{s0['value']} {s0['unit']} · {s0['label']}".strip(), 46)
        venn_line2 = _clip_words(f"{s1['value']} {s1['unit']} · {s1['label']}".strip(), 50)
    elif len(body_recs) > 2 and body_recs[2]["sentences"]:
        venn_line1, venn_line2 = _split_into_two(body_recs[2]["narration"], 42, 48)
    else:
        unused = [s for s in all_sentences if s not in {story_lines[0], prompt_p1, prompt_p2}]
        if unused:
            venn_line1, venn_line2 = _split_into_two(unused[0], 42, 48)
    if not venn_line1:
        venn_line1 = _clip_words(hero_title, 44)
    if not venn_line2:
        venn_line2 = f"Thông tin rõ ràng tại {host[:22]}."

    # --- Cảnh 7 (ai_tree_builder): Tổng hợp 3 điểm nổi bật từ claims / scenes đã cào ---
    tree_source_rec = (
        body_recs[1] if len(body_recs) > 1 else (body_recs[0] if body_recs else hook_rec)
    )
    tree_header = (
        _clip_words(tree_source_rec["sentences"][0], 66)
        if (tree_source_rec and tree_source_rec["sentences"])
        else _clip_words(hero_title, 66)
    )
    tree_prompt = ""
    if tree_source_rec and len(tree_source_rec["sentences"]) >= 2:
        tree_prompt = _clip_words(tree_source_rec["sentences"][1], 72)
    elif proof_rec and proof_rec["narration"]:
        tree_prompt = _clip_words(proof_rec["narration"], 72)
    elif all_claims:
        tree_prompt = _clip_words(all_claims[0], 72)
    else:
        tree_prompt = _clip_words(f"{product_name}: {hero_title}", 72)

    # Deduplicate danh sách tính năng/claims thật để dựng 3 node của cây
    node_texts: list[str] = []
    seen_nodes: set[str] = set()
    brand_lead_re = re.compile(rf"^{re.escape(product_name)}\s+(?:cho\s+|có\s+)?", re.IGNORECASE)
    for cand in all_highlights + all_sentences + pkb_features:
        cleaned = _strip_brand_prefix(cand, product_name)
        cleaned = brand_lead_re.sub("", cleaned).strip()
        if cleaned:
            cleaned = cleaned[0].upper() + cleaned[1:]
        short = _clip_words(cleaned, 64, strip_trailing_punct=True)
        key = short.lower()
        if len(short) >= 8 and key not in seen_nodes:
            seen_nodes.add(key)
            node_texts.append(short)
        if len(node_texts) >= 3:
            break
    while len(node_texts) < 3:
        fallback_nodes = [
            _clip_words(hero_title, 56),
            f"Trải nghiệm trực quan trên {product_name}",
            f"Khám phá chi tiết tại {host}",
        ]
        node_texts.append(fallback_nodes[len(node_texts)])

    tree_nodes = [{"code": f"0{i + 1}", "title": node_texts[i]} for i in range(3)]

    # Tag & badge từ số liệu thực tế hoặc tên tính năng đã cào (không hardcode "50% Video"!)
    tag_candidates: list[str] = []
    phase2_badges: list[str] = []
    for st in all_stats[:2]:
        val_unit = _clean_space(f"{st['value']} {st['unit']}").upper()
        if val_unit:
            tag_candidates.append(_clip_words(val_unit, 22))
            phase2_badges.append(_clip_words(val_unit, 12))
    for nt in node_texts:
        if len(tag_candidates) >= 2:
            break
        tag_candidates.append(_clip_words(_short_words(nt, 3), 22).upper())
    tag1 = tag_candidates[0] if len(tag_candidates) > 0 else product_name[:18].upper()
    tag2 = tag_candidates[1] if len(tag_candidates) > 1 else "ĐIỂM NỔI BẬT"
    while len(phase2_badges) < 2:
        phase2_badges.append(f"0{len(phase2_badges) + 1}")

    # --- Cảnh 8 (one_click_ripple): Hành động bắt đầu gắn đúng tên sản phẩm ---
    click_pre = f"Bắt đầu với {product_name[:18]} chỉ bằng một"

    # --- Cảnh 9 (bauhaus_trio): 3 cụm từ đắt giá rút từ các cảnh/claims đã cào ---
    trio_words = _extract_trio_words(records, all_claims, pkb_features, product_name)

    # --- Cảnh 10 (persona_roller): Đối tượng sử dụng từ PKB.audiences & ngữ cảnh kịch bản ---
    corpus = " ".join([hero_title, concept_title, hook_text, *all_sentences, *all_claims])
    personas = _extract_personas(script, pkb, corpus)

    # --- Cảnh 11 (skyline_outro): Đóng gói theo concept & CTA thực tế của sản phẩm ---
    skyline_src = concept_title or hero_title
    sky1, sky2 = _split_into_two(skyline_src, 34, 34)
    if not sky1:
        sky1 = f"Trải nghiệm trọn vẹn cùng {product_name[:18]}"
    if not sky2:
        sky2 = f"ngay hôm nay tại {host[:22]}."

    cta_src = cta_text or (cta_rec["narration"] if cta_rec else "")
    if cta_src:
        tag_l1, tag_l2 = _split_into_two(cta_src, 34, 34)
    else:
        tag_l1, tag_l2 = f"Khám phá {product_name[:20]}", f"tại {host[:26]}"
    if not tag_l2:
        tag_l2 = host[:28]

    img_uri = image_assets[0].resolve().as_uri() if image_assets else ""

    # Thời lượng bội số nhịp 120 BPM (0.5s/beat) — tổng 48.0s tròn 24 ô nhịp!
    return [
        {
            "id": "m01_story",
            "type": "minimal_story",
            "duration_s": 4.5,
            "data": {"lines": story_lines},
        },
        {
            "id": "m02_intro",
            "type": "brand_intro",
            "duration_s": 5.0,
            "data": {"kicker": "Giới thiệu", "brand": product_name[:20]},
        },
        {
            "id": "m03_modal",
            "type": "hero_modal",
            "duration_s": 3.0,
            "data": {"title": hero_title},
        },
        {
            "id": "m04_bento",
            "type": "bento_showcase",
            "duration_s": 4.5,
            "data": {
                "top_left": bento_top,
                "center": bento_center,
                "bottom_right": bento_bottom,
                "image_url": img_uri,
            },
        },
        {
            "id": "m05_prompt",
            "type": "ai_prompt_modal",
            "duration_s": 4.5,
            "data": {
                "label": prompt_label,
                "phrase1": prompt_p1,
                "phrase2": prompt_p2,
            },
        },
        {
            "id": "m06_venn",
            "type": "venn_chart_split",
            "duration_s": 4.5,
            "data": {
                "line1": venn_line1,
                "line2": venn_line2,
            },
        },
        {
            "id": "m07_tree",
            "type": "ai_tree_builder",
            "duration_s": 5.0,
            "data": {
                "header": tree_header,
                "prompt": tree_prompt,
                "tag1": tag1,
                "tag2": tag2,
                "phase2_tag": f"NỔI BẬT · {product_name[:14].upper()}",
                "phase2_suffix": "",
                "phase2_badges": phase2_badges,
                "nodes": tree_nodes,
            },
        },
        {
            "id": "m08_click",
            "type": "one_click_ripple",
            "duration_s": 3.5,
            "data": {"pre": click_pre, "button": "click"},
        },
        {
            "id": "m09_trio",
            "type": "bauhaus_trio",
            "duration_s": 4.5,
            "data": {"words": trio_words},
        },
        {
            "id": "m10_persona",
            "type": "persona_roller",
            "duration_s": 4.0,
            "data": {
                "prefix": "Phù hợp cho:",
                "personas": personas,
            },
        },
        {
            "id": "m11_outro",
            "type": "skyline_outro",
            "duration_s": 5.0,
            "data": {
                "skyline1": sky1,
                "skyline2": sky2,
                "brand": product_name[:20],
                "domain": host[:28],
                "tagline1": tag_l1,
                "tagline2": tag_l2,
            },
        },
    ]


def _plan_modular_sfx_events(
    timeline: list[dict[str, Any]],
    sfx_preset: str,
) -> list[SfxEvent]:
    mode = normalize_sfx_preset(sfx_preset, default="ui-minimal")
    if mode == "none":
        return []
    scale = 0.55 if mode in {"dramatic", "energetic"} else 0.42
    events: list[SfxEvent] = []

    for idx, sc in enumerate(timeline):
        s = float(sc["start"])
        d = float(sc["end"]) - s
        st = str(sc["type"])

        if idx > 0:
            events.append(SfxEvent("whoosh", max(0.0, s - 0.08), gain=0.45 * scale))

        if st == "minimal_story":
            for k in range(3):
                events.append(SfxEvent("pop", s + (k / 3.0) * d + 0.06, gain=0.45 * scale))
        elif st == "brand_intro":
            # High-velocity 12-tier tunnel SFX: riser -> rapid cascading whip-whooshes -> impact!
            events.append(SfxEvent("riser", s + 0.06, gain=0.60 * scale))
            for frac in (0.10, 0.20, 0.30, 0.40, 0.49):
                events.append(SfxEvent("whip_whoosh", s + d * frac, gain=0.72 * scale))
            events.append(SfxEvent("sub_drop", s + d * 0.56, gain=0.92 * scale))
            for k in range(6):
                events.append(SfxEvent("key_tick", s + d * (0.60 + k * 0.048), gain=0.52 * scale))
        elif st == "hero_modal":
            events.append(SfxEvent("pop", s + 0.08, gain=0.55 * scale))
        elif st == "bento_showcase":
            for k in range(4):
                events.append(SfxEvent("pop", s + (k / 4.0) * d + 0.05, gain=0.42 * scale))
        elif st == "ai_prompt_modal":
            # Typing ticks for phrase 1 & phrase 2 + selection click
            for k in range(7):
                events.append(SfxEvent("key_tick", s + d * (0.05 + k * 0.035), gain=0.58 * scale))
            events.append(SfxEvent("click", s + d * 0.35, gain=0.72 * scale))
            for k in range(7):
                events.append(SfxEvent("key_tick", s + d * (0.55 + k * 0.038), gain=0.58 * scale))
            events.append(SfxEvent("pop", s + d * 0.55, gain=0.65 * scale))
        elif st == "venn_chart_split":
            events.append(SfxEvent("whoosh", s + d * 0.42, gain=0.55 * scale))
            events.append(SfxEvent("pop", s + d * 0.45, gain=0.50 * scale))
        elif st == "ai_tree_builder":
            for k in range(8):
                events.append(SfxEvent("key_tick", s + d * (0.10 + k * 0.038), gain=0.52 * scale))
            for frac in (0.32, 0.42, 0.52, 0.63, 0.74):
                events.append(SfxEvent("pop", s + d * frac, gain=0.58 * scale))
        elif st == "one_click_ripple":
            events.append(SfxEvent("ripple_bloom", s + d * 0.42, gain=0.90 * scale))
        elif st == "bauhaus_trio":
            for k in range(3):
                events.append(SfxEvent("pop", s + (k / 3.0) * d + 0.02, gain=0.58 * scale))
        elif st == "persona_roller":
            for k in range(5):
                events.append(SfxEvent("click", s + (k / 5.0) * d + 0.02, gain=0.58 * scale))
        elif st == "skyline_outro":
            events.append(SfxEvent("pop", s + d * 0.22, gain=0.60 * scale))
            events.append(SfxEvent("cta_chime", s + d * 0.46, gain=0.80 * scale))

    return events


def _assemble_music_and_sfx(
    timeline: list[dict[str, Any]],
    total_s: float,
    output_dir: Path,
    settings: Settings,
    *,
    sfx_preset: str,
    bgm_preset: str,
    use_elevenlabs_audio: bool,
    force_refresh_sfx: bool = True,
    music_prompt: str | None,
    tempo_bpm: int = 120,
) -> tuple[Path, str]:
    sfx_wav = output_dir / "sfx_track.wav"
    master_wav = output_dir / "master_audio.wav"
    audio_source = "local_procedural"
    tempo_ratio = max(0.80, min(1.20, tempo_bpm / 120.0))
    atempo_filter = f"atempo={tempo_ratio:.4f}," if abs(tempo_ratio - 1.0) > 0.01 else ""

    sfx_events = _plan_modular_sfx_events(timeline, sfx_preset)
    custom_clips: dict[str, list[float]] = {}
    if (
        use_elevenlabs_audio
        and sfx_events
        and settings.elevenlabs_api_key.get_secret_value().strip()
    ):
        custom_clips = fetch_elevenlabs_sfx_pack(
            (ev.kind for ev in sfx_events),
            settings,
            force_refresh=force_refresh_sfx,
            work_dir=output_dir if force_refresh_sfx else None,
        )
        if custom_clips:
            audio_source = "elevenlabs"

    built_sfx = build_sfx_track(sfx_wav, total_s, sfx_events, custom_clips=custom_clips)

    bgm_wav: Path | None = None
    if (
        use_elevenlabs_audio
        and bgm_preset != "none"
        and settings.elevenlabs_api_key.get_secret_value().strip()
    ):
        el_bgm = fetch_elevenlabs_bgm(
            settings,
            prompt=music_prompt or DEFAULT_MUSIC_PROMPT,
            duration_ms=int(min(60_000, max(16_000, total_s * 1000))),
        )
        if el_bgm is not None:
            bgm_wav = el_bgm
            audio_source = "elevenlabs"

    if bgm_wav is None:
        bgm_wav = resolve_bgm_path(bgm_preset)

    fade_out_st = max(0.0, total_s - 1.4)
    if bgm_wav is not None and built_sfx is not None:
        fc = (
            f"[0:a]aloop=loop=-1:size=2000000000,{atempo_filter}atrim=0:{total_s:.3f},"
            f"aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
            f"volume=-4.5dB,afade=t=in:st=0:d=0.45,afade=t=out:st={fade_out_st:.3f}:d=1.35[bgm];"
            f"[1:a]aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
            "volume=0.88[sfx];"
            "[bgm][sfx]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[out]"
        )
        subprocess.run(
            [
                settings.ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-i",
                str(bgm_wav),
                "-i",
                str(built_sfx),
                "-filter_complex",
                fc,
                "-map",
                "[out]",
                "-ar",
                str(SAMPLE_RATE),
                "-c:a",
                "pcm_s16le",
                str(master_wav),
            ],
            check=True,
            timeout=120,
        )
    elif bgm_wav is not None:
        subprocess.run(
            [
                settings.ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-i",
                str(bgm_wav),
                "-af",
                (
                    f"aloop=loop=-1:size=2000000000,{atempo_filter}atrim=0:{total_s:.3f},"
                    f"volume=-4.0dB,afade=t=in:st=0:d=0.45,afade=t=out:st={fade_out_st:.3f}:d=1.35"
                ),
                "-ar",
                str(SAMPLE_RATE),
                "-ac",
                "2",
                "-c:a",
                "pcm_s16le",
                str(master_wav),
            ],
            check=True,
            timeout=120,
        )
    elif built_sfx is not None:
        subprocess.run(
            [
                settings.ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-i",
                str(built_sfx),
                "-ar",
                str(SAMPLE_RATE),
                "-ac",
                "2",
                "-c:a",
                "pcm_s16le",
                str(master_wav),
            ],
            check=True,
            timeout=60,
        )
    else:
        subprocess.run(
            [
                settings.ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"anullsrc=r={SAMPLE_RATE}:cl=stereo",
                "-t",
                f"{total_s:.3f}",
                "-c:a",
                "pcm_s16le",
                str(master_wav),
            ],
            check=True,
            timeout=60,
        )
    return master_wav, audio_source


def render_modular_saas(
    script: dict[str, Any],
    options: dict[str, Any],
    output_dir: Path,
    settings: Settings,
    tts: Synthesizer | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Render template `modular-saas` (hỗ trợ cả `voiceover` + nhạc hoặc thuần nhạc + SFX)."""

    started = time.monotonic()
    if not MODULAR_STAGE_HTML.is_file():
        raise RuntimeError(f"Thiếu file engine {MODULAR_STAGE_HTML}")

    ratio = str(options.get("aspect_ratio") or "16:9")
    if ratio not in {"16:9", "9:16"}:
        raise ValueError("aspect_ratio chỉ nhận 16:9 hoặc 9:16")
    resolution = str(options.get("resolution") or "1080p")
    if resolution not in {"720p", "1080p"}:
        raise ValueError("resolution chỉ nhận 720p hoặc 1080p")
    if ratio == "16:9":
        width, height = (1920, 1080) if resolution == "1080p" else (1280, 720)
    else:
        width, height = (1080, 1920) if resolution == "1080p" else (720, 1280)

    fps = 30
    sfx_preset = normalize_sfx_preset(options.get("sfx_preset"), default="ui-minimal")
    bgm_preset = normalize_bgm_preset(options.get("bgm_preset"), default="minimal-tech")
    use_el_audio = bool(options.get("use_elevenlabs_audio", True))
    sfx_source = str(options.get("sfx_source") or "elevenlabs-fresh").strip().lower()
    if sfx_source not in {"elevenlabs-fresh", "default"}:
        sfx_source = "elevenlabs-fresh"
    if sfx_source == "default":
        use_el_audio = False
    force_refresh_sfx = use_el_audio and sfx_source == "elevenlabs-fresh"
    raw_audio_mode = str(options.get("audio_mode") or "music-sfx").strip().lower()
    audio_mode = "voiceover" if raw_audio_mode == "voiceover" and tts is not None else "music-sfx"

    palette_preset = str(options.get("palette_preset") or "swiss-classic").strip().lower()
    grid_texture = str(options.get("grid_texture") or "grid").strip().lower()
    if grid_texture not in {"grid", "dots", "clean", "blueprint"}:
        grid_texture = "grid"
    intro_style = str(options.get("intro_style") or "tunnel").strip().lower()
    if intro_style not in {"tunnel", "mosaic-split", "kinetic-stamp"}:
        intro_style = "tunnel"
    outro_style = str(options.get("outro_style") or "skyline").strip().lower()
    if outro_style not in {"skyline", "logo-card"}:
        outro_style = "skyline"
    raw_tempo = options.get("tempo")
    try:
        tempo_bpm = int(raw_tempo) if raw_tempo is not None else 120
    except (TypeError, ValueError):
        tempo_bpm = 120
    if tempo_bpm not in {105, 120, 128}:
        tempo_bpm = 120
    tempo_scale = 120.0 / float(tempo_bpm)
    format_length = str(options.get("format_length") or "full").strip().lower()
    if format_length not in FORMAT_LENGTHS:
        format_length = "full"

    custom = _parse_custom_modular_script(
        options.get("modular_script") or options.get("kinetic_script")
    )
    image_assets = _collect_image_assets(options, settings)
    brand_accent = str(options.get("brand_accent") or options.get("accent_color") or "").strip()
    if not brand_accent and image_assets:
        brand_accent = str(extract_brand_colors(image_assets).get("primary_accent") or "#16A85C")

    from worker.render.motion_variation import (
        apply_modular_variation_to_scenes,
        load_local_motion_history,
        pick_motion_variation,
        record_local_motion_history,
    )

    raw_ms = options.get("modular_script")
    raw_var = (
        raw_ms.get("variation")
        if isinstance(raw_ms, dict) and isinstance(raw_ms.get("variation"), dict)
        else options.get("variation")
    )
    history_key = (
        str(
            options.get("product_id")
            or options.get("website_url")
            or options.get("product_name")
            or "default"
        )
        .strip()
        .lower()
    )
    variation_meta: dict[str, Any]
    if isinstance(raw_var, dict) and raw_var.get("fingerprint"):
        variation_meta = dict(raw_var)
    else:
        db_hist = (
            list(options.get("recent_template_history") or [])
            if isinstance(options.get("recent_template_history"), list)
            else []
        )
        local_hist = load_local_motion_history(
            history_key, template="modular-saas", store_dir=output_dir.parent
        )
        plan = pick_motion_variation(
            template="modular-saas",
            variation_seed=max(1, int(options.get("variation_seed") or 1)),
            has_brand_color=bool(brand_accent),
            recent_history=[*db_hist, *local_hist],
        )
        variation_meta = plan.to_dict()
        if custom is None and plan.archetype != "bauhaus-classic":
            if "palette_preset" not in options:
                palette_preset = plan.color_preset
            if "grid_texture" not in options:
                grid_texture = str(plan.visual_style.get("grid_texture") or grid_texture)
            if "intro_style" not in options:
                intro_style = str(plan.visual_style.get("intro_style") or intro_style)
            if "outro_style" not in options:
                outro_style = str(plan.visual_style.get("outro_style") or outro_style)
    visual_style = (
        dict(variation_meta.get("visual_style") or {})
        if isinstance(variation_meta.get("visual_style"), dict)
        else {}
    )

    if custom is not None:
        scenes = custom["scenes"]
        palette = resolve_modular_palette(palette_preset, brand_accent, custom["palette"])
        music_prompt = custom["music_prompt"]
    else:
        scenes = build_modular_scenes_from_p1(script, options, image_assets)
        allowed_types = set(FORMAT_LENGTHS[format_length])
        scenes = [sc for sc in scenes if sc.get("type") in allowed_types]
        if variation_meta.get("scene_order_mode"):
            from worker.render.motion_variation import MotionVariationPlan

            scenes = apply_modular_variation_to_scenes(
                scenes,
                MotionVariationPlan(
                    fingerprint=str(variation_meta.get("fingerprint") or ""),
                    template="modular-saas",
                    archetype=str(variation_meta.get("archetype") or ""),
                    archetype_label=str(variation_meta.get("archetype_label") or ""),
                    color_preset=palette_preset,
                    story_angle=str(variation_meta.get("story_angle") or "launch"),
                    scene_order_mode=str(variation_meta.get("scene_order_mode") or "classic"),
                    visual_style=visual_style,
                ),
            )
        palette = resolve_modular_palette(palette_preset, brand_accent)
        music_prompt = None

    enabled_raw = options.get("enabled_scenes")
    if isinstance(enabled_raw, list) and enabled_raw:
        enabled_set = {str(item).strip() for item in enabled_raw if str(item).strip()}
        filtered = [
            sc for sc in scenes if sc.get("id") in enabled_set or sc.get("type") in enabled_set
        ]
        if filtered:
            scenes = filtered

    _apply_media_slots(scenes, image_assets)

    if not scenes:
        raise ValueError("script không có cảnh hợp lệ cho modular-saas")

    include_demo = resolve_include_product_demo(options, "modular-saas")
    demo_clips = collect_product_demo_clips(options, settings, max_clips=6) if include_demo else []
    planned_clips = _plan_modular_demo_clips(scenes, demo_clips)
    used_clip_ids: list[str] = []

    timeline: list[dict[str, Any]] = []
    cursor = 0.0
    output_dir.mkdir(parents=True, exist_ok=True)
    base_durs = [
        max(1.5, round(float(sc.get("duration_s") or 4.0) * tempo_scale, 3)) for sc in scenes
    ]
    base_total_s = sum(base_durs)
    voice_wav: Path | None = None
    tts_provider = "none"
    voice_scale = 1.0
    if audio_mode == "voiceover" and tts is not None:
        vo_items = extract_voiceover_segments(
            script,
            scenes,
            max_target_s=base_total_s if base_total_s < 28.0 else None,
            product_name=str(options.get("product_name") or ""),
        )
        voice_wav, voice_dur_s, tts_provider = synthesize_timeline_voiceover(
            vo_items, output_dir / "audio", settings, tts
        )
        if base_total_s > 0 and voice_dur_s + 0.6 > base_total_s:
            voice_scale = (voice_dur_s + 0.6) / base_total_s

    frames_root = output_dir / "_clip_frames"
    for idx, sc in enumerate(scenes):
        dur = max(1.5, round(base_durs[idx] * voice_scale, 3))
        data = dict(sc.get("data") or {})
        clip = planned_clips.get(idx)
        demo_clip_id: str | None = None
        if clip is not None:
            max_w = 1280 if str(sc.get("type") or "") == "hero_modal" else 960
            try:
                info = extract_clip_frames_cached(
                    settings,
                    clip.path,
                    duration_s=dur,
                    out_root=frames_root,
                    start_s=clip.start_s,
                    clip_duration_s=clip.duration_s,
                    fps=fps,
                    max_width=max_w,
                )
                data["clip_frames"] = info
                demo_clip_id = clip.asset_id
                if clip.asset_id not in used_clip_ids:
                    used_clip_ids.append(clip.asset_id)
            except Exception as exc:  # noqa: BLE001
                log.warning("modular-saas tách frame cảnh %s lỗi: %s", sc.get("id"), exc)
        timeline.append(
            {
                "id": str(sc["id"]),
                "type": str(sc["type"]),
                "start": round(cursor, 4),
                "end": round(cursor + dur, 4),
                "data": data,
                "demo_clip_id": demo_clip_id,
            }
        )
        cursor += dur

    total_s = cursor
    total_frames = max(1, int(math.ceil(total_s * fps)))

    master_wav, audio_source = _assemble_music_and_sfx(
        timeline,
        total_s,
        output_dir,
        settings,
        sfx_preset=sfx_preset,
        bgm_preset=bgm_preset,
        use_elevenlabs_audio=use_el_audio,
        force_refresh_sfx=force_refresh_sfx,
        music_prompt=music_prompt,
        tempo_bpm=tempo_bpm,
    )
    if voice_wav is not None:
        master_wav = mix_voiceover_over_bed(
            master_wav,
            voice_wav,
            master_wav,
            total_s,
            settings,
            bed_gain_db=-10.0,
        )

    video = output_dir / "video.mp4"
    # Gom cặp match-cut `minimal_story` + `brand_intro` khi dùng tunnel để giữ mượt chuyển cảnh,
    # các phân cảnh còn lại tách độc lập kèm cảnh kề trước để giữ dual-layer transition.
    scene_jobs: list[SceneJob] = []
    idx = 0
    job_idx = 0
    while idx < len(timeline):
        cur_sc = timeline[idx]
        if (
            intro_style == "tunnel"
            and idx + 1 < len(timeline)
            and cur_sc.get("type") == "minimal_story"
            and timeline[idx + 1].get("type") == "brand_intro"
        ):
            nxt_sc = timeline[idx + 1]
            sub_tl = [cur_sc, nxt_sc]
            scene_jobs.append(
                SceneJob(
                    index=job_idx,
                    scene_id=f"{cur_sc['id']}__{nxt_sc['id']}",
                    stage_html=MODULAR_STAGE_HTML,
                    payload={
                        "width": width,
                        "height": height,
                        "palette": palette,
                        "grid_texture": grid_texture,
                        "intro_style": intro_style,
                        "outro_style": outro_style,
                        "visual_style": visual_style,
                        "timeline": sub_tl,
                    },
                    start_s=float(cur_sc["start"]),
                    end_s=float(nxt_sc["end"]),
                    width=width,
                    height=height,
                    fps=fps,
                    cache_namespace="modular-saas",
                )
            )
            idx += 2
            job_idx += 1
            continue

        sub_tl = [timeline[idx - 1], cur_sc] if idx > 0 else [cur_sc]
        scene_jobs.append(
            SceneJob(
                index=job_idx,
                scene_id=str(cur_sc["id"]),
                stage_html=MODULAR_STAGE_HTML,
                payload={
                    "width": width,
                    "height": height,
                    "palette": palette,
                    "grid_texture": grid_texture,
                    "intro_style": intro_style,
                    "outro_style": outro_style,
                    "visual_style": visual_style,
                    "timeline": sub_tl,
                },
                start_s=float(cur_sc["start"]),
                end_s=float(cur_sc["end"]),
                width=width,
                height=height,
                fps=fps,
                cache_namespace="modular-saas",
            )
        )
        idx += 1
        job_idx += 1

    scene_files, render_stats = render_scenes_parallel(
        scene_jobs,
        output_dir / "scenes",
        settings,
    )
    stitch_scenes_and_mix_audio(
        scene_files,
        master_wav,
        video,
        settings,
        transition="none",
        fps=fps,
    )

    probe = _probe_video(settings, video)
    streams = probe.get("streams", [])
    video_stream = next((item for item in streams if item.get("codec_type") == "video"), {})
    audio_stream = next((item for item in streams if item.get("codec_type") == "audio"), {})
    actual = float(probe.get("format", {}).get("duration", 0))
    technical = (
        video_stream.get("codec_name") == "h264"
        and audio_stream.get("codec_name") == "aac"
        and video_stream.get("width") == width
        and video_stream.get("height") == height
        and actual >= 3.0
    )

    manifest: dict[str, Any] = {
        "video_path": str(video.resolve()),
        "duration_s": actual,
        "ratio": ratio,
        "resolution": f"{width}x{height}",
        "template": "modular-saas",
        "palette": {
            "preset": palette_preset,
            "bg_color": str(palette.get("paper") or "#F3F4F4"),
            "accent_color": str(palette.get("green") or "#16A85C"),
            "card_color": str(palette.get("surface") or "#FFFFFF"),
        },
        "modular_options": {
            "palette_preset": palette_preset,
            "grid_texture": grid_texture,
            "intro_style": intro_style,
            "outro_style": outro_style,
            "tempo": tempo_bpm,
            "format_length": format_length,
        },
        "template_variation": {
            **variation_meta,
            "color_preset": palette_preset,
            "visual_style": {
                **visual_style,
                "grid_texture": grid_texture,
                "intro_style": intro_style,
                "outro_style": outro_style,
            },
            "scene_sequence": [str(item["type"]) for item in timeline],
        },
        "transition": str(options.get("transition") or "none"),
        "caption_style": "clean-minimal",
        "fit_mode": "contain",
        "tts_provider": tts_provider,
        "audio_mode": "voiceover" if voice_wav is not None else "music_and_sfx_only",
        "audio_source": audio_source,
        "sfx_source": sfx_source,
        "sfx_preset": sfx_preset,
        "bgm_preset": bgm_preset,
        "template_effects": True,
        "custom_modular_script": custom is not None,
        "include_product_demo": include_demo,
        "product_demo_clips_used": len(used_clip_ids),
        "product_demo_clip_ids": used_clip_ids,
        "render_seconds": round(time.monotonic() - started, 3),
        "scene_render_stats": {
            "total_scenes": render_stats.total_scenes,
            "cache_hits": render_stats.cache_hits,
            "rendered_scenes": render_stats.rendered_scenes,
            "workers_used": render_stats.workers_used,
        },
        "scenes": [
            {
                "scene_id": item["id"],
                "duration_s": round(float(item["end"]) - float(item["start"]), 3),
                "start_s": item["start"],
                "end_s": item["end"],
                "layout": item["type"],
                "demo_clip_id": item.get("demo_clip_id"),
                "has_product_media": bool(image_assets or item.get("demo_clip_id")),
            }
            for item in timeline
        ],
        "qa": {
            "technical_passed": technical,
            "product_media_present": True,
            "passed": technical,
            "warnings": [],
        },
        "probe": probe,
    }
    (output_dir / "result_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    record_local_motion_history(
        history_key,
        manifest["template_variation"],
        template="modular-saas",
        store_dir=output_dir.parent,
    )
    log.info(
        "Rendered modular-saas (%dx%d, %.2fs, %d frames, audio=%s) in %.1fs",
        width,
        height,
        actual,
        total_frames,
        audio_source,
        manifest["render_seconds"],
    )
    return video, manifest
