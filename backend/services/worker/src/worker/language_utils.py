"""Quy chuẩn đa ngôn ngữ thống nhất cho sinh kịch bản (M2 + Motion templates) và TTS video."""

from __future__ import annotations

import re
from typing import Any, Literal

ScriptLanguage = Literal["vi", "en", "zh", "hi", "es"]
SUPPORTED_SCRIPT_LANGUAGES: tuple[str, ...] = ("vi", "en", "zh", "hi", "es")

_DISPLAY_NAMES: dict[str, str] = {
    "vi": "Vietnamese (Tiếng Việt)",
    "en": "English",
    "zh": "Simplified Chinese (简体中文)",
    "hi": "Hindi (हिन्दी)",
    "es": "Spanish (Español)",
}

_EDGE_VOICES: dict[str, str] = {
    "vi": "vi-VN-HoaiMyNeural",
    "en": "en-US-JennyNeural",
    "zh": "zh-CN-XiaoxiaoNeural",
    "hi": "hi-IN-SwaraNeural",
    "es": "es-ES-ElviraNeural",
}

_GTTS_LANGS: dict[str, str] = {
    "vi": "vi",
    "en": "en",
    "zh": "zh-CN",
    "hi": "hi",
    "es": "es",
}


def normalize_language(raw: Any, *, default: str = "vi") -> str:
    val = str(raw or "").strip().lower()
    if val in _DISPLAY_NAMES:
        return val
    if val.startswith("zh"):
        return "zh"
    if val.startswith("en"):
        return "en"
    if val.startswith("hi"):
        return "hi"
    if val.startswith("es"):
        return "es"
    if val.startswith("vi"):
        return "vi"
    return default if default in _DISPLAY_NAMES else "vi"


def language_display_name(lang: str) -> str:
    return _DISPLAY_NAMES.get(normalize_language(lang), _DISPLAY_NAMES["vi"])


def edge_tts_voice_for_language(lang: str) -> str:
    return _EDGE_VOICES.get(normalize_language(lang), _EDGE_VOICES["vi"])


def gtts_lang_for_language(lang: str) -> str:
    return _GTTS_LANGS.get(normalize_language(lang), "vi")


def elevenlabs_language_code(lang: str) -> str:
    return normalize_language(lang)


def script_language_prompt_rule(lang: str, *, for_m2_schema: bool = False) -> str:
    norm = normalize_language(lang)
    if norm == "vi":
        return (
            "Write all spoken narration, headlines, on-screen text, claims[].text, "
            "stat_display.label/scope, subtitles, badges, hooks, and CTAs in natural, "
            "concise Vietnamese (Tiếng Việt có dấu chuẩn). NEVER copy raw English sentences "
            "from the product knowledge base verbatim into claims[].text."
        )
    name = _DISPLAY_NAMES[norm]
    schema_note = (
        " OVERRIDE all earlier Vietnamese-only instructions: keep ONLY the JSON schema field "
        '`"language": "vi"` unchanged for contract compatibility, and write EVERY human-readable '
        "text field — specifically `concept.title`, `hook.text`, `cta.text`, "
        "`scenes[].narration_segments[].text`, `scenes[].subtitle_text`, "
        "`scenes[].visual_plan.text`, `scenes[].visual_plan.purpose`, "
        "`scenes[].claims[].text`, `scenes[].claims[].stat_display.label`, "
        "`scenes[].claims[].stat_display.scope`, and `scenes[].claims[].stat_display.unit` — "
        f"strictly in natural, concise {name}. "
        "CRITICAL: `scenes[].claims[].text` is rendered directly as large on-screen headlines "
        "in the video — NEVER copy raw English or Vietnamese sentences from `approved_pkb_json` "
        f"verbatim into `claims[].text`; every claim text MUST be translated into {name}."
        if for_m2_schema
        else (
            " Write EVERY human-readable text field "
            "(narration, headlines, subtitles, claims, labels, hooks, CTAs) "
            f"strictly in natural, idiomatic {name}."
        )
    )
    return (
        f"MANDATORY OUTPUT LANGUAGE: {name}.{schema_note} "
        f"Translate facts from the product knowledge base naturally into {name} "
        "while preserving exact brand names, product names, URLs, and verified numbers."
    )


