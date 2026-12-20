"""Renderer P1 nhẹ: một tiến trình FFmpeg mỗi cảnh, rồi nối thành MP4."""

from __future__ import annotations

import difflib
import json
import logging
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageStat

from worker.language_utils import resolve_video_language
from worker.render.asset_paths import resolve_page_asset_path
from worker.render.brand_ribbon import render_brand_ribbon
from worker.render.canvas import (
    _domain_label,
    _hex_rgb,
    build_offset_shadow_layers,
    reset_render_font_language,
    set_render_font_language,
    ui_label,
)
from worker.render.catalog import SUPPORTED_IDS
from worker.render.demo_clips import (
    DemoClip,
    collect_product_demo_clips,
    compute_clip_playback_speed,
    match_demo_clips_semantic,
    resolve_include_product_demo,
)
from worker.render.design import contrast_text_for, normalize_hex, relative_luminance
from worker.render.explainer_host import render_explainer_host
from worker.render.kinetic_promo import render_kinetic_promo
from worker.render.layouts import (
    SceneLayoutPlan,
    plan_scene_layouts,
    resolve_surface_palette,
)
from worker.render.light_grunge import render_light_grunge
from worker.render.modular_composer import render_modular_composer
from worker.render.modular_saas import render_modular_saas
from worker.render.music_mv import render_music_mv
from worker.render.offset_lite_canvas import build_offset_lite_layers
from worker.render.p1_variation import (
    P1_VARIATION_TEMPLATES,
    P1VariationPlan,
    load_local_p1_history,
    pick_p1_variation,
    record_local_p1_history,
)
from worker.render.product_spotlight import render_product_spotlight
from worker.render.review_pro_canvas import build_review_pro_layers
from worker.render.sfx import (
    bgm_base_volume_db,
    build_sfx_track,
    normalize_bgm_preset,
    normalize_sfx_preset,
    plan_sfx_events,
    resolve_bgm_path,
)
from worker.render.social_canvas import build_social_media_layers
from worker.render.stomp_typo import render_stomp_typo
from worker.render.swiss_lab import render_swiss_lab
from worker.render.template_library import LIBRARY_TEMPLATE_IDS, render_template_library
from worker.render.tts import ContinuousAudio, FallbackTts, Synthesizer, TtsError, WordTiming
from worker.settings import Settings

log = logging.getLogger("worker.render.ffmpeg")

VALID_TRANSITIONS = ("smoothup", "wipeup", "slide", "zoomin", "fadewhite", "fade", "none")
TRANSITION_XFADE_MAP: dict[str, str] = {
    "smoothup": "smoothup",
    "wipeup": "wipeup",
    "slide": "smoothleft",
    "zoomin": "zoomin",
    "fadewhite": "fadewhite",
    "fade": "fade",
}
TEMPLATE_DEFAULT_TRANSITION: dict[str, str] = {
    "social-media": "smoothup",
    "offset-shadow-lite": "wipeup",
    "offset-shadow": "slide",
    "review-pro": "zoomin",
    "kinetic-promo": "fadewhite",
    "modular-saas": "none",
    "stomp-typo": "none",
    "swiss-lab": "none",
    "modular-composer": "none",
    "music-mv": "none",
    "explainer-host": "none",
    "brand-ribbon": "none",
    "light-grunge": "none",
    "dem-nguoc": "none",
    "ban-tin": "none",
    "neon": "none",
    "pixel": "none",
    "chia-doi": "none",
}
VALID_CAPTION_STYLES = ("highlight-box", "karaoke-pop", "clean-minimal")
TEMPLATE_DEFAULT_CAPTION_STYLE: dict[str, str] = {
    "offset-shadow": "highlight-box",
    "offset-shadow-lite": "highlight-box",
    "social-media": "karaoke-pop",
    "review-pro": "clean-minimal",
    "kinetic-promo": "karaoke-pop",
    "modular-saas": "clean-minimal",
    "stomp-typo": "clean-minimal",
    "swiss-lab": "clean-minimal",
    "modular-composer": "clean-minimal",
    "music-mv": "karaoke-pop",
    "explainer-host": "clean-minimal",
    "brand-ribbon": "clean-minimal",
    "light-grunge": "clean-minimal",
    "dem-nguoc": "clean-minimal",
    "ban-tin": "clean-minimal",
    "neon": "clean-minimal",
    "pixel": "clean-minimal",
    "chia-doi": "clean-minimal",
}
TEMPLATE_DEFAULT_BGM_PRESET: dict[str, str] = {
    "social-media": "upbeat-social",
    "offset-shadow": "lofi-tech",
    "offset-shadow-lite": "lofi-tech",
    "review-pro": "corporate-clean",
    "kinetic-promo": "kinetic-funk",
    "modular-saas": "minimal-tech",
    "stomp-typo": "stomp-percussion",
    "swiss-lab": "minimal-tech",
    "modular-composer": "upbeat-social",
    "music-mv": "stomp-percussion",
    "explainer-host": "upbeat-social",
    "brand-ribbon": "kinetic-funk",
    "light-grunge": "kinetic-funk",
    "dem-nguoc": "kinetic-funk",
    "ban-tin": "corporate-clean",
    "neon": "minimal-tech",
    "pixel": "upbeat-social",
    "chia-doi": "lofi-tech",
}

PRO_TEMPLATES = {
    "offset-shadow",
    "offset-shadow-lite",
    "social-media",
    "short-countdown",
    "review-pro",
    "kinetic-promo",
    "modular-saas",
    "stomp-typo",
    "swiss-lab",
    "modular-composer",
    "music-mv",
    "product-spotlight",
    "explainer-host",
    "brand-ribbon",
    "light-grunge",
    *LIBRARY_TEMPLATE_IDS,
    "animation",
    "reels-aurora",
    "reels-editorial",
    "reels-neon",
    "reels-comparison",
}
SUPPORTED_TEMPLATES = set(SUPPORTED_IDS)

# Các preset lấy cảm hứng từ catalog template MIT của AI-auto-generate-video.
# Renderer vẫn thuộc P1: clip/ảnh thật của sản phẩm luôn được đặt contain trong khung.
TEMPLATE_PALETTES = {
    "offset-shadow": ("faf3ec", "e44332", "ffffff"),
    "offset-shadow-lite": ("0f766e", "facc15", "ffffff"),
    "social-media": ("ffffff", "e1306c", "ffffff"),
    "short-countdown": ("facc15", "111827", "ffffff"),
    "animation": ("180d2b", "e879f9", "2c1b46"),
    "review-pro": ("07110d", "8ee8bc", "15231d"),
    "kinetic-promo": ("dc0a14", "6b0206", "ffffff"),
    "modular-saas": ("f3f4f4", "16a85c", "ffffff"),
    "stomp-typo": ("1d0e4b", "3ae873", "ffffff"),
    "swiss-lab": ("111111", "e53e22", "eae8e1"),
    "modular-composer": ("f4f6fa", "16a85c", "ffffff"),
    "music-mv": ("141722", "e85848", "ffffff"),
    "explainer-host": ("f9f7f2", "e85d2a", "ffffff"),
    "brand-ribbon": ("f5f4f2", "ff3008", "4b0436"),
    "light-grunge": ("f6f5f1", "e03a2e", "141414"),
    "dem-nguoc": ("1f3a93", "ffd60a", "ffffff"),
    "ban-tin": ("0a1530", "ff4b55", "0a1530"),
    "neon": ("07040f", "ff2bd6", "100628"),
    "pixel": ("14142b", "ffcc00", "1d1d3f"),
    "chia-doi": ("0e1116", "b8f13a", "1b212c"),
    "reels-aurora": ("160d35", "ff9a3d", "30205f"),
    "reels-editorial": ("efe9df", "e6372f", "28231f"),
    "reels-neon": ("070912", "22d3ee", "171b2d"),
    "reels-comparison": ("071918", "34e0c0", "123432"),
}

ICON_RULES = (
    (("lịch", "calendar", "schedule", "thời khóa"), "calendar-days", "schedule"),
    (("bảo mật", "secure", "security", "quyền"), "shield-check", "security"),
    (("tìm", "search", "tra cứu"), "search", "search"),
    (("nhanh", "tốc độ", "instant", "real-time"), "zap", "speed"),
    (
        ("thống kê", "kết quả", "report", "analytics", "điểm"),
        "chart-no-axes-column-increasing",
        "results",
    ),
    (("người dùng", "sinh viên", "đội ngũ", "team", "users"), "users-round", "users"),
    (("điện thoại", "smartphone", "mobile", "hướng dẫn"), "smartphone", "guide"),
    (("giọng", "audio", "voice", "nghe"), "headphones", "audio"),
    (("đối đầu", "so sánh", "versus", " vs "), "scale", "compare"),
    (("top 3", "đếm ngược", "thứ ba", "hạng"), "trophy", "top3"),
    (("video", "demo", "xem", "play"), "circle-play", "demo_short"),
)
ICON_GLYPHS = {
    "calendar-days": "▦",
    "shield-check": "⬡",
    "search": "⌕",
    "zap": "ϟ",
    "chart-no-axes-column-increasing": "▥",
    "users-round": "♙",
    "smartphone": "▯",
    "headphones": "♫",
    "scale": "⚖",
    "trophy": "♜",
    "circle-play": "▶",
    "sparkles": "✦",
}
ICON_FILES = {
    "calendar-days",
    "shield-check",
    "search",
    "zap",
    "chart-no-axes-column-increasing",
    "users-round",
    "smartphone",
    "headphones",
    "scale",
    "trophy",
    "circle-play",
}
STOPWORDS = {
    "và",
    "của",
    "cho",
    "trong",
    "trên",
    "một",
    "những",
    "được",
    "với",
    "các",
    "giúp",
    "ngay",
    "theo",
    "từ",
    "đến",
    "là",
    "có",
    "the",
    "and",
    "for",
    "your",
}


class RenderError(RuntimeError):
    pass


@dataclass(frozen=True)
class RenderResult:
    video: Path
    manifest: dict[str, Any]


def _image_has_content(path: Path) -> bool:
    try:
        with Image.open(path) as image:
            stat = ImageStat.Stat(image.convert("RGB"))
        return sum(stat.var) / len(stat.var) >= 4
    except (OSError, ValueError):
        return False


