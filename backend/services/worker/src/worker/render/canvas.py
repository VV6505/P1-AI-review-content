"""Dựng các lớp đồ họa Offset Shadow (RGBA) bằng Pillow để FFmpeg tạo animation 30fps."""

from __future__ import annotations

import random
import re
from contextvars import ContextVar, Token
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from PIL import Image, ImageDraw, ImageFont

from worker.language_utils import is_text_wrong_language, normalize_language
from worker.render.design import contrast_text_for, normalize_hex, relative_luminance
from worker.render.layouts import SceneLayoutPlan, contrast_ratio_hex

_ACTIVE_RENDER_LANG: ContextVar[str] = ContextVar("_ACTIVE_RENDER_LANG", default="vi")
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097f]")

FONT_BOLD_CANDIDATES = (
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\tahomabd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
FONT_REG_CANDIDATES = (
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\tahoma.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)
FONT_CJK_BOLD_CANDIDATES: tuple[tuple[str, int], ...] = (
    (r"C:\Windows\Fonts\msyhbd.ttc", 0),
    (r"C:\Windows\Fonts\msyh.ttc", 0),
    (r"C:\Windows\Fonts\simsunb.ttf", 0),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc", 0),
)
FONT_CJK_REG_CANDIDATES: tuple[tuple[str, int], ...] = (
    (r"C:\Windows\Fonts\msyh.ttc", 0),
    (r"C:\Windows\Fonts\simsun.ttc", 0),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc", 0),
)
FONT_HI_BOLD_CANDIDATES: tuple[tuple[str, int], ...] = (
    (r"C:\Windows\Fonts\Nirmala.ttc", 1),
    (r"C:\Windows\Fonts\Nirmala.ttc", 0),
    ("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf", 0),
)
FONT_HI_REG_CANDIDATES: tuple[tuple[str, int], ...] = (
    (r"C:\Windows\Fonts\Nirmala.ttc", 0),
    ("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf", 0),
)

_CANVAS_LABELS: dict[str, dict[str, str]] = {
    "vi": {
        "highlight": "ĐIỂM NỔI BẬT",
        "try": "TRẢI NGHIỆM",
        "try_now": "TRẢI NGHIỆM NGAY",
        "explore": "Khám phá",
        "starter": "GÓI BẮT ĐẦU",
        "pro": "NÂNG CẤP PRO",
        "metric": "SỐ LIỆU THẬT",
        "demo": "THAO TÁC",
        "demo_live": "DEMO THỰC TẾ",
        "feature": "TÍNH NĂNG",
        "pricing": "BẢNG GIÁ",
        "intro": "MỞ ĐẦU",
        "problem": "VẤN ĐỀ",
        "result": "HIỆU QUẢ",
        "proof": "BẰNG CHỨNG",
        "news_badge": "TIN NHANH",
        "schedule": "LỊCH",
        "security": "AN TOÀN",
        "search": "TÌM KIẾM",
        "speed": "NHANH",
        "results": "KẾT QUẢ",
        "users": "NGƯỜI DÙNG",
        "guide": "HƯỚNG DẪN",
        "audio": "NGHE THỬ",
        "compare": "SO SÁNH",
        "top3": "TOP 3",
        "demo_short": "DEMO",
        "before": "TRƯỚC ĐÂY",
        "with_product": "VỚI SẢN PHẨM",
        "highlight_01": "ĐIỂM NỔI BẬT 01",
        "highlight_02": "ĐIỂM NỔI BẬT 02",
        "web_experience": "Tối ưu trải nghiệm trực tiếp trên web",
    },
    "en": {
        "highlight": "HIGHLIGHT",
        "try": "TRY NOW",
        "try_now": "TRY IT NOW",
        "explore": "Explore",
        "starter": "STARTER",
        "pro": "PRO PLAN",
        "metric": "KEY METRIC",
        "demo": "LIVE DEMO",
        "demo_live": "LIVE DEMO",
        "feature": "FEATURE",
        "pricing": "PRICING",
        "intro": "OVERVIEW",
        "problem": "CHALLENGE",
        "result": "IMPACT",
        "proof": "PROOF",
        "news_badge": "BREAKING",
        "schedule": "SCHEDULE",
        "security": "SECURITY",
        "search": "SEARCH",
        "speed": "FAST",
        "results": "RESULTS",
        "users": "TEAMS",
        "guide": "GUIDE",
        "audio": "AUDIO",
        "compare": "COMPARE",
        "top3": "TOP 3",
        "demo_short": "DEMO",
        "before": "BEFORE",
        "with_product": "WITH PRODUCT",
        "highlight_01": "HIGHLIGHT 01",
        "highlight_02": "HIGHLIGHT 02",
        "web_experience": "Streamlined workflow directly on the web",
    },
    "zh": {
        "highlight": "核心亮点",
        "try": "立即体验",
        "try_now": "立即体验",
        "explore": "立即体验",
        "starter": "入门版",
        "pro": "专业版",
        "metric": "核心数据",
        "demo": "实操演示",
        "demo_live": "实操演示",
        "feature": "核心功能",
        "pricing": "价格方案",
        "intro": "概览",
        "problem": "痛点",
        "result": "成效",
        "proof": "实测",
        "news_badge": "快讯",
        "schedule": "日程",
        "security": "安全",
        "search": "搜索",
        "speed": "高效",
        "results": "数据结果",
        "users": "用户",
        "guide": "指南",
        "audio": "语音",
        "compare": "对比",
        "top3": "前三亮点",
        "demo_short": "演示",
        "before": "之前",
        "with_product": "使用后",
        "highlight_01": "亮点 01",
        "highlight_02": "亮点 02",
        "web_experience": "在网页端顺畅完成全流程体验",
    },
    "hi": {
        "highlight": "मुख्य विशेषता",
        "try": "अभी आज़माएं",
        "try_now": "अभी आज़माएं",
        "explore": "जानें",
        "starter": "स्टार्टर",
        "pro": "प्रो प्लान",
        "metric": "मुख्य आंकड़ा",
        "demo": "लाइव डेमो",
        "demo_live": "लाइव डेमो",
        "feature": "मुख्य फीचर",
        "pricing": "कीमत",
        "intro": "परिचय",
        "problem": "समस्या",
        "result": "परिणाम",
        "proof": "प्रमाण",
        "news_badge": "ब्रेकिंग",
        "schedule": "शेड्यूल",
        "security": "सुरक्षा",
        "search": "खोज",
        "speed": "तेज़",
        "results": "परिणाम",
        "users": "यूज़र्स",
        "guide": "गाइड",
        "audio": "ऑडियो",
        "compare": "तुलना",
        "top3": "टॉप 3",
        "demo_short": "डेमो",
        "before": "पहले",
        "with_product": "प्रोडक्ट के साथ",
        "highlight_01": "मुख्य बिंदु 01",
        "highlight_02": "मुख्य बिंदु 02",
        "web_experience": "सीधे वेब पर सहज अनुभव",
    },
    "es": {
        "highlight": "DESTACADO",
        "try": "PRUÉBALO",
        "try_now": "PRUÉBALO AHORA",
        "explore": "Explora",
        "starter": "INICIAL",
        "pro": "PLAN PRO",
        "metric": "DATO CLAVE",
        "demo": "DEMO EN VIVO",
        "demo_live": "DEMO EN VIVO",
        "feature": "FUNCIÓN",
        "pricing": "PRECIOS",
        "intro": "RESUMEN",
        "problem": "DESAFÍO",
        "result": "IMPACTO",
        "proof": "PRUEBA",
        "news_badge": "ÚLTIMA HORA",
        "schedule": "AGENDA",
        "security": "SEGURIDAD",
        "search": "BÚSQUEDA",
        "speed": "RÁPIDO",
        "results": "RESULTADOS",
        "users": "USUARIOS",
        "guide": "GUÍA",
        "audio": "AUDIO",
        "compare": "COMPARAR",
        "top3": "TOP 3",
        "demo_short": "DEMO",
        "before": "ANTES",
        "with_product": "CON EL PRODUCTO",
        "highlight_01": "DESTACADO 01",
        "highlight_02": "DESTACADO 02",
        "web_experience": "Experiencia fluida directamente en la web",
    },
}


def set_render_font_language(lang: str | None) -> Token[str]:
    return _ACTIVE_RENDER_LANG.set(normalize_language(lang, default="vi"))


def reset_render_font_language(token: Token[str]) -> None:
    _ACTIVE_RENDER_LANG.reset(token)


def ui_label(key: str, lang: str | None = None) -> str:
    """Trả về nhãn UI bản địa hóa theo 5 ngôn ngữ (mặc định theo context render hiện tại)."""
    active = normalize_language(lang, default="vi") if lang else _ACTIVE_RENDER_LANG.get()
    labels = _CANVAS_LABELS.get(active, _CANVAS_LABELS["vi"])
    return labels.get(key) or _CANVAS_LABELS["vi"].get(key, key)


def _ui_label(key: str) -> str:
    return ui_label(key)


def format_cta_button(product_name: str, *, max_len: int = 20, lang: str | None = None) -> str:
    """Định dạng nhãn nút CTA theo ngôn ngữ (dùng `>` cho tiếng Hindi để tránh thiếu glyph `→`)."""
    active = normalize_language(lang, default="vi") if lang else _ACTIVE_RENDER_LANG.get()
    clean_name = str(product_name or "").strip()[:max_len]
    verb = ui_label("explore", active)
    if active == "hi":
        return f"{clean_name} {verb} >".strip()
    if active == "zh":
        return f"{verb} {clean_name} →".strip()
    return f"{verb} {clean_name}  →".strip()


@dataclass(frozen=True)
class CanvasLayers:
    bg_path: Path
    title_path: Path | None
    browser_path: Path | None
    info_path: Path | None
    cta_btn_path: Path | None
    progress_path: Path | None
    progress_box: tuple[int, int, int, int] | None  # (x, y, w, h)
    media_box: tuple[int, int, int, int] | None  # (x, y, w, h)
    card_box: tuple[int, int, int, int] | None  # (x, y, w, h)
    border_px: int
    badge_path: Path | None = None
    shadow_path: Path | None = None
    shadow_offset: tuple[int, int] = (0, 0)


def _load_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    lang = _ACTIVE_RENDER_LANG.get()
    if lang == "zh":
        for candidate, idx in FONT_CJK_BOLD_CANDIDATES if bold else FONT_CJK_REG_CANDIDATES:
            if Path(candidate).is_file():
                try:
                    return ImageFont.truetype(candidate, size=max(10, size), index=idx)
                except OSError:
                    continue
    elif lang == "hi":
        for candidate, idx in FONT_HI_BOLD_CANDIDATES if bold else FONT_HI_REG_CANDIDATES:
            if Path(candidate).is_file():
                try:
                    return ImageFont.truetype(candidate, size=max(10, size), index=idx)
                except OSError:
                    continue
    candidates = FONT_BOLD_CANDIDATES if bold else FONT_REG_CANDIDATES
    for candidate in candidates:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=max(10, size))
            except OSError:
                continue
    return ImageFont.load_default()


def _hex_rgb(hex_color: str, fallback: str = "#111827") -> tuple[int, int, int]:
    clean = normalize_hex(hex_color, fallback)[1:]
    return (int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16))


def _rgba(rgb: tuple[int, int, int], alpha: int = 255) -> tuple[int, int, int, int]:
    return (rgb[0], rgb[1], rgb[2], alpha)


def _mix(c1: tuple[int, int, int], c2: tuple[int, int, int], weight: float) -> tuple[int, int, int]:
    return (
        round(c1[0] * (1 - weight) + c2[0] * weight),
        round(c1[1] * (1 - weight) + c2[1] * weight),
        round(c1[2] * (1 - weight) + c2[2] * weight),
    )


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
    max_lines: int,
) -> list[str]:
    clean = text.strip()
    if not clean:
        return []
    if _CJK_RE.search(clean):
        # Tách token CJK theo từng ký tự và giữ nguyên cụm Latin/số để xuống dòng đẹp không tràn.
        tokens = re.findall(
            r"[\u3400-\u4dbf\u4e00-\u9fff]|[^\s\u3400-\u4dbf\u4e00-\u9fff]+|\s+", clean
        )
        lines: list[str] = []
        current = ""
        consumed = 0
        for idx, tok in enumerate(tokens):
            if not current and tok.isspace():
                consumed = idx + 1
                continue
            candidate = f"{current}{tok}"
            if draw.textlength(candidate.strip(), font=font) <= max_width or not current:
                current = candidate
                consumed = idx + 1
            else:
                lines.append(current.strip())
                if len(lines) >= max_lines - 1:
                    current = ""
                    break
                current = "" if tok.isspace() else tok
                consumed = idx + 1
        tail = (current + "".join(tokens[consumed:])).strip()
        if tail:
            while draw.textlength(tail, font=font) > max_width and len(tail) > 2:
                tail = tail[:-2].rstrip() + "…"
            lines.append(tail)
        return lines[:max_lines]

    words = clean.split()
    if not words:
        return []
    lines = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if draw.textlength(candidate, font=font) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
            if len(lines) >= max_lines - 1:
                break
    remaining_idx = sum(len(line.split()) for line in lines)
    tail = " ".join(words[remaining_idx:])
    if tail:
        while draw.textlength(tail, font=font) > max_width and len(tail) > 4:
            tail = tail[:-2].rstrip() + "…"
        lines.append(tail)
    return lines[:max_lines]