_URL_TOKEN_RE = re.compile(
    r"https?://\S+|www\.\S+|\b[\w.-]+\.(?:com|io|ai|app|dev|org|net|vn)\b", re.I
)
_LATIN_WORD_RE = re.compile(r"\b[A-Za-z]{3,}\b")
_DEVANAGARI_CHAR_RE = re.compile(r"[\u0900-\u097f]")
_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_VI_DIACRITIC_RE = re.compile(
    r"[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ"
    r"ÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴĐ]"
)
_VI_ONLY_CHAR_RE = re.compile(
    r"[ăằắẳẵặâầấẩẫậêềếểễệôồốổỗộơờớởỡợưừứửữựđảãạẻẽẹỉĩịỏõọủũụỳỷỹỵ"
    r"ĂẰẮẲẴẶÂẦẤẨẪẬÊỀẾỂỄỆÔỒỐỔỖỘƠỜỚỞỠỢƯỪỨỬỮỰĐẢÃẠẺẼẸỈĨỊỎÕỌỦŨỤỲỶỸỴ]"
)
_EN_SIGNAL_WORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "within",
        "from",
        "into",
        "across",
        "without",
        "through",
        "that",
        "this",
        "your",
        "their",
        "which",
        "allows",
        "provides",
        "supports",
        "offers",
        "built",
        "comprehensive",
        "breadth",
        "single",
        "platform",
        "workflow",
        "workflows",
        "features",
        "models",
        "using",
    }
)
_ES_SIGNAL_WORDS = frozenset(
    {
        "con",
        "para",
        "por",
        "que",
        "una",
        "los",
        "las",
        "del",
        "sin",
        "como",
        "más",
        "sus",
        "tus",
        "puede",
        "permite",
        "ofrece",
        "plataforma",
        "herramienta",
        "desde",
        "todo",
        "todos",
        "modelo",
        "modelos",
    }
)


def is_text_wrong_language(text: str, lang: str) -> bool:
    """Phát hiện chuỗi hiển thị/claim bị dính sai ngôn ngữ (vd. chép tiếng Anh từ PKB)."""
    cleaned = _URL_TOKEN_RE.sub(" ", str(text or "")).strip()
    if len(cleaned) < 8:
        return False
    norm = normalize_language(lang)
    latin_words = [w.lower() for w in _LATIN_WORD_RE.findall(cleaned)]
    en_hits = sum(1 for w in latin_words if w in _EN_SIGNAL_WORDS)

    if norm == "hi":
        if _DEVANAGARI_CHAR_RE.search(cleaned):
            return False
        return len(latin_words) >= 4 or (len(latin_words) >= 3 and en_hits >= 1)

    if norm == "zh":
        if _CJK_CHAR_RE.search(cleaned):
            return False
        return len(latin_words) >= 4 or (len(latin_words) >= 3 and en_hits >= 1)

    if norm == "vi":
        if _VI_DIACRITIC_RE.search(cleaned):
            return False
        if (
            len(_CJK_CHAR_RE.findall(cleaned)) >= 2
            or len(_DEVANAGARI_CHAR_RE.findall(cleaned)) >= 2
        ):
            return True
        return len(latin_words) >= 5 and en_hits >= 1

    if norm == "en":
        if (
            len(_VI_DIACRITIC_RE.findall(cleaned)) >= 2
            or len(_CJK_CHAR_RE.findall(cleaned)) >= 2
            or len(_DEVANAGARI_CHAR_RE.findall(cleaned)) >= 2
        ):
            return True
        return False

    if norm == "es":
        if (
            len(_VI_ONLY_CHAR_RE.findall(cleaned)) >= 2
            or len(_CJK_CHAR_RE.findall(cleaned)) >= 2
            or len(_DEVANAGARI_CHAR_RE.findall(cleaned)) >= 2
        ):
            return True
        es_hits = sum(1 for w in latin_words if w in _ES_SIGNAL_WORDS)
        return len(latin_words) >= 6 and en_hits >= 2 and es_hits == 0

    return False