def _run(command: list[str], timeout: int = 600) -> None:
    try:
        done = subprocess.run(command, check=True, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise RenderError(f"không tìm thấy chương trình: {command[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RenderError("FFmpeg quá thời gian cho phép") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc))[-1200:]
        raise RenderError(f"FFmpeg thất bại: {detail}") from exc
    if done.returncode:
        raise RenderError("FFmpeg kết thúc bất thường")


def _ass_escape(text: str) -> str:
    return text.replace("\\", "／").replace("{", "(").replace("}", ")").replace("\n", r"\N")


def _ass_time(seconds: float) -> str:
    centiseconds = max(0, round(seconds * 100))
    hours, remainder = divmod(centiseconds, 360000)
    minutes, remainder = divmod(remainder, 6000)
    secs, cents = divmod(remainder, 100)
    return f"{hours}:{minutes:02}:{secs:02}.{cents:02}"


_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_OPEN_PUNCT = frozenset("（《〈【「『“‘([")
_CLOSE_PUNCT = frozenset("，。！？、；：）》〉】」』”’—…·,.!?;:)]\"'")
_CLAUSE_BREAK_PUNCT = frozenset("。！？，；：.!?,;")


def _norm_speech_unit(text: str) -> str:
    return "".join(ch.lower() for ch in text if ch.isalnum())


def _tokenize_caption_text(text: str) -> list[tuple[str, str]]:
    """Tách văn bản thành các cặp `(sep_before, token)` giữ nguyên khoảng trắng & dấu câu.

    - Ngôn ngữ có dấu cách (VI/EN/ES): giữ đúng tách từ theo khoảng trắng.
    - Văn bản chứa CJK (ZH/JA/KO): tách cụm 2 chữ CJK liên tiếp, giữ nguyên cụm Latin/số/URL
      (`aistudio.google.com`, `100%`) và gắn dấu câu đóng vào token đứng trước để tái tạo chính
      xác chuỗi gốc khi nối `"".join(sep + tok for sep, tok in tokens)`.
    """
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    if not _CJK_CHAR_RE.search(cleaned):
        return [("" if idx == 0 else " ", word) for idx, word in enumerate(cleaned.split(" "))]

    tokens: list[tuple[str, str]] = []
    sep_buf = ""
    prefix_buf = ""
    i = 0
    n = len(cleaned)
    while i < n:
        ch = cleaned[i]
        if ch == " ":
            sep_buf += " "
            i += 1
            continue
        if ch in _OPEN_PUNCT:
            prefix_buf += ch
            i += 1
            continue
        if ch in _CLOSE_PUNCT:
            if tokens and not sep_buf and not prefix_buf:
                prev_sep, prev_tok = tokens[-1]
                tokens[-1] = (prev_sep, prev_tok + ch)
            else:
                tokens.append((sep_buf, prefix_buf + ch))
                sep_buf = ""
                prefix_buf = ""
            i += 1
            continue
        if _CJK_CHAR_RE.match(ch):
            end = i + 1
            if end < n and _CJK_CHAR_RE.match(cleaned[end]):
                end += 1
            tokens.append((sep_buf, prefix_buf + cleaned[i:end]))
            sep_buf = ""
            prefix_buf = ""
            i = end
            continue
        # Cụm Latin / số / URL: giữ dấu `.` `/` `-` `'` nội bộ nếu phía sau vẫn là ký tự từ/số.
        end = i + 1
        while end < n:
            nxt = cleaned[end]
            if nxt == " " or _CJK_CHAR_RE.match(nxt) or nxt in _OPEN_PUNCT:
                break
            if nxt in _CLOSE_PUNCT:
                after = cleaned[end + 1] if end + 1 < n else ""
                if (
                    not after
                    or after == " "
                    or bool(_CJK_CHAR_RE.match(after))
                    or after in _OPEN_PUNCT
                    or after in _CLOSE_PUNCT
                ):
                    break
            end += 1
        tokens.append((sep_buf, prefix_buf + cleaned[i:end]))
        sep_buf = ""
        prefix_buf = ""
        i = end

    if prefix_buf:
        if tokens and not sep_buf:
            prev_sep, prev_tok = tokens[-1]
            tokens[-1] = (prev_sep, prev_tok + prefix_buf)
        else:
            tokens.append((sep_buf, prefix_buf))
    return tokens


def _token_visual_units(tok: str) -> int:
    cjk_count = len(_CJK_CHAR_RE.findall(tok))
    if cjk_count > 0:
        return max(1, cjk_count)
    return 2 if _norm_speech_unit(tok) else 1


def _chunk_caption_tokens(
    tokens: list[tuple[str, str]], target_words: int = 7
) -> list[list[tuple[str, str]]]:
    """Chia token thành các cụm hiển thị tự nhiên theo ngôn ngữ (khớp ranh giới câu CJK)."""
    if not tokens:
        return []
    has_cjk = any(_CJK_CHAR_RE.search(tok) for _, tok in tokens)
    if not has_cjk:
        chunks: list[list[tuple[str, str]]] = []
        for start in range(0, len(tokens), max(1, target_words)):
            chunk = list(tokens[start : start + max(1, target_words)])
            chunk[0] = ("", chunk[0][1])
            chunks.append(chunk)
        return chunks

    max_units = 14 if target_words >= 7 else 11
    min_break_units = max(4, max_units // 2)
    chunks = []
    cur: list[tuple[str, str]] = []
    cur_units = 0
    total = len(tokens)
    for idx, (sep, tok) in enumerate(tokens):
        units = _token_visual_units(tok)
        is_last = idx == total - 1
        allow_tail_absorb = is_last and cur and (cur_units + units <= max_units + 2)
        if cur and (cur_units + units > max_units) and not allow_tail_absorb:
            cur[0] = ("", cur[0][1])
            chunks.append(cur)
            cur = [("", tok)]
            cur_units = units
        else:
            cur.append((sep if cur else "", tok))
            cur_units += units
        if cur and not is_last and cur_units >= min_break_units and tok[-1] in _CLAUSE_BREAK_PUNCT:
            cur[0] = ("", cur[0][1])
            chunks.append(cur)
            cur = []
            cur_units = 0
    if cur:
        cur[0] = ("", cur[0][1])
        chunks.append(cur)
    return chunks


def _caption_chunks(text: str, target_words: int = 7) -> list[str]:
    chunked = _chunk_caption_tokens(_tokenize_caption_text(text), target_words=target_words)
    return ["".join(sep + tok for sep, tok in chunk) for chunk in chunked]


def _align_tokens_to_word_timings(
    tokens: list[tuple[str, str]],
    word_timings: list[WordTiming],
    clip_origin_s: float,
    duration: float,
) -> list[tuple[str, str, float, float]] | None:
    """Căn chỉnh mốc thời gian từng token hiển thị bằng đối chiếu chuỗi ký tự với `WordTiming`."""
    if not tokens or not word_timings:
        return None
    spoken = [wt for wt in word_timings if _norm_speech_unit(wt.text)]
    if not spoken:
        return None

    d_chars: list[str] = []
    tok_ranges: list[tuple[int, int]] = []
    for _, tok in tokens:
        norm = _norm_speech_unit(tok)
        start_idx = len(d_chars)
        d_chars.extend(norm)
        tok_ranges.append((start_idx, len(d_chars)))

    t_chars: list[str] = []
    char_to_wt: list[int] = []
    for wt_idx, wt in enumerate(spoken):
        norm = _norm_speech_unit(wt.text)
        t_chars.extend(norm)
        char_to_wt.extend([wt_idx] * len(norm))

    if not d_chars or not t_chars:
        return None

    d_str = "".join(d_chars)
    t_str = "".join(t_chars)
    matcher = difflib.SequenceMatcher(None, d_str, t_str, autojunk=False)
    if matcher.ratio() < 0.25:
        return None

    n_d = len(d_str)
    n_t = len(t_str)
    char_map = [-1] * n_d
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            char_map[block.a + offset] = block.b + offset

    matched = [idx for idx, val in enumerate(char_map) if val >= 0]
    if not matched:
        return None

    if matched[0] > 0:
        first_d = matched[0]
        first_t = char_map[first_d]
        for d in range(first_d):
            char_map[d] = min(n_t - 1, round((d / first_d) * first_t))

    for idx in range(len(matched) - 1):
        d0, d1 = matched[idx], matched[idx + 1]
        if d1 - d0 <= 1:
            continue
        t0, t1 = char_map[d0], char_map[d1]
        span_d = d1 - d0
        span_t = max(0, t1 - t0)
        for d in range(d0 + 1, d1):
            char_map[d] = min(n_t - 1, t0 + round(((d - d0) / span_d) * span_t))

    if matched[-1] < n_d - 1:
        last_d = matched[-1]
        last_t = char_map[last_d]
        span_d = (n_d - 1) - last_d
        span_t = (n_t - 1) - last_t
        for d in range(last_d + 1, n_d):
            char_map[d] = min(n_t - 1, last_t + round(((d - last_d) / span_d) * span_t))

    max_ws = max(0.0, duration - 0.04)
    aligned: list[tuple[str, str, float, float]] = []
    for (sep, tok), (a, b) in zip(tokens, tok_ranges, strict=True):
        if b > a:
            wt_first = spoken[char_to_wt[char_map[a]]]
            wt_last = spoken[char_to_wt[char_map[b - 1]]]
            raw_start = wt_first.start_s - clip_origin_s
            raw_end = wt_last.end_s - clip_origin_s
        else:
            prev_end = aligned[-1][3] if aligned else 0.0
            raw_start = prev_end
            raw_end = prev_end + 0.04
        ws = max(0.0, min(max_ws, raw_start))
        if aligned:
            ws = max(ws, aligned[-1][2])
        ws = min(max_ws, ws)
        we = min(duration, max(ws + 0.04, raw_end)) if duration >= 0.04 else duration
        aligned.append((sep, tok, ws, we))
    return aligned


INTERNAL_ROLES = {"HOOK", "PROBLEM", "DEMO", "RESULT", "CTA", "FEATURE", "PROOF"}


def _display_headline(
    scene: dict[str, Any], script: dict[str, Any], override: dict[str, Any], narration: str
) -> str:
    """Dùng câu người xem hiểu được, không đưa role nội bộ lên video."""
    role = str(scene.get("role") or "").lower()
    approved = (
        script.get("hook") if role == "hook" else script.get("cta") if role == "cta" else None
    )
    approved_text = approved.get("text") if isinstance(approved, dict) else None
    override_headline = str(override.get("headline") or "").strip()
    if override_headline.upper() in INTERNAL_ROLES:
        override_headline = ""
    candidate = override_headline or approved_text or scene.get("subtitle_text") or narration
    words = str(candidate or "").strip().split()
    headline = " ".join(words[:11])
    if len(words) > 11:
        headline += "…"
    return headline[:90]


def _media_dimensions(asset: Path, settings: Settings) -> tuple[int, int]:
    """Đọc kích thước gốc (width, height) của ảnh hoặc video để ôm sát khung thẻ."""
    suffix = asset.suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
        try:
            with Image.open(asset) as img:
                w, h = img.size
                if w > 0 and h > 0:
                    return w, h
        except OSError:
            pass
    elif suffix in {".mp4", ".webm", ".mov", ".mkv"}:
        try:
            info = _probe(settings, asset)
            vs = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
            w, h = int(vs.get("width") or 0), int(vs.get("height") or 0)
            if w > 0 and h > 0:
                return w, h
        except RenderError:
            pass
    return 1280, 720


def _fit_box(src_w: int, src_h: int, max_w: int, max_h: int) -> tuple[int, int]:
    scale = min(max_w / max(1, src_w), max_h / max(1, src_h))
    fit_w = max(2, int(round(src_w * scale)) // 2 * 2)
    fit_h = max(2, int(round(src_h * scale)) // 2 * 2)
    return fit_w, fit_h


def _strip_hash(hex_color: str, fallback: str) -> str:
    return normalize_hex(hex_color, f"#{fallback}")[1:].lower()


def _safe_keyword_hex(accent_hex: str, on_dark_pill: bool) -> str:
    """Đảm bảo màu nhấn từ khóa phụ đề luôn có độ tương phản cao, không bị chìm."""
    lum = relative_luminance(f"#{accent_hex}")
    if on_dark_pill and lum < 0.22:
        r, g, b = _hex_rgb(accent_hex, "#fde047")
        # Nâng độ sáng giữ nguyên tông màu brand (vd. hồng Instagram #E1306C -> #FF6B9D)
        lr = min(255, round(r + (255 - r) * 0.42))
        lg = min(255, round(g + (255 - g) * 0.42))
        lb = min(255, round(b + (255 - b) * 0.42))
        bright = f"{lr:02x}{lg:02x}{lb:02x}"
        return bright if relative_luminance(f"#{bright}") >= 0.26 else "fde047"
    if not on_dark_pill and lum > 0.72:
        return "e44332"
    return accent_hex


def _ass_color(hex_color: str) -> str:
    value = hex_color.lstrip("#").zfill(6)[-6:]
    return f"&H00{value[4:6]}{value[2:4]}{value[0:2]}"


def _graphic_cues(role: str, headline: str, narration: str) -> dict[str, Any]:
    haystack = f"{role} {headline} {narration}".lower()
    icon, badge = "sparkles", ui_label("highlight")
    for keywords, candidate_icon, candidate_badge in ICON_RULES:
        if any(keyword in haystack for keyword in keywords):
            icon, badge = candidate_icon, ui_label(candidate_badge)
            break
    words = [word.strip(".,:;!?()[]{}\"'“”").lower() for word in narration.split()]
    keywords = sorted(
        {word for word in words if len(word) >= 5 and word not in STOPWORDS},
        key=lambda word: (-len(word), words.index(word)),
    )[:2]
    role_lower = role.lower()
    card = "hook" if "hook" in role_lower else "cta" if "cta" in role_lower else "feature"
    if "vs" in haystack or "đối đầu" in haystack or "so sánh" in haystack:
        card = "comparison"
    elif "top 3" in haystack or "đếm ngược" in haystack:
        card = "countdown"
    return {
        "icon": icon,
        "icon_glyph": ICON_GLYPHS[icon],
        "badge": badge,
        "keywords": keywords,
        "card": card,
    }


def _rasterize_lucide_icons(names: set[str], output_dir: Path, accent: str) -> dict[str, Path]:
    """Raster hóa SVG Lucide đã đóng gói bằng Chromium local, không truy cập mạng."""
    selected = names & ICON_FILES
    if not selected:
        return {}
    icon_dir = Path(__file__).parent / "assets" / "lucide"
    svg_by_name: dict[str, str] = {}
    for name in selected:
        path = icon_dir / f"{name}.svg"
        if not path.is_file():
            continue
        svg = path.read_text(encoding="utf-8")
        svg = svg.replace('stroke="currentColor"', f'stroke="#{accent}"')
        svg_by_name[name] = svg
    if not svg_by_name:
        return {}
    output_dir.mkdir(parents=True, exist_ok=True)
    targets = {name: output_dir / f"{name}-{accent}.png" for name in svg_by_name}
    missing = {name: svg for name, svg in svg_by_name.items() if not targets[name].is_file()}
    if missing:
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                page = browser.new_page(
                    viewport={"width": 192, "height": 192}, device_scale_factor=1
                )
                for name, svg in missing.items():
                    page.set_content(
                        "<html><body style='margin:0;background:transparent;display:grid;"
                        "place-items:center;width:192px;height:192px'>"
                        f"{svg}</body></html>",
                        wait_until="load",
                    )
                    page.locator("svg").evaluate(
                        "el => {el.setAttribute('width','144');el.setAttribute('height','144')}"
                    )
                    page.locator("body").screenshot(path=str(targets[name]), omit_background=True)
                browser.close()
        except Exception as exc:  # noqa: BLE001
            detail = " ".join(str(exc).split())[:300]
            suffix = f": {detail}" if detail else ""
            raise RenderError(
                f"không raster hóa được icon Lucide ({type(exc).__name__}){suffix}"
            ) from exc
    return {name: path for name, path in targets.items() if path.is_file()}


def _highlight_ass(
    text: str, keywords: list[str], accent: str, *, reset_style: str = "Caption"
) -> str:
    escaped = _ass_escape(text)
    for keyword in sorted(keywords, key=len, reverse=True):
        pattern = re.compile(re.escape(keyword), re.IGNORECASE)
        escaped = pattern.sub(
            lambda match: f"{{\\c{accent}\\b1}}{match.group(0)}{{\\r{reset_style}}}",
            escaped,
        )
    return escaped


def _caption_chunk_spans(
    chunks: list[str],
    duration: float,
    *,
    word_timings: list[WordTiming] | None = None,
    clip_origin_s: float = 0.0,
    speech_span: tuple[float, float] | None = None,
) -> list[tuple[float, float]]:
    """Tính mốc (start, end) cục bộ cho từng cụm phụ đề, ưu tiên khớp theo WordBoundary."""
    if not chunks:
        return []
    total_chunk_words = sum(len(chunk.split()) for chunk in chunks)
    if word_timings and total_chunk_words > 0 and len(word_timings) >= len(chunks):
        spans: list[tuple[float, float]] = []
        word_cursor = 0
        n_words = len(word_timings)
        for index, chunk in enumerate(chunks):
            if index == len(chunks) - 1:
                end_idx = n_words
            else:
                expected_share = len(chunk.split()) / total_chunk_words
                take = max(1, round(expected_share * n_words))
                end_idx = min(n_words - (len(chunks) - 1 - index), word_cursor + take)
            fallback_word = word_timings[min(word_cursor, n_words - 1)]
            group = word_timings[word_cursor:end_idx] or [fallback_word]
            word_cursor = end_idx
            start = max(0.0, min(duration, group[0].start_s - clip_origin_s))
            end = max(start + 0.12, min(duration, group[-1].end_s - clip_origin_s + 0.12))
            spans.append((start, end))
        # Cho mỗi cụm nối liền sang cụm kế tiếp (tối đa +0.18s) để phụ đề không bị chớp tắt.
        smoothed: list[tuple[float, float]] = []
        for idx, (start, end) in enumerate(spans):
            if idx + 1 < len(spans):
                nxt_start = spans[idx + 1][0]
                if nxt_start > start:
                    end = min(nxt_start, max(end, min(nxt_start, end + 0.18)))
            smoothed.append((start, min(duration, max(start + 0.08, end))))
        return smoothed

    if speech_span is not None:
        win_start = max(0.0, min(duration, speech_span[0] - clip_origin_s))
        win_end = max(win_start + 0.2, min(duration, speech_span[1] - clip_origin_s))
    else:
        win_start, win_end = 0.0, duration
    span_len = max(0.1, win_end - win_start)
    chunk_duration = span_len / len(chunks)
    return [
        (
            win_start + index * chunk_duration,
            min(duration, win_start + (index + 1) * chunk_duration + 0.08),
        )
        for index in range(len(chunks))
    ]


def _align_chunk_word_timings(
    chunks: list[str],
    chunk_spans: list[tuple[float, float]],
    word_timings: list[WordTiming] | None,
    clip_origin_s: float,
    duration: float,
) -> list[list[tuple[str, float, float]]] | None:
    """Ánh xạ `WordTiming` về từng từ hiển thị trong mỗi cụm phụ đề (lệch < 150ms)."""
    if not chunks or not word_timings:
        return None
    total_chunk_words = sum(len(chunk.split()) for chunk in chunks)
    if total_chunk_words <= 0 or len(word_timings) < len(chunks):
        return None

    result: list[list[tuple[str, float, float]]] = []
    n_words = len(word_timings)
    word_cursor = 0
    for idx, (chunk, (c_start, c_end)) in enumerate(zip(chunks, chunk_spans, strict=True)):
        display_words = chunk.split()
        if not display_words:
            result.append([])
            continue
        if idx == len(chunks) - 1:
            end_idx = n_words
        else:
            expected_share = len(display_words) / total_chunk_words
            take = max(1, round(expected_share * n_words))
            end_idx = min(n_words - (len(chunks) - 1 - idx), word_cursor + take)
        group = word_timings[word_cursor:end_idx]
        word_cursor = end_idx
        if not group:
            step = max(0.06, (c_end - c_start) / len(display_words))
            result.append(
                [
                    (
                        w,
                        c_start + j * step,
                        c_end if j == len(display_words) - 1 else c_start + (j + 1) * step,
                    )
                    for j, w in enumerate(display_words)
                ]
            )
            continue

        m = len(display_words)
        g_len = len(group)
        raw_slots: list[tuple[str, float, float]] = []
        for j, w in enumerate(display_words):
            g0 = min(g_len - 1, (j * g_len) // m)
            g1 = min(g_len - 1, max(g0, ((j + 1) * g_len) // m - 1))
            ws = max(c_start, min(duration, group[g0].start_s - clip_origin_s))
            we = max(ws + 0.04, min(duration, group[g1].end_s - clip_origin_s))
            raw_slots.append((w, ws, we))

        # Nối liền mốc các từ trong cùng 1 chunk để phụ đề không bị nhấp nháy giữa các từ.
        contiguous: list[tuple[str, float, float]] = []
        for j, (w, ws, _we) in enumerate(raw_slots):
            slot_start = c_start if j == 0 else max(contiguous[-1][2], ws)
            if j + 1 < len(raw_slots):
                nxt_start = max(slot_start + 0.04, raw_slots[j + 1][1])
                slot_end = min(c_end, nxt_start)
            else:
                slot_end = max(slot_start + 0.04, c_end)
            contiguous.append((w, slot_start, min(duration, max(slot_start + 0.04, slot_end))))
        result.append(contiguous)
    return result


def _ass(
    path: Path,
    text: str,
    headline: str,
    width: int,
    height: int,
    duration: float,
    template: str,
    graphics: dict[str, Any],
    *,
    bg_hex: str = "111827",
    accent_hex: str = "8ee8bc",
    card_hex: str = "ffffff",
    has_media: bool = True,
    captions_only: bool = False,
    word_timings: list[WordTiming] | None = None,
    clip_origin_s: float = 0.0,
    speech_span: tuple[float, float] | None = None,
    caption_style: str | None = None,
) -> None:
    is_portrait = height > width
    is_hd = max(width, height) >= 1600
    is_light_bg = relative_luminance(f"#{bg_hex}") > 0.42
    is_light_card = relative_luminance(f"#{card_hex}") > 0.42
    font = "Georgia" if template == "vintage" else "Arial"
    resolved_caption_style = (
        caption_style
        if caption_style in VALID_CAPTION_STYLES
        else TEMPLATE_DEFAULT_CAPTION_STYLE.get(template, "clean-minimal")
    )

    caption_margin_x = round(width * 0.08)
    caption_margin_v = (210 if is_hd else 140) if is_portrait else (56 if is_hd else 38)
    badge_margin_v = (128 if is_hd else 86) if is_portrait else (34 if is_hd else 24)
    headline_margin_v = (232 if is_hd else 156) if is_portrait else (96 if is_hd else 64)
    headline_margin_x = round(width * 0.08)

    style_format = (
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding"
    )

    # Phụ đề: đồng bộ theo `caption_style` (`highlight-box`, `karaoke-pop`, `clean-minimal`).
    caption_size = (56 if is_hd else 38) if is_portrait else (44 if is_hd else 32)
    if resolved_caption_style == "highlight-box":
        caption_pad = 14 if is_hd else 10
        caption_shadow = 6 if template == "offset-shadow" else 3
        caption_box_ass = (
            "&H220B121C"
            if template == "offset-shadow-lite"
            else ("&H00111827" if template == "offset-shadow" or is_light_bg else "&H180B101B")
        )
        caption_shadow_ass = (
            _ass_color(accent_hex)
            if (template == "offset-shadow" and not is_light_bg)
            else "&H00000000"
        )
        sm_margin_v = caption_margin_v + (
            26 if template == "offset-shadow-lite" and is_portrait else 0
        )
        caption_effective_size = caption_size
        caption_effective_margin_v = sm_margin_v
        caption_uses_box = True
        style = (
            f"Style: Caption,{font},{caption_size},&H00FFFFFF,&H000000FF,{caption_box_ass},"
            f"{caption_shadow_ass},-1,0,0,0,100,100,0,0,3,{caption_pad},{caption_shadow},2,"
            f"{caption_margin_x},{caption_margin_x},{sm_margin_v},1"
        )
    elif resolved_caption_style == "karaoke-pop":
        caption_pad = 14 if is_hd else 10
        caption_box_ass = "&H10111827" if is_light_bg else "&H200B101B"
        caption_effective_size = caption_size
        caption_effective_margin_v = caption_margin_v
        caption_uses_box = True
        style = (
            f"Style: Caption,{font},{caption_size},&H00FFFFFF,&H000000FF,{caption_box_ass},"
            f"&H00000000,-1,0,0,0,100,100,0,0,3,{caption_pad},3,2,"
            f"{caption_margin_x},{caption_margin_x},{caption_margin_v},1"
        )
    elif template == "offset-shadow-lite":
        caption_outline = 6 if is_hd else 4
        sm_margin_v = caption_margin_v + (30 if is_portrait else 0)
        caption_effective_size = caption_size
        caption_effective_margin_v = sm_margin_v
        caption_uses_box = False
        style = (
            f"Style: Caption,{font},{caption_size},&H00FFFFFF,&H000000FF,&H000B121C,"
            f"&H66000000,-1,0,0,0,100,100,0,0,1,{caption_outline},2,2,"
            f"{caption_margin_x},{caption_margin_x},{sm_margin_v},1"
        )
    else:
        # clean-minimal: gọn 1-2 dòng đáy khung, nền bán trong suốt tinh tế
        caption_pad = 12 if is_hd else 8
        min_size = (50 if is_hd else 34) if is_portrait else (40 if is_hd else 28)
        caption_box_ass = "&H28111827" if is_light_bg else "&H3807110D"
        caption_effective_size = min_size
        caption_effective_margin_v = caption_margin_v
        caption_uses_box = True
        style = (
            f"Style: Caption,{font},{min_size},&H00FFFFFF,&H000000FF,{caption_box_ass},"
            f"&H00000000,-1,0,0,0,100,100,0,0,3,{caption_pad},2,2,"
            f"{caption_margin_x},{caption_margin_x},{caption_margin_v},1"
        )

    # Tiêu đề đặt gọn phía trên khung sản phẩm, tự tính tương phản theo màu nền.
    headline_primary = "&H00111827" if is_light_bg else "&H00FFFFFF"
    headline_outline = _ass_color(bg_hex) if is_light_bg else "&H000B101B"
    headline_size = (56 if is_hd else 38) if is_portrait else (44 if is_hd else 30)
    headline_style = (
        f"Style: Headline,{font},{headline_size},{headline_primary},"
        f"&H000000FF,{headline_outline},&H40000000,-1,0,0,0,100,100,0,0,1,"
        f"{2 if is_light_bg else 4},{0 if is_light_bg else 2},8,"
        f"{headline_margin_x},{headline_margin_x},{headline_margin_v},1"
    )

    # Badge căn giữa trên cùng, nền màu nhấn (hoặc đen đậm), chữ tương phản tuyệt đối + bóng lệch.
    badge_bg_hex = accent_hex if relative_luminance(f"#{accent_hex}") < 0.65 else "111827"
    badge_fg_hex = contrast_text_for(f"#{badge_bg_hex}")[1:]
    badge_bg_ass = _ass_color(badge_bg_hex)
    badge_fg_ass = _ass_color(badge_fg_hex)
    badge_size = (30 if is_hd else 22) if is_portrait else (26 if is_hd else 18)
    badge_pad = 12 if is_hd else 8
    badge_shadow = 6 if template == "offset-shadow" else 2
    badge_style = (
        f"Style: Badge,{font},{badge_size},{badge_fg_ass},&H000000FF,"
        f"{badge_bg_ass},&H00111827,-1,0,0,0,100,100,1,0,3,{badge_pad},{badge_shadow},8,"
        f"70,70,{badge_margin_v},1"
    )

    # Card chỉ dùng cho cảnh text-only (vd. CTA không có ảnh), đặt chính giữa khung thẻ.
    card_fg = "&H00111827" if is_light_card else "&H00FFFFFF"
    card_size = (58 if is_hd else 40) if is_portrait else (48 if is_hd else 34)
    card_style = (
        f"Style: Card,{font},{card_size},{card_fg},&H000000FF,"
        f"{card_fg},&H00000000,-1,0,0,0,100,100,0,0,1,0,0,5,"
        f"{round(width * 0.14)},{round(width * 0.14)},120,1"
    )

    keyword_hex = (
        "FACC15"
        if template == "offset-shadow-lite"
        else _safe_keyword_hex(accent_hex, on_dark_pill=True)
    )
    keyword_ass = _ass_color(keyword_hex)
    hl_box_hex = "FACC15" if template == "offset-shadow-lite" else accent_hex
    hl_box_ass = _ass_color(hl_box_hex)
    hl_box_fg_ass = _ass_color(contrast_text_for(f"#{hl_box_hex}")[1:])
    # Tách style lớp phủ chữ/pill có cùng thông số font & căn lề với Caption để nền BorderStyle=3
    # ở Layer 3 vẽ một khối liền mạch, không bị chạy đè giữa các run khi đổi màu giữa dòng.
    hl_xbord = 6 if is_hd else 4
    hl_ybord = 7 if is_hd else 5
    caption_hl_style = (
        f"Style: CaptionHL,{font},{caption_effective_size},&H00FFFFFF,&H000000FF,"
        f"{hl_box_ass},&H00000000,-1,0,0,0,100,100,0,0,3,{hl_xbord},0,2,"
        f"{caption_margin_x},{caption_margin_x},{caption_effective_margin_v},1"
    )
    caption_text_style = (
        f"Style: CaptionText,{font},{caption_effective_size},&H00FFFFFF,&H000000FF,"
        f"&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,2,"
        f"{caption_margin_x},{caption_margin_x},{caption_effective_margin_v},1"
    )

    events: list[str] = []
    if template in PRO_TEMPLATES:
        if not captions_only:
            countdown = str(graphics.get("countdown", ""))
            badge_label = str(graphics.get("badge", ui_label("highlight"))).strip()
            badge_text = (
                f"#{countdown}  ·  {badge_label}"
                if (template == "short-countdown" and countdown)
                else badge_label
            )
            events.append(
                f"Dialogue: 5,0:00:00.10,{_ass_time(duration)},Badge,,0,0,0,,"
                f"{{\\fad(140,140)}}  {_ass_escape(badge_text)}  "
            )
            if not has_media:
                events.append(
                    f"Dialogue: 3,0:00:00.00,{_ass_time(duration)},Card,,0,0,0,,"
                    f"{{\\fad(160,160)}}{_ass_escape(headline)}"
                )
            else:
                events.append(
                    f"Dialogue: 2,0:00:00.00,{_ass_time(duration)},Headline,,0,0,0,,"
                    f"{{\\fad(160,160)}}{_ass_escape(headline)}"
                )
        target_words = 7 if resolved_caption_style == "clean-minimal" else 5
        all_tokens = _tokenize_caption_text(text)
        chunked_tokens = _chunk_caption_tokens(all_tokens, target_words=target_words)
        chunks = ["".join(sep + tok for sep, tok in chunk) for chunk in chunked_tokens]
        timed_tokens = (
            _align_tokens_to_word_timings(all_tokens, word_timings, clip_origin_s, duration)
            if word_timings
            else None
        )
        word_slots_by_chunk: list[list[tuple[str, str, float, float]]] | None = None
        if timed_tokens is not None and chunked_tokens:
            chunk_timed_groups: list[list[tuple[str, str, float, float]]] = []
            cursor = 0
            for chunk_toks in chunked_tokens:
                group = list(timed_tokens[cursor : cursor + len(chunk_toks)])
                cursor += len(chunk_toks)
                if group:
                    group[0] = ("", group[0][1], group[0][2], group[0][3])
                chunk_timed_groups.append(group)

            raw_spans: list[tuple[float, float]] = []
            for group in chunk_timed_groups:
                c_start = group[0][2]
                c_end = min(duration, max(c_start + 0.12, group[-1][3] + 0.14))
                raw_spans.append((c_start, c_end))

            chunk_spans = []
            for idx, (c_start, c_end) in enumerate(raw_spans):
                if idx + 1 < len(raw_spans):
                    nxt_start = raw_spans[idx + 1][0]
                    if nxt_start > c_start:
                        c_end = min(nxt_start, max(c_end, min(nxt_start, c_end + 0.18)))
                chunk_spans.append((c_start, min(duration, max(c_start + 0.08, c_end))))

            if resolved_caption_style in {"highlight-box", "karaoke-pop"}:
                word_slots_by_chunk = []
                for group, (c_start, c_end) in zip(chunk_timed_groups, chunk_spans, strict=True):
                    contiguous: list[tuple[str, str, float, float]] = []
                    for j, (sep, tok, ws, _we) in enumerate(group):
                        slot_start = c_start if j == 0 else max(contiguous[-1][3], ws)
                        if j + 1 < len(group):
                            nxt_start = max(slot_start + 0.04, group[j + 1][2])
                            slot_end = min(c_end, nxt_start)
                        else:
                            slot_end = max(slot_start + 0.04, c_end)
                        contiguous.append(
                            (
                                sep,
                                tok,
                                slot_start,
                                min(duration, max(slot_start + 0.04, slot_end)),
                            )
                        )
                    word_slots_by_chunk.append(contiguous)
        else:
            chunk_spans = _caption_chunk_spans(
                chunks,
                duration,
                word_timings=None,
                clip_origin_s=clip_origin_s,
                speech_span=speech_span,
            )
        if word_slots_by_chunk is not None:
            hide = r"{\1a&HFF&\3a&HFF&\4a&HFF&}"
            show = (
                f"{{\\1a&H00&\\3a&H00&\\4a&HFF&"
                f"\\c{hl_box_fg_ass}\\3c{hl_box_ass}\\xbord{hl_xbord}\\ybord{hl_ybord}}}"
            )
            for chunk_slots in word_slots_by_chunk:
                escaped_pairs = [(sep, _ass_escape(w)) for sep, w, _, _ in chunk_slots]
                base_line = "".join(sep + esc for sep, esc in escaped_pairs)
                for active_idx, (_sep, _w, ws, we) in enumerate(chunk_slots):
                    t_start, t_end = _ass_time(ws), _ass_time(we)
                    if resolved_caption_style == "highlight-box":
                        prefix = "".join(sep + esc for sep, esc in escaped_pairs[:active_idx])
                        active_sep, active_word = escaped_pairs[active_idx]
                        suffix = "".join(sep + esc for sep, esc in escaped_pairs[active_idx + 1 :])
                        hl_line = (
                            (f"{hide}{prefix}{active_sep}" if (prefix or active_sep) else "")
                            + f"{show}{active_word}"
                            + (f"{hide}{suffix}" if suffix else "")
                        )
                        events.append(f"Dialogue: 3,{t_start},{t_end},Caption,,0,0,0,,{base_line}")
                        events.append(f"Dialogue: 4,{t_start},{t_end},CaptionHL,,0,0,0,,{hl_line}")
                    else:
                        rendered_parts: list[str] = []
                        for j, (sep, esc) in enumerate(escaped_pairs):
                            if j == active_idx:
                                rendered_parts.append(
                                    f"{sep}{{\\c{keyword_ass}\\b1\\fscx108\\fscy108"
                                    f"\\t(0,110,\\fscx100\\fscy100)}}{esc}{{\\rCaptionText}}"
                                )
                            else:
                                rendered_parts.append(f"{sep}{esc}")
                        line = "".join(rendered_parts)
                        events.append(
                            f"Dialogue: 3,{t_start},{t_end},"
                            f"Caption,,0,0,0,,{{\\1a&HFF&}}{base_line}"
                        )
                        events.append(f"Dialogue: 4,{t_start},{t_end},CaptionText,,0,0,0,,{line}")
        else:
            for chunk, (start, end) in zip(chunks, chunk_spans, strict=True):
                entrance = (
                    r"{\fad(60,80)\fscx92\fscy92\t(0,110,\fscx100\fscy100)}"
                    if resolved_caption_style in {"highlight-box", "karaoke-pop"}
                    else r"{\fad(90,90)}"
                )
                t_start, t_end = _ass_time(start), _ass_time(end)
                if caption_uses_box:
                    bg_entrance = entrance[:-1] + r"\1a&HFF&}"
                    hl = _highlight_ass(
                        chunk,
                        list(graphics.get("keywords", [])),
                        keyword_ass,
                        reset_style="CaptionText",
                    )
                    events.append(
                        f"Dialogue: 3,{t_start},{t_end},"
                        f"Caption,,0,0,0,,{bg_entrance}{_ass_escape(chunk)}"
                    )
                    events.append(
                        f"Dialogue: 4,{t_start},{t_end},CaptionText,,0,0,0,,{entrance}{hl}"
                    )
                else:
                    hl = _highlight_ass(chunk, list(graphics.get("keywords", [])), keyword_ass)
                    events.append(f"Dialogue: 3,{t_start},{t_end},Caption,,0,0,0,,{entrance}{hl}")
    else:
        events.append(
            f"Dialogue: 0,0:00:00.00,{_ass_time(duration)},Caption,,0,0,0,,{_ass_escape(text)}"
        )
    content = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0

[V4+ Styles]
{style_format}
{style}
{caption_hl_style}
{caption_text_style}
{headline_style}
{badge_style}
{card_style}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
{chr(10).join(events)}
"""
    path.write_text(content, encoding="utf-8-sig")


def _filter_path(path: Path) -> str:
    value = str(path.resolve()).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")
    return f"'{value}'"


def _motion_filter(
    style: str,
    width: int,
    height: int,
    fps: int,
    duration: float,
    *,
    zoom_delta: float = 0.07,
) -> str:
    """Ken Burns mượt cho ảnh tĩnh (supersample 4× trước zoompan để khử rung làm tròn pixel)."""
    if style == "none":
        return (
            f"scale={width}:{height}:flags=lanczos,setsar=1,loop=loop=-1:size=1:start=0,fps={fps}"
        )
    frames = max(2, round(duration * fps))
    center_x = "iw/2-(iw/zoom/2)"
    center_y = "ih/2-(ih/zoom/2)"
    progress = f"min(1\\,on/{frames - 1})"
    zd = max(0.02, min(0.25, float(zoom_delta)))
    z_top = f"{1.0 + zd:.2f}"
    z_step = f"{zd:.2f}"
    if style == "zoom_out":
        zoom = f"{z_top}-{z_step}*({progress})"
        x, y = center_x, center_y
    elif style == "pan_left":
        zoom = z_top
        x, y = f"(iw-iw/zoom)*(1-({progress}))", center_y
    elif style == "pan_right":
        zoom = z_top
        x, y = f"(iw-iw/zoom)*({progress})", center_y
    else:
        zoom = f"1.0+{z_step}*({progress})"
        x, y = center_x, center_y
    max_dim = max(width, height)
    up_factor = 4 if max_dim <= 1100 else 3 if max_dim <= 1400 else 2
    up_w = max(2, (width * up_factor) // 2 * 2)
    up_h = max(2, (height * up_factor) // 2 * 2)
    mid_factor = 2 if max_dim <= 1280 else 1
    mid_w = max(2, (width * mid_factor) // 2 * 2)
    mid_h = max(2, (height * mid_factor) // 2 * 2)
    post_scale = f",scale={width}:{height}:flags=lanczos,setsar=1" if mid_factor > 1 else ""
    return (
        f"scale={up_w}:{up_h}:flags=lanczos,setsar=1,"
        f"zoompan=z='{zoom}':x='{x}':y='{y}':d={frames}:s={mid_w}x{mid_h}:fps={fps}"
        f"{post_scale}"
    )


def _ease_out_expr(
    start_s: float,
    dur_s: float,
    delta_px: int,
    base_px: int = 0,
    *,
    float_amp: float = 0.0,
    float_freq: float = 1.9,
    float_phase: float = 0.0,
) -> str:
    """Biểu thức FFmpeg trượt mượt cubic ease-out + nhấp nhô nhẹ liên tục để thẻ luôn sống động."""
    end_s = start_s + dur_s
    start_val = base_px + delta_px
    settle = (
        f"{base_px}+({float_amp:.2f})*sin((t-{end_s:.3f})*{float_freq:.2f}+{float_phase:.2f})"
        if float_amp > 0
        else f"{base_px}"
    )
    return (
        f"if(lt(t\\,{start_s:.3f})\\,{start_val}\\,"
        f"if(lt(t\\,{end_s:.3f})\\,{base_px}+({delta_px})*pow(1-(t-{start_s:.3f})/{dur_s:.3f}\\,3)\\,{settle}))"
    )


def _stamp_overshoot_expr(
    start_s: float,
    dur_s: float,
    delta_px: int,
    base_px: int = 0,
    *,
    overshoot_px: int = 7,
) -> str:
    """Hard-Drop / Stamp Entrance (0.28s): rơi nhanh kèm nảy overshoot 6-8px rồi đứng chắc."""
    if delta_px == 0:
        return str(base_px)
    ov = -abs(overshoot_px) if delta_px > 0 else abs(overshoot_px)
    t_mid = start_s + dur_s * 0.70
    end_s = start_s + dur_s
    d1 = max(0.02, dur_s * 0.70)
    d2 = max(0.02, dur_s * 0.30)
    start_val = base_px + delta_px
    return (
        f"if(lt(t\\,{start_s:.3f})\\,{start_val}\\,"
        f"if(lt(t\\,{t_mid:.3f})\\,{base_px}+({ov})"
        f"+({delta_px - ov})*pow(1-(t-{start_s:.3f})/{d1:.3f}\\,3)\\,"
        f"if(lt(t\\,{end_s:.3f})\\,{base_px}+({ov})"
        f"*pow(1-(t-{t_mid:.3f})/{d2:.3f}\\,2)\\,{base_px})))"
    )


def _build_review_pro_effect_assets(
    output_dir: Path,
    scene_id: str,
    *,
    bar_height: int,
    accent_hex: str,
    scale: float,
) -> tuple[Path, Path, Path]:
    """Sinh PNG nhẹ cho Glass Sheen Sweep (thanh macOS) & Cursor Ripple Click (`review-pro`)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    sheen_path = output_dir / f"{scene_id}_rp_sheen.png"
    ripple_a_path = output_dir / f"{scene_id}_rp_ripple_a.png"
    ripple_b_path = output_dir / f"{scene_id}_rp_ripple_b.png"

    sh_w = max(120, round(200 * scale))
    sh_h = max(24, int(bar_height))
    sheen = Image.new("RGBA", (sh_w, sh_h), (0, 0, 0, 0))
    px = sheen.load()
    if px is not None:
        mid = sh_w * 0.5
        half_band = sh_w * 0.24
        for y in range(sh_h):
            slant = (y - sh_h * 0.5) * 0.85
            for x in range(sh_w):
                dist = abs((x - slant) - mid)
                if dist < half_band:
                    strength = (1.0 - dist / half_band) ** 1.8
                    px[x, y] = (255, 255, 255, int(round(125 * strength)))
    sheen.save(sheen_path, format="PNG")

    acc = _hex_rgb(accent_hex, "#8EE8BC")
    for path, radius, alpha, ring_w in (
        (ripple_a_path, max(24, round(36 * scale)), 220, max(3, round(4 * scale))),
        (ripple_b_path, max(44, round(66 * scale)), 155, max(2, round(3 * scale))),
    ):
        size = radius * 2 + round(24 * scale)
        rip = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        rd = ImageDraw.Draw(rip)
        c = size // 2
        rd.ellipse(
            (c - radius, c - radius, c + radius, c + radius),
            outline=(*acc, alpha),
            width=ring_w,
        )
        if path == ripple_a_path:
            dot_r = max(5, round(7 * scale))
            rd.ellipse((c - dot_r, c - dot_r, c + dot_r, c + dot_r), fill=(*acc, 230))
        rip = rip.filter(ImageFilter.GaussianBlur(radius=0.8))
        rip.save(path, format="PNG")

    return sheen_path, ripple_a_path, ripple_b_path


def _build_audio_mix_filter(
    *,
    voice_label: str,
    sfx_idx: int | None,
    bgm_idx: int | None,
    bgm_preset: str,
    total_dur_s: float,
) -> str:
    """Trộn voice + SFX + BGM tự giảm âm (sidechaincompress) chống vỡ tiếng bằng alimiter."""
    parts: list[str] = []
    mix_inputs: list[str] = []
    if bgm_idx is not None:
        parts.append(f"[{voice_label}]asplit=2[v_mix][v_sc]")
        mix_inputs.append("[v_mix]")
        bgm_db = bgm_base_volume_db(bgm_preset)
        # Đặt base cao hơn +4dB so với mức khi có giọng để lúc chuyển cảnh/CTA nhạc nổi nhẹ tự nhiên
        # rồi sidechaincompress kéo xuống đúng mục tiêu (-16/-18/-20dB) khi voice đọc.
        fade_out_st = max(0.0, total_dur_s - 0.55)
        parts.append(
            f"[{bgm_idx}:a]atrim=0:{total_dur_s:.3f},asetpts=PTS-STARTPTS,"
            f"aformat=sample_rates=48000:channel_layouts=mono,"
            f"volume={bgm_db + 4.0:.1f}dB,"
            f"afade=t=in:st=0:d=0.35,afade=t=out:st={fade_out_st:.3f}:d=0.55[bgm_lvl]"
        )
        parts.append(
            "[v_sc]aformat=sample_rates=48000:channel_layouts=mono[v_sc_norm];"
            "[bgm_lvl][v_sc_norm]sidechaincompress="
            "threshold=0.02:ratio=4.5:attack=35:release=320:makeup=1[bgm_duck]"
        )
        mix_inputs.append("[bgm_duck]")
    else:
        mix_inputs.append(f"[{voice_label}]")

    if sfx_idx is not None:
        parts.append(
            f"[{sfx_idx}:a]apad=whole_dur={total_dur_s:.3f},atrim=0:{total_dur_s:.3f}[sfx]"
        )
        mix_inputs.append("[sfx]")

    if len(mix_inputs) == 1:
        parts.append(f"{mix_inputs[0]}alimiter=limit=0.95[aout]")
    else:
        parts.append(
            f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:normalize=0,"
            "alimiter=limit=0.95[aout]"
        )
    return ";".join(parts)


def _split_scene_beats(
    narration: str,
    *,
    target_words: int = 13,
    max_words: int = 20,
) -> list[str]:
    """Tách lời thoại cảnh dài thành các nhịp 3–5 giây (~10–20 từ) theo đúng ranh giới câu."""
    clean = " ".join(narration.strip().split())
    if not clean:
        return []
    if len(clean.split()) <= max_words:
        return [clean]

    raw_sentences = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", clean) if s.strip()]
    beats: list[str] = []
    for sentence in raw_sentences:
        words = sentence.split()
        if len(words) <= max_words:
            # Chỉ ghép 2 câu rất ngắn liên tiếp để mỗi nhịp đủ 3–5 giây, không cắt ngang câu sau.
            if (
                beats
                and beats[-1].endswith((".", "!", "?", "…"))
                and len(beats[-1].split()) < 9
                and len(beats[-1].split()) + len(words) <= target_words + 4
            ):
                beats[-1] = f"{beats[-1]} {sentence}"
            else:
                beats.append(sentence)
            continue
        # Câu đơn dài > max_words: tách tại dấu phẩy/chấm phẩy gần giữa câu nhất.
        clauses = [c.strip() for c in re.split(r"(?<=[,;:])\s+", sentence) if c.strip()]
        if len(clauses) >= 2:
            half = len(words) / 2
            acc = 0
            best_idx = 1
            best_diff = float("inf")
            for idx, clause in enumerate(clauses[:-1], start=1):
                acc += len(clause.split())
                diff = abs(acc - half)
                if diff < best_diff:
                    best_diff = diff
                    best_idx = idx
            left = " ".join(clauses[:best_idx]).strip()
            right = " ".join(clauses[best_idx:]).strip()
            if len(left.split()) >= 7 and len(right.split()) >= 7:
                beats.extend([left, right])
                continue
        mid = len(words) // 2
        beats.append(" ".join(words[:mid]))
        beats.append(" ".join(words[mid:]))
    return beats or [clean]


def _beat_headline(text: str, fallback: str) -> str:
    """Rút tiêu đề ngắn gọn (4–7 từ) từ chính nhịp lời đọc để mỗi cảnh 3–5s có chữ mới."""
    first = re.split(r"[.!?…,;:]", text.strip(), maxsplit=1)[0].strip()
    words = [w for w in first.split() if w]
    if len(words) < 3:
        words = text.strip().split()
    short = " ".join(words[:7]).strip(" ,.;:!?")
    return short[:54] or fallback


def _enrich_generic_cta(
    text: str,
    *,
    role: str,
    product_name: str,
    website_url: str,
) -> str:
    """Thay câu CTA chung chung 'Xem thêm thông tin.' bằng tên sản phẩm/website cụ thể."""
    if role.strip().lower() != "cta":
        return text
    norm = re.sub(r"[\s.!?,…]+", " ", text.strip().lower()).strip()
    if norm not in {"xem thêm thông tin", "tìm hiểu thêm", "tìm hiểu thêm ngay"}:
        return text
    clean_name = product_name.strip()
    domain = _domain_label(website_url, "").strip()
    if clean_name and domain and clean_name.lower() != domain.lower():
        return f"Xem thêm thông tin về {clean_name} tại {domain}."
    if domain:
        return f"Xem thêm thông tin tại {domain}."
    if clean_name:
        return f"Xem thêm thông tin về {clean_name}."
    return text


def _probe(settings: Settings, video: Path) -> dict[str, Any]:
    try:
        done = subprocess.run(
            [
                settings.ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "stream=index,codec_type,codec_name,width,height,r_frame_rate:format=duration,size",
                "-of",
                "json",
                str(video),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
        return json.loads(done.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise RenderError("ffprobe không kiểm tra được MP4") from exc


@dataclass(frozen=True)
class _ContinuousTimeline:
    cuts: list[float]
    clip_durations: list[float]
    clip_origins: list[float]
    total_video_s: float
    use_xfade: bool
    xfade_dur: float


def _plan_continuous_timeline(
    ids: list[str],
    segments: dict[str, tuple[float, float]],
    total_audio_s: float,
    *,
    fps: int,
    want_xfade: bool,
    requested_xfade_s: float = 0.54,
) -> _ContinuousTimeline:
    """Tính mốc chuyển cảnh khớp nhịp nghỉ giọng đọc liên tục (làm tròn theo frame)."""
    n = len(ids)
    last_speech_end = max((segments[i][1] for i in ids), default=total_audio_s)
    # Giữ phần đuôi tự nhiên ~0.40s sau chữ cuối, tránh khoảng lặng thừa cuối video.
    if total_audio_s > last_speech_end + 0.45:
        raw_total = last_speech_end + 0.45
    else:
        raw_total = max(total_audio_s, last_speech_end + 0.25)

    def snap(t: float) -> float:
        return round(t * fps) / fps

    total_video_s = max(snap(raw_total), snap(0.5 * n))
    if n <= 1:
        return _ContinuousTimeline(
            cuts=[0.0, total_video_s],
            clip_durations=[total_video_s],
            clip_origins=[0.0],
            total_video_s=total_video_s,
            use_xfade=False,
            xfade_dur=0.0,
        )

    min_gap = max(2 / fps, min(0.45, total_video_s / (n * 2.0)))
    cuts: list[float] = [0.0]
    for idx in range(n - 1):
        prev_end = segments[ids[idx]][1]
        next_start = segments[ids[idx + 1]][0]
        pause = next_start - prev_end
        # Đặt tâm chuyển cảnh vào khoảng thở tự nhiên ngay trước câu mới (~0.20s trước tiếng đầu).
        raw_cut = (next_start - min(pause * 0.5, 0.22)) if pause > 0 else next_start
        lo = cuts[-1] + min_gap
        hi = total_video_s - min_gap * (n - 1 - idx)
        clamped = min(max(raw_cut, lo), max(lo, hi))
        cuts.append(snap(clamped))
    cuts.append(total_video_s)

    min_seg = min(cuts[i + 1] - cuts[i] for i in range(n))
    use_xfade = want_xfade and n > 1
    xfade_dur = 0.0
    if use_xfade:
        # Số frame chẵn để nửa chuyển cảnh (half) rơi chính xác vào ranh giới frame.
        max_xfade = min(requested_xfade_s, min_seg * 0.4)
        half_frames = int(round((max_xfade / 2.0) * fps))
        xfade_dur = (2 * half_frames) / fps
        if xfade_dur < 0.08 or half_frames < 1:
            use_xfade = False
            xfade_dur = 0.0

    if use_xfade:
        half = xfade_dur / 2.0
        clip_durs: list[float] = []
        clip_origins: list[float] = []
        for idx in range(n):
            seg_len = cuts[idx + 1] - cuts[idx]
            if idx == 0:
                clip_durs.append(snap(seg_len + half))
                clip_origins.append(0.0)
            elif idx == n - 1:
                clip_durs.append(snap(seg_len + half))
                clip_origins.append(snap(cuts[idx] - half))
            else:
                clip_durs.append(snap(seg_len + xfade_dur))
                clip_origins.append(snap(cuts[idx] - half))
        total_video_s = snap(sum(clip_durs) - (n - 1) * xfade_dur)
        cuts[-1] = total_video_s
    else:
        clip_durs = [snap(cuts[i + 1] - cuts[i]) for i in range(n)]
        clip_origins = [cuts[i] for i in range(n)]
        total_video_s = snap(sum(clip_durs))
        cuts[-1] = total_video_s

    return _ContinuousTimeline(
        cuts=cuts,
        clip_durations=clip_durs,
        clip_origins=clip_origins,
        total_video_s=total_video_s,
        use_xfade=use_xfade,
        xfade_dur=xfade_dur,
    )


_VIDEO_SUFFIXES = {".mp4", ".webm", ".mov", ".mkv"}
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
_RHYTHM_TEMPLATES = {"social-media", "offset-shadow"}


def _fill_missing_scene_media(
    prepared: list[dict[str, Any]],
    assets: dict[str, Any],
    asset_root: Path,
) -> None:
    """Fallback gán tư liệu sản phẩm khi kịch bản thiếu media dưới ngưỡng QA tối thiểu."""
    if not prepared:
        return
    required_unique = min(2, len(prepared))
    current_unique = {
        str(item["asset_id"])
        for item in prepared
        if item.get("asset") is not None and item.get("asset_id")
    }
    if len(current_unique) >= required_unique:
        return

    candidates: list[tuple[int, int, str, Path]] = []
    for idx, (aid, raw_path) in enumerate(assets.items()):
        if not isinstance(aid, str) or not aid or not raw_path:
            continue
        resolved = resolve_page_asset_path(raw_path, asset_root)
        if resolved is None:
            continue
        suf = resolved.suffix.lower()
        if suf not in _IMAGE_SUFFIXES and suf not in _VIDEO_SUFFIXES:
            continue
        low = aid.lower()
        is_footer = low.endswith(":bottom") or "footer" in low
        priority = 2 if is_footer else (0 if suf in _IMAGE_SUFFIXES else 1)
        candidates.append((priority, idx, aid, resolved))

    if not candidates:
        return
    candidates.sort(key=lambda entry: (entry[0], entry[1]))
    pool = [(aid, path) for _, _, aid, path in candidates]

    def _pick_next(cursor: int) -> tuple[tuple[str, Path], int]:
        for offset in range(len(pool)):
            pair = pool[(cursor + offset) % len(pool)]
            if pair[0] not in current_unique:
                return pair, (cursor + offset + 1) % len(pool)
        return pool[cursor % len(pool)], (cursor + 1) % len(pool)

    cursor = 0
    for item in prepared:
        if item.get("asset") is not None:
            continue
        if str(item.get("role") or "").strip().lower() == "cta":
            continue
        pair, cursor = _pick_next(cursor)
        item["asset_id"], item["asset"] = pair
        current_unique.add(pair[0])

    if len(current_unique) < required_unique:
        for item in prepared:
            if item.get("asset") is not None:
                continue
            pair, cursor = _pick_next(cursor)
            item["asset_id"], item["asset"] = pair
            current_unique.add(pair[0])
            if len(current_unique) >= required_unique:
                break


def _apply_template_media_rhythm(
    prepared: list[dict[str, Any]],
    assets: dict[str, Any],
    asset_root: Path,
    template: str,
) -> None:
    """Phối nhịp tư liệu cho `social-media` & `offset-shadow`:

    - Cảnh mở đầu (0): ưu tiên clip quay màn hình (`screen_recording`) nếu có.
    - Các cảnh tiếp theo: dùng ảnh chụp tĩnh đúng ngữ cảnh (tránh lặp video con mọi cảnh).
    - Xen kẽ cảnh thuần chữ/icon không cần tư liệu (cảnh CTA cuối + 1 cảnh nhấn giữa video
      khi đủ dài hoặc khi cảnh chi phí không có ảnh bảng giá), vẫn đảm bảo >= 2 tư liệu khác nhau.
    """
    if template not in _RHYTHM_TEMPLATES or len(prepared) < 3:
        return

    from worker.m2.assets_match import classify_scene_topic

    video_pool: list[tuple[str, Path]] = []
    image_pool: list[tuple[str, Path]] = []
    for aid, raw_path in assets.items():
        if not isinstance(aid, str) or not aid or not raw_path:
            continue
        resolved = resolve_page_asset_path(raw_path, asset_root)
        if resolved is None:
            continue
        suf = resolved.suffix.lower()
        if suf in _VIDEO_SUFFIXES:
            video_pool.append((aid, resolved))
        elif suf in _IMAGE_SUFFIXES:
            image_pool.append((aid, resolved))

    def _is_video_path(path: Path | None) -> bool:
        return path is not None and path.suffix.lower() in _VIDEO_SUFFIXES

    def _is_pricing_id(aid: str) -> bool:
        low = aid.lower()
        return any(k in low for k in ("pricing", "price", "plan", "gia", "chi-phi"))

    def _is_footer_id(aid: str) -> bool:
        low = aid.lower()
        return low.endswith(":bottom") or "footer" in low

    def _pick_image(topic: str, used: set[str]) -> tuple[str, Path] | None:
        if not image_pool:
            return None

        def _score(pair: tuple[str, Path]) -> tuple[int, int]:
            aid = pair[0].lower()
            is_used = 1 if pair[0] in used else 0
            if topic == "pricing":
                if _is_pricing_id(aid):
                    return (0, is_used)
                if _is_footer_id(aid):
                    return (5, is_used)
                return (2, is_used)
            if _is_footer_id(aid):
                return (5, is_used)
            if topic == "features" and any(
                k in aid for k in ("feature", "product", "tab-", "middle")
            ):
                return (0, is_used)
            if topic == "demo" and any(k in aid for k in ("demo", "dashboard", "tab-", "top")):
                return (0, is_used)
            if _is_pricing_id(aid):
                return (3, is_used)
            return (1, is_used)

        return min(image_pool, key=_score)

    # 1. Cảnh mở đầu (index 0): ưu tiên clip quay trang chủ/tổng quan nếu có.
    if video_pool and prepared[0]["asset"] is not None:
        hero_clip = next(
            (pair for pair in video_pool if not _is_pricing_id(pair[0])),
            video_pool[0],
        )
        prepared[0]["asset_id"], prepared[0]["asset"] = hero_clip

    # 2. Các cảnh sau (index > 0): ưu tiên ảnh chụp tĩnh khớp ngữ cảnh thay vì lặp clip quay.
    used_ids: set[str] = {str(prepared[0]["asset_id"]) for _ in (0,) if prepared[0]["asset_id"]}
    for item in prepared[1:]:
        topic = classify_scene_topic(item["scene"])
        cur_asset: Path | None = item["asset"]
        cur_id = str(item["asset_id"] or "")
        if _is_video_path(cur_asset) and image_pool:
            # Nếu là cảnh bảng giá và đang giữ đúng clip bảng giá riêng mà không có ảnh bảng giá
            # thì giữ clip; ngược lại đổi sang ảnh tĩnh khớp chủ đề để chỉ mở đầu dùng clip.
            has_pricing_img = any(_is_pricing_id(aid) for aid, _ in image_pool)
            if not (topic == "pricing" and _is_pricing_id(cur_id) and not has_pricing_img):
                chosen = _pick_image(topic, used_ids)
                if chosen is not None:
                    item["asset_id"], item["asset"] = chosen
        if item["asset_id"]:
            used_ids.add(str(item["asset_id"]))

    # 3. Nhịp thở không cần tư liệu ảnh/video (thẻ Spotlight chữ + icon / thẻ CTA sạch).
    required_unique = min(2, len(prepared))

    def _can_clear(target_idx: int) -> bool:
        remaining = {
            str(it["asset_id"])
            for i, it in enumerate(prepared)
            if i != target_idx and it["asset"] is not None and it["asset_id"]
        }
        return len(remaining) >= required_unique

    # 3a. Cảnh CTA cuối → thẻ CTA thuần sạch đẹp, không nhồi ảnh/footer thừa.
    for idx in range(len(prepared) - 1, 0, -1):
        role = str(prepared[idx]["role"]).lower()
        if (role == "cta" or idx == len(prepared) - 1) and prepared[idx]["asset"] is not None:
            if _can_clear(idx):
                prepared[idx]["asset_id"] = None
                prepared[idx]["asset"] = None
            break

    # 3b. Chỉ ẩn ảnh ở cảnh bảng giá giữa video nếu không có ảnh bảng giá thật (tránh lệch chủ đề);
    # các cảnh giữa khác giữ nguyên tư liệu thật vì Multi-Layout Scene Engine đã tự đa dạng bố cục.
    for idx in range(1, len(prepared) - 1):
        it = prepared[idx]
        if it["asset"] is None:
            continue
        topic = classify_scene_topic(it["scene"])
        aid = str(it["asset_id"] or "")
        if topic == "pricing" and not _is_pricing_id(aid) and _can_clear(idx):
            prepared[idx]["asset_id"] = None
            prepared[idx]["asset"] = None
            break


_P1_DEMO_MODE_TEMPLATES = {
    "offset-shadow",
    "offset-shadow-lite",
    "social-media",
    "review-pro",
}


def _apply_p1_demo_clips_mode(
    prepared: list[dict[str, Any]],
    assets: dict[str, Any],
    asset_root: Path,
    options: dict[str, Any],
    settings: Settings,
    template: str,
) -> bool:
    """Áp dụng chế độ Có thao tác sản phẩm vs Thuần quảng cáo cho các template P1 đã kích hoạt.

    - Có thao tác (`include_product_demo=True`): phân bổ các clip thao tác đã cắt lát (`clip-*`,
      fallback cắt lát từ video tổng) cho các cảnh hero/demo/feature mà không lặp clip; giữ cảnh
      CTA sạch và giữ ảnh bảng giá riêng cho cảnh pricing nếu có.
    - Thuần quảng cáo (`include_product_demo=False`): thay toàn bộ clip video bằng ảnh tĩnh khớp
      ngữ cảnh để giữ nguyên giao diện quảng cáo gốc.
    """
    include_demo = resolve_include_product_demo(options, template)
    if template not in _P1_DEMO_MODE_TEMPLATES or not prepared:
        return include_demo

    from worker.m2.assets_match import classify_scene_topic

    image_pool: list[tuple[str, Path]] = []
    for aid, raw_path in assets.items():
        if not isinstance(aid, str) or not aid or not raw_path:
            continue
        resolved = resolve_page_asset_path(raw_path, asset_root)
        if resolved is not None and resolved.suffix.lower() in _IMAGE_SUFFIXES:
            image_pool.append((aid, resolved))

    def _is_pricing_id(aid: str) -> bool:
        low = aid.lower()
        return any(k in low for k in ("pricing", "price", "plan", "gia", "chi-phi"))

    def _is_footer_id(aid: str) -> bool:
        low = aid.lower()
        return low.endswith(":bottom") or "footer" in low

    def _pick_image(topic: str, used: set[str]) -> tuple[str, Path] | None:
        if not image_pool:
            return None

        def _score(pair: tuple[str, Path]) -> tuple[int, int]:
            aid = pair[0].lower()
            is_used = 1 if pair[0] in used else 0
            if topic == "pricing":
                return (0 if _is_pricing_id(aid) else (5 if _is_footer_id(aid) else 2), is_used)
            if _is_footer_id(aid):
                return (5, is_used)
            if topic in {"features", "demo"} and any(
                k in aid for k in ("feature", "product", "demo", "dashboard", "clip-", "middle")
            ):
                return (0, is_used)
            return (3 if _is_pricing_id(aid) else 1, is_used)

        return min(image_pool, key=_score)

    if not include_demo:
        used_ids: set[str] = set()
        for item in prepared:
            item["demo_clip"] = None
            cur_asset: Path | None = item.get("asset")
            if cur_asset is not None and cur_asset.suffix.lower() in _VIDEO_SUFFIXES:
                topic = classify_scene_topic(item["scene"])
                chosen = _pick_image(topic, used_ids)
                if chosen is not None:
                    item["asset_id"], item["asset"] = chosen
                    used_ids.add(chosen[0])
                else:
                    item["asset_id"] = None
                    item["asset"] = None
            elif item.get("asset_id"):
                used_ids.add(str(item["asset_id"]))
        return False

    demo_clips = collect_product_demo_clips(options, settings, max_clips=6)
    if not demo_clips:
        return True

    has_pricing_img = any(_is_pricing_id(aid) for aid, _ in image_pool)
    slots_payload: list[dict[str, Any]] = []
    for idx, item in enumerate(prepared):
        role = str(item.get("role") or "").strip().lower()
        if role in {"cta", "outro"}:
            slots_payload.append({"role": "cta", "allow_video": False})
            continue
        topic = classify_scene_topic(item["scene"])
        if topic == "pricing" and has_pricing_img:
            slots_payload.append({"role": "pricing", "allow_video": False})
            continue

        # Chỉ đọc đúng lời thoại & tiêu đề của riêng beat này (không trộn lời của beat khác!)
        beat_text = " ".join(
            part
            for part in (
                str(item.get("headline") or "").strip(),
                str(item.get("narration") or "").strip(),
            )
            if part
        )
        raw_scene = item.get("scene")
        scene_obj: dict[str, Any] = raw_scene if isinstance(raw_scene, dict) else {}
        raw_visual = scene_obj.get("visual_plan")
        visual: dict[str, Any] = raw_visual if isinstance(raw_visual, dict) else {}
        parent_id = str(scene_obj.get("scene_id") or str(item.get("id") or "").split("_b")[0])
        is_first_sub = "_b" not in str(item.get("id") or "") or str(item.get("id") or "").endswith(
            "_b1"
        )
        pref_aid = str(visual.get("asset_id") or "").strip() if is_first_sub else ""
        if idx == 0 or role == "hook":
            slot_role = "hook"
        elif topic == "pricing":
            slot_role = "pricing"
        elif topic == "demo" or role in {"demo", "product_demo"}:
            slot_role = "demo"
        else:
            slot_role = "feature"
        slots_payload.append(
            {
                "role": slot_role,
                "text": beat_text,
                "preferred_asset_id": pref_aid,
                "parent_id": parent_id,
                "allow_video": True,
            }
        )

    assigned = match_demo_clips_semantic(slots_payload, demo_clips)
    for idx, (item, clip) in enumerate(zip(prepared, assigned, strict=True)):
        if clip is not None:
            # Nếu 2 beat liên tiếp cùng chia sẻ 1 clip (cùng 1 cảnh tách đôi),
            # tự chia nửa đầu (beat 1) và nửa sau (beat 2) để hình chạy liền mạch không lặp lại.
            prev_clip = assigned[idx - 1] if idx > 0 else None
            next_clip = assigned[idx + 1] if idx + 1 < len(assigned) else None
            if (
                prev_clip is not None
                and prev_clip.asset_id == clip.asset_id
                and clip.duration_s >= 5.5
            ):
                half = round(clip.duration_s * 0.48, 2)
                clip = DemoClip(
                    asset_id=clip.asset_id,
                    path=clip.path,
                    label=clip.label,
                    scene_role=clip.scene_role,
                    zone=clip.zone,
                    duration_s=round(max(0.8, clip.duration_s - half), 3),
                    start_s=round(clip.start_s + half, 2),
                    width=clip.width,
                    height=clip.height,
                    is_sliced=clip.is_sliced,
                    zoom_mode=clip.zoom_mode,
                )
            elif (
                next_clip is not None
                and next_clip.asset_id == clip.asset_id
                and clip.duration_s >= 5.5
            ):
                half = round(clip.duration_s * 0.52, 3)
                clip = DemoClip(
                    asset_id=clip.asset_id,
                    path=clip.path,
                    label=clip.label,
                    scene_role=clip.scene_role,
                    zone=clip.zone,
                    duration_s=round(max(0.8, half), 3),
                    start_s=clip.start_s,
                    width=clip.width,
                    height=clip.height,
                    is_sliced=clip.is_sliced,
                    zoom_mode=clip.zoom_mode,
                )
            item["asset_id"] = clip.asset_id
            item["asset"] = clip.path
            item["demo_clip"] = clip
        else:
            # Cảnh pricing không có clip bảng giá riêng → bỏ media (để thẻ số liệu/giá sạch)
            if slots_payload[idx].get("role") == "pricing" and not has_pricing_img:
                item["asset_id"] = None
                item["asset"] = None
            item["demo_clip"] = None
    return True


def render_video(
    script: dict[str, Any],
    options: dict[str, Any],
    output_dir: Path,
    settings: Settings,
    tts: Synthesizer,
) -> RenderResult:
    lang_token = set_render_font_language(resolve_video_language(options, script))
    try:
        return _render_video_impl(script, options, output_dir, settings, tts)
    finally:
        reset_render_font_language(lang_token)


def _render_video_impl(
    script: dict[str, Any],
    options: dict[str, Any],
    output_dir: Path,
    settings: Settings,
    tts: Synthesizer,
) -> RenderResult:
    started = time.monotonic()
    req_template = str(options.get("template") or "").strip().lower()
    from worker.render.creative_registry import creative_ids

    if req_template in creative_ids():
        from worker.render.creative_renderer import render_creative

        try:
            video, manifest = render_creative(script, options, output_dir, settings, tts)
        except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            raise RenderError(str(exc)) from exc
        return RenderResult(video=video, manifest=manifest)
    if req_template == "product-spotlight":
        try:
            video, manifest = render_product_spotlight(script, options, output_dir, settings, tts)
        except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            raise RenderError(str(exc)) from exc
        return RenderResult(video=video, manifest=manifest)
    if req_template == "kinetic-promo":
        try:
            kp_video, kp_manifest = render_kinetic_promo(script, options, output_dir, settings, tts)
        except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            raise RenderError(str(exc)) from exc
        return RenderResult(video=kp_video, manifest=kp_manifest)
    if req_template == "modular-saas":
        try:
            ms_video, ms_manifest = render_modular_saas(script, options, output_dir, settings, tts)
        except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            raise RenderError(str(exc)) from exc
        return RenderResult(video=ms_video, manifest=ms_manifest)
    if req_template == "stomp-typo":
        try:
            st_video, st_manifest = render_stomp_typo(script, options, output_dir, settings, tts)
        except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            raise RenderError(str(exc)) from exc
        return RenderResult(video=st_video, manifest=st_manifest)
    if req_template == "swiss-lab":
        try:
            sw_video, sw_manifest = render_swiss_lab(script, options, output_dir, settings, tts)
        except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            raise RenderError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise RenderError(f"Lỗi dựng swiss-lab: {exc}") from exc
        return RenderResult(video=sw_video, manifest=sw_manifest)
    if req_template == "modular-composer":
        try:
            mc_video, mc_manifest = render_modular_composer(
                script, options, output_dir, settings, tts
            )
        except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            raise RenderError(str(exc)) from exc
        return RenderResult(video=mc_video, manifest=mc_manifest)
    if req_template == "music-mv":
        try:
            mv_video, mv_manifest = render_music_mv(script, options, output_dir, settings)
        except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            raise RenderError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise RenderError(f"Lỗi dựng music-mv: {exc}") from exc
        return RenderResult(video=mv_video, manifest=mv_manifest)
    if req_template == "explainer-host":
        try:
            eh_video, eh_manifest = render_explainer_host(
                script, options, output_dir, settings, tts
            )
        except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            raise RenderError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise RenderError(f"Lỗi dựng explainer-host: {exc}") from exc
        return RenderResult(video=eh_video, manifest=eh_manifest)
    if req_template == "brand-ribbon":
        try:
            br_video, br_manifest = render_brand_ribbon(script, options, output_dir, settings, tts)
        except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            raise RenderError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise RenderError(f"Lỗi dựng brand-ribbon: {exc}") from exc
        return RenderResult(video=br_video, manifest=br_manifest)
    if req_template == "light-grunge":
        try:
            lg_video, lg_manifest = render_light_grunge(script, options, output_dir, settings, tts)
        except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            raise RenderError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise RenderError(f"Lỗi dựng light-grunge: {exc}") from exc
        return RenderResult(video=lg_video, manifest=lg_manifest)
    if req_template in LIBRARY_TEMPLATE_IDS:
        try:
            tl_video, tl_manifest = render_template_library(
                script, options, output_dir, settings, tts
            )
        except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            raise RenderError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise RenderError(f"Lỗi dựng {req_template}: {exc}") from exc
        return RenderResult(video=tl_video, manifest=tl_manifest)
    scenes = script.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise RenderError("script không có cảnh")
    overrides_raw = options.get("scene_overrides")
    overrides = overrides_raw if isinstance(overrides_raw, dict) else {}
    order_raw = options.get("scene_order")
    if isinstance(order_raw, list):
        rank = {str(scene_id): index for index, scene_id in enumerate(order_raw)}
        scenes = sorted(
            scenes,
            key=lambda scene: rank.get(str(scene.get("scene_id")), len(rank)),
        )
    ratio = options.get("aspect_ratio", "16:9")
    if ratio not in {"16:9", "9:16"}:
        raise RenderError("aspect_ratio chỉ nhận 16:9 hoặc 9:16")
    resolution = options.get("resolution", "720p")
    if resolution not in {"720p", "1080p"}:
        raise RenderError("resolution chỉ nhận 720p hoặc 1080p")
    if ratio == "16:9":
        width, height = (1920, 1080) if resolution == "1080p" else (1280, 720)
    else:
        width, height = (1080, 1920) if resolution == "1080p" else (720, 1280)
    template = options.get("template", "cinematic")
    if template not in SUPPORTED_TEMPLATES:
        raise RenderError("template không nằm trong catalog renderer P1")
    fps = 30 if template in PRO_TEMPLATES else 24
    raw_transition = options.get("transition")
    default_transition = TEMPLATE_DEFAULT_TRANSITION.get(template, "fade")
    transition = (
        str(raw_transition).strip().lower()
        if isinstance(raw_transition, str) and raw_transition.strip()
        else default_transition
    )
    if transition not in VALID_TRANSITIONS:
        raise RenderError(f"transition chỉ nhận {', '.join(VALID_TRANSITIONS)}")
    raw_caption_style = options.get("caption_style")
    default_caption_style = TEMPLATE_DEFAULT_CAPTION_STYLE.get(template, "clean-minimal")
    caption_style = (
        str(raw_caption_style).strip().lower()
        if isinstance(raw_caption_style, str) and raw_caption_style.strip()
        else default_caption_style
    )
    if caption_style not in VALID_CAPTION_STYLES:
        raise RenderError(f"caption_style chỉ nhận {', '.join(VALID_CAPTION_STYLES)}")

    # Slot-Based Pool + Visual DNA + Anti-Repetition History cho 3 template P1 Canvas
    p1_variation: P1VariationPlan | None = None
    p1_history_key = (
        str(
            options.get("product_id")
            or options.get("website_url")
            or options.get("product_name")
            or "default"
        )
        .strip()
        .lower()
    )
    if template in P1_VARIATION_TEMPLATES:
        try:
            v_seed = max(1, int(options.get("variation_seed") or 1))
        except (TypeError, ValueError):
            v_seed = 1
        db_p1_hist = (
            list(options.get("recent_template_history") or [])
            if isinstance(options.get("recent_template_history"), list)
            else []
        )
        local_p1_hist = load_local_p1_history(
            p1_history_key, template=template, store_dir=output_dir.parent
        )
        excl_p1 = (
            [str(x) for x in options.get("exclude_fingerprints") or []]
            if isinstance(options.get("exclude_fingerprints"), list)
            else []
        )
        p1_variation = pick_p1_variation(
            template=template,
            variation_seed=v_seed,
            recent_history=[*db_p1_hist, *local_p1_hist],
            exclude_fingerprints=excl_p1,
        )
        # Khi người dùng để mặc định và đã có biến thể mới, tự đổi chuyển cảnh theo archetype
        if (
            transition == default_transition
            and p1_variation.archetype != "editorial-classic"
            and p1_variation.transition_hint in VALID_TRANSITIONS
        ):
            transition = p1_variation.transition_hint
    raw_effects = options.get("template_effects", True)
    template_effects = (
        raw_effects.strip().lower() not in {"0", "false", "no", "off"}
        if isinstance(raw_effects, str)
        else bool(raw_effects)
    )
    bgm_preset = normalize_bgm_preset(
        options.get("bgm_preset"),
        default=TEMPLATE_DEFAULT_BGM_PRESET.get(template, "none"),
    )
    bgm_wav = resolve_bgm_path(bgm_preset)
    default_palette = TEMPLATE_PALETTES.get(
        template,
        {
            "cinematic": ("111827", "8ee8bc", "15231d"),
            "vintage": ("3f2d20", "e8d5b7", "2c1e14"),
        }.get(template, ("111827", "8ee8bc", "15231d")),
    )
    if (
        p1_variation is not None
        and p1_variation.archetype != "editorial-classic"
        and isinstance(p1_variation.palette, dict)
    ):
        var_pal = p1_variation.palette
        default_palette = (
            _strip_hash(str(var_pal.get("bg_color") or ""), default_palette[0]),
            _strip_hash(str(var_pal.get("accent_color") or ""), default_palette[1]),
            _strip_hash(str(var_pal.get("card_color") or ""), default_palette[2]),
        )
    custom_bg = options.get("bg_color")
    custom_accent = options.get("accent_color")
    custom_card = options.get("card_color")
    base_bg = (
        _strip_hash(str(custom_bg), default_palette[0])
        if isinstance(custom_bg, str) and custom_bg.strip()
        else default_palette[0]
    )
    base_accent = (
        _strip_hash(str(custom_accent), default_palette[1])
        if isinstance(custom_accent, str) and custom_accent.strip()
        else default_palette[1]
    )
    base_card = (
        _strip_hash(str(custom_card), default_palette[2])
        if isinstance(custom_card, str) and custom_card.strip()
        else default_palette[2]
    )
    raw_assets = options.get("asset_paths")
    assets: dict[str, Any] = raw_assets if isinstance(raw_assets, dict) else {}
    asset_root = Path(settings.page_store_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    audio_dir, scene_dir = output_dir / "audio", output_dir / "scenes"
    scene_dir.mkdir(parents=True, exist_ok=True)
    # Danh sách asset hợp lệ để tự xoay góc nhìn sản phẩm khi tách cảnh dài thành nhịp 3–5s.
    valid_asset_ids: list[str] = []
    for aid, raw_path in assets.items():
        if not isinstance(aid, str) or not aid:
            continue
        if resolve_page_asset_path(raw_path, asset_root) is not None:
            valid_asset_ids.append(aid)

    product_name = str(options.get("product_name") or "").strip()
    website_url = str(options.get("website_url") or "").strip()

    # Tự động tách các cảnh dài (>20 từ) thành nhịp 3–5 giây khi dùng template chuyên nghiệp.
    expanded_entries: list[dict[str, Any]] = []
    for index, scene in enumerate(scenes, start=1):
        parent_id = str(scene.get("scene_id") or f"s{index:02}")
        role_str = str(scene.get("role") or "feature")
        segments = scene.get("narration_segments") or []
        narration = " ".join(str(item.get("text", "")).strip() for item in segments).strip()
        if not narration:
            raise RenderError(f"cảnh {parent_id} thiếu lời đọc")
        enriched_cta = _enrich_generic_cta(
            narration, role=role_str, product_name=product_name, website_url=website_url
        )
        cta_was_enriched = enriched_cta != narration
        narration = enriched_cta
        visual = scene.get("visual_plan") or {}
        override_value = overrides.get(parent_id)
        override: dict[str, Any] = override_value if isinstance(override_value, dict) else {}
        if cta_was_enriched:
            override = {**override, "subtitle": narration}
        base_asset_id = override.get("asset_id") or visual.get("asset_id")
        beats = _split_scene_beats(narration) if template in PRO_TEMPLATES else [narration]
        for sub_idx, beat_text in enumerate(beats):
            beat_id = parent_id if len(beats) == 1 else f"{parent_id}_b{sub_idx + 1}"
            beat_asset_id = base_asset_id
            if (
                sub_idx > 0
                and isinstance(base_asset_id, str)
                and base_asset_id in valid_asset_ids
                and len(valid_asset_ids) > 1
            ):
                base_pos = valid_asset_ids.index(base_asset_id)
                beat_asset_id = valid_asset_ids[(base_pos + sub_idx) % len(valid_asset_ids)]
            beat_override = (
                override
                if sub_idx == 0
                else {
                    **override,
                    "headline": _beat_headline(
                        beat_text,
                        str(override.get("headline") or ""),
                    ),
                    "highlights": [beat_text[:86].rstrip(" ,;:")],
                    "subtitle": beat_text,
                }
            )
            expanded_entries.append(
                {
                    "id": beat_id,
                    "scene": scene,
                    "override": beat_override,
                    "narration": beat_text,
                    "asset_id": beat_asset_id,
                    "sub_idx": sub_idx,
                    "is_last_sub": sub_idx == len(beats) - 1,
                }
            )

    narration_items: list[tuple[str, str]] = []
    for entry in expanded_entries:
        tts_text = str(entry["narration"]).strip()
        # Giữ câu liền mạch giữa các beat cùng cảnh; chỉ thêm dấu chấm cuối cảnh nếu còn thiếu.
        if entry["is_last_sub"] and tts_text and tts_text[-1] not in ".!?…":
            tts_text = f"{tts_text}."
        narration_items.append((entry["id"], tts_text))

    continuous: ContinuousAudio | None = None
    audio_results: dict[str, tuple[Path, float]] = {}
    if isinstance(tts, FallbackTts):
        try:
            continuous = tts.synthesize_continuous(narration_items, audio_dir)
        except TtsError as exc:
            log.warning(
                "Continuous primary TTS failed (%s); falling back to %s",
                exc,
                type(tts.fallback).__name__,
            )
            audio_results = {
                beat_id: tts.fallback.synthesize(beat_id, beat_text, audio_dir)
                for beat_id, beat_text in narration_items
            }
        else:
            if continuous is None:
                audio_results = tts.synthesize_all(narration_items, audio_dir)
    else:
        synth_continuous = getattr(tts, "synthesize_continuous", None)
        if callable(synth_continuous):
            result = synth_continuous(narration_items, audio_dir)
            continuous = result if isinstance(result, ContinuousAudio) else None
        else:
            audio_results = {
                beat_id: tts.synthesize(beat_id, beat_text, audio_dir)
                for beat_id, beat_text in narration_items
            }

    want_xfade = (
        len(expanded_entries) > 1
        and transition in TRANSITION_XFADE_MAP
        and template in PRO_TEMPLATES
    )
    requested_xfade_s = 0.38 if transition == "fadewhite" else 0.54
    timeline: _ContinuousTimeline | None = None
    if continuous is not None:
        timeline = _plan_continuous_timeline(
            [entry["id"] for entry in expanded_entries],
            continuous.segments,
            continuous.total_duration_s,
            fps=fps,
            want_xfade=want_xfade,
            requested_xfade_s=requested_xfade_s,
        )

    prepared: list[dict[str, Any]] = []
    narration_word_count = 0
    for index, entry in enumerate(expanded_entries, start=1):
        beat_id = entry["id"]
        scene = entry["scene"]
        override = entry["override"]
        narration = entry["narration"]
        narration_word_count += len(narration.split())
        asset_id = entry["asset_id"]
        asset: Path | None = None
        if isinstance(asset_id, str) and asset_id in assets:
            raw_asset_val = assets.get(asset_id, "")
            remapped = resolve_page_asset_path(raw_asset_val, asset_root)
            if remapped is not None:
                asset = remapped
            else:
                candidate = Path(str(raw_asset_val)).resolve()
                if not candidate.is_relative_to(asset_root):
                    raise RenderError(f"asset {asset_id} nằm ngoài kho tư liệu của worker")
                raise RenderError(f"asset {asset_id} không tồn tại")
        motion_cycle = (
            p1_variation.motion_cycle()
            if p1_variation is not None
            else ("zoom_in", "pan_right", "zoom_out", "pan_left")
        )
        beat_motion = (
            str(override.get("motion"))
            if entry["sub_idx"] == 0 and override.get("motion")
            else motion_cycle[(index - 1) % len(motion_cycle)]
        )
        if continuous is not None and timeline is not None:
            idx0 = index - 1
            speech_span = continuous.segments[beat_id]
            audio: Path | None = None
            speech = max(0.0, speech_span[1] - speech_span[0])
            clip_dur = timeline.clip_durations[idx0]
            seg_start = timeline.cuts[idx0]
            seg_end = timeline.cuts[idx0 + 1]
            clip_origin = timeline.clip_origins[idx0]
            word_timings = continuous.words_by_id.get(beat_id) or None
        else:
            audio, speech = audio_results[beat_id]
            pause_pad = 0.55 if entry["is_last_sub"] else 0.36
            min_dur = 2.6 if template in PRO_TEMPLATES else 3.0
            clip_dur = max(min_dur, speech + pause_pad)
            seg_start = 0.0
            seg_end = clip_dur
            clip_origin = 0.0
            speech_span = None
            word_timings = None

        subtitle_text = str(
            override.get("subtitle")
            or (scene.get("subtitle_text") if entry["sub_idx"] == 0 else None)
            or narration
        )
        # Chỉ gắn WordBoundary trực tiếp khi phụ đề khớp lời đọc;
        # nếu bị ghi đè nội dung khác thì chia đều trong speech_span.
        if word_timings is not None:
            sub_tok_count = len(_tokenize_caption_text(subtitle_text))
            nar_tok_count = len(_tokenize_caption_text(narration))
            if sub_tok_count != nar_tok_count and abs(sub_tok_count - nar_tok_count) > max(
                2, nar_tok_count // 3
            ):
                word_timings = None

        prepared.append(
            {
                "id": beat_id,
                "scene": scene,
                "override": override,
                "narration": narration,
                "audio": audio,
                "speech": speech,
                "duration": clip_dur,
                "seg_start": seg_start,
                "seg_end": seg_end,
                "clip_origin": clip_origin,
                "speech_span": speech_span,
                "word_timings": word_timings,
                "subtitle": subtitle_text,
                "headline": _display_headline(scene, script, override, narration),
                "role": str(scene.get("role") or "feature"),
                "asset_id": asset_id,
                "asset": asset,
                "motion": beat_motion,
            }
        )
        graphics = _graphic_cues(prepared[-1]["role"], prepared[-1]["headline"], narration)
        custom_badge = str(override.get("badge") or "").strip()
        if custom_badge and custom_badge.upper() not in INTERNAL_ROLES:
            graphics["badge"] = custom_badge.upper()[:22]
        prepared[-1]["graphics"] = graphics
        if template == "short-countdown" and 1 < index < len(expanded_entries):
            prepared[-1]["graphics"]["countdown"] = f"{len(expanded_entries) - index:02}"

    _fill_missing_scene_media(prepared, assets, asset_root)
    _apply_template_media_rhythm(prepared, assets, asset_root, template)
    include_product_demo = _apply_p1_demo_clips_mode(
        prepared, assets, asset_root, options, settings, template
    )
    layout_plans = plan_scene_layouts(prepared, template=template, variation_plan=p1_variation)
    for item, plan in zip(prepared, layout_plans, strict=True):
        item["layout_plan"] = plan

    if continuous is not None and timeline is not None:
        total = timeline.total_video_s
        tts_provider = continuous.provider
    else:
        total = sum(item["duration"] for item in prepared)
        tts_providers: set[str] = set()
        for item in prepared:
            meta_path = audio_dir / f"{item['id']}.json"
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            provider = meta.get("provider")
            if isinstance(provider, str) and provider:
                tts_providers.add(provider)
        if len(tts_providers) > 1:
            raise RenderError(
                "TTS không nhất quán giữa các cảnh: " + ", ".join(sorted(tts_providers))
            )
        tts_provider = next(iter(tts_providers), type(tts).__name__)

    max_dur = max(15.0, float(settings.video_max_duration_s))
    if total > max_dur - 0.5:
        recommended_max = max(1, round(narration_word_count * max(10.0, max_dur - 5.0) / total))
        raise RenderError(
            f"TTS dài {total:.2f}s, vượt giới hạn {max_dur:.0f}s; "
            f"kịch bản hiện có {narration_word_count} từ. "
            f"Hãy tạo revision tối đa khoảng {recommended_max} từ với giọng hiện tại."
        )
    real_media = 0
    unique_media: set[str] = set()
    files: list[Path] = []
    if timeline is not None:
        use_xfade = timeline.use_xfade
        xfade_dur = timeline.xfade_dur
    else:
        use_xfade = want_xfade
        xfade_dur = 0.38 if transition == "fadewhite" else 0.56
    scene_durations: list[float] = []
    for scene_index, item in enumerate(prepared, start=1):
        scene_path = scene_dir / f"{item['id']}.mp4"
        ass = scene_dir / f"{item['id']}.ass"
        asset: Path | None = item["asset"]
        plan: SceneLayoutPlan = item["layout_plan"]
        use_rich_canvas = template in {
            "offset-shadow",
            "offset-shadow-lite",
            "social-media",
            "review-pro",
        }
        scene_bg = base_bg
        scene_accent = base_accent
        scene_card = base_card
        if use_rich_canvas and template_effects:
            scene_bg, scene_accent, scene_card = resolve_surface_palette(
                base_bg, base_accent, base_card, plan.surface, template=template
            )
        if template == "short-countdown" and not (isinstance(custom_bg, str) and custom_bg.strip()):
            scene_bg = ("facc15", "1e293b", "0f766e", "6b21a8", "9a3412")[len(files) % 5]
        scene_dur = float(item["duration"])
        _ass(
            ass,
            item["subtitle"],
            item["headline"],
            width,
            height,
            scene_dur,
            template,
            item["graphics"],
            bg_hex=scene_bg,
            accent_hex=scene_accent,
            card_hex=scene_card,
            has_media=asset is not None,
            captions_only=use_rich_canvas,
            word_timings=item["word_timings"],
            clip_origin_s=float(item["clip_origin"]),
            speech_span=item["speech_span"],
            caption_style=caption_style,
        )
        command = [settings.ffmpeg_bin, "-y", "-loglevel", "error"]
        is_still = asset is not None and asset.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
        is_video_media = asset is not None and asset.suffix.lower() in {
            ".mp4",
            ".webm",
            ".mov",
            ".mkv",
        }
        template_filter = {
            "offset-shadow": "eq=contrast=1.03:saturation=1.05",
            "offset-shadow-lite": "eq=contrast=1.04:saturation=1.06",
            "social-media": "eq=contrast=1.02:saturation=1.08",
            "short-countdown": "eq=contrast=1.06:saturation=1.10",
            "cinematic": "eq=contrast=1.08:saturation=1.05",
            "animation": "eq=contrast=1.04:saturation=1.16",
            "vintage": "colorchannelmixer=.393:.769:.189:.349:.686:.168:.272:.534:.131",
            "review-pro": "eq=contrast=1.05:saturation=1.06",
            "reels-aurora": "eq=contrast=1.05:saturation=1.12",
            "reels-editorial": "eq=contrast=1.03:saturation=.94:brightness=.01",
            "reels-neon": "eq=contrast=1.10:saturation=1.15",
            "reels-comparison": "eq=contrast=1.06:saturation=1.08",
        }[template]
        transition_filter = ""
        audio_fade = ""
        if transition != "none" and not use_xfade:
            fade_out = max(0.0, scene_dur - 0.48)
            transition_filter = f",fade=t=out:st={fade_out:.3f}:d=0.48"
            audio_fade = f",afade=t=in:st=0:d=0.14,afade=t=out:st={fade_out:.3f}:d=0.28"
        elif use_xfade:
            audio_fade = ",afade=t=in:st=0:d=0.08"

        if use_rich_canvas:
            media_dim: tuple[int, int] | None = None
            if asset is not None:
                if is_still and not _image_has_content(asset):
                    raise RenderError(f"asset {item['asset_id']} là ảnh trắng hoặc không đọc được")
                if not is_still and not is_video_media:
                    raise RenderError(f"asset {item['asset_id']} có loại file chưa hỗ trợ")
                real_media += 1
                unique_media.add(str(item["asset_id"]))
                media_dim = _media_dimensions(asset, settings)
            badge_layer: Path | None = None
            shadow_layer: Path | None = None
            os_shadow_offset: tuple[int, int] = (0, 0)
            num_box: tuple[int, int, int, int] | None = None
            underline_layer: Path | None = None
            underline_box: tuple[int, int, int, int] | None = None
            heart_layer: Path | None = None
            heart_mini_layer: Path | None = None
            heart_pos: tuple[int, int] | None = None
            rp_chrome_box: tuple[int, int, int, int] | None = None
            rp_ripple_pos: tuple[int, int] | None = None

            if template == "offset-shadow-lite":
                ol_layers = build_offset_lite_layers(
                    output_dir=scene_dir / "layers",
                    scene_id=str(item["id"]),
                    width=width,
                    height=height,
                    scene=item["scene"],
                    override=item["override"],
                    headline=item["headline"],
                    badge=str(item["graphics"].get("badge", ui_label("highlight"))),
                    narration=item["narration"],
                    scene_index=scene_index,
                    scene_total=len(prepared),
                    product_name=product_name,
                    website_url=website_url,
                    bg_hex=scene_bg,
                    accent_hex=scene_accent,
                    card_hex=scene_card,
                    media_size=media_dim,
                    is_video_media=is_video_media,
                    template_effects=template_effects,
                    layout_plan=plan,
                )
                bg_layer = ol_layers.bg_path
                float_a_layer: Path | None = ol_layers.float_a_path
                float_b_layer: Path | None = ol_layers.float_b_path
                title_layer = ol_layers.title_path
                browser_layer = ol_layers.card_path
                info_layer = ol_layers.info_path
                cta_btn_layer = ol_layers.cta_btn_path
                progress_layer = ol_layers.progress_path
                progress_box = ol_layers.progress_box
                media_box = ol_layers.media_box
                num_box = ol_layers.num_box
                underline_layer = ol_layers.underline_path
                underline_box = ol_layers.underline_box
            elif template == "social-media":
                sm_layers = build_social_media_layers(
                    output_dir=scene_dir / "layers",
                    scene_id=str(item["id"]),
                    width=width,
                    height=height,
                    scene=item["scene"],
                    override=item["override"],
                    headline=item["headline"],
                    badge=str(item["graphics"].get("badge", ui_label("highlight"))),
                    narration=item["narration"],
                    scene_index=scene_index,
                    scene_total=len(prepared),
                    product_name=product_name,
                    website_url=website_url,
                    bg_hex=scene_bg,
                    accent_hex=scene_accent,
                    card_hex=scene_card,
                    media_size=media_dim,
                    is_video_media=is_video_media,
                    template_effects=template_effects,
                    layout_plan=plan,
                )
                bg_layer = sm_layers.bg_path
                float_a_layer = sm_layers.float_a_path
                float_b_layer = sm_layers.float_b_path
                title_layer = sm_layers.title_path
                browser_layer = sm_layers.card_path
                info_layer = sm_layers.info_path
                cta_btn_layer = sm_layers.cta_btn_path
                progress_layer = sm_layers.progress_path
                progress_box = sm_layers.progress_box
                media_box = sm_layers.media_box
                heart_layer = sm_layers.heart_path
                heart_mini_layer = sm_layers.heart_mini_path
                heart_pos = sm_layers.heart_pos
            elif template == "review-pro":
                rp_layers = build_review_pro_layers(
                    output_dir=scene_dir / "layers",
                    scene_id=str(item["id"]),
                    width=width,
                    height=height,
                    scene=item["scene"],
                    override=item["override"],
                    headline=item["headline"],
                    badge=str(item["graphics"].get("badge", ui_label("highlight"))),
                    narration=item["narration"],
                    scene_index=scene_index,
                    scene_total=len(prepared),
                    product_name=product_name,
                    website_url=website_url,
                    bg_hex=scene_bg,
                    accent_hex=scene_accent,
                    card_hex=scene_card,
                    media_size=media_dim,
                    is_video_media=is_video_media,
                    template_effects=template_effects,
                    layout_plan=plan,
                )
                bg_layer = rp_layers.bg_path
                float_a_layer = None
                float_b_layer = None
                title_layer = rp_layers.title_path
                browser_layer = rp_layers.card_path
                info_layer = rp_layers.info_path
                cta_btn_layer = rp_layers.cta_btn_path
                progress_layer = rp_layers.progress_path
                progress_box = rp_layers.progress_box
                media_box = rp_layers.media_box
                rp_chrome_box = rp_layers.chrome_bar_box
                rp_ripple_pos = rp_layers.ripple_pos
            else:
                os_layers = build_offset_shadow_layers(
                    output_dir=scene_dir / "layers",
                    scene_id=str(item["id"]),
                    width=width,
                    height=height,
                    scene=item["scene"],
                    override=item["override"],
                    headline=item["headline"],
                    badge=str(item["graphics"].get("badge", ui_label("highlight"))),
                    narration=item["narration"],
                    scene_index=scene_index,
                    scene_total=len(prepared),
                    product_name=product_name,
                    website_url=website_url,
                    bg_hex=scene_bg,
                    accent_hex=scene_accent,
                    card_hex=scene_card,
                    media_size=media_dim,
                    is_video_media=is_video_media,
                    template_effects=template_effects,
                    layout_plan=plan,
                )
                bg_layer = os_layers.bg_path
                float_a_layer = None
                float_b_layer = None
                title_layer = os_layers.title_path
                browser_layer = os_layers.browser_path
                info_layer = os_layers.info_path
                cta_btn_layer = os_layers.cta_btn_path
                progress_layer = os_layers.progress_path
                progress_box = os_layers.progress_box
                media_box = os_layers.media_box
                badge_layer = os_layers.badge_path
                shadow_layer = os_layers.shadow_path
                os_shadow_offset = os_layers.shadow_offset

            # Nạp input theo đúng thứ tự: 0=bg, audio (khi không liên tục), lớp RGBA và media.
            idx = 0
            command += ["-loop", "1", "-framerate", str(fps), "-i", str(bg_layer)]
            bg_idx = idx
            idx += 1

            audio_input_index: int | None = None
            if continuous is None:
                command += ["-i", str(item["audio"])]
                audio_input_index = idx
                idx += 1

            prog_idx: int | None = None
            if progress_layer is not None and progress_box is not None:
                command += ["-loop", "1", "-framerate", str(fps), "-i", str(progress_layer)]
                prog_idx = idx
                idx += 1

            float_a_idx: int | None = None
            if float_a_layer is not None:
                command += ["-loop", "1", "-framerate", str(fps), "-i", str(float_a_layer)]
                float_a_idx = idx
                idx += 1

            float_b_idx: int | None = None
            if float_b_layer is not None:
                command += ["-loop", "1", "-framerate", str(fps), "-i", str(float_b_layer)]
                float_b_idx = idx
                idx += 1

            title_idx: int | None = None
            if title_layer is not None:
                command += ["-loop", "1", "-framerate", str(fps), "-i", str(title_layer)]
                title_idx = idx
                idx += 1

            badge_idx: int | None = None
            if badge_layer is not None:
                command += ["-loop", "1", "-framerate", str(fps), "-i", str(badge_layer)]
                badge_idx = idx
                idx += 1

            shadow_idx: int | None = None
            if shadow_layer is not None:
                command += ["-loop", "1", "-framerate", str(fps), "-i", str(shadow_layer)]
                shadow_idx = idx
                idx += 1

            browser_idx: int | None = None
            media_idx: int | None = None
            if browser_layer is not None:
                command += ["-loop", "1", "-framerate", str(fps), "-i", str(browser_layer)]
                browser_idx = idx
                idx += 1
                if media_box is not None and asset is not None:
                    if is_still:
                        command += ["-i", str(asset)]
                    else:
                        demo_clip_meta: DemoClip | None = item.get("demo_clip")
                        if demo_clip_meta is not None and demo_clip_meta.start_s > 0.01:
                            command += ["-ss", f"{demo_clip_meta.start_s:.3f}", "-i", str(asset)]
                        elif demo_clip_meta is not None:
                            command += ["-i", str(asset)]
                        else:
                            command += ["-stream_loop", "-1", "-i", str(asset)]
                    media_idx = idx
                    idx += 1

            info_idx: int | None = None
            if info_layer is not None:
                command += ["-loop", "1", "-framerate", str(fps), "-i", str(info_layer)]
                info_idx = idx
                idx += 1

            cta_btn_idx: int | None = None
            if cta_btn_layer is not None:
                command += ["-loop", "1", "-framerate", str(fps), "-i", str(cta_btn_layer)]
                cta_btn_idx = idx
                idx += 1

            underline_idx: int | None = None
            if underline_layer is not None and underline_box is not None:
                command += ["-loop", "1", "-framerate", str(fps), "-i", str(underline_layer)]
                underline_idx = idx
                idx += 1

            heart_idx: int | None = None
            heart_mini_idx: int | None = None
            if heart_layer is not None and heart_mini_layer is not None and heart_pos is not None:
                command += ["-loop", "1", "-framerate", str(fps), "-i", str(heart_layer)]
                heart_idx = idx
                idx += 1
                command += ["-loop", "1", "-framerate", str(fps), "-i", str(heart_mini_layer)]
                heart_mini_idx = idx
                idx += 1

            is_rp_fx = template == "review-pro" and template_effects
            rp_sheen_idx: int | None = None
            rp_rip_a_idx: int | None = None
            rp_rip_b_idx: int | None = None
            if is_rp_fx and (rp_chrome_box is not None or rp_ripple_pos is not None):
                rp_scale = (width / 1080.0) if height > width else (height / 1080.0)
                sheen_h = rp_chrome_box[3] if rp_chrome_box is not None else round(56 * rp_scale)
                sheen_p, rip_a_p, rip_b_p = _build_review_pro_effect_assets(
                    scene_dir / "layers",
                    str(item["id"]),
                    bar_height=sheen_h,
                    accent_hex=scene_accent,
                    scale=rp_scale,
                )
                if rp_chrome_box is not None:
                    command += ["-loop", "1", "-framerate", str(fps), "-i", str(sheen_p)]
                    rp_sheen_idx = idx
                    idx += 1
                if rp_ripple_pos is not None:
                    command += ["-loop", "1", "-framerate", str(fps), "-i", str(rip_a_p)]
                    rp_rip_a_idx = idx
                    idx += 1
                    command += ["-loop", "1", "-framerate", str(fps), "-i", str(rip_b_p)]
                    rp_rip_b_idx = idx
                    idx += 1

            filter_parts: list[str] = [
                f"[{bg_idx}:v]scale={width}:{height},fps={fps},format=rgba[s0]"
            ]
            cur = "s0"
            step = 1
            slide_scale = (width / 1080.0) if height > width else (height / 1080.0)
            is_os_fx = template == "offset-shadow" and template_effects
            is_ol_fx = template == "offset-shadow-lite" and template_effects
            is_sm_fx = template == "social-media" and template_effects

            # 1. Thanh tiến độ sống chạy mượt 0% → 100% suốt cảnh
            if prog_idx is not None and progress_box is not None:
                px, py, pw, ph = progress_box
                nxt = f"s{step}"
                step += 1
                filter_parts.append(
                    f"color=c=black@0.0:s={pw}x{ph}:r={fps}:d={scene_dur:.3f},format=rgba[trk];"
                    f"[{prog_idx}:v]format=rgba[pfill];"
                    f"[trk][pfill]overlay=x='-w+w*min(1\\,t/{scene_dur:.3f})':y=0:shortest=1[pbar];"
                    f"[{cur}][pbar]overlay={px}:{py}:shortest=1[{nxt}]"
                )
                cur = nxt

            # 2. Title / Big Number layer (Wipe Reveal + Parallax 2.5D cho offset-shadow-lite;
            #    Stamp Drop cho offset-shadow; cubic ease-out cho các mẫu còn lại)
            if title_idx is not None:
                nxt = f"s{step}"
                step += 1
                if is_ol_fx and num_box is not None:
                    nx, ny, nw, nh = num_box
                    p_px = max(8, round(12 * slide_scale))
                    filter_parts.append(
                        f"color=c=black@0.0:s={nw}x{nh}:r={fps}:d={scene_dur:.3f},format=rgba[ntrk];"
                        f"[{title_idx}:v]crop={nw}:{nh}:{nx}:{ny},format=rgba[ncrop];"
                        f"[ntrk][ncrop]overlay=x=0:y='h*pow(1-min(1\\,t/0.54)\\,3)':shortest=1[nwipe];"
                        f"[{cur}][nwipe]overlay=x={nx}:y='{ny}-{p_px}*pow(1-min(1\\,t/0.85)\\,2)':shortest=1[{nxt}]"
                    )
                elif is_os_fx:
                    ty_expr = _stamp_overshoot_expr(
                        0.0, 0.44, -round(150 * slide_scale), overshoot_px=7
                    )
                    filter_parts.append(
                        f"[{title_idx}:v]format=rgba,fade=t=in:st=0.0:d=0.22:alpha=1[tlay];"
                        f"[{cur}][tlay]overlay=x=0:y='{ty_expr}':shortest=1[{nxt}]"
                    )
                else:
                    ty_expr = _ease_out_expr(0.0, 0.72, -round(220 * slide_scale))
                    filter_parts.append(
                        f"[{title_idx}:v]format=rgba,fade=t=in:st=0.0:d=0.44:alpha=1[tlay];"
                        f"[{cur}][tlay]overlay=x=0:y='{ty_expr}':shortest=1[{nxt}]"
                    )
                cur = nxt

            # 2b. Corner Tag Pop (±3° nghiêng) cho `offset-shadow`
            if badge_idx is not None:
                nxt = f"s{step}"
                step += 1
                bg_y_expr = _stamp_overshoot_expr(
                    0.18, 0.34, -round(44 * slide_scale), overshoot_px=6
                )
                filter_parts.append(
                    f"[{badge_idx}:v]format=rgba,fade=t=in:st=0.18:d=0.18:alpha=1[bdglay];"
                    f"[{cur}][bdglay]overlay=x=0:y='{bg_y_expr}':shortest=1[{nxt}]"
                )
                cur = nxt

            # 3. Main Card (+ Hard Shadow split + Media)
            card_st_used = 0.10 if media_idx is None else 0.18
            card_dur_used = 0.76
            card_delta_used = round(300 * slide_scale)
            if is_os_fx:
                card_st_used = 0.10
                card_dur_used = 0.44
                card_delta_used = round(190 * slide_scale)
            elif is_ol_fx:
                # Thẻ trắng vào sau số lớn mượt mà
                card_st_used = 0.18
                card_dur_used = 0.68
                card_delta_used = round(260 * slide_scale)
            elif is_sm_fx:
                # Ổn định êm trước mốc Heart Pop
                card_st_used = 0.10
                card_dur_used = 0.64
                card_delta_used = round(260 * slide_scale)

            # 3a. Lớp bóng đen cứng tách lệch góc sau ~0.10s cho `offset-shadow`
            if shadow_idx is not None and browser_idx is not None:
                nxt = f"s{step}"
                step += 1
                sh_dx, sh_dy = os_shadow_offset
                st_sh = card_st_used + 0.10
                sx_expr = _ease_out_expr(st_sh, 0.28, -sh_dx)
                sy_expr = _ease_out_expr(st_sh, 0.28, -sh_dy)
                filter_parts.append(
                    f"[{shadow_idx}:v]format=rgba,fade=t=in:st={st_sh:.2f}:d=0.16:alpha=1[shlay];"
                    f"[{cur}][shlay]overlay=x='{sx_expr}':y='{sy_expr}':shortest=1[{nxt}]"
                )
                cur = nxt

            if browser_idx is not None:
                if is_os_fx:
                    by_expr = _stamp_overshoot_expr(
                        card_st_used, card_dur_used, card_delta_used, overshoot_px=8
                    )
                    b_fade_d = 0.22
                else:
                    by_expr = _ease_out_expr(card_st_used, card_dur_used, card_delta_used)
                    b_fade_d = 0.44
                nxt1 = f"s{step}"
                step += 1
                filter_parts.append(
                    f"[{browser_idx}:v]format=rgba,fade=t=in:st={card_st_used:.2f}:d={b_fade_d:.2f}:alpha=1[blay];"
                    f"[{cur}][blay]overlay=x=0:y='{by_expr}':shortest=1[{nxt1}]"
                )
                cur = nxt1
                if media_idx is not None and media_box is not None:
                    mx, my, mw, mh = media_box
                    if is_os_fx:
                        my_expr = _stamp_overshoot_expr(
                            card_st_used,
                            card_dur_used,
                            card_delta_used,
                            base_px=my,
                            overshoot_px=8,
                        )
                    else:
                        my_expr = _ease_out_expr(
                            card_st_used,
                            card_dur_used,
                            card_delta_used,
                            base_px=my,
                        )
                    nxt2 = f"s{step}"
                    step += 1
                    if is_still:
                        if is_rp_fx and item["motion"] != "none":
                            role_low = str(item["role"]).lower()
                            nar_low = f"{item['headline']} {item['narration']}".lower()
                            is_callout = role_low in {"demo", "feature", "proof", "result"} or any(
                                k in nar_low
                                for k in (
                                    "giá",
                                    "bảng giá",
                                    "chi phí",
                                    "demo",
                                    "thao tác",
                                    "tính năng",
                                )
                            )
                            motion_f = _motion_filter(
                                "zoom_in" if is_callout else item["motion"],
                                mw,
                                mh,
                                fps,
                                scene_dur,
                                zoom_delta=0.15 if is_callout else 0.07,
                            )
                            spot_v = ",vignette=angle=PI/5.2" if is_callout else ""
                            media_prep = (
                                f"{motion_f}{spot_v},format=rgba,"
                                f"fade=t=in:st={card_st_used:.2f}:d={b_fade_d:.2f}:alpha=1"
                            )
                        else:
                            motion_f = _motion_filter(item["motion"], mw, mh, fps, scene_dur)
                            media_prep = (
                                f"{motion_f},format=rgba,"
                                f"fade=t=in:st={card_st_used:.2f}:d={b_fade_d:.2f}:alpha=1"
                            )
                    else:
                        spot_vid = ",vignette=angle=PI/5.5" if is_rp_fx else ""
                        demo_clip_meta = item.get("demo_clip")
                        if demo_clip_meta is not None:
                            clip_spd = compute_clip_playback_speed(
                                demo_clip_meta.duration_s, scene_dur
                            )
                            pts_mul = 1.0 / clip_spd
                            tpad_dur = max(4.0, round(scene_dur + 1.0, 2))
                            media_prep = (
                                f"setpts={pts_mul:.4f}*(PTS-STARTPTS),"
                                f"scale={mw}:{mh}:force_original_aspect_ratio=decrease:flags=lanczos,"
                                f"pad={mw}:{mh}:(ow-iw)/2:(oh-ih)/2:color=0x{scene_card},"
                                f"setsar=1,fps={fps},tpad=stop_mode=clone:stop_duration={tpad_dur:.2f}"
                                f"{spot_vid},format=rgba,"
                                f"fade=t=in:st={card_st_used:.2f}:d={b_fade_d:.2f}:alpha=1"
                            )
                        else:
                            media_prep = (
                                f"setpts=0.69*(PTS-STARTPTS),scale={mw}:{mh}:flags=lanczos,setsar=1,"
                                f"fps={fps}{spot_vid},format=rgba,"
                                f"fade=t=in:st={card_st_used:.2f}:d={b_fade_d:.2f}:alpha=1"
                            )
                    filter_parts.append(
                        f"[{media_idx}:v]{media_prep}[prod];"
                        f"[{cur}][prod]overlay=x={mx}:y='{my_expr}':shortest=1[{nxt2}]"
                    )
                    cur = nxt2

            # 4. Highlights / Footer / CTA Card
            info_st_used = 0.10 if browser_layer is None else 0.42
            info_dur_used = 0.72
            info_delta_used = round(240 * slide_scale)
            if info_idx is not None:
                nxt = f"s{step}"
                step += 1
                if is_os_fx:
                    info_st_used = 0.10 if browser_layer is None else 0.30
                    info_dur_used = 0.44
                    info_delta_used = round(160 * slide_scale)
                    iy_expr = _stamp_overshoot_expr(
                        info_st_used, info_dur_used, info_delta_used, overshoot_px=7
                    )
                    i_fade_d = 0.22
                elif is_ol_fx and browser_layer is None:
                    info_st_used = 0.18
                    info_dur_used = 0.68
                    info_delta_used = round(260 * slide_scale)
                    iy_expr = _ease_out_expr(info_st_used, info_dur_used, info_delta_used)
                    i_fade_d = 0.44
                else:
                    iy_expr = _ease_out_expr(info_st_used, info_dur_used, info_delta_used)
                    i_fade_d = 0.46
                filter_parts.append(
                    f"[{info_idx}:v]format=rgba,fade=t=in:st={info_st_used:.2f}:d={i_fade_d:.2f}:alpha=1[ilay];"
                    f"[{cur}][ilay]overlay=x=0:y='{iy_expr}':shortest=1[{nxt}]"
                )
                cur = nxt

            # 4b. Accent Underline Swipe (0.52s) cho `offset-shadow-lite`
            if underline_idx is not None and underline_box is not None:
                ux, uy, uw, uh = underline_box
                nxt = f"s{step}"
                step += 1
                if plan.layout == "compare-pricing":
                    ul_y_expr = str(uy)
                    st_ul = 0.34
                elif info_idx is not None:
                    ul_y_expr = _ease_out_expr(
                        info_st_used, info_dur_used, info_delta_used, base_px=uy
                    )
                    st_ul = info_st_used + 0.22
                else:
                    ul_y_expr = _ease_out_expr(
                        card_st_used, card_dur_used, card_delta_used, base_px=uy
                    )
                    st_ul = card_st_used + 0.22
                filter_parts.append(
                    f"color=c=black@0.0:s={uw}x{uh}:r={fps}:d={scene_dur:.3f},format=rgba[utrk];"
                    f"[{underline_idx}:v]format=rgba[ufill];"
                    f"[utrk][ufill]overlay=x='-w+w*min(1\\,max(0\\,(t-{st_ul:.2f})/0.52))':y=0:shortest=1[ubar];"
                    f"[{cur}][ubar]overlay=x={ux}:y='{ul_y_expr}':shortest=1[{nxt}]"
                )
                cur = nxt

            # 5. Nút CTA bật trượt lên tiếp nhịp (0.50s → 1.15s) rồi đứng vững sắc nét
            if cta_btn_idx is not None:
                nxt = f"s{step}"
                step += 1
                cy_expr = (
                    _stamp_overshoot_expr(0.46, 0.42, round(130 * slide_scale), overshoot_px=6)
                    if is_os_fx
                    else _ease_out_expr(0.50, 0.65, round(160 * slide_scale))
                )
                filter_parts.append(
                    f"[{cta_btn_idx}:v]format=rgba,fade=t=in:st=0.46:d=0.28:alpha=1[clay];"
                    f"[{cur}][clay]overlay=x=0:y='{cy_expr}':shortest=1[{nxt}]"
                )
                cur = nxt

            # 5a. Glass Sheen Sweep + Cursor Ripple Click cho `review-pro`
            if rp_sheen_idx is not None and rp_chrome_box is not None:
                cbx, cby, cbw, cbh = rp_chrome_box
                nxt_sh = f"s{step}"
                step += 1
                sh_st = card_st_used + 0.48
                sh_end = sh_st + 0.74
                filter_parts.append(
                    f"color=c=black@0.0:s={cbw}x{cbh}:r={fps}:d={scene_dur:.3f},format=rgba[shtrk];"
                    f"[{rp_sheen_idx}:v]format=rgba,fade=t=in:st={sh_st:.2f}:d=0.10:alpha=1,"
                    f"fade=t=out:st={sh_st + 0.56:.2f}:d=0.14:alpha=1[shstrip];"
                    f"[shtrk][shstrip]overlay=x='-w+({cbw}+w)*min(1\\,max(0\\,(t-{sh_st:.2f})/0.68))'"
                    f":y=0:enable='between(t\\,{sh_st:.2f}\\,{sh_end:.2f})':shortest=1[shbar];"
                    f"[{cur}][shbar]overlay={cbx}:{cby}:shortest=1[{nxt_sh}]"
                )
                cur = nxt_sh
            if rp_rip_a_idx is not None and rp_rip_b_idx is not None and rp_ripple_pos is not None:
                rx, ry = rp_ripple_pos
                nxt_ra = f"s{step}"
                step += 1
                nxt_rb = f"s{step}"
                step += 1
                filter_parts.append(
                    f"[{rp_rip_a_idx}:v]format=rgba,fade=t=in:st=0.82:d=0.10:alpha=1,"
                    f"fade=t=out:st=1.16:d=0.32:alpha=1[ripa];"
                    f"[{rp_rip_b_idx}:v]format=rgba,fade=t=in:st=0.96:d=0.12:alpha=1,"
                    f"fade=t=out:st=1.30:d=0.36:alpha=1[ripb];"
                    f"[{cur}][ripa]overlay=x={rx}-w/2:y={ry}-h/2:enable='between(t\\,0.82\\,1.50)':shortest=1[{nxt_ra}];"
                    f"[{nxt_ra}][ripb]overlay=x={rx}-w/2:y={ry}-h/2:enable='between(t\\,0.96\\,1.68)':shortest=1[{nxt_rb}]"
                )
                cur = nxt_rb

            # 5b. Heart / Reaction Pop (0.70–0.94s + 3 tim nhỏ bay lên mờ dần) cho `social-media`
            if heart_idx is not None and heart_mini_idx is not None and heart_pos is not None:
                hx, hy = heart_pos
                pop_h = max(3, round(5 * slide_scale))
                nxt_h = f"s{step}"
                step += 1
                filter_parts.append(
                    f"[{heart_idx}:v]format=rgba,fade=t=in:st=0.70:d=0.05:alpha=1[hpop];"
                    f"[{cur}][hpop]overlay=x={hx}-w/2:"
                    f"y='{hy}-h/2-if(between(t\\,0.70\\,0.92)\\,{pop_h}*sin(PI*(t-0.70)/0.22)\\,0)'"
                    f":enable='gte(t\\,0.70)':shortest=1[{nxt_h}]"
                )
                cur = nxt_h

                filter_parts.append(f"[{heart_mini_idx}:v]format=rgba,split=3[hm0][hm1][hm2]")
                particles = (
                    (
                        0,
                        0.72,
                        -round(18 * slide_scale),
                        round(220 * slide_scale),
                        round(12 * slide_scale),
                    ),
                    (
                        1,
                        0.78,
                        round(22 * slide_scale),
                        round(260 * slide_scale),
                        -round(14 * slide_scale),
                    ),
                    (
                        2,
                        0.85,
                        round(4 * slide_scale),
                        round(190 * slide_scale),
                        round(10 * slide_scale),
                    ),
                )
                for p_idx, p_st, p_dx, p_rise, p_sway in particles:
                    nxt_p = f"s{step}"
                    step += 1
                    p_fade_out = p_st + 0.34
                    p_end = p_st + 0.78
                    filter_parts.append(
                        f"[hm{p_idx}]fade=t=in:st={p_st:.2f}:d=0.08:alpha=1,"
                        f"fade=t=out:st={p_fade_out:.2f}:d=0.42:alpha=1[hmp{p_idx}];"
                        f"[{cur}][hmp{p_idx}]overlay="
                        f"x='{hx}-w/2+({p_dx})+({p_sway})*sin((t-{p_st:.2f})*6.2)':"
                        f"y='{hy}-h/2-({p_rise})*max(0\\,t-{p_st:.2f})'"
                        f":enable='between(t\\,{p_st:.2f}\\,{p_end:.2f})':shortest=1[{nxt_p}]"
                    )
                    cur = nxt_p

            # 6. Chỉ các icon/huy hiệu trang trí nhỏ bay rất nhẹ (không gây rung chữ)
            if float_a_idx is not None:
                nxt = f"s{step}"
                step += 1
                amp_a = max(4, round(8 * slide_scale))
                filter_parts.append(
                    f"[{float_a_idx}:v]format=rgba,fade=t=in:st=0.14:d=0.36:alpha=1[falay];"
                    f"[{cur}][falay]overlay=x=0:y='{amp_a}*sin(t*1.8)':shortest=1[{nxt}]"
                )
                cur = nxt
            if float_b_idx is not None:
                nxt = f"s{step}"
                step += 1
                amp_b = max(4, round(7 * slide_scale))
                filter_parts.append(
                    f"[{float_b_idx}:v]format=rgba,fade=t=in:st=0.26:d=0.36:alpha=1[fblay];"
                    f"[{cur}][fblay]overlay=x=0:y='{amp_b}*cos(t*1.5)':shortest=1[{nxt}]"
                )
                cur = nxt

            filter_parts.append(
                f"[{cur}]{template_filter},format=yuv420p,subtitles={_filter_path(ass)}{transition_filter}[video]"
            )
            if audio_input_index is not None:
                filter_parts.append(
                    f"[{audio_input_index}:a]apad=pad_dur={scene_dur:.3f}{audio_fade}[audio]"
                )
            video_filter = ";".join(filter_parts)
        else:
            use_rp_fx = template == "review-pro" and template_effects and asset is not None
            if asset is None:
                command += [
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=c=0x{scene_bg}:s={width}x{height}:r={fps}:d={scene_dur}",
                ]
            elif is_still:
                if not _image_has_content(asset):
                    raise RenderError(f"asset {item['asset_id']} là ảnh trắng hoặc không đọc được")
                real_media += 1
                unique_media.add(str(item["asset_id"]))
                if (template not in PRO_TEMPLATES or use_rp_fx) and item["motion"] != "none":
                    command += ["-i", str(asset)]
                else:
                    command += ["-loop", "1", "-framerate", str(fps), "-i", str(asset)]
            elif is_video_media:
                real_media += 1
                unique_media.add(str(item["asset_id"]))
                command += ["-stream_loop", "-1", "-i", str(asset)]
            else:
                raise RenderError(f"asset {item['asset_id']} có loại file chưa hỗ trợ")
            review_composite = template in PRO_TEMPLATES and asset is not None
            if review_composite:
                command += [
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=c=0x{scene_bg}:s={width}x{height}:r={fps}:d={scene_dur}",
                ]
            audio_input_index = None
            if continuous is None:
                audio_input_index = 2 if review_composite else 1
                command += ["-i", str(item["audio"])]

            is_portrait = height > width
            is_hd = max(width, height) >= 1600
            border_px = 4 if is_hd else 3
            shadow_offset = 10 if is_hd else 7
            is_light_bg = relative_luminance(f"#{scene_bg}") > 0.42
            shadow_color = "111827" if is_light_bg else "05070d"
            border_color = base_accent

            if asset is None and template in PRO_TEMPLATES:
                cta_w = round(width * (0.84 if is_portrait else 0.68))
                cta_h = round(height * (0.26 if is_portrait else 0.40))
                cta_x = (width - cta_w) // 2
                cta_y = (height - cta_h) // 2
                ribbon_h = max(14, round(height * (0.012 if is_portrait else 0.018)))
                visual_filter = (
                    f"scale={width}:{height},"
                    f"drawbox=x={cta_x + shadow_offset}:y={cta_y + shadow_offset}"
                    f":w={cta_w}:h={cta_h}:color=0x{shadow_color}:t=fill,"
                    f"drawbox=x={cta_x}:y={cta_y}:w={cta_w}:h={cta_h}:color=0x{base_card}:t=fill,"
                    f"drawbox=x={cta_x}:y={cta_y}:w={cta_w}:h={ribbon_h}:color=0x{base_accent}:t=fill,"
                    f"drawbox=x={cta_x}:y={cta_y}:w={cta_w}:h={cta_h}:color=0x{border_color}:t={border_px},"
                    f"fps={fps}"
                )
                motion_filter = ""
            elif asset is None:
                visual_filter = f"scale={width}:{height},fps={fps}"
                motion_filter = ""
            elif template in PRO_TEMPLATES:
                src_w, src_h = _media_dimensions(asset, settings)
                zone_top = round(height * (0.25 if is_portrait else 0.19))
                zone_bottom = round(height * (0.76 if is_portrait else 0.84))
                bar_height = max(36, round(height * (0.028 if is_portrait else 0.042)))
                max_media_w = round(width * (0.86 if is_portrait else 0.72)) - border_px * 2
                max_media_h = max(
                    120, (zone_bottom - zone_top) - bar_height - border_px * 2 - shadow_offset
                )
                fit_w, fit_h = _fit_box(src_w, src_h, max_media_w, max_media_h)
                card_w = fit_w + border_px * 2
                card_h = bar_height + fit_h + border_px * 2
                card_x = (width - card_w) // 2
                card_y = zone_top + max(0, ((zone_bottom - zone_top) - card_h) // 2)
                media_x = card_x + border_px
                media_y = card_y + bar_height + border_px
                dot = max(10, round(bar_height * 0.28))
                dot_y = card_y + border_px + (bar_height - dot) // 2
                dot_gap = dot + max(8, round(dot * 0.7))
                chrome_fill = base_card
                divider_color = base_accent
                shadow_draw = (
                    f"drawbox=x={card_x + shadow_offset}:y={card_y + shadow_offset}"
                    f":w={card_w}:h={card_h}:color=0x{shadow_color}@0.45:t=fill,"
                )
                accent_strip_w = max(80, round(card_w * 0.22))
                accent_strip_h = max(8, round(dot * 0.75))
                accent_strip_x = card_x + card_w - border_px - accent_strip_w - 22
                accent_strip_y = card_y + border_px + (bar_height - accent_strip_h) // 2
                clip_speed = "setpts=0.72*(PTS-STARTPTS)," if is_video_media else ""
                dot_x0 = card_x + border_px + 20
                bar_w = card_w - border_px * 2

                # Spotlight / Callout Zoom (1.15x + vignette nhẹ) cho cảnh demo/giá trên review-pro
                role_low = str(item["role"]).lower()
                nar_low = f"{item['headline']} {item['narration']}".lower()
                is_callout = role_low in {"demo", "feature", "proof", "result"} or any(
                    k in nar_low
                    for k in ("giá", "bảng giá", "chi phí", "demo", "thao tác", "tính năng")
                )
                if use_rp_fx and is_still and item["motion"] != "none":
                    rp_motion = _motion_filter(
                        "zoom_in" if is_callout else item["motion"],
                        fit_w,
                        fit_h,
                        fps,
                        scene_dur,
                        zoom_delta=0.15 if is_callout else 0.07,
                    )
                    spotlight_v = ",vignette=angle=PI/5.2" if is_callout else ""
                    product_prep = f"{rp_motion}{spotlight_v}[product]"
                elif use_rp_fx and is_video_media and is_callout:
                    product_prep = (
                        f"{clip_speed}scale={fit_w}:{fit_h}:flags=lanczos,setsar=1,"
                        "vignette=angle=PI/5.5[product]"
                    )
                else:
                    product_prep = (
                        f"{clip_speed}scale={fit_w}:{fit_h}:flags=lanczos,setsar=1[product]"
                    )

                rp_fx_tail = ""
                if use_rp_fx:
                    rp_scale = (width / 1080.0) if is_portrait else (height / 1080.0)
                    sheen_p, rip_a_p, rip_b_p = _build_review_pro_effect_assets(
                        scene_dir / "layers",
                        str(item["id"]),
                        bar_height=bar_height,
                        accent_hex=base_accent,
                        scale=rp_scale,
                    )
                    sheen_idx = 3 if continuous is None else 2
                    rip_a_idx = sheen_idx + 1
                    rip_b_idx = sheen_idx + 2
                    command += [
                        "-loop",
                        "1",
                        "-framerate",
                        str(fps),
                        "-i",
                        str(sheen_p),
                        "-loop",
                        "1",
                        "-framerate",
                        str(fps),
                        "-i",
                        str(rip_a_p),
                        "-loop",
                        "1",
                        "-framerate",
                        str(fps),
                        "-i",
                        str(rip_b_p),
                    ]
                    rx = media_x + round(fit_w * 0.62)
                    ry = media_y + round(fit_h * 0.44)
                    # Glass Sheen Sweep (0.45s qua thanh macOS) + Cursor Ripple Click
                    rp_fx_tail = (
                        f",format=rgba[rpbase];"
                        f"color=c=black@0.0:s={bar_w}x{bar_height}:r={fps}:d={scene_dur:.3f},format=rgba[shtrk];"
                        f"[{sheen_idx}:v]format=rgba,fade=t=in:st=0.05:d=0.08:alpha=1,"
                        f"fade=t=out:st=0.40:d=0.10:alpha=1[shstrip];"
                        f"[shtrk][shstrip]overlay=x='-w+({bar_w}+w)*min(1\\,max(0\\,(t-0.05)/0.45))'"
                        f":y=0:enable='between(t\\,0.05\\,0.52)':shortest=1[shbar];"
                        f"[rpbase][shbar]overlay={card_x + border_px}:{card_y + border_px}"
                        f":shortest=1[rp1];"
                        f"[{rip_a_idx}:v]format=rgba,fade=t=in:st=0.78:d=0.10:alpha=1,"
                        f"fade=t=out:st=1.12:d=0.32:alpha=1[ripa];"
                        f"[{rip_b_idx}:v]format=rgba,fade=t=in:st=0.92:d=0.12:alpha=1,"
                        f"fade=t=out:st=1.26:d=0.36:alpha=1[ripb];"
                        f"[rp1][ripa]overlay=x={rx}-w/2:y={ry}-h/2:enable='between(t\\,0.78\\,1.46)':shortest=1[rp2];"
                        f"[rp2][ripb]overlay=x={rx}-w/2:y={ry}-h/2:enable='between(t\\,0.92\\,1.64)':shortest=1"
                    )

                visual_filter = (
                    f"{product_prep};"
                    f"[1:v]{shadow_draw}"
                    f"drawbox=x={card_x}:y={card_y}:w={card_w}:h={card_h}"
                    f":color=0x{chrome_fill}:t=fill,"
                    f"drawbox=x={card_x + border_px}:y={card_y + border_px}"
                    f":w={bar_w}:h={bar_height}:color=0x{chrome_fill}:t=fill,"
                    f"drawbox=x={dot_x0}:y={dot_y}:w={dot}:h={dot}:color=0xff5f56:t=fill,"
                    f"drawbox=x={dot_x0 + dot_gap}:y={dot_y}:w={dot}:h={dot}:color=0xffbd2e:t=fill,"
                    f"drawbox=x={dot_x0 + dot_gap * 2}:y={dot_y}"
                    f":w={dot}:h={dot}:color=0x27c93f:t=fill,"
                    f"drawbox=x={accent_strip_x}:y={accent_strip_y}"
                    f":w={accent_strip_w}:h={accent_strip_h}:color=0x{base_accent}:t=fill,"
                    f"drawbox=x={card_x}:y={media_y - 3}:w={card_w}:h=3"
                    f":color=0x{divider_color}:t=fill[canvas];"
                    f"[canvas][product]overlay={media_x}:{media_y},"
                    f"drawbox=x={card_x}:y={card_y}:w={card_w}:h={card_h}"
                    f":color=0x{border_color}:t={border_px},"
                    f"fps={fps}{rp_fx_tail}"
                )
                motion_filter = ""
            else:
                animate_still = is_still and item["motion"] != "none"
                # zoompan supplies its own cadence. FFmpeg 6 can drop the only input
                # frame when fps runs after the overlay and before zoompan.
                frame_rate_filter = "" if animate_still else f",fps={fps}"
                visual_filter = (
                    f"split=2[bg][fg];"
                    f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
                    f"crop={width}:{height},gblur=sigma=24[back];"
                    f"[fg]scale={width}:{height}:force_original_aspect_ratio=decrease[front];"
                    f"[back][front]overlay=(W-w)/2:(H-h)/2{frame_rate_filter}"
                )
                motion_filter = (
                    f",{_motion_filter(item['motion'], width, height, fps, scene_dur)}"
                    if animate_still
                    else ""
                )
            video_filter = (
                f"[0:v]{visual_filter}{motion_filter},{template_filter},format=yuv420p,"
                f"subtitles={_filter_path(ass)}{transition_filter}[video]"
            )
            if audio_input_index is not None:
                video_filter += (
                    f";[{audio_input_index}:a]apad=pad_dur={scene_dur:.3f}{audio_fade}[audio]"
                )
        command += [
            "-filter_complex",
            video_filter,
            "-map",
            "[video]",
        ]
        if continuous is None:
            command += ["-map", "[audio]"]
        else:
            command += ["-an"]
        command += [
            "-t",
            f"{scene_dur:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "fast" if template in PRO_TEMPLATES else "veryfast",
            "-crf",
            "19" if template in PRO_TEMPLATES else "23",
        ]
        if continuous is None:
            command += [
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-ar",
                "48000",
            ]
        command += [
            "-threads",
            "2",
            str(scene_path),
        ]
        _run(command)
        files.append(scene_path)
        scene_durations.append(scene_dur)

    video = output_dir / "video.mp4"
    sfx_preset = normalize_sfx_preset(
        options.get("sfx_preset"),
        default="subtle" if template in PRO_TEMPLATES else "none",
    )
    if continuous is not None and timeline is not None:
        sfx_starts = list(timeline.cuts[:-1])
        sfx_total = float(timeline.total_video_s)
    else:
        sfx_starts = [0.0]
        acc = 0.0
        step_overlap = xfade_dur if (use_xfade and len(files) > 1) else 0.0
        for dur in scene_durations[:-1]:
            acc += max(0.1, dur - step_overlap)
            sfx_starts.append(acc)
        sfx_total = sum(scene_durations) - max(0, len(scene_durations) - 1) * step_overlap
    sfx_events = plan_sfx_events(
        sfx_starts,
        [str(item["role"]) for item in prepared],
        preset=sfx_preset,
        template=template if template_effects else "",
    )
    sfx_wav = build_sfx_track(audio_dir / "sfx_track.wav", sfx_total, sfx_events)
    xfade_style = TRANSITION_XFADE_MAP.get(transition, "fade")

    if continuous is not None and timeline is not None:
        # Giọng đọc liên tục: chỉ xfade hình ảnh, ghép 1 track giọng xuyên suốt + SFX + BGM ducking.
        total_vid = timeline.total_video_s
        fade_out_st = max(0.0, total_vid - 0.18)
        if use_xfade and len(files) > 1:
            stitch_cmd = [settings.ffmpeg_bin, "-y", "-loglevel", "error"]
            for path in files:
                stitch_cmd += ["-i", str(path)]
            audio_idx = len(files)
            stitch_cmd += ["-i", str(continuous.audio_path)]
            next_idx = audio_idx + 1
            sfx_idx: int | None = None
            if sfx_wav is not None:
                sfx_idx = next_idx
                stitch_cmd += ["-i", str(sfx_wav)]
                next_idx += 1
            bgm_idx: int | None = None
            if bgm_wav is not None:
                bgm_idx = next_idx
                stitch_cmd += ["-stream_loop", "-1", "-i", str(bgm_wav)]
                next_idx += 1
            v_filters: list[str] = []
            v_cur = "[0:v]"
            for idx in range(1, len(files)):
                v_next = f"[v{idx}]" if idx < len(files) - 1 else "[vout]"
                offset = max(0.05, timeline.clip_origins[idx])
                v_filters.append(
                    f"{v_cur}[{idx}:v]xfade=transition={xfade_style}"
                    f":duration={xfade_dur:.3f}:offset={offset:.3f}{v_next}"
                )
                v_cur = v_next
            voice_prep = (
                f"[{audio_idx}:a]apad=whole_dur={total_vid:.3f},atrim=0:{total_vid:.3f},"
                f"afade=t=in:st=0:d=0.015,afade=t=out:st={fade_out_st:.3f}:d=0.18[voice]"
            )
            if sfx_idx is not None or bgm_idx is not None:
                a_filter = f"{voice_prep};" + _build_audio_mix_filter(
                    voice_label="voice",
                    sfx_idx=sfx_idx,
                    bgm_idx=bgm_idx,
                    bgm_preset=bgm_preset,
                    total_dur_s=total_vid,
                )
            else:
                a_filter = (
                    f"[{audio_idx}:a]apad=whole_dur={total_vid:.3f},atrim=0:{total_vid:.3f},"
                    f"afade=t=in:st=0:d=0.015,afade=t=out:st={fade_out_st:.3f}:d=0.18[aout]"
                )
            stitch_cmd += [
                "-filter_complex",
                ";".join([*v_filters, a_filter]),
                "-map",
                "[vout]",
                "-map",
                "[aout]",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "19",
                "-pix_fmt",
                "yuv420p",
                "-r",
                str(fps),
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-ar",
                "48000",
                "-movflags",
                "+faststart",
                "-threads",
                "2",
                str(video),
            ]
            _run(stitch_cmd)
        else:
            stitch_cmd = [settings.ffmpeg_bin, "-y", "-loglevel", "error"]
            if len(files) == 1:
                stitch_cmd += ["-i", str(files[0])]
            else:
                listing = output_dir / "scenes.ffconcat"
                listing.write_text(
                    "ffconcat version 1.0\n"
                    + "".join(
                        f"file '{str(path.resolve()).replace('\\', '/')}'\n" for path in files
                    ),
                    encoding="utf-8",
                )
                stitch_cmd += ["-f", "concat", "-safe", "0", "-i", str(listing)]
            stitch_cmd += ["-i", str(continuous.audio_path)]
            next_c_idx = 2
            sfx_c_idx: int | None = None
            if sfx_wav is not None:
                sfx_c_idx = next_c_idx
                stitch_cmd += ["-i", str(sfx_wav)]
                next_c_idx += 1
            bgm_c_idx: int | None = None
            if bgm_wav is not None:
                bgm_c_idx = next_c_idx
                stitch_cmd += ["-stream_loop", "-1", "-i", str(bgm_wav)]
                next_c_idx += 1
            voice_prep = (
                f"[1:a]apad=whole_dur={total_vid:.3f},atrim=0:{total_vid:.3f},"
                f"afade=t=in:st=0:d=0.015,afade=t=out:st={fade_out_st:.3f}:d=0.18[voice]"
            )
            if sfx_c_idx is not None or bgm_c_idx is not None:
                a_concat_filter = f"{voice_prep};" + _build_audio_mix_filter(
                    voice_label="voice",
                    sfx_idx=sfx_c_idx,
                    bgm_idx=bgm_c_idx,
                    bgm_preset=bgm_preset,
                    total_dur_s=total_vid,
                )
            else:
                a_concat_filter = (
                    f"[1:a]apad=whole_dur={total_vid:.3f},atrim=0:{total_vid:.3f},"
                    f"afade=t=in:st=0:d=0.015,afade=t=out:st={fade_out_st:.3f}:d=0.18[aout]"
                )
            stitch_cmd += [
                "-filter_complex",
                a_concat_filter,
                "-map",
                "0:v",
                "-map",
                "[aout]",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-ar",
                "48000",
                "-movflags",
                "+faststart",
                str(video),
            ]
            _run(stitch_cmd)
    elif use_xfade and len(files) > 1:
        # Chuyển cảnh mượt giữa các cảnh bằng xfade + acrossfade + SFX + BGM auto-ducking.
        stitch_cmd = [settings.ffmpeg_bin, "-y", "-loglevel", "error"]
        for path in files:
            stitch_cmd += ["-i", str(path)]
        next_xf_idx = len(files)
        sfx_xf_idx: int | None = None
        if sfx_wav is not None:
            sfx_xf_idx = next_xf_idx
            stitch_cmd += ["-i", str(sfx_wav)]
            next_xf_idx += 1
        bgm_xf_idx: int | None = None
        if bgm_wav is not None:
            bgm_xf_idx = next_xf_idx
            stitch_cmd += ["-stream_loop", "-1", "-i", str(bgm_wav)]
            next_xf_idx += 1
        has_extra_audio = sfx_xf_idx is not None or bgm_xf_idx is not None
        v_filters = []
        a_filters: list[str] = []
        v_cur = "[0:v]"
        a_cur = "[0:a]"
        offset = scene_durations[0] - xfade_dur
        for idx in range(1, len(files)):
            v_next = f"[v{idx}]" if idx < len(files) - 1 else "[vout]"
            is_last_a = idx == len(files) - 1
            a_next = ("[voice]" if has_extra_audio else "[aout]") if is_last_a else f"[a{idx}]"
            v_filters.append(
                f"{v_cur}[{idx}:v]xfade=transition={xfade_style}"
                f":duration={xfade_dur:.3f}:offset={max(0.1, offset):.3f}{v_next}"
            )
            a_filters.append(f"{a_cur}[{idx}:a]acrossfade=d={xfade_dur:.3f}:c1=tri:c2=tri{a_next}")
            v_cur, a_cur = v_next, a_next
            offset += scene_durations[idx] - xfade_dur
        if has_extra_audio:
            a_filters.append(
                _build_audio_mix_filter(
                    voice_label="voice",
                    sfx_idx=sfx_xf_idx,
                    bgm_idx=bgm_xf_idx,
                    bgm_preset=bgm_preset,
                    total_dur_s=sfx_total,
                )
            )
        stitch_cmd += [
            "-filter_complex",
            ";".join(v_filters + a_filters),
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "19",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(fps),
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            "-threads",
            "2",
            str(video),
        ]
        _run(stitch_cmd)
    else:
        listing = output_dir / "scenes.ffconcat"
        listing.write_text(
            "ffconcat version 1.0\n"
            + "".join(f"file '{str(path.resolve()).replace('\\', '/')}'\n" for path in files),
            encoding="utf-8",
        )
        if sfx_wav is not None or bgm_wav is not None:
            concat_cmd = [
                settings.ffmpeg_bin,
                "-y",
                "-loglevel",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(listing),
            ]
            next_k = 1
            sfx_k: int | None = None
            if sfx_wav is not None:
                sfx_k = next_k
                concat_cmd += ["-i", str(sfx_wav)]
                next_k += 1
            bgm_k: int | None = None
            if bgm_wav is not None:
                bgm_k = next_k
                concat_cmd += ["-stream_loop", "-1", "-i", str(bgm_wav)]
                next_k += 1
            mix_f = "[0:a]anull[voice];" + _build_audio_mix_filter(
                voice_label="voice",
                sfx_idx=sfx_k,
                bgm_idx=bgm_k,
                bgm_preset=bgm_preset,
                total_dur_s=sfx_total,
            )
            concat_cmd += [
                "-filter_complex",
                mix_f,
                "-map",
                "0:v",
                "-map",
                "[aout]",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-ar",
                "48000",
                "-movflags",
                "+faststart",
                str(video),
            ]
            _run(concat_cmd)
        else:
            _run(
                [
                    settings.ffmpeg_bin,
                    "-y",
                    "-loglevel",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(listing),
                    "-c",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(video),
                ]
            )
    probe = _probe(settings, video)
    streams = probe.get("streams", [])
    video_stream = next((item for item in streams if item.get("codec_type") == "video"), {})
    audio_stream = next((item for item in streams if item.get("codec_type") == "audio"), {})
    actual = float(probe.get("format", {}).get("duration", 0))
    technical = (
        video_stream.get("codec_name") == "h264"
        and audio_stream.get("codec_name") == "aac"
        and video_stream.get("width") == width
        and video_stream.get("height") == height
        and 5.0 <= actual <= max_dur + 0.5
    )
    required_unique = min(2, len(prepared))
    media_ok = real_media > 0 and len(unique_media) >= required_unique
    media_warnings: list[str] = []
    if real_media == 0:
        media_warnings.append("Chưa có ảnh/clip sản phẩm; không cho phát hành.")
    elif len(unique_media) < required_unique:
        media_warnings.append("Các cảnh đang lặp một tư liệu; cần ít nhất hai ảnh/clip sản phẩm.")
    manifest = {
        "video_path": str(video.resolve()),
        "duration_s": actual,
        "ratio": ratio,
        "resolution": f"{width}x{height}",
        "template": template,
        "palette": {
            "bg_color": f"#{base_bg.upper()}",
            "accent_color": f"#{base_accent.upper()}",
            "card_color": f"#{base_card.upper()}",
        },
        "transition": transition,
        "caption_style": caption_style,
        "fit_mode": "contain",
        "tts_provider": tts_provider,
        "audio_mode": "continuous" if continuous is not None else "per_scene",
        "sfx_preset": sfx_preset,
        "bgm_preset": bgm_preset,
        "template_effects": template_effects,
        "include_product_demo": include_product_demo,
        "product_demo_clips_used": sum(
            1
            for item in prepared
            if item.get("asset") is not None and item["asset"].suffix.lower() in _VIDEO_SUFFIXES
        ),
        "product_demo_clip_ids": [
            str(item["asset_id"])
            for item in prepared
            if item.get("asset") is not None
            and item["asset"].suffix.lower() in _VIDEO_SUFFIXES
            and item.get("asset_id")
        ],
        **(
            {
                "template_variation": p1_variation.to_dict(
                    layout_sequence=[item["layout_plan"].layout for item in prepared]
                )
            }
            if p1_variation is not None
            else {}
        ),
        "render_seconds": round(time.monotonic() - started, 3),
        "scenes": [
            {
                "scene_id": item["id"],
                "duration_s": round(
                    item["seg_end"] - item["seg_start"]
                    if continuous is not None
                    else item["duration"],
                    3,
                ),
                **(
                    {
                        "start_s": round(item["seg_start"], 3),
                        "end_s": round(item["seg_end"], 3),
                    }
                    if continuous is not None
                    else {}
                ),
                "asset_id": item["asset_id"],
                "motion": item["motion"],
                "layout": item["layout_plan"].layout,
                "surface": item["layout_plan"].surface,
                "graphics": item["graphics"],
                "has_product_media": item["asset"] is not None,
            }
            for item in prepared
        ],
        "qa": {
            "technical_passed": technical,
            "product_media_present": media_ok,
            "include_product_demo": include_product_demo,
            "product_demo_clips_used": sum(
                1
                for item in prepared
                if item.get("asset") is not None and item["asset"].suffix.lower() in _VIDEO_SUFFIXES
            ),
            "passed": technical and media_ok,
            "warnings": media_warnings,
        },
        "probe": probe,
    }
    (output_dir / "result_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if p1_variation is not None:
        record_local_p1_history(
            p1_history_key,
            manifest["template_variation"],
            template=template,
            store_dir=output_dir.parent,
        )
    return RenderResult(video=video, manifest=manifest)