def _draw_offset_box(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    *,
    fill: tuple[int, int, int],
    border: tuple[int, int, int],
    shadow: tuple[int, int, int],
    border_w: int,
    shadow_dx: int,
    shadow_dy: int,
    radius: int = 0,
    shadow_draw: ImageDraw.ImageDraw | None = None,
) -> None:
    x, y, w, h = box
    s_box = (x + shadow_dx, y + shadow_dy, x + w + shadow_dx, y + h + shadow_dy)
    m_box = (x, y, x + w, y + h)
    target_shadow = shadow_draw if shadow_draw is not None else draw
    if radius > 0:
        if shadow_dx or shadow_dy:
            target_shadow.rounded_rectangle(s_box, radius=radius, fill=_rgba(shadow))
        draw.rounded_rectangle(
            m_box, radius=radius, fill=_rgba(fill), outline=_rgba(border), width=border_w
        )
    else:
        if shadow_dx or shadow_dy:
            target_shadow.rectangle(s_box, fill=_rgba(shadow))
        draw.rectangle(m_box, fill=_rgba(fill), outline=_rgba(border), width=border_w)


@lru_cache(maxsize=4)
def _paper_grain_tile(is_light: bool) -> Image.Image:
    """Tạo tile hạt giấy + halftone nhẹ ~5.5% opacity (vẽ 1 lần, tái sử dụng qua cache)."""
    size = 128
    tile = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = tile.load()
    if px is not None:
        rng = random.Random(20261123 if is_light else 20261124)
        base_col = (18, 22, 32) if is_light else (245, 248, 255)
        for y in range(size):
            for x in range(size):
                roll = rng.random()
                if roll < 0.22:
                    alpha = rng.randint(8, 16)
                    px[x, y] = (*base_col, alpha)
                elif roll > 0.94:
                    alt = (255, 255, 255) if is_light else (8, 10, 16)
                    px[x, y] = (*alt, 12)
    return tile


def _apply_paper_grain(img: Image.Image, *, is_light: bool) -> None:
    tile = _paper_grain_tile(is_light)
    w, h = img.size
    tw, th = tile.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for y in range(0, h, th):
        for x in range(0, w, tw):
            overlay.paste(tile, (x, y))
    base_rgba = img.convert("RGBA")
    composed = Image.alpha_composite(base_rgba, overlay)
    img.paste(composed.convert(img.mode))