def m2_language_mismatch_feedback(script: dict[str, Any], lang: str) -> list[dict[str, Any]]:
    """Tạo feedback cho lượt sửa M2 nếu có trường văn bản/claim bị dính sai ngôn ngữ đích."""
    norm = normalize_language(lang)
    target_name = language_display_name(norm)
    out: list[dict[str, Any]] = []

    def _check(val: Any, path: str, scene_id: str | None = None) -> None:
        if not isinstance(val, str) or not val.strip():
            return
        if is_text_wrong_language(val, norm):
            item: dict[str, Any] = {
                "source": "content_validator",
                "path": path,
                "message": (
                    f"Trường `{path}` đang bị dính sai ngôn ngữ ({val[:80]!r}). "
                    f"Bắt buộc dịch/viết lại hoàn toàn bằng {target_name}, "
                    "không chép nguyên văn câu tiếng Anh/ngôn ngữ khác từ PKB."
                ),
            }
            if scene_id:
                item["scene_id"] = scene_id
            out.append(item)

    concept = script.get("concept")
    if isinstance(concept, dict):
        _check(concept.get("title"), "concept.title")
    hook = script.get("hook")
    if isinstance(hook, dict):
        _check(hook.get("text"), "hook.text")
    cta = script.get("cta")
    if isinstance(cta, dict):
        _check(cta.get("text"), "cta.text")

    for s_idx, scene in enumerate(script.get("scenes") or []):
        if not isinstance(scene, dict):
            continue
        sid = str(scene.get("scene_id") or f"s{s_idx + 1:02d}")
        _check(scene.get("subtitle_text"), f"scenes[{s_idx}].subtitle_text", sid)
        vp = scene.get("visual_plan")
        if isinstance(vp, dict):
            _check(vp.get("text"), f"scenes[{s_idx}].visual_plan.text", sid)
        for seg_idx, seg in enumerate(scene.get("narration_segments") or []):
            if isinstance(seg, dict):
                _check(
                    seg.get("text"),
                    f"scenes[{s_idx}].narration_segments[{seg_idx}].text",
                    sid,
                )
        for c_idx, claim in enumerate(scene.get("claims") or []):
            if not isinstance(claim, dict):
                continue
            _check(claim.get("text"), f"scenes[{s_idx}].claims[{c_idx}].text", sid)
            sd = claim.get("stat_display")
            if isinstance(sd, dict):
                _check(
                    sd.get("label"),
                    f"scenes[{s_idx}].claims[{c_idx}].stat_display.label",
                    sid,
                )
                _check(
                    sd.get("scope"),
                    f"scenes[{s_idx}].claims[{c_idx}].stat_display.scope",
                    sid,
                )
    return out


def resolve_video_language(
    options: dict[str, Any],
    script_content: dict[str, Any] | None,
    script_report: dict[str, Any] | None = None,
) -> str:
    """Suy ra ngôn ngữ đầu ra video từ options, specialized script payload hoặc script report/M2."""
    if options.get("language"):
        return normalize_language(options.get("language"))
    for key in (
        "explainer_script",
        "brand_ribbon_script",
        "light_grunge_script",
        "composer_script",
        "kinetic_script",
        "modular_script",
        "stomp_script",
        "swiss_script",
        "music_mv_script",
    ):
        payload = options.get(key)
        if isinstance(payload, dict) and payload.get("language"):
            raw_lang = str(payload.get("language") or "").strip().lower()
            if raw_lang != "bilingual":
                return normalize_language(raw_lang)
    if isinstance(script_report, dict):
        if script_report.get("output_language"):
            return normalize_language(script_report.get("output_language"))
        stages = script_report.get("stages")
        if isinstance(stages, dict):
            final = stages.get("final")
            if isinstance(final, dict) and final.get("output_language"):
                return normalize_language(final.get("output_language"))
    if isinstance(script_content, dict):
        if script_content.get("output_language"):
            return normalize_language(script_content.get("output_language"))
        if script_content.get("language"):
            return normalize_language(script_content.get("language"))
    return "vi"