def _paste_tilted_badge(
    canvas: Image.Image,
    *,
    box: tuple[int, int, int, int],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int],
    border: tuple[int, int, int],
    shadow: tuple[int, int, int],
    fg: tuple[int, int, int],
    border_w: int,
    shadow_dx: int,
    shadow_dy: int,
    radius: int,
    angle_deg: float,
) -> None:
    """Vẽ nhãn góc Neo-brutalist nghiêng ±3° để bật Pop nổi khối khi mở cảnh."""
    bx, by, bw, bh = box
    pad = max(12, shadow_dx + shadow_dy + 8)
    patch = Image.new("RGBA", (bw + pad * 2, bh + pad * 2), (0, 0, 0, 0))
    pd = ImageDraw.Draw(patch)
    _draw_offset_box(
        pd,
        (pad, pad, bw, bh),
        fill=fill,
        border=border,
        shadow=shadow,
        border_w=border_w,
        shadow_dx=shadow_dx,
        shadow_dy=shadow_dy,
        radius=radius,
    )
    pd.text((pad + bw // 2, pad + bh // 2), text, font=font, fill=_rgba(fg), anchor="mm")
    if abs(angle_deg) > 0.1:
        patch = patch.rotate(angle_deg, resample=Image.Resampling.BICUBIC, expand=True)
    cx = bx + bw // 2
    cy = by + bh // 2
    canvas.alpha_composite(patch, (cx - patch.width // 2, cy - patch.height // 2))


def _domain_label(url: str, fallback: str) -> str:
    if url:
        host = urlparse(url).netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        if host:
            return host[:28]
    return (fallback or "reviewlab").strip()[:28]


def _extract_highlights(
    scene: dict[str, Any], override: dict[str, Any], narration: str, headline: str
) -> list[str]:
    raw = override.get("highlights")
    points: list[str] = []
    active_lang = _ACTIVE_RENDER_LANG.get()
    if isinstance(raw, list):
        for item in raw:
            text = str(item or "").strip()
            if text and not is_text_wrong_language(text, active_lang):
                points.append(text[:68])
    if not points:
        claims = scene.get("claims")
        if isinstance(claims, list):
            for claim in claims:
                if isinstance(claim, dict):
                    t = str(claim.get("text") or "").strip()
                    if t and not is_text_wrong_language(t, active_lang):
                        points.append(t[:74])
    if not points:
        parts = [p.strip() for p in narration.replace(";", ".").split(".") if len(p.strip()) > 8]
        for part in parts[:2]:
            if part.lower() != headline.lower():
                points.append(part[:74])
    if not points:
        points = [headline[:68]]
    return points[:2]


def _draw_background(
    img: Image.Image,
    *,
    accent_rgb: tuple[int, int, int],
    ink_rgb: tuple[int, int, int],
    is_light: bool,
    scale: float,
    template_effects: bool = True,
    bg_pattern: str = "dots-classic",
) -> None:
    w, h = img.size
    draw = ImageDraw.Draw(img, "RGBA")
    soft_accent = (*accent_rgb, 36 if is_light else 46)
    soft_ink = (*ink_rgb, 20 if is_light else 30)
    m = round(34 * scale)

    if bg_pattern == "blueprint-grid":
        step = max(36, round(64 * scale))
        grid_col = (*ink_rgb, 22 if is_light else 30)
        for x in range(step, w, step):
            draw.line((x, 0, x, h), fill=grid_col, width=1)
        for y in range(step, h, step):
            draw.line((0, y, w, y), fill=grid_col, width=1)
        # Dấu cộng kỹ thuật tại giao điểm chính + khung góc chữ L
        cross_s = max(4, round(8 * scale))
        for y in range(step * 2, h, step * 3):
            for x in range(step * 2, w, step * 3):
                draw.line((x - cross_s, y, x + cross_s, y), fill=(*accent_rgb, 115), width=2)
                draw.line((x, y - cross_s, x, y + cross_s), fill=(*accent_rgb, 115), width=2)
        draw.rectangle(
            (round(18 * scale), round(18 * scale), w - round(18 * scale), h - round(18 * scale)),
            outline=(*accent_rgb, 95),
            width=max(2, round(3 * scale)),
        )
    elif bg_pattern == "diagonal-stripes":
        step = max(28, round(44 * scale))
        stripe_col = (*ink_rgb, 16 if is_light else 24)
        for offset in range(-h, w + h, step):
            draw.line((offset, 0, offset - h, h), fill=stripe_col, width=max(1, round(2 * scale)))
        # Dải màu nhấn chéo 2 góc đối diện
        draw.polygon(
            [(0, 0), (round(220 * scale), 0), (0, round(220 * scale))],
            fill=soft_accent,
        )
        draw.polygon(
            [(w, h), (w - round(220 * scale), h), (w, h - round(220 * scale))],
            fill=soft_accent,
        )
        draw.rectangle(
            (round(22 * scale), round(22 * scale), w - round(22 * scale), h - round(22 * scale)),
            outline=soft_ink,
            width=max(2, round(2.5 * scale)),
        )
    elif bg_pattern == "clean-framed":
        # Nền tinh gọn kiểu tạp chí + khung viền đôi editorial + vòng tròn mềm 2 góc
        r_big = round(170 * scale)
        draw.ellipse((w - r_big, -r_big // 2, w + r_big // 2, r_big), fill=soft_accent)
        draw.ellipse((-r_big // 2, h - r_big, r_big, h + r_big // 2), fill=soft_accent)
        outer = round(18 * scale)
        inner = round(30 * scale)
        draw.rectangle(
            (outer, outer, w - outer, h - outer), outline=soft_ink, width=max(2, round(3 * scale))
        )
        draw.rectangle((inner, inner, w - inner, h - inner), outline=(*accent_rgb, 70), width=1)
    else:
        step = max(24, round(40 * scale))
        dot_r = max(1, round(2.1 * scale))
        dot_color = (*ink_rgb, 34 if is_light else 42)
        for y in range(step // 2, h, step):
            for x in range(step // 2, w, step):
                draw.ellipse((x - dot_r, y - dot_r, x + dot_r, y + dot_r), fill=dot_color)

        draw.rounded_rectangle(
            (w - round(260 * scale), -round(40 * scale), w + round(60 * scale), round(220 * scale)),
            radius=round(28 * scale),
            fill=soft_accent,
        )
        draw.rounded_rectangle(
            (-round(70 * scale), h - round(270 * scale), round(220 * scale), h + round(50 * scale)),
            radius=round(28 * scale),
            fill=soft_accent,
        )
        plus_s = round(14 * scale)
        plus_w = max(2, round(3.5 * scale))
        for px, py in (
            (w - m - round(36 * scale), h - m - round(44 * scale)),
            (m + round(24 * scale), h - round(310 * scale)),
        ):
            draw.line((px - plus_s, py, px + plus_s, py), fill=(*accent_rgb, 150), width=plus_w)
            draw.line((px, py - plus_s, px, py + plus_s), fill=(*accent_rgb, 150), width=plus_w)

        frame_m = round(20 * scale)
        draw.rectangle(
            (frame_m, frame_m, w - frame_m, h - frame_m),
            outline=soft_ink,
            width=max(2, round(2.5 * scale)),
        )
    if template_effects:
        _apply_paper_grain(img, is_light=is_light)


def build_offset_shadow_layers(
    *,
    output_dir: Path,
    scene_id: str,
    width: int,
    height: int,
    scene: dict[str, Any],
    override: dict[str, Any],
    headline: str,
    badge: str,
    narration: str,
    scene_index: int,
    scene_total: int,
    product_name: str,
    website_url: str,
    bg_hex: str,
    accent_hex: str,
    card_hex: str,
    media_size: tuple[int, int] | None,
    is_video_media: bool,
    template_effects: bool = True,
    layout_plan: SceneLayoutPlan | None = None,
) -> CanvasLayers:
    """Sinh các lớp RGBA tách rời với 6 biến thể bố cục cảnh (Multi-Layout) cho Offset Shadow."""
    sample_text = f"{headline} {badge} {narration}"
    auto_lang_token: Token[str] | None = None
    if _CJK_RE.search(sample_text) and _ACTIVE_RENDER_LANG.get() != "zh":
        auto_lang_token = set_render_font_language("zh")
    elif _DEVANAGARI_RE.search(sample_text) and _ACTIVE_RENDER_LANG.get() != "hi":
        auto_lang_token = set_render_font_language("hi")
    try:
        return _build_offset_shadow_layers_impl(
            output_dir=output_dir,
            scene_id=scene_id,
            width=width,
            height=height,
            scene=scene,
            override=override,
            headline=headline,
            badge=badge,
            narration=narration,
            scene_index=scene_index,
            scene_total=scene_total,
            product_name=product_name,
            website_url=website_url,
            bg_hex=bg_hex,
            accent_hex=accent_hex,
            card_hex=card_hex,
            media_size=media_size,
            is_video_media=is_video_media,
            template_effects=template_effects,
            layout_plan=layout_plan,
        )
    finally:
        if auto_lang_token is not None:
            reset_render_font_language(auto_lang_token)


def _build_offset_shadow_layers_impl(
    *,
    output_dir: Path,
    scene_id: str,
    width: int,
    height: int,
    scene: dict[str, Any],
    override: dict[str, Any],
    headline: str,
    badge: str,
    narration: str,
    scene_index: int,
    scene_total: int,
    product_name: str,
    website_url: str,
    bg_hex: str,
    accent_hex: str,
    card_hex: str,
    media_size: tuple[int, int] | None,
    is_video_media: bool,
    template_effects: bool = True,
    layout_plan: SceneLayoutPlan | None = None,
) -> CanvasLayers:
    output_dir.mkdir(parents=True, exist_ok=True)
    is_portrait = height > width
    scale = (width / 1080.0) if is_portrait else (height / 1080.0)
    tilt_sign = layout_plan.badge_tilt_sign if layout_plan is not None else 1
    badge_tilt = (-3.0 if scene_index % 2 == 1 else 3.0) * tilt_sign
    layout = layout_plan.layout if layout_plan is not None else "hero-hook"
    bg_pattern = layout_plan.bg_pattern if layout_plan is not None else "dots-classic"
    card_style = layout_plan.card_style if layout_plan is not None else "balanced"
    shadow_dir = layout_plan.shadow_dir if layout_plan is not None else "br"

    bg_rgb = _hex_rgb(bg_hex, "#FAF3EC")
    accent_rgb = _hex_rgb(accent_hex, "#E44332")
    card_rgb = _hex_rgb(card_hex, "#FFFFFF")
    is_light_bg = relative_luminance(f"#{bg_hex}") > 0.42
    is_light_card = relative_luminance(f"#{card_hex}") > 0.42
    ink_rgb = (17, 24, 39) if is_light_bg else (248, 250, 252)
    border_rgb = (17, 24, 39) if is_light_bg else (241, 245, 249)
    shadow_rgb = (17, 24, 39) if is_light_bg else (5, 7, 13)
    card_ink = (17, 24, 39) if is_light_card else (248, 250, 252)
    card_muted = _mix(card_ink, card_rgb, 0.35)

    card_matches_accent = contrast_ratio_hex(f"#{card_hex}", f"#{accent_hex}") < 2.2
    card_accent_rgb = card_ink if card_matches_accent else accent_rgb
    badge_bg_hex = accent_hex if relative_luminance(f"#{accent_hex}") < 0.65 else "111827"
    badge_bg_rgb = card_ink if card_matches_accent else _hex_rgb(badge_bg_hex)
    badge_fg_rgb = (
        card_rgb if card_matches_accent else _hex_rgb(contrast_text_for(f"#{badge_bg_hex}"))
    )

    border_px = max(
        3, round((6 if card_style == "sharp" else 4 if card_style == "soft" else 5) * scale)
    )
    card_border_px = max(
        4, round((7 if card_style == "sharp" else 5 if card_style == "soft" else 6) * scale)
    )
    shadow_sm = max(
        4, round((8 if card_style == "sharp" else 5 if card_style == "soft" else 7) * scale)
    )
    shadow_md = max(
        7, round((14 if card_style == "sharp" else 9 if card_style == "soft" else 12) * scale)
    )
    shadow_lg = max(
        10, round((18 if card_style == "sharp" else 12 if card_style == "soft" else 16) * scale)
    )
    del shadow_dir

    domain = _domain_label(website_url, product_name)
    highlights = _extract_highlights(scene, override, narration, headline)

    # Layer 1: Background + Top Bar + Progress Track
    bg_img = Image.new("RGB", (width, height), bg_rgb)
    _draw_background(
        bg_img,
        accent_rgb=accent_rgb,
        ink_rgb=ink_rgb,
        is_light=is_light_bg,
        scale=scale,
        template_effects=template_effects,
        bg_pattern=bg_pattern,
    )
    bg_draw = ImageDraw.Draw(bg_img)

    bg_path = output_dir / f"{scene_id}_bg.png"
    title_path = output_dir / f"{scene_id}_title.png"
    browser_path = output_dir / f"{scene_id}_browser.png"
    info_path = output_dir / f"{scene_id}_info.png"
    cta_btn_path = output_dir / f"{scene_id}_ctabtn.png"
    progress_path = output_dir / f"{scene_id}_prog.png"
    badge_path = output_dir / f"{scene_id}_badge.png"
    shadow_path = output_dir / f"{scene_id}_shadow.png"

    if is_portrait:
        pad_x = round(58 * scale)
        content_w = width - pad_x * 2

        # Top Meta Bar trên nền
        top_y = round(54 * scale)
        pill_h = round(58 * scale)
        font_pill = _load_font(round(24 * scale), bold=True)
        brand_w = min(
            round(content_w * 0.62),
            int(bg_draw.textlength(f"  {domain}", font=font_pill)) + round(66 * scale),
        )
        _draw_offset_box(
            bg_draw,
            (pad_x, top_y, brand_w, pill_h),
            fill=card_rgb,
            border=border_rgb,
            shadow=shadow_rgb,
            border_w=max(2, round(3.5 * scale)),
            shadow_dx=shadow_sm,
            shadow_dy=shadow_sm,
            radius=round(10 * scale),
        )
        dot_r = round(8 * scale)
        dot_cx = pad_x + round(24 * scale)
        dot_cy = top_y + pill_h // 2
        bg_draw.ellipse(
            (dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r), fill=accent_rgb
        )
        bg_draw.text(
            (dot_cx + round(14 * scale), dot_cy), domain, font=font_pill, fill=card_ink, anchor="lm"
        )

        step_label = f"{scene_index:02d} / {scene_total:02d}"
        step_w = int(bg_draw.textlength(step_label, font=font_pill)) + round(44 * scale)
        step_x = width - pad_x - step_w
        _draw_offset_box(
            bg_draw,
            (step_x, top_y, step_w, pill_h),
            fill=badge_bg_rgb,
            border=border_rgb,
            shadow=shadow_rgb,
            border_w=max(2, round(3.5 * scale)),
            shadow_dx=shadow_sm,
            shadow_dy=shadow_sm,
            radius=round(10 * scale),
        )
        bg_draw.text(
            (step_x + step_w // 2, top_y + pill_h // 2),
            step_label,
            font=font_pill,
            fill=badge_fg_rgb,
            anchor="mm",
        )

        # Thanh tiến độ: các cảnh trước tô đầy, cảnh hiện tại để trống track cho FFmpeg chạy live
        seg_y = top_y + pill_h + round(22 * scale)
        seg_h = max(8, round(12 * scale))
        seg_gap = round(10 * scale)
        seg_w = (content_w - seg_gap * max(0, scene_total - 1)) // max(1, scene_total)
        active_seg_box: tuple[int, int, int, int] | None = None
        for i in range(scene_total):
            sx = pad_x + i * (seg_w + seg_gap)
            completed = i < scene_index - 1
            seg_fill = accent_rgb if completed else _mix(bg_rgb, ink_rgb, 0.14)
            bg_draw.rounded_rectangle(
                (sx, seg_y, sx + seg_w, seg_y + seg_h),
                radius=seg_h // 2,
                fill=seg_fill,
                outline=border_rgb if completed else None,
                width=max(1, round(2 * scale)),
            )
            if i == scene_index - 1:
                active_seg_box = (sx, seg_y, seg_w, seg_h)
        bg_img.save(bg_path, format="PNG")

        # Ảnh thanh tiến độ sống (RGBA) cho phân đoạn hiện tại
        prog_img = Image.new("RGBA", (seg_w, seg_h), (0, 0, 0, 0))
        p_draw = ImageDraw.Draw(prog_img)
        p_draw.rounded_rectangle(
            (0, 0, seg_w - 1, seg_h - 1),
            radius=seg_h // 2,
            fill=_rgba(accent_rgb),
            outline=_rgba(border_rgb),
            width=max(1, round(2 * scale)),
        )
        prog_img.save(progress_path, format="PNG")

        if media_size is None or layout == "cta-closer":
            scene_role = str(scene.get("role") or "").strip().lower()
            is_cta = (
                layout == "cta-closer"
                or scene_role == "cta"
                or (scene_total > 1 and scene_index >= scene_total)
            )
            if not is_cta:
                # Typography Highlight Card (không cần ảnh/clip) cho cảnh giữa video.
                card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
                c_draw = ImageDraw.Draw(card_img)
                card_y = round(340 * scale)
                card_h = round(920 * scale)
                _draw_offset_box(
                    c_draw,
                    (pad_x, card_y, content_w, card_h),
                    fill=card_rgb,
                    border=border_rgb,
                    shadow=shadow_rgb,
                    border_w=card_border_px,
                    shadow_dx=shadow_lg,
                    shadow_dy=shadow_lg,
                    radius=round(16 * scale),
                )
                stripe_w = round(20 * scale)
                c_draw.rectangle(
                    (
                        pad_x + card_border_px,
                        card_y + card_border_px,
                        pad_x + card_border_px + stripe_w,
                        card_y + card_h - card_border_px,
                    ),
                    fill=_rgba(card_accent_rgb),
                )
                font_badge = _load_font(round(26 * scale), bold=True)
                b_text = (badge or _ui_label("highlight")).upper()[:24]
                b_w = int(c_draw.textlength(b_text, font=font_badge)) + round(52 * scale)
                b_h = round(52 * scale)
                b_x = pad_x + card_border_px + stripe_w + round(36 * scale)
                b_y = card_y - b_h // 2
                _draw_offset_box(
                    c_draw,
                    (b_x, b_y, b_w, b_h),
                    fill=badge_bg_rgb,
                    border=border_rgb,
                    shadow=shadow_rgb,
                    border_w=border_px,
                    shadow_dx=shadow_sm,
                    shadow_dy=shadow_sm,
                    radius=round(8 * scale),
                )
                c_draw.text(
                    (b_x + b_w // 2, b_y + b_h // 2),
                    b_text,
                    font=font_badge,
                    fill=_rgba(badge_fg_rgb),
                    anchor="mm",
                )

                inner_x = pad_x + card_border_px + stripe_w + round(38 * scale)
                inner_w = content_w - card_border_px * 2 - stripe_w - round(76 * scale)
                font_hl = _load_font(round(58 * scale), bold=True)
                hl_lines = _wrap_text(c_draw, headline, font_hl, inner_w, 3)
                hl_y = card_y + round(96 * scale)
                for idx, line in enumerate(hl_lines):
                    c_draw.text(
                        (inner_x, hl_y + idx * round(72 * scale)),
                        line,
                        font=font_hl,
                        fill=_rgba(card_ink),
                        anchor="la",
                    )

                div_y = hl_y + len(hl_lines) * round(72 * scale) + round(36 * scale)
                c_draw.line(
                    (inner_x, div_y, inner_x + inner_w, div_y),
                    fill=_rgba(_mix(border_rgb, card_rgb, 0.75)),
                    width=max(2, round(3 * scale)),
                )

                pt_y = div_y + round(36 * scale)
                font_pt = _load_font(round(32 * scale), bold=True)
                box_fill = (
                    _mix(card_rgb, accent_rgb, 0.08)
                    if is_light_card
                    else _mix(card_rgb, accent_rgb, 0.16)
                )
                check_sz = round(40 * scale)
                for pt in highlights[:2]:
                    pt_lines = _wrap_text(c_draw, pt, font_pt, inner_w - round(112 * scale), 2)
                    box_h = max(
                        round(92 * scale), len(pt_lines) * round(44 * scale) + round(38 * scale)
                    )
                    if pt_y + box_h > card_y + card_h - round(84 * scale):
                        break
                    _draw_offset_box(
                        c_draw,
                        (inner_x, pt_y, inner_w, box_h),
                        fill=box_fill,
                        border=border_rgb,
                        shadow=shadow_rgb,
                        border_w=max(2, round(3.5 * scale)),
                        shadow_dx=shadow_sm,
                        shadow_dy=shadow_sm,
                        radius=round(10 * scale),
                    )
                    cx = inner_x + round(24 * scale)
                    cy = pt_y + (box_h - check_sz) // 2
                    c_draw.rounded_rectangle(
                        (cx, cy, cx + check_sz, cy + check_sz),
                        radius=round(8 * scale),
                        fill=_rgba(badge_bg_rgb),
                        outline=_rgba(border_rgb),
                        width=max(2, round(2.5 * scale)),
                    )
                    c_draw.line(
                        [
                            (cx + round(check_sz * 0.24), cy + round(check_sz * 0.52)),
                            (cx + round(check_sz * 0.44), cy + round(check_sz * 0.72)),
                            (cx + round(check_sz * 0.78), cy + round(check_sz * 0.30)),
                        ],
                        fill=_rgba(badge_fg_rgb),
                        width=max(3, round(4.4 * scale)),
                        joint="curve",
                    )
                    ty = pt_y + (box_h - len(pt_lines) * round(42 * scale)) // 2
                    for li, pl in enumerate(pt_lines):
                        c_draw.text(
                            (cx + check_sz + round(20 * scale), ty + li * round(42 * scale)),
                            pl,
                            font=font_pt,
                            fill=_rgba(card_ink),
                            anchor="la",
                        )
                    pt_y += box_h + round(24 * scale)

                font_dom = _load_font(round(23 * scale), bold=True)
                c_draw.text(
                    (inner_x, card_y + card_h - round(44 * scale)),
                    f"◆  {domain}",
                    font=font_dom,
                    fill=_rgba(card_muted),
                    anchor="lm",
                )
                card_img.save(info_path, format="PNG")
                return CanvasLayers(
                    bg_path=bg_path,
                    title_path=None,
                    browser_path=None,
                    info_path=info_path,
                    cta_btn_path=None,
                    progress_path=progress_path,
                    progress_box=active_seg_box,
                    media_box=None,
                    card_box=None,
                    border_px=card_border_px,
                )

            # CTA Scene: tách Thẻ CTA (info_path) và Nút hành động (cta_btn_path) để bật nhịp
            cta_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            c_draw = ImageDraw.Draw(cta_img)
            cta_y = round(430 * scale)
            cta_h = round(760 * scale)
            _draw_offset_box(
                c_draw,
                (pad_x, cta_y, content_w, cta_h),
                fill=card_rgb,
                border=border_rgb,
                shadow=shadow_rgb,
                border_w=card_border_px,
                shadow_dx=shadow_lg,
                shadow_dy=shadow_lg,
                radius=round(16 * scale),
            )
            ribbon_h = round(24 * scale)
            c_draw.rectangle(
                (
                    pad_x + card_border_px,
                    cta_y + card_border_px,
                    pad_x + content_w - card_border_px,
                    cta_y + card_border_px + ribbon_h,
                ),
                fill=_rgba(accent_rgb),
            )
            font_badge = _load_font(round(28 * scale), bold=True)
            b_text = (badge or _ui_label("try")).upper()
            b_w = int(c_draw.textlength(b_text, font=font_badge)) + round(52 * scale)
            b_h = round(54 * scale)
            b_x = (width - b_w) // 2
            b_y = cta_y - b_h // 2
            _draw_offset_box(
                c_draw,
                (b_x, b_y, b_w, b_h),
                fill=badge_bg_rgb,
                border=border_rgb,
                shadow=shadow_rgb,
                border_w=border_px,
                shadow_dx=shadow_sm,
                shadow_dy=shadow_sm,
                radius=round(8 * scale),
            )
            c_draw.text(
                (b_x + b_w // 2, b_y + b_h // 2),
                b_text,
                font=font_badge,
                fill=_rgba(badge_fg_rgb),
                anchor="mm",
            )

            font_cta = _load_font(round(56 * scale), bold=True)
            cta_lines = _wrap_text(c_draw, headline, font_cta, content_w - round(96 * scale), 3)
            line_h = round(72 * scale)
            text_top = cta_y + round(140 * scale)
            for idx, line in enumerate(cta_lines):
                c_draw.text(
                    (width // 2, text_top + idx * line_h),
                    line,
                    font=font_cta,
                    fill=_rgba(card_ink),
                    anchor="ma",
                )

            font_sub = _load_font(round(30 * scale), bold=False)
            sub_lines = _wrap_text(
                c_draw, highlights[0], font_sub, content_w - round(110 * scale), 2
            )
            sub_y = text_top + len(cta_lines) * line_h + round(26 * scale)
            for idx, line in enumerate(sub_lines):
                c_draw.text(
                    (width // 2, sub_y + idx * round(42 * scale)),
                    line,
                    font=font_sub,
                    fill=_rgba(card_muted),
                    anchor="ma",
                )
            cta_img.save(info_path, format="PNG")

            btn_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            b_draw = ImageDraw.Draw(btn_img)
            btn_font = _load_font(round(32 * scale), bold=True)
            btn_text = format_cta_button(product_name, max_len=18)
            btn_w = min(
                content_w - round(100 * scale),
                int(b_draw.textlength(btn_text, font=btn_font)) + round(84 * scale),
            )
            btn_h = round(84 * scale)
            btn_x = (width - btn_w) // 2
            btn_y = cta_y + cta_h - round(170 * scale)
            _draw_offset_box(
                b_draw,
                (btn_x, btn_y, btn_w, btn_h),
                fill=badge_bg_rgb,
                border=border_rgb,
                shadow=shadow_rgb,
                border_w=border_px,
                shadow_dx=shadow_sm,
                shadow_dy=shadow_sm,
                radius=round(12 * scale),
            )
            b_draw.text(
                (btn_x + btn_w // 2, btn_y + btn_h // 2),
                btn_text,
                font=btn_font,
                fill=_rgba(badge_fg_rgb),
                anchor="mm",
            )
            font_dom = _load_font(round(24 * scale), bold=True)
            b_draw.text(
                (width // 2, cta_y + cta_h - round(46 * scale)),
                domain,
                font=font_dom,
                fill=_rgba(card_muted),
                anchor="mm",
            )
            btn_img.save(cta_btn_path, format="PNG")

            return CanvasLayers(
                bg_path=bg_path,
                title_path=None,
                browser_path=None,
                info_path=info_path,
                cta_btn_path=cta_btn_path,
                progress_path=progress_path,
                progress_box=active_seg_box,
                media_box=None,
                card_box=None,
                border_px=card_border_px,
            )

        def _emit_badge(
            target_draw: ImageDraw.ImageDraw,
            b_x: int,
            b_y: int,
            b_text_raw: str,
            f_sz: int,
        ) -> tuple[Path | None, int, int]:
            font_b = _load_font(f_sz, bold=True)
            txt = (b_text_raw or _ui_label("highlight")).upper()[:24]
            bw = int(target_draw.textlength(txt, font=font_b)) + round(44 * scale)
            bh = round(48 * scale)
            if template_effects:
                b_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
                _paste_tilted_badge(
                    b_img,
                    box=(b_x, b_y, bw, bh),
                    text=txt,
                    font=font_b,
                    fill=badge_bg_rgb,
                    border=border_rgb,
                    shadow=shadow_rgb,
                    fg=badge_fg_rgb,
                    border_w=max(2, round(3.5 * scale)),
                    shadow_dx=max(3, round(5 * scale)),
                    shadow_dy=max(3, round(5 * scale)),
                    radius=round(8 * scale),
                    angle_deg=badge_tilt,
                )
                b_img.save(badge_path, format="PNG")
                return badge_path, bw, bh
            _draw_offset_box(
                target_draw,
                (b_x, b_y, bw, bh),
                fill=badge_bg_rgb,
                border=border_rgb,
                shadow=shadow_rgb,
                border_w=max(2, round(3.5 * scale)),
                shadow_dx=max(3, round(5 * scale)),
                shadow_dy=max(3, round(5 * scale)),
                radius=round(8 * scale),
            )
            target_draw.text(
                (b_x + bw // 2, b_y + bh // 2),
                txt,
                font=font_b,
                fill=_rgba(badge_fg_rgb),
                anchor="mm",
            )
            return None, bw, bh

        def _render_browser_card(
            zone_top: int,
            zone_h: int,
            max_w: int,
            max_h: int,
            *,
            bar_h_px: int | None = None,
        ) -> tuple[Path | None, tuple[int, int, int, int], tuple[int, int, int, int]]:
            b_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            bd = ImageDraw.Draw(b_img)
            src_w, src_h = media_size
            bh = bar_h_px if bar_h_px is not None else round(54 * scale)
            f_scale = min(max_w / max(1, src_w), max_h / max(1, src_h))
            fw = max(2, int(round(src_w * f_scale)) // 2 * 2)
            fh = max(2, int(round(src_h * f_scale)) // 2 * 2)
            cw = fw + card_border_px * 2
            ch = bh + fh + card_border_px * 2
            cx_card = (width - cw) // 2
            cy_card = zone_top + max(0, (zone_h - ch) // 2)

            sh_saved: Path | None = None
            if template_effects:
                sh_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
                sh_d = ImageDraw.Draw(sh_img)
                _draw_offset_box(
                    bd,
                    (cx_card, cy_card, cw, ch),
                    fill=card_rgb,
                    border=border_rgb,
                    shadow=shadow_rgb,
                    border_w=card_border_px,
                    shadow_dx=shadow_lg,
                    shadow_dy=shadow_lg,
                    radius=0,
                    shadow_draw=sh_d,
                )
                sh_img.save(shadow_path, format="PNG")
                sh_saved = shadow_path
            else:
                _draw_offset_box(
                    bd,
                    (cx_card, cy_card, cw, ch),
                    fill=card_rgb,
                    border=border_rgb,
                    shadow=shadow_rgb,
                    border_w=card_border_px,
                    shadow_dx=shadow_lg,
                    shadow_dy=shadow_lg,
                    radius=0,
                )
            b_bg = (
                _mix(card_rgb, border_rgb, 0.05)
                if is_light_card
                else _mix(card_rgb, (255, 255, 255), 0.06)
            )
            bd.rectangle(
                (
                    cx_card + card_border_px,
                    cy_card + card_border_px,
                    cx_card + cw - card_border_px,
                    cy_card + card_border_px + bh,
                ),
                fill=_rgba(b_bg),
            )
            dd = round(14 * scale)
            dy = cy_card + card_border_px + (bh - dd) // 2
            for di, dcol in enumerate(((255, 95, 86), (255, 189, 46), (39, 201, 63))):
                dx = cx_card + card_border_px + round(22 * scale) + di * (dd + round(10 * scale))
                bd.ellipse((dx, dy, dx + dd, dy + dd), fill=_rgba(dcol))
            uw = round(cw * 0.48)
            uh = round(32 * scale)
            ux = cx_card + (cw - uw) // 2
            uy = cy_card + card_border_px + (bh - uh) // 2
            bd.rounded_rectangle(
                (ux, uy, ux + uw, uy + uh),
                radius=uh // 2,
                fill=_rgba(card_rgb),
                outline=_rgba(_mix(border_rgb, card_rgb, 0.72)),
                width=max(1, round(2 * scale)),
            )
            bd.text(
                (ux + uw // 2, uy + uh // 2),
                domain,
                font=_load_font(round(19 * scale), bold=False),
                fill=_rgba(card_muted),
                anchor="mm",
            )
            t_txt = "DEMO CLIP" if is_video_media else "TRANG THẬT"
            f_tag = _load_font(round(17 * scale), bold=True)
            tw = int(bd.textlength(t_txt, font=f_tag)) + round(24 * scale)
            th = round(28 * scale)
            tx_tag = cx_card + cw - card_border_px - tw - round(16 * scale)
            ty_tag = cy_card + card_border_px + (bh - th) // 2
            bd.rounded_rectangle(
                (tx_tag, ty_tag, tx_tag + tw, ty_tag + th),
                radius=round(6 * scale),
                fill=_rgba(badge_bg_rgb),
            )
            bd.text(
                (tx_tag + tw // 2, ty_tag + th // 2),
                t_txt,
                font=f_tag,
                fill=_rgba(badge_fg_rgb),
                anchor="mm",
            )
            mx = cx_card + card_border_px
            my = cy_card + card_border_px + bh
            bd.rectangle(
                (cx_card, my - max(2, round(3 * scale)), cx_card + cw, my),
                fill=_rgba(border_rgb),
            )
            b_img.save(browser_path, format="PNG")
            return sh_saved, (mx, my, fw, fh), (cx_card, cy_card, cw, ch)

        # --- MULTI-LAYOUT DISPATCH (PORTRAIT 9:16) ---
        if layout == "hero-hook":
            # Layout 1: Tiêu đề mở đầu cỡ lớn + Khung sản phẩm rộng tâm điểm (không Info Card)
            title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            t_draw = ImageDraw.Draw(title_img)
            t_y = round(222 * scale)
            t_h = round(268 * scale)
            _draw_offset_box(
                t_draw,
                (pad_x, t_y, content_w, t_h),
                fill=card_rgb,
                border=border_rgb,
                shadow=shadow_rgb,
                border_w=border_px,
                shadow_dx=shadow_md,
                shadow_dy=shadow_md,
                radius=round(14 * scale),
            )
            stripe_w = round(20 * scale)
            t_draw.rectangle(
                (
                    pad_x + border_px,
                    t_y + border_px,
                    pad_x + border_px + stripe_w,
                    t_y + t_h - border_px,
                ),
                fill=_rgba(accent_rgb),
            )
            saved_badge_path, _, _ = _emit_badge(
                t_draw, pad_x + round(34 * scale), t_y - round(26 * scale), badge, round(24 * scale)
            )
            hl_max_w = content_w - round(84 * scale)
            font_hl = _load_font(round(56 * scale), bold=True)
            hl_lines = _wrap_text(t_draw, headline, font_hl, hl_max_w, 3)
            if len(hl_lines) >= 3:
                font_hl = _load_font(round(48 * scale), bold=True)
                hl_lines = _wrap_text(t_draw, headline, font_hl, hl_max_w, 3)
            hl_lh = round(66 * scale)
            hl_start_y = (
                t_y
                + round(24 * scale)
                + max(0, (t_h - round(36 * scale) - len(hl_lines) * hl_lh) // 2)
            )
            for idx, line in enumerate(hl_lines):
                t_draw.text(
                    (pad_x + border_px + stripe_w + round(28 * scale), hl_start_y + idx * hl_lh),
                    line,
                    font=font_hl,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
            title_img.save(title_path, format="PNG")

            wide_pad = round(34 * scale)
            saved_shadow_path, media_box_res, card_box_res = _render_browser_card(
                zone_top=round(542 * scale),
                zone_h=round(880 * scale),
                max_w=width - wide_pad * 2 - card_border_px * 2,
                max_h=round(780 * scale),
            )
            return CanvasLayers(
                bg_path=bg_path,
                title_path=title_path,
                browser_path=browser_path,
                info_path=None,
                cta_btn_path=None,
                progress_path=progress_path,
                progress_box=active_seg_box,
                media_box=media_box_res,
                card_box=card_box_res,
                border_px=card_border_px,
                badge_path=saved_badge_path,
                shadow_path=saved_shadow_path,
                shadow_offset=(shadow_lg, shadow_lg) if saved_shadow_path else (0, 0),
            )

        if layout == "browser-focus":
            # Layout 2: Khung sản phẩm khổng lồ chiếm 65% + Thanh tiêu đề mảnh + Pill chú thích đáy
            title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            t_draw = ImageDraw.Draw(title_img)
            t_y = round(204 * scale)
            t_h = round(112 * scale)
            _draw_offset_box(
                t_draw,
                (pad_x, t_y, content_w, t_h),
                fill=card_rgb,
                border=border_rgb,
                shadow=shadow_rgb,
                border_w=border_px,
                shadow_dx=shadow_sm,
                shadow_dy=shadow_sm,
                radius=round(12 * scale),
            )
            saved_badge_path, _, _ = _emit_badge(
                t_draw,
                pad_x + round(24 * scale),
                t_y - round(26 * scale),
                badge or "DEMO",
                round(22 * scale),
            )
            font_hl = _load_font(round(36 * scale), bold=True)
            hl_one = _wrap_text(t_draw, headline, font_hl, content_w - round(56 * scale), 1)
            if hl_one:
                t_draw.text(
                    (pad_x + round(28 * scale), t_y + t_h // 2 + round(6 * scale)),
                    hl_one[0],
                    font=font_hl,
                    fill=_rgba(card_ink),
                    anchor="lm",
                )
            title_img.save(title_path, format="PNG")

            wide_pad = round(28 * scale)
            saved_shadow_path, media_box_res, card_box_res = _render_browser_card(
                zone_top=round(352 * scale),
                zone_h=round(950 * scale),
                max_w=width - wide_pad * 2 - card_border_px * 2,
                max_h=round(850 * scale),
            )

            # Pill chú thích gọn 1 dòng ngay dưới khung demo
            info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            i_draw = ImageDraw.Draw(info_img)
            pill_y = min(card_box_res[1] + card_box_res[3] + round(44 * scale), round(1360 * scale))
            pill_h = round(84 * scale)
            _draw_offset_box(
                i_draw,
                (pad_x, pill_y, content_w, pill_h),
                fill=badge_bg_rgb,
                border=border_rgb,
                shadow=shadow_rgb,
                border_w=border_px,
                shadow_dx=shadow_sm,
                shadow_dy=shadow_sm,
                radius=round(14 * scale),
            )
            note_txt = highlights[0] if highlights else headline
            f_note = _load_font(round(28 * scale), bold=True)
            note_line = _wrap_text(
                i_draw, f"▶  {note_txt}", f_note, content_w - round(64 * scale), 1
            )
            i_draw.text(
                (width // 2, pill_y + pill_h // 2),
                note_line[0] if note_line else domain,
                font=f_note,
                fill=_rgba(badge_fg_rgb),
                anchor="mm",
            )
            info_img.save(info_path, format="PNG")

            return CanvasLayers(
                bg_path=bg_path,
                title_path=title_path,
                browser_path=browser_path,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=progress_path,
                progress_box=active_seg_box,
                media_box=media_box_res,
                card_box=card_box_res,
                border_px=card_border_px,
                badge_path=saved_badge_path,
                shadow_path=saved_shadow_path,
                shadow_offset=(shadow_lg, shadow_lg) if saved_shadow_path else (0, 0),
            )

        if layout == "split-checklist":
            # Layout 3: ĐẢO CHIỀU — Thẻ Checklist Điểm Nổi Bật ở TRÊN, ảnh sản phẩm gọn bên DƯỚI
            title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            t_draw = ImageDraw.Draw(title_img)
            t_y = round(214 * scale)
            t_h = round(556 * scale)
            _draw_offset_box(
                t_draw,
                (pad_x, t_y, content_w, t_h),
                fill=card_rgb,
                border=border_rgb,
                shadow=shadow_rgb,
                border_w=border_px,
                shadow_dx=shadow_md,
                shadow_dy=shadow_md,
                radius=round(14 * scale),
            )
            stripe_w = round(18 * scale)
            t_draw.rectangle(
                (
                    pad_x + border_px,
                    t_y + border_px,
                    pad_x + border_px + stripe_w,
                    t_y + t_h - border_px,
                ),
                fill=_rgba(accent_rgb),
            )
            saved_badge_path, _, _ = _emit_badge(
                t_draw,
                pad_x + round(34 * scale),
                t_y - round(26 * scale),
                badge or ui_label("feature"),
                round(24 * scale),
            )
            in_x = pad_x + border_px + stripe_w + round(28 * scale)
            in_w = content_w - border_px * 2 - stripe_w - round(56 * scale)
            font_hl = _load_font(round(44 * scale), bold=True)
            hl_lines = _wrap_text(t_draw, headline, font_hl, in_w, 2)
            hl_y = t_y + round(54 * scale)
            for idx, line in enumerate(hl_lines):
                t_draw.text(
                    (in_x, hl_y + idx * round(54 * scale)),
                    line,
                    font=font_hl,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
            div_y = hl_y + len(hl_lines) * round(54 * scale) + round(22 * scale)
            t_draw.line(
                (in_x, div_y, in_x + in_w, div_y),
                fill=_rgba(_mix(border_rgb, card_rgb, 0.78)),
                width=max(2, round(2.5 * scale)),
            )
            pt_y = div_y + round(24 * scale)
            font_pt = _load_font(round(28 * scale), bold=True)
            chk_sz = round(36 * scale)
            box_fill = _mix(card_rgb, accent_rgb, 0.08 if is_light_card else 0.16)
            for pt in highlights[:2]:
                plines = _wrap_text(t_draw, pt, font_pt, in_w - round(94 * scale), 2)
                bh = max(round(78 * scale), len(plines) * round(36 * scale) + round(28 * scale))
                if pt_y + bh > t_y + t_h - round(20 * scale):
                    break
                _draw_offset_box(
                    t_draw,
                    (in_x, pt_y, in_w, bh),
                    fill=box_fill,
                    border=border_rgb,
                    shadow=shadow_rgb,
                    border_w=max(2, round(3 * scale)),
                    shadow_dx=shadow_sm,
                    shadow_dy=shadow_sm,
                    radius=round(10 * scale),
                )
                cx = in_x + round(18 * scale)
                cy = pt_y + (bh - chk_sz) // 2
                t_draw.rounded_rectangle(
                    (cx, cy, cx + chk_sz, cy + chk_sz),
                    radius=round(7 * scale),
                    fill=_rgba(badge_bg_rgb),
                    outline=_rgba(border_rgb),
                    width=2,
                )
                t_draw.line(
                    [
                        (cx + round(chk_sz * 0.24), cy + round(chk_sz * 0.52)),
                        (cx + round(chk_sz * 0.44), cy + round(chk_sz * 0.72)),
                        (cx + round(chk_sz * 0.78), cy + round(chk_sz * 0.30)),
                    ],
                    fill=_rgba(badge_fg_rgb),
                    width=max(3, round(4 * scale)),
                    joint="curve",
                )
                ty0 = pt_y + (bh - len(plines) * round(36 * scale)) // 2
                for li, pl in enumerate(plines):
                    t_draw.text(
                        (cx + chk_sz + round(16 * scale), ty0 + li * round(36 * scale)),
                        pl,
                        font=font_pt,
                        fill=_rgba(card_ink),
                        anchor="la",
                    )
                pt_y += bh + round(18 * scale)
            title_img.save(title_path, format="PNG")

            saved_shadow_path, media_box_res, card_box_res = _render_browser_card(
                zone_top=round(820 * scale),
                zone_h=round(650 * scale),
                max_w=content_w - card_border_px * 2,
                max_h=round(530 * scale),
                bar_h_px=round(46 * scale),
            )
            return CanvasLayers(
                bg_path=bg_path,
                title_path=title_path,
                browser_path=browser_path,
                info_path=None,
                cta_btn_path=None,
                progress_path=progress_path,
                progress_box=active_seg_box,
                media_box=media_box_res,
                card_box=card_box_res,
                border_px=card_border_px,
                badge_path=saved_badge_path,
                shadow_path=saved_shadow_path,
                shadow_offset=(shadow_lg, shadow_lg) if saved_shadow_path else (0, 0),
            )

        if layout == "stat-callout":
            # Layout 4: CON SỐ / BẰNG CHỨNG KHỔNG LỒ (đảo nhịp mạnh) + Khung sản phẩm gọn dưới
            title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            t_draw = ImageDraw.Draw(title_img)
            t_y = round(220 * scale)
            t_h = round(560 * scale)
            _draw_offset_box(
                t_draw,
                (pad_x, t_y, content_w, t_h),
                fill=card_rgb,
                border=border_rgb,
                shadow=shadow_rgb,
                border_w=card_border_px,
                shadow_dx=shadow_lg,
                shadow_dy=shadow_lg,
                radius=round(16 * scale),
            )
            ribbon_h = round(22 * scale)
            t_draw.rectangle(
                (
                    pad_x + card_border_px,
                    t_y + card_border_px,
                    pad_x + content_w - card_border_px,
                    t_y + card_border_px + ribbon_h,
                ),
                fill=_rgba(card_accent_rgb),
            )
            saved_badge_path, _, _ = _emit_badge(
                t_draw,
                pad_x + round(34 * scale),
                t_y - round(26 * scale),
                badge or "CON SỐ THẬT",
                round(24 * scale),
            )
            stat_val = layout_plan.stat_value if layout_plan and layout_plan.stat_value else None
            if stat_val:
                f_stat = _load_font(
                    round(138 * scale if len(stat_val) <= 6 else 96 * scale), bold=True
                )
                t_draw.text(
                    (width // 2, t_y + round(192 * scale)),
                    stat_val,
                    font=f_stat,
                    fill=_rgba(card_accent_rgb),
                    anchor="mm",
                )
                f_hl = _load_font(round(40 * scale), bold=True)
                lbl_lines = _wrap_text(
                    t_draw,
                    (
                        layout_plan.stat_label
                        if layout_plan and layout_plan.stat_label
                        else headline
                    ),
                    f_hl,
                    content_w - round(96 * scale),
                    2,
                )
                ly = t_y + round(315 * scale)
                for idx, line in enumerate(lbl_lines):
                    t_draw.text(
                        (width // 2, ly + idx * round(52 * scale)),
                        line,
                        font=f_hl,
                        fill=_rgba(card_ink),
                        anchor="ma",
                    )
            else:
                f_q = _load_font(round(56 * scale), bold=True)
                q_lines = _wrap_text(t_draw, f"“{headline}”", f_q, content_w - round(92 * scale), 3)
                qy = t_y + round(140 * scale)
                for idx, line in enumerate(q_lines):
                    t_draw.text(
                        (width // 2, qy + idx * round(70 * scale)),
                        line,
                        font=f_q,
                        fill=_rgba(card_ink),
                        anchor="ma",
                    )
            f_sub = _load_font(round(26 * scale), bold=False)
            sub_txt = highlights[0] if highlights else domain
            sub_lines = _wrap_text(t_draw, sub_txt, f_sub, content_w - round(100 * scale), 1)
            if sub_lines:
                t_draw.text(
                    (width // 2, t_y + t_h - round(56 * scale)),
                    f"◆  {sub_lines[0]}",
                    font=f_sub,
                    fill=_rgba(card_muted),
                    anchor="mm",
                )
            title_img.save(title_path, format="PNG")

            saved_shadow_path, media_box_res, card_box_res = _render_browser_card(
                zone_top=round(828 * scale),
                zone_h=round(630 * scale),
                max_w=content_w - card_border_px * 2,
                max_h=round(500 * scale),
                bar_h_px=round(44 * scale),
            )
            return CanvasLayers(
                bg_path=bg_path,
                title_path=title_path,
                browser_path=browser_path,
                info_path=None,
                cta_btn_path=None,
                progress_path=progress_path,
                progress_box=active_seg_box,
                media_box=media_box_res,
                card_box=card_box_res,
                border_px=card_border_px,
                badge_path=saved_badge_path,
                shadow_path=saved_shadow_path,
                shadow_offset=(shadow_lg, shadow_lg) if saved_shadow_path else (0, 0),
            )

        if layout == "compare-pricing":
            # Layout 5: 2 THẺ SO SÁNH / BẢNG GIÁ SONG SONG + Ảnh chứng thực gọn bên dưới
            title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            t_draw = ImageDraw.Draw(title_img)
            t_y = round(204 * scale)
            t_h = round(148 * scale)
            _draw_offset_box(
                t_draw,
                (pad_x, t_y, content_w, t_h),
                fill=card_rgb,
                border=border_rgb,
                shadow=shadow_rgb,
                border_w=border_px,
                shadow_dx=shadow_sm,
                shadow_dy=shadow_sm,
                radius=round(12 * scale),
            )
            saved_badge_path, _, _ = _emit_badge(
                t_draw,
                pad_x + round(28 * scale),
                t_y - round(26 * scale),
                badge or "SO SÁNH",
                round(22 * scale),
            )
            f_hl = _load_font(round(40 * scale), bold=True)
            hl_lines = _wrap_text(t_draw, headline, f_hl, content_w - round(56 * scale), 2)
            hy0 = (
                t_y
                + round(24 * scale)
                + max(0, (t_h - round(32 * scale) - len(hl_lines) * round(48 * scale)) // 2)
            )
            for idx, line in enumerate(hl_lines):
                t_draw.text(
                    (pad_x + round(28 * scale), hy0 + idx * round(48 * scale)),
                    line,
                    font=f_hl,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
            title_img.save(title_path, format="PNG")

            # 2 thẻ so sánh song song trên `info_path`
            info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            i_draw = ImageDraw.Draw(info_img)
            pair = (
                layout_plan.compare_items
                if layout_plan and layout_plan.compare_items
                else ((_ui_label("starter"), highlights[0]), (_ui_label("pro"), highlights[-1]))
            )
            col_gap = round(24 * scale)
            col_w = (content_w - col_gap) // 2
            col_y = round(392 * scale)
            col_h = round(430 * scale)
            f_col_hdr = _load_font(round(23 * scale), bold=True)
            f_col_body = _load_font(round(29 * scale), bold=True)
            for col_idx, (c_title, c_body) in enumerate(pair):
                cx = pad_x + col_idx * (col_w + col_gap)
                is_hi = col_idx == 1
                c_fill = (
                    _mix(card_rgb, accent_rgb, 0.11 if is_light_card else 0.22)
                    if is_hi
                    else card_rgb
                )
                _draw_offset_box(
                    i_draw,
                    (cx, col_y, col_w, col_h),
                    fill=c_fill,
                    border=border_rgb,
                    shadow=shadow_rgb,
                    border_w=border_px,
                    shadow_dx=shadow_md,
                    shadow_dy=shadow_md,
                    radius=round(14 * scale),
                )
                hdr_h = round(64 * scale)
                hdr_fill = badge_bg_rgb if is_hi else border_rgb
                hdr_fg = (
                    badge_fg_rgb
                    if is_hi
                    else _hex_rgb(
                        contrast_text_for(
                            f"#{border_rgb[0]:02x}{border_rgb[1]:02x}{border_rgb[2]:02x}"
                        )
                    )
                )
                i_draw.rectangle(
                    (
                        cx + border_px,
                        col_y + border_px,
                        cx + col_w - border_px,
                        col_y + border_px + hdr_h,
                    ),
                    fill=_rgba(hdr_fill),
                )
                i_draw.text(
                    (cx + col_w // 2, col_y + border_px + hdr_h // 2),
                    c_title[:20],
                    font=f_col_hdr,
                    fill=_rgba(hdr_fg),
                    anchor="mm",
                )
                body_lines = _wrap_text(i_draw, c_body, f_col_body, col_w - round(48 * scale), 5)
                by_start = col_y + hdr_h + round(38 * scale)
                for li, line in enumerate(body_lines):
                    i_draw.text(
                        (cx + round(24 * scale), by_start + li * round(42 * scale)),
                        line,
                        font=f_col_body,
                        fill=_rgba(card_ink),
                        anchor="la",
                    )
            info_img.save(info_path, format="PNG")

            saved_shadow_path, media_box_res, card_box_res = _render_browser_card(
                zone_top=round(864 * scale),
                zone_h=round(605 * scale),
                max_w=content_w - card_border_px * 2,
                max_h=round(480 * scale),
                bar_h_px=round(42 * scale),
            )
            return CanvasLayers(
                bg_path=bg_path,
                title_path=title_path,
                browser_path=browser_path,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=progress_path,
                progress_box=active_seg_box,
                media_box=media_box_res,
                card_box=card_box_res,
                border_px=card_border_px,
                badge_path=saved_badge_path,
                shadow_path=saved_shadow_path,
                shadow_offset=(shadow_lg, shadow_lg) if saved_shadow_path else (0, 0),
            )

        # Default fallback (Classic 3-card stack)
        title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        t_draw = ImageDraw.Draw(title_img)
        title_card_y = round(218 * scale)
        title_card_h = round(220 * scale)
        _draw_offset_box(
            t_draw,
            (pad_x, title_card_y, content_w, title_card_h),
            fill=card_rgb,
            border=border_rgb,
            shadow=shadow_rgb,
            border_w=border_px,
            shadow_dx=shadow_md,
            shadow_dy=shadow_md,
            radius=round(12 * scale),
        )
        stripe_w = round(16 * scale)
        t_draw.rectangle(
            (
                pad_x + border_px,
                title_card_y + border_px,
                pad_x + border_px + stripe_w,
                title_card_y + title_card_h - border_px,
            ),
            fill=_rgba(accent_rgb),
        )
        saved_badge_path, _, _ = _emit_badge(
            t_draw,
            pad_x + round(32 * scale),
            title_card_y - round(26 * scale),
            badge,
            round(24 * scale),
        )

        hl_max_w = content_w - round(76 * scale)
        font_hl = _load_font(round(48 * scale), bold=True)
        hl_lines = _wrap_text(t_draw, headline, font_hl, hl_max_w, 2)
        if len(hl_lines) == 2 and t_draw.textlength(hl_lines[1], font=font_hl) > hl_max_w * 0.94:
            font_hl = _load_font(round(42 * scale), bold=True)
            hl_lines = _wrap_text(t_draw, headline, font_hl, hl_max_w, 2)
        hl_lh = round(58 * scale)
        hl_total_h = len(hl_lines) * hl_lh
        hl_start_y = (
            title_card_y
            + round(22 * scale)
            + max(0, (title_card_h - round(32 * scale) - hl_total_h) // 2)
        )
        for idx, line in enumerate(hl_lines):
            t_draw.text(
                (pad_x + border_px + stripe_w + round(28 * scale), hl_start_y + idx * hl_lh),
                line,
                font=font_hl,
                fill=_rgba(card_ink),
                anchor="la",
            )
        title_img.save(title_path, format="PNG")

        saved_shadow_path, (media_x, media_y, fit_w, fit_h), (card_x, card_y, card_w, card_h) = (
            _render_browser_card(
                zone_top=round(488 * scale),
                zone_h=round(616 * scale),
                max_w=content_w - card_border_px * 2,
                max_h=round(556 * scale),
            )
        )

        # Layer 4: Key Takeaways Card (bật trễ nhịp từ dưới lên)
        info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        i_draw = ImageDraw.Draw(info_img)
        info_y = card_y + card_h + round(44 * scale)
        font_pt = _load_font(round(29 * scale), bold=True)
        wrapped_pts = [
            _wrap_text(i_draw, pt, font_pt, content_w - round(118 * scale), 2)
            for pt in highlights[:2]
        ]
        rows_h = sum(
            max(round(56 * scale), len(lines) * round(38 * scale) + round(16 * scale))
            for lines in wrapped_pts
        )
        info_h = min(round(106 * scale) + rows_h + round(22 * scale), round(1525 * scale) - info_y)
        info_fill = (
            _mix(card_rgb, accent_rgb, 0.06) if is_light_card else _mix(card_rgb, accent_rgb, 0.12)
        )
        _draw_offset_box(
            i_draw,
            (pad_x, info_y, content_w, info_h),
            fill=info_fill,
            border=border_rgb,
            shadow=shadow_rgb,
            border_w=border_px,
            shadow_dx=shadow_md,
            shadow_dy=shadow_md,
            radius=round(12 * scale),
        )
        font_kicker = _load_font(round(21 * scale), bold=True)
        kicker_y = info_y + round(26 * scale)
        dm_cx = pad_x + round(38 * scale)
        dm_cy = kicker_y + round(12 * scale)
        dm_r = round(9 * scale)
        i_draw.polygon(
            [
                (dm_cx, dm_cy - dm_r),
                (dm_cx + dm_r, dm_cy),
                (dm_cx, dm_cy + dm_r),
                (dm_cx - dm_r, dm_cy),
            ],
            fill=_rgba(accent_rgb),
        )
        i_draw.text(
            (dm_cx + round(20 * scale), kicker_y),
            _ui_label("highlight"),
            font=font_kicker,
            fill=_rgba(accent_rgb),
            anchor="la",
        )
        div_y = kicker_y + round(36 * scale)
        i_draw.line(
            (pad_x + round(28 * scale), div_y, pad_x + content_w - round(28 * scale), div_y),
            fill=_rgba(_mix(border_rgb, info_fill, 0.78)),
            width=max(1, round(2 * scale)),
        )

        pt_y = div_y + round(24 * scale)
        check_size = round(36 * scale)
        chk_w = max(3, round(4.2 * scale))
        for pt_lines in wrapped_pts:
            cx = pad_x + round(28 * scale)
            cy = pt_y + round(2 * scale)
            i_draw.rounded_rectangle(
                (cx, cy, cx + check_size, cy + check_size),
                radius=round(7 * scale),
                fill=_rgba(badge_bg_rgb),
                outline=_rgba(border_rgb),
                width=max(2, round(2.5 * scale)),
            )
            i_draw.line(
                [
                    (cx + round(check_size * 0.24), cy + round(check_size * 0.52)),
                    (cx + round(check_size * 0.44), cy + round(check_size * 0.72)),
                    (cx + round(check_size * 0.78), cy + round(check_size * 0.30)),
                ],
                fill=_rgba(badge_fg_rgb),
                width=chk_w,
                joint="curve",
            )
            for li, pl in enumerate(pt_lines):
                i_draw.text(
                    (cx + check_size + round(18 * scale), pt_y + li * round(37 * scale)),
                    pl,
                    font=font_pt,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
            pt_y += max(round(56 * scale), len(pt_lines) * round(38 * scale) + round(16 * scale))
        info_img.save(info_path, format="PNG")

        return CanvasLayers(
            bg_path=bg_path,
            title_path=title_path,
            browser_path=browser_path,
            info_path=info_path,
            cta_btn_path=None,
            progress_path=progress_path,
            progress_box=active_seg_box,
            media_box=(media_x, media_y, fit_w, fit_h),
            card_box=(card_x, card_y, card_w, card_h),
            border_px=card_border_px,
            badge_path=saved_badge_path,
            shadow_path=saved_shadow_path,
            shadow_offset=(shadow_lg, shadow_lg) if saved_shadow_path else (0, 0),
        )

    # --- LANDSCAPE 16:9 ---
    pad_x = round(54 * scale)
    top_y = round(38 * scale)
    pill_h = round(48 * scale)
    font_pill = _load_font(round(22 * scale), bold=True)
    brand_w = int(bg_draw.textlength(domain, font=font_pill)) + round(64 * scale)
    _draw_offset_box(
        bg_draw,
        (pad_x, top_y, brand_w, pill_h),
        fill=card_rgb,
        border=border_rgb,
        shadow=shadow_rgb,
        border_w=max(2, round(3 * scale)),
        shadow_dx=shadow_sm,
        shadow_dy=shadow_sm,
        radius=round(9 * scale),
    )
    dot_r = round(7 * scale)
    bg_draw.ellipse(
        (
            pad_x + round(20 * scale) - dot_r,
            top_y + pill_h // 2 - dot_r,
            pad_x + round(20 * scale) + dot_r,
            top_y + pill_h // 2 + dot_r,
        ),
        fill=accent_rgb,
    )
    bg_draw.text(
        (pad_x + round(36 * scale), top_y + pill_h // 2),
        domain,
        font=font_pill,
        fill=card_ink,
        anchor="lm",
    )

    step_label = f"{scene_index:02d} / {scene_total:02d}"
    step_w = int(bg_draw.textlength(step_label, font=font_pill)) + round(40 * scale)
    step_x = width - pad_x - step_w
    _draw_offset_box(
        bg_draw,
        (step_x, top_y, step_w, pill_h),
        fill=badge_bg_rgb,
        border=border_rgb,
        shadow=shadow_rgb,
        border_w=max(2, round(3 * scale)),
        shadow_dx=shadow_sm,
        shadow_dy=shadow_sm,
        radius=round(9 * scale),
    )
    bg_draw.text(
        (step_x + step_w // 2, top_y + pill_h // 2),
        step_label,
        font=font_pill,
        fill=badge_fg_rgb,
        anchor="mm",
    )
    bg_img.save(bg_path, format="PNG")

    if layout == "cta-closer" or (
        media_size is None and layout not in {"stat-callout", "compare-pricing"}
    ):
        cta_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        c_draw = ImageDraw.Draw(cta_img)
        cta_w = round(width * 0.66)
        cta_h = round(height * 0.56)
        cta_x = (width - cta_w) // 2
        cta_y = round(height * 0.18)
        _draw_offset_box(
            c_draw,
            (cta_x, cta_y, cta_w, cta_h),
            fill=card_rgb,
            border=border_rgb,
            shadow=shadow_rgb,
            border_w=card_border_px,
            shadow_dx=shadow_lg,
            shadow_dy=shadow_lg,
            radius=round(14 * scale),
        )
        c_draw.rectangle(
            (
                cta_x + card_border_px,
                cta_y + card_border_px,
                cta_x + cta_w - card_border_px,
                cta_y + card_border_px + round(20 * scale),
            ),
            fill=_rgba(accent_rgb),
        )
        font_cta = _load_font(round(52 * scale), bold=True)
        for idx, line in enumerate(
            _wrap_text(c_draw, headline, font_cta, cta_w - round(100 * scale), 2)
        ):
            c_draw.text(
                (width // 2, cta_y + round(140 * scale) + idx * round(64 * scale)),
                line,
                font=font_cta,
                fill=_rgba(card_ink),
                anchor="ma",
            )
        cta_img.save(info_path, format="PNG")

        btn_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        b_draw = ImageDraw.Draw(btn_img)
        btn_font = _load_font(round(28 * scale), bold=True)
        btn_text = format_cta_button(product_name, max_len=20)
        btn_w = int(b_draw.textlength(btn_text, font=btn_font)) + round(72 * scale)
        btn_h = round(72 * scale)
        btn_x = (width - btn_w) // 2
        btn_y = cta_y + cta_h - round(130 * scale)
        _draw_offset_box(
            b_draw,
            (btn_x, btn_y, btn_w, btn_h),
            fill=badge_bg_rgb,
            border=border_rgb,
            shadow=shadow_rgb,
            border_w=border_px,
            shadow_dx=shadow_sm,
            shadow_dy=shadow_sm,
            radius=round(10 * scale),
        )
        b_draw.text(
            (btn_x + btn_w // 2, btn_y + btn_h // 2),
            btn_text,
            font=btn_font,
            fill=_rgba(badge_fg_rgb),
            anchor="mm",
        )
        btn_img.save(cta_btn_path, format="PNG")
        return CanvasLayers(
            bg_path=bg_path,
            title_path=None,
            browser_path=None,
            info_path=info_path,
            cta_btn_path=cta_btn_path,
            progress_path=None,
            progress_box=None,
            media_box=None,
            card_box=None,
            border_px=card_border_px,
        )

    # Helper vẽ khung browser ngang tại tọa độ bất kỳ
    def _render_ls_browser(
        *,
        box_x: int,
        box_y: int,
        max_w: int,
        max_h: int,
        bar_h_px: int | None = None,
        center_in_w: int | None = None,
    ) -> tuple[Path | None, tuple[int, int, int, int], tuple[int, int, int, int]]:
        assert media_size is not None
        br_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        bdr = ImageDraw.Draw(br_img)
        sw, sh = media_size
        bh = bar_h_px if bar_h_px is not None else round(44 * scale)
        fsc = min(max_w / max(1, sw), (max_h - bh - card_border_px * 2) / max(1, sh))
        fw = max(2, int(round(sw * fsc)) // 2 * 2)
        fh = max(2, int(round(sh * fsc)) // 2 * 2)
        cw = fw + card_border_px * 2
        ch = bh + fh + card_border_px * 2
        cx = box_x + (max(0, (center_in_w - cw) // 2) if center_in_w is not None else 0)
        cy = box_y + max(0, (max_h - ch) // 2)
        sh_out: Path | None = None
        if template_effects:
            sh_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            sh_d = ImageDraw.Draw(sh_img)
            _draw_offset_box(
                bdr,
                (cx, cy, cw, ch),
                fill=card_rgb,
                border=border_rgb,
                shadow=shadow_rgb,
                border_w=card_border_px,
                shadow_dx=shadow_lg,
                shadow_dy=shadow_lg,
                shadow_draw=sh_d,
            )
            sh_img.save(shadow_path, format="PNG")
            sh_out = shadow_path
        else:
            _draw_offset_box(
                bdr,
                (cx, cy, cw, ch),
                fill=card_rgb,
                border=border_rgb,
                shadow=shadow_rgb,
                border_w=card_border_px,
                shadow_dx=shadow_lg,
                shadow_dy=shadow_lg,
            )
        dd = round(11 * scale)
        dy = cy + card_border_px + (bh - dd) // 2
        for di, dcol in enumerate(((255, 95, 86), (255, 189, 46), (39, 201, 63))):
            dx = cx + card_border_px + round(16 * scale) + di * (dd + round(7 * scale))
            bdr.ellipse((dx, dy, dx + dd, dy + dd), fill=_rgba(dcol))
        mx = cx + card_border_px
        my = cy + card_border_px + bh
        bdr.rectangle(
            (cx, my - max(2, round(3 * scale)), cx + cw, my),
            fill=_rgba(border_rgb),
        )
        br_img.save(browser_path, format="PNG")
        return sh_out, (mx, my, fw, fh), (cx, cy, cw, ch)

    def _emit_ls_badge(
        target_draw: ImageDraw.ImageDraw, bx: int, by: int, label_txt: str
    ) -> Path | None:
        f_bdg = _load_font(round(21 * scale), bold=True)
        bt = (label_txt or _ui_label("highlight")).upper()
        bw = int(target_draw.textlength(bt, font=f_bdg)) + round(34 * scale)
        bh = round(40 * scale)
        if template_effects:
            bimg = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            _paste_tilted_badge(
                bimg,
                box=(bx, by, bw, bh),
                text=bt,
                font=f_bdg,
                fill=badge_bg_rgb,
                border=border_rgb,
                shadow=shadow_rgb,
                fg=badge_fg_rgb,
                border_w=max(2, round(3 * scale)),
                shadow_dx=4,
                shadow_dy=4,
                radius=round(7 * scale),
                angle_deg=badge_tilt,
            )
            bimg.save(badge_path, format="PNG")
            return badge_path
        _draw_offset_box(
            target_draw,
            (bx, by, bw, bh),
            fill=badge_bg_rgb,
            border=border_rgb,
            shadow=shadow_rgb,
            border_w=max(2, round(3 * scale)),
            shadow_dx=4,
            shadow_dy=4,
            radius=round(7 * scale),
        )
        target_draw.text(
            (bx + bw // 2, by + bh // 2),
            bt,
            font=f_bdg,
            fill=_rgba(badge_fg_rgb),
            anchor="mm",
        )
        return None

    ls_content_w = width - pad_x * 2
    ls_zone_y = round(118 * scale)
    ls_zone_h = round(730 * scale)

    # --- LANDSCAPE LAYOUT: STAT CALLOUT (CON SỐ SIÊU LỚN TRÁI + CHỨNG MINH PHẢI) ---
    if layout == "stat-callout":
        stat_val = (
            layout_plan.stat_value
            if layout_plan is not None and layout_plan.stat_value
            else f"{scene_index:02d}/{scene_total:02d}"
        )
        stat_lbl = (
            layout_plan.stat_label
            if layout_plan is not None and layout_plan.stat_label
            else headline
        )
        title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        t_draw = ImageDraw.Draw(title_img)
        st_w = round(ls_content_w * (0.46 if media_size is not None else 0.72))
        st_x = pad_x if media_size is not None else (width - st_w) // 2
        st_h = round(580 * scale)
        st_y = ls_zone_y + (ls_zone_h - st_h) // 2
        _draw_offset_box(
            t_draw,
            (st_x, st_y, st_w, st_h),
            fill=card_rgb,
            border=border_rgb,
            shadow=shadow_rgb,
            border_w=card_border_px,
            shadow_dx=shadow_lg,
            shadow_dy=shadow_lg,
            radius=round(14 * scale),
        )
        t_draw.rectangle(
            (
                st_x + card_border_px,
                st_y + card_border_px,
                st_x + st_w - card_border_px,
                st_y + card_border_px + round(16 * scale),
            ),
            fill=_rgba(card_accent_rgb),
        )
        ls_badge_s = _emit_ls_badge(
            t_draw, st_x + round(28 * scale), st_y - round(20 * scale), badge or _ui_label("metric")
        )
        stat_sz = round((164 if len(stat_val) <= 4 else 132 if len(stat_val) <= 6 else 104) * scale)
        t_draw.text(
            (st_x + st_w // 2, st_y + round(108 * scale)),
            stat_val,
            font=_load_font(stat_sz, bold=True),
            fill=_rgba(card_accent_rgb),
            anchor="ma",
        )
        lbl_y = st_y + round(112 * scale) + round(stat_sz * 1.15)
        f_lbl = _load_font(round(36 * scale), bold=True)
        lbl_lines = _wrap_text(t_draw, stat_lbl, f_lbl, st_w - round(68 * scale), 2)
        for li, line in enumerate(lbl_lines):
            t_draw.text(
                (st_x + st_w // 2, lbl_y + li * round(46 * scale)),
                line,
                font=f_lbl,
                fill=_rgba(card_ink),
                anchor="ma",
            )
        sub_y = lbl_y + len(lbl_lines) * round(46 * scale) + round(18 * scale)
        f_sub = _load_font(round(23 * scale), bold=False)
        for li, line in enumerate(
            _wrap_text(t_draw, highlights[0], f_sub, st_w - round(76 * scale), 2)
        ):
            if sub_y + li * round(32 * scale) < st_y + st_h - round(30 * scale):
                t_draw.text(
                    (st_x + st_w // 2, sub_y + li * round(32 * scale)),
                    line,
                    font=f_sub,
                    fill=_rgba(_mix(card_ink, card_rgb, 0.36)),
                    anchor="ma",
                )
        title_img.save(title_path, format="PNG")

        if media_size is None:
            return CanvasLayers(
                bg_path=bg_path,
                title_path=title_path,
                browser_path=None,
                info_path=None,
                cta_btn_path=None,
                progress_path=None,
                progress_box=None,
                media_box=None,
                card_box=None,
                border_px=card_border_px,
                badge_path=ls_badge_s,
            )

        right_x = st_x + st_w + round(42 * scale)
        right_w = width - pad_x - right_x
        sh_out, m_box, c_box = _render_ls_browser(
            box_x=right_x,
            box_y=ls_zone_y,
            max_w=right_w - card_border_px * 2,
            max_h=ls_zone_h - round(40 * scale),
            center_in_w=right_w,
        )
        return CanvasLayers(
            bg_path=bg_path,
            title_path=title_path,
            browser_path=browser_path,
            info_path=None,
            cta_btn_path=None,
            progress_path=None,
            progress_box=None,
            media_box=m_box,
            card_box=c_box,
            border_px=card_border_px,
            badge_path=ls_badge_s,
            shadow_path=sh_out,
            shadow_offset=(shadow_lg, shadow_lg) if sh_out else (0, 0),
        )

    # --- LANDSCAPE LAYOUT: BROWSER FOCUS (PHÓNG ĐẠI TOÀN CẢNH CĂN GIỮA RỘNG 76%) ---
    if layout == "browser-focus" and media_size is not None:
        title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        t_draw = ImageDraw.Draw(title_img)
        bar_y = round(106 * scale)
        bar_h_t = round(84 * scale)
        _draw_offset_box(
            t_draw,
            (pad_x, bar_y, ls_content_w, bar_h_t),
            fill=card_rgb,
            border=border_rgb,
            shadow=shadow_rgb,
            border_w=border_px,
            shadow_dx=shadow_sm,
            shadow_dy=shadow_sm,
            radius=round(10 * scale),
        )
        ls_badge_bf = _emit_ls_badge(
            t_draw, pad_x + round(22 * scale), bar_y - round(18 * scale), badge or "DEMO THỰC TẾ"
        )
        f_hl_bf = _load_font(round(36 * scale), bold=True)
        hl_1 = _wrap_text(t_draw, headline, f_hl_bf, ls_content_w - round(320 * scale), 1)
        if hl_1:
            t_draw.text(
                (pad_x + round(270 * scale), bar_y + bar_h_t // 2),
                hl_1[0],
                font=f_hl_bf,
                fill=_rgba(card_ink),
                anchor="lm",
            )
        title_img.save(title_path, format="PNG")

        sh_out, m_box, c_box = _render_ls_browser(
            box_x=pad_x,
            box_y=bar_y + bar_h_t + round(24 * scale),
            max_w=round(ls_content_w * 0.78),
            max_h=round(625 * scale),
            bar_h_px=round(40 * scale),
            center_in_w=ls_content_w,
        )
        return CanvasLayers(
            bg_path=bg_path,
            title_path=title_path,
            browser_path=browser_path,
            info_path=None,
            cta_btn_path=None,
            progress_path=None,
            progress_box=None,
            media_box=m_box,
            card_box=c_box,
            border_px=card_border_px,
            badge_path=ls_badge_bf,
            shadow_path=sh_out,
            shadow_offset=(shadow_lg, shadow_lg) if sh_out else (0, 0),
        )

    # --- LANDSCAPE LAYOUT: COMPARE PRICING (2 CỘT SO SÁNH TRÁI + ẢNH BẢNG GIÁ PHẢI) ---
    if layout == "compare-pricing":
        pair = (
            layout_plan.compare_items
            if layout_plan is not None and layout_plan.compare_items is not None
            else (
                (_ui_label("starter"), highlights[0]),
                (_ui_label("pro"), highlights[1] if len(highlights) > 1 else headline),
            )
        )
        left_zone_w = round(ls_content_w * (0.52 if media_size is not None else 0.86))
        left_x0 = pad_x if media_size is not None else (width - left_zone_w) // 2

        title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        t_draw = ImageDraw.Draw(title_img)
        th_box = round(118 * scale)
        ty_box = round(128 * scale)
        _draw_offset_box(
            t_draw,
            (left_x0, ty_box, left_zone_w, th_box),
            fill=card_rgb,
            border=border_rgb,
            shadow=shadow_rgb,
            border_w=border_px,
            shadow_dx=shadow_md,
            shadow_dy=shadow_md,
            radius=round(12 * scale),
        )
        ls_badge_cp = _emit_ls_badge(
            t_draw, left_x0 + round(24 * scale), ty_box - round(20 * scale), badge or "BẢNG GIÁ"
        )
        f_hl_cp = _load_font(round(36 * scale), bold=True)
        for li, line in enumerate(
            _wrap_text(t_draw, headline, f_hl_cp, left_zone_w - round(52 * scale), 2)
        ):
            t_draw.text(
                (left_x0 + round(26 * scale), ty_box + round(32 * scale) + li * round(42 * scale)),
                line,
                font=f_hl_cp,
                fill=_rgba(card_ink),
                anchor="la",
            )
        title_img.save(title_path, format="PNG")

        info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        i_draw = ImageDraw.Draw(info_img)
        col_y = ty_box + th_box + round(32 * scale)
        col_h = round(520 * scale)
        gap_c = round(22 * scale)
        col_w = (left_zone_w - gap_c) // 2
        hdr_h = round(64 * scale)
        f_ch = _load_font(round(22 * scale), bold=True)
        f_cb = _load_font(round(25 * scale), bold=True)
        for ci, (ct, cb) in enumerate(pair):
            cx = left_x0 + ci * (col_w + gap_c)
            is_hi = ci == 1
            c_fill = _mix(card_rgb, accent_rgb, 0.08) if is_hi else card_rgb
            _draw_offset_box(
                i_draw,
                (cx, col_y, col_w, col_h),
                fill=c_fill,
                border=border_rgb,
                shadow=shadow_rgb,
                border_w=border_px,
                shadow_dx=shadow_md,
                shadow_dy=shadow_md,
                radius=round(12 * scale),
            )
            h_fill = accent_rgb if is_hi else border_rgb
            h_fg = (
                _hex_rgb(contrast_text_for(f"#{accent_hex}"))
                if is_hi
                else _hex_rgb(
                    contrast_text_for(f"#{border_rgb[0]:02x}{border_rgb[1]:02x}{border_rgb[2]:02x}")
                )
            )
            i_draw.rectangle(
                (
                    cx + border_px,
                    col_y + border_px,
                    cx + col_w - border_px,
                    col_y + border_px + hdr_h,
                ),
                fill=_rgba(h_fill),
            )
            i_draw.text(
                (cx + col_w // 2, col_y + border_px + hdr_h // 2),
                ct[:20],
                font=f_ch,
                fill=_rgba(h_fg),
                anchor="mm",
            )
            for li, line in enumerate(_wrap_text(i_draw, cb, f_cb, col_w - round(44 * scale), 6)):
                i_draw.text(
                    (
                        cx + round(22 * scale),
                        col_y + hdr_h + round(34 * scale) + li * round(38 * scale),
                    ),
                    line,
                    font=f_cb,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
        info_img.save(info_path, format="PNG")

        if media_size is None:
            return CanvasLayers(
                bg_path=bg_path,
                title_path=title_path,
                browser_path=None,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=None,
                progress_box=None,
                media_box=None,
                card_box=None,
                border_px=card_border_px,
                badge_path=ls_badge_cp,
            )

        right_x = left_x0 + left_zone_w + round(38 * scale)
        right_w = width - pad_x - right_x
        sh_out, m_box, c_box = _render_ls_browser(
            box_x=right_x,
            box_y=ty_box,
            max_w=right_w - card_border_px * 2,
            max_h=col_y + col_h - ty_box,
            center_in_w=right_w,
        )
        return CanvasLayers(
            bg_path=bg_path,
            title_path=title_path,
            browser_path=browser_path,
            info_path=info_path,
            cta_btn_path=None,
            progress_path=None,
            progress_box=None,
            media_box=m_box,
            card_box=c_box,
            border_px=card_border_px,
            badge_path=ls_badge_cp,
            shadow_path=sh_out,
            shadow_offset=(shadow_lg, shadow_lg) if sh_out else (0, 0),
        )

    # --- LANDSCAPE LAYOUT: SPLIT CHECKLIST (ĐẢO CHIỀU: TEXT+CHECKLIST TRÁI, MEDIA PHẢI)
    #     vs HERO HOOK (MẶC ĐỊNH: MEDIA TRÁI 56%, TIÊU ĐỀ+ĐIỂM NHẤN PHẢI) ---
    flip_lr = layout == "split-checklist"
    text_col_w = round(ls_content_w * 0.40)
    media_col_w = ls_content_w - text_col_w - round(42 * scale)
    media_col_x = (pad_x + text_col_w + round(42 * scale)) if flip_lr else pad_x
    text_col_x = pad_x if flip_lr else (pad_x + media_col_w + round(42 * scale))

    ls_shadow_path, (media_x, media_y, fit_w, fit_h), (card_x, card_y, card_w, card_h) = (
        _render_ls_browser(
            box_x=media_col_x,
            box_y=round(135 * scale),
            max_w=media_col_w - card_border_px * 2,
            max_h=round(height * 0.68),
            center_in_w=media_col_w,
        )
    )

    title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    t_draw = ImageDraw.Draw(title_img)
    t_y = card_y
    t_h = round((236 if flip_lr else 260) * scale)
    _draw_offset_box(
        t_draw,
        (text_col_x, t_y, text_col_w, t_h),
        fill=card_rgb,
        border=border_rgb,
        shadow=shadow_rgb,
        border_w=border_px,
        shadow_dx=shadow_md,
        shadow_dy=shadow_md,
        radius=round(12 * scale),
    )
    if not flip_lr:
        t_draw.rectangle(
            (
                text_col_x + border_px,
                t_y + border_px,
                text_col_x + border_px + round(14 * scale),
                t_y + t_h - border_px,
            ),
            fill=_rgba(accent_rgb),
        )
    ls_badge_path = _emit_ls_badge(
        t_draw, text_col_x + round(24 * scale), t_y - round(22 * scale), badge
    )
    font_hl = _load_font(round(40 * scale), bold=True)
    hl_x = text_col_x + round((26 if flip_lr else 34) * scale)
    for idx, line in enumerate(
        _wrap_text(t_draw, headline, font_hl, text_col_w - round(56 * scale), 3)
    ):
        t_draw.text(
            (hl_x, t_y + round(50 * scale) + idx * round(50 * scale)),
            line,
            font=font_hl,
            fill=_rgba(card_ink),
            anchor="la",
        )
    title_img.save(title_path, format="PNG")

    info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    i_draw = ImageDraw.Draw(info_img)
    i_y = t_y + t_h + round(30 * scale)
    i_h = max(round(220 * scale), card_y + card_h - i_y)
    info_fill = (
        _mix(card_rgb, accent_rgb, 0.06) if is_light_card else _mix(card_rgb, accent_rgb, 0.12)
    )
    _draw_offset_box(
        i_draw,
        (text_col_x, i_y, text_col_w, i_h),
        fill=info_fill,
        border=border_rgb,
        shadow=shadow_rgb,
        border_w=border_px,
        shadow_dx=shadow_md,
        shadow_dy=shadow_md,
        radius=round(12 * scale),
    )
    font_pt = _load_font(round(24 * scale), bold=True)
    py = i_y + round(28 * scale)
    cs = round(26 * scale)
    for pt in highlights[:2]:
        cx = text_col_x + round(22 * scale)
        i_draw.rounded_rectangle(
            (cx, py + 2, cx + cs, py + 2 + cs),
            radius=round(5 * scale),
            fill=_rgba(badge_bg_rgb),
            outline=_rgba(border_rgb),
            width=2,
        )
        i_draw.line(
            [
                (cx + round(cs * 0.24), py + 2 + round(cs * 0.52)),
                (cx + round(cs * 0.44), py + 2 + round(cs * 0.72)),
                (cx + round(cs * 0.78), py + 2 + round(cs * 0.30)),
            ],
            fill=_rgba(badge_fg_rgb),
            width=3,
        )
        pt_lines = _wrap_text(i_draw, pt, font_pt, text_col_w - round(76 * scale), 2)
        for li, pl in enumerate(pt_lines):
            i_draw.text(
                (cx + cs + round(14 * scale), py + li * round(32 * scale)),
                pl,
                font=font_pt,
                fill=_rgba(card_ink),
                anchor="la",
            )
        py += max(round(56 * scale), len(pt_lines) * round(34 * scale) + round(14 * scale))
    info_img.save(info_path, format="PNG")

    return CanvasLayers(
        bg_path=bg_path,
        title_path=title_path,
        browser_path=browser_path,
        info_path=info_path,
        cta_btn_path=None,
        progress_path=None,
        progress_box=None,
        media_box=(media_x, media_y, fit_w, fit_h),
        card_box=(card_x, card_y, card_w, card_h),
        border_px=card_border_px,
        badge_path=ls_badge_path,
        shadow_path=ls_shadow_path,
        shadow_offset=(shadow_lg, shadow_lg) if ls_shadow_path else (0, 0),
    )
