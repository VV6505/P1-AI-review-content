"""Dựng lớp RGBA cho template `social-media`: Instagram Story Poster & khung Post nổi hiện đại."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from worker.render.canvas import (
    _domain_label,
    _extract_highlights,
    _hex_rgb,
    _load_font,
    _mix,
    _rgba,
    _wrap_text,
    format_cta_button,
    ui_label,
)
from worker.render.design import contrast_text_for, relative_luminance
from worker.render.layouts import SceneLayoutPlan, contrast_ratio_hex

SOCIAL_ICONS_DIR = Path(__file__).resolve().parent / "assets" / "social-media" / "icons"
_PLATFORM_ICONS = (
    "icons8-instagram-100-2.png",
    "tiktok.png",
    "icons8-youtube-100-7.png",
    "icons8-facebook-100-3.png",
)


def _fit_box(src_w: int, src_h: int, max_w: int, max_h: int) -> tuple[int, int]:
    ratio = min(max_w / max(1, src_w), max_h / max(1, src_h))
    return max(16, round(src_w * ratio)), max(16, round(src_h * ratio))


def _load_social_icon(
    filename: str,
    size: int,
    *,
    rotate: float = 0.0,
    add_shadow: bool = True,
) -> Image.Image | None:
    """Nạp icon RGBA từ `assets/social-media/icons/` với xoay nhẹ và bóng mềm."""
    path = SOCIAL_ICONS_DIR / filename
    if not path.is_file():
        return None
    try:
        with Image.open(path) as raw:
            icon = raw.convert("RGBA")
    except OSError:
        return None
    px = max(16, int(size))
    icon = icon.resize((px, px), Image.Resampling.LANCZOS)
    if abs(rotate) > 0.1:
        icon = icon.rotate(rotate, resample=Image.Resampling.BICUBIC, expand=True)
    if not add_shadow:
        return icon
    pad = max(12, px // 4)
    w, h = icon.size
    out = Image.new("RGBA", (w + pad * 2, h + pad * 2), (0, 0, 0, 0))
    alpha = icon.getchannel("A")
    shadow = Image.new("RGBA", (w, h), (15, 18, 28, 86))
    shadow.putalpha(alpha.point([round(v * 0.42) for v in range(256)]))
    out.paste(shadow, (pad, pad + max(3, px // 16)), shadow)
    out = out.filter(ImageFilter.GaussianBlur(radius=max(4, px // 12)))
    out.alpha_composite(icon, (pad, pad))
    return out


def _paste_social_icon(
    canvas: Image.Image,
    filename: str,
    *,
    cx: int,
    cy: int,
    size: int,
    rotate: float = 0.0,
    add_shadow: bool = True,
) -> bool:
    sticker = _load_social_icon(filename, size, rotate=rotate, add_shadow=add_shadow)
    if sticker is None:
        return False
    x = cx - sticker.width // 2
    y = cy - sticker.height // 2
    canvas.alpha_composite(sticker, (x, y))
    return True


def _pick_scene_icons(
    role: str, badge: str, headline: str, narration: str, scene_index: int
) -> tuple[str, str]:
    """Chọn cặp icon (chính, phụ) hợp ngữ cảnh cảnh từ kho `assets/social-media/icons/`."""
    haystack = f"{role} {badge} {headline} {narration}".lower()
    if role == "cta":
        return ("link.png", "heart.png")
    if any(k in haystack for k in ("giá", "chi phí", "miễn phí", "pricing", "gói", "free", "pro")):
        return ("thumbs-up.png", "love.png")
    if any(k in haystack for k in ("tìm", "search", "tra cứu", "khám phá", "ai ")):
        return ("search.png", "internet.png")
    if any(k in haystack for k in ("giao diện", "thiết kế", "mẫu", "template", "màu", "design")):
        return ("graphic-designer.png", "heart.png")
    if any(k in haystack for k in ("chia sẻ", "kết nối", "nhóm", "cộng đồng", "social", "nhắn")):
        return ("facebook-messenger.png", "facebook-reactions.png")
    if role == "hook" or scene_index == 1:
        return ("social-media.png", "heart.png")
    cycle = (
        ("web-development.png", "like.png"),
        ("publicity.png", "love.png"),
        ("internet.png", "thumbs-up.png"),
        ("tiktok.png", "heart.png"),
    )
    return cycle[(max(1, scene_index) - 1) % len(cycle)]


def _draw_social_platform_strip(
    canvas: Image.Image, *, cx: int, cy: int, icon_size: int, gap: int
) -> None:
    """Dải 4 icon mạng xã hội gọn đẹp cho thẻ CTA Social Media."""
    loaded = [
        img
        for name in _PLATFORM_ICONS
        if (img := _load_social_icon(name, icon_size, rotate=0.0, add_shadow=False)) is not None
    ]
    if not loaded:
        return
    total_w = len(loaded) * icon_size + (len(loaded) - 1) * gap
    start_x = cx - total_w // 2
    for idx, img in enumerate(loaded):
        ix = start_x + idx * (icon_size + gap)
        iy = cy - img.height // 2
        canvas.alpha_composite(img, (ix, iy))


FONT_ITALIC_CANDIDATES = (
    r"C:\Windows\Fonts\segoeuii.ttf",
    r"C:\Windows\Fonts\ariali.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
)
FONT_SCRIPT_CANDIDATES = (
    r"C:\Windows\Fonts\segoepr.ttf",
    r"C:\Windows\Fonts\segoesc.ttf",
    r"C:\Windows\Fonts\segoeuii.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
)


@dataclass(frozen=True)
class SocialCanvasLayers:
    bg_path: Path
    float_a_path: Path
    float_b_path: Path
    title_path: Path | None
    card_path: Path | None
    info_path: Path | None
    cta_btn_path: Path | None
    progress_path: Path | None
    progress_box: tuple[int, int, int, int] | None
    media_box: tuple[int, int, int, int] | None
    heart_path: Path | None = None
    heart_mini_path: Path | None = None
    heart_pos: tuple[int, int] | None = None


def _load_italic_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in FONT_ITALIC_CANDIDATES:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=max(10, size))
            except OSError:
                continue
    return _load_font(size, bold=False)


def _load_script_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in FONT_SCRIPT_CANDIDATES:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=max(10, size))
            except OSError:
                continue
    return _load_italic_font(size)


def _draw_graph_grid(
    img: Image.Image,
    *,
    bg_rgb: tuple[int, int, int],
    is_light_bg: bool,
    step: int,
    bg_pattern: str = "dots-classic",
    accent_rgb: tuple[int, int, int] = (225, 48, 108),
) -> None:
    """Vẽ nền poster Social Media theo 4 Visual DNA pattern."""
    draw = ImageDraw.Draw(img, "RGBA")
    width, height = img.size
    line_rgb = (
        _mix(bg_rgb, (15, 23, 42), 0.075) if is_light_bg else _mix(bg_rgb, (255, 255, 255), 0.08)
    )
    line_col = _rgba(line_rgb, 255)
    soft_acc = (*accent_rgb, 34 if is_light_bg else 46)

    if bg_pattern == "blueprint-grid":
        fine = max(28, step // 2)
        for idx, x in enumerate(range(fine, width, fine)):
            col = (*accent_rgb, 48) if idx % 2 == 1 else line_col
            draw.line([(x, 0), (x, height)], fill=col, width=1)
        for idx, y in enumerate(range(fine, height, fine)):
            col = (*accent_rgb, 48) if idx % 2 == 1 else line_col
            draw.line([(0, y), (width, y)], fill=col, width=1)
    elif bg_pattern == "diagonal-stripes":
        stripe_step = max(32, round(step * 0.65))
        for offset in range(-height, width + height, stripe_step):
            draw.line([(offset, 0), (offset - height, height)], fill=line_col, width=2)
        r = max(120, step * 2)
        draw.ellipse((width - r, -r // 2, width + r // 2, r), fill=soft_acc)
        draw.ellipse((-r // 2, height - r, r, height + r // 2), fill=soft_acc)
    elif bg_pattern == "clean-framed":
        pad1 = max(18, round(step * 0.25))
        pad2 = pad1 + max(10, round(step * 0.14))
        draw.rounded_rectangle(
            (pad1, pad1, width - pad1, height - pad1),
            radius=max(16, round(step * 0.3)),
            outline=line_col,
            width=2,
        )
        draw.rounded_rectangle(
            (pad2, pad2, width - pad2, height - pad2),
            radius=max(12, round(step * 0.24)),
            outline=(*accent_rgb, 65),
            width=1,
        )
    else:
        for x in range(step, width, step):
            draw.line([(x, 0), (x, height)], fill=line_col, width=1)
        for y in range(step, height, step):
            draw.line([(0, y), (width, y)], fill=line_col, width=1)


def _draw_floating_card(
    canvas: Image.Image,
    box: tuple[int, int, int, int],
    *,
    fill: tuple[int, int, int],
    is_light_bg: bool,
    radius: int,
    scale: float,
) -> None:
    """Thẻ Instagram Post nổi với bóng đổ tán mịn sâu (soft ambient shadow)."""
    x, y, w, h = box
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    spread = round(6 * scale)
    dy = round(16 * scale)
    s_alpha = 64 if is_light_bg else 115
    sd.rounded_rectangle(
        (x - spread, y + dy - spread // 2, x + w + spread, y + h + dy + spread),
        radius=radius + spread,
        fill=(15, 18, 28, s_alpha),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=max(12, round(28 * scale))))
    canvas.alpha_composite(shadow)

    cd = ImageDraw.Draw(canvas)
    border_col = (226, 232, 240, 255) if is_light_bg else (255, 255, 255, 42)
    cd.rounded_rectangle(
        (x, y, x + w, y + h), radius=radius, fill=_rgba(fill), outline=border_col, width=2
    )


def _draw_ig_story_avatar(
    canvas: Image.Image,
    *,
    cx: int,
    cy: int,
    radius: int,
    initial: str,
    inner_bg: tuple[int, int, int],
    card_bg: tuple[int, int, int],
    scale: float,
) -> None:
    """Vẽ avatar vòng tròn gradient đa sắc chuẩn Instagram Story (vàng -> cam -> hồng -> tím)."""
    ring_w = max(3, round(4.2 * scale))
    gap_w = max(2, round(3.0 * scale))
    outer_r = radius + ring_w + gap_w
    size = outer_r * 2 + 6
    ring_img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    rc = size // 2

    stops = [
        (254, 218, 117),  # #FEDA75
        (250, 126, 30),  # #FA7E1E
        (214, 41, 118),  # #D62976
        (150, 47, 191),  # #962FBF
        (79, 91, 213),  # #4F5BD5
    ]
    px = ring_img.load()
    if px is not None:
        r_in_sq = (radius + gap_w) ** 2
        r_out_sq = outer_r**2
        for py in range(size):
            dy = py - rc
            for pxx in range(size):
                dx = pxx - rc
                d2 = dx * dx + dy * dy
                if r_in_sq <= d2 <= r_out_sq:
                    # Gradient chéo từ góc dưới-trái (vàng) lên góc trên-phải (tím)
                    t = (dx - dy) / (2.0 * outer_r) + 0.5
                    t = max(0.0, min(1.0, t))
                    pos = t * (len(stops) - 1)
                    i0 = min(len(stops) - 2, int(pos))
                    frac = pos - i0
                    c0, c1 = stops[i0], stops[i0 + 1]
                    r = round(c0[0] + (c1[0] - c0[0]) * frac)
                    g = round(c0[1] + (c1[1] - c0[1]) * frac)
                    b = round(c0[2] + (c1[2] - c0[2]) * frac)
                    px[pxx, py] = (r, g, b, 255)

    canvas.alpha_composite(ring_img, (cx - rc, cy - rc))
    draw = ImageDraw.Draw(canvas)
    draw.ellipse(
        (cx - radius - gap_w, cy - radius - gap_w, cx + radius + gap_w, cy + radius + gap_w),
        fill=_rgba(card_bg),
    )
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=_rgba(inner_bg))
    draw.text(
        (cx, cy),
        initial,
        font=_load_font(max(14, round(radius * 1.05)), bold=True),
        fill=_rgba(
            _hex_rgb(contrast_text_for(f"#{inner_bg[0]:02X}{inner_bg[1]:02X}{inner_bg[2]:02X}"))
        ),
        anchor="mm",
    )


def _draw_heart(
    draw: ImageDraw.ImageDraw,
    *,
    cx: int,
    cy: int,
    size: float,
    fill: tuple[int, int, int, int] | None,
    outline: tuple[int, int, int, int] | None = None,
    width: int = 3,
) -> None:
    """Vẽ icon trái tim Instagram mượt bằng phương trình tham số."""
    pts: list[tuple[float, float]] = []
    for step in range(44):
        t = (step / 44.0) * 2.0 * math.pi
        hx = 16.0 * (math.sin(t) ** 3)
        hy = -(13.0 * math.cos(t) - 5.0 * math.cos(2 * t) - 2.0 * math.cos(3 * t) - math.cos(4 * t))
        pts.append((cx + hx * size / 16.0, cy + hy * size / 16.0))
    if fill is not None:
        draw.polygon(pts, fill=fill)
    if outline is not None:
        draw.line(pts + [pts[0]], fill=outline, width=width, joint="curve")


def _save_heart_assets(output_dir: Path, scene_id: str, scale: float) -> tuple[Path, Path]:
    """Tạo 2 ảnh PNG tim đỏ chuẩn Instagram: tim chính bật nảy + tim nhỏ bay lên mờ dần."""
    heart_path = output_dir / f"{scene_id}_sm_heart.png"
    mini_path = output_dir / f"{scene_id}_sm_heart_mini.png"
    big_sz = max(36, round(54 * scale))
    big = Image.new("RGBA", (big_sz, big_sz), (0, 0, 0, 0))
    _draw_heart(
        ImageDraw.Draw(big),
        cx=big_sz // 2,
        cy=big_sz // 2,
        size=round(20 * scale),
        fill=(237, 73, 86, 255),
    )
    big.save(heart_path, format="PNG")

    mini_sz = max(28, round(40 * scale))
    mini = Image.new("RGBA", (mini_sz, mini_sz), (0, 0, 0, 0))
    _draw_heart(
        ImageDraw.Draw(mini),
        cx=mini_sz // 2,
        cy=mini_sz // 2,
        size=round(14 * scale),
        fill=(237, 73, 86, 240),
    )
    mini.save(mini_path, format="PNG")
    return heart_path, mini_path


def _draw_ig_action_bar(
    draw: ImageDraw.ImageDraw,
    *,
    x: int,
    y: int,
    w: int,
    scale: float,
    ink_rgb: tuple[int, int, int],
    center_script: str = "Tap here",
    filled_bookmark: bool = False,
    filled_heart: bool = True,
) -> tuple[int, int]:
    """Thanh tương tác chuẩn Instagram: Tim (outline/đỏ đầy), Bình luận, Chia sẻ, Bookmark."""
    cy = y + round(22 * scale)
    lw = max(2, round(3.4 * scale))
    stroke = _rgba(ink_rgb, 230)

    # 1. Tim Instagram: outline khi chờ Heart Pop, đỏ đầy (#ED4956) khi tĩnh
    hx = x + round(22 * scale)
    if filled_heart:
        _draw_heart(draw, cx=hx, cy=cy, size=round(18 * scale), fill=(237, 73, 86, 255))
    else:
        _draw_heart(
            draw,
            cx=hx,
            cy=cy,
            size=round(18 * scale),
            fill=None,
            outline=stroke,
            width=lw,
        )

    # 2. Bong bóng bình luận (vòng tròn + đuôi góc dưới-phải)
    cx2 = hx + round(64 * scale)
    cr = round(16 * scale)
    draw.ellipse((cx2 - cr, cy - cr, cx2 + cr, cy + cr), outline=stroke, width=lw)
    draw.polygon(
        [
            (cx2 + round(7 * scale), cy + round(10 * scale)),
            (cx2 + round(17 * scale), cy + round(17 * scale)),
            (cx2 + round(13 * scale), cy + round(5 * scale)),
        ],
        fill=_rgba(ink_rgb, 230),
    )

    # 3. Máy bay giấy chia sẻ
    sx = cx2 + round(62 * scale)
    r_s = round(17 * scale)
    p_top = (sx + r_s, cy - round(13 * scale))
    p_left = (sx - r_s, cy - round(5 * scale))
    p_mid = (sx - round(2 * scale), cy + round(2 * scale))
    p_bot = (sx + round(4 * scale), cy + round(16 * scale))
    draw.polygon([p_left, p_top, p_bot, p_mid], outline=stroke, width=lw)
    draw.line([p_top, p_mid], fill=stroke, width=lw)

    # 4. Chữ ký tay / micro script tinh tế ở giữa (giống "Tap here" trong ảnh mẫu 2)
    if center_script:
        script_col = _rgba(ink_rgb, 180)
        draw.text(
            (x + round(w * 0.54), cy + round(2 * scale)),
            center_script,
            font=_load_script_font(round(24 * scale)),
            fill=script_col,
            anchor="mm",
        )

    # 5. Bookmark bên phải
    bx = x + w - round(22 * scale)
    bw = round(24 * scale)
    bh = round(30 * scale)
    bm_pts = [
        (bx - bw // 2, cy - bh // 2),
        (bx + bw // 2, cy - bh // 2),
        (bx + bw // 2, cy + bh // 2),
        (bx, cy + round(bh * 0.14)),
        (bx - bw // 2, cy + bh // 2),
    ]
    if filled_bookmark:
        draw.polygon(bm_pts, fill=stroke)
    else:
        draw.polygon(bm_pts, outline=stroke, width=lw)
    return (hx, cy)


def _draw_ig_bottom_nav(
    draw: ImageDraw.ImageDraw,
    *,
    x: int,
    y: int,
    w: int,
    scale: float,
    ink_rgb: tuple[int, int, int],
) -> None:
    """Thanh điều hướng 5 icon tối giản chuẩn Instagram (Home, Search, Plus, Heart, Profile)."""
    cy = y + round(26 * scale)
    lw = max(2, round(3.0 * scale))
    stroke = _rgba(ink_rgb, 235)
    cols = [x + round(w * frac) for frac in (0.10, 0.30, 0.50, 0.70, 0.90)]
    r = round(14 * scale)

    # 1. Home (filled)
    hx = cols[0]
    draw.polygon(
        [
            (hx, cy - r - 2),
            (hx + r + 2, cy - 2),
            (hx + r - 2, cy - 2),
            (hx + r - 2, cy + r),
            (hx - r + 2, cy + r),
            (hx - r + 2, cy - 2),
            (hx - r - 2, cy - 2),
        ],
        fill=stroke,
    )

    # 2. Search
    sx = cols[1]
    sr = round(11 * scale)
    draw.ellipse((sx - sr - 2, cy - sr - 2, sx + sr - 2, cy + sr - 2), outline=stroke, width=lw)
    draw.line([(sx + sr - 5, cy + sr - 5), (sx + r + 1, cy + r + 1)], fill=stroke, width=lw + 1)

    # 3. Plus box
    px = cols[2]
    draw.rounded_rectangle(
        (px - r, cy - r, px + r, cy + r), radius=round(6 * scale), outline=stroke, width=lw
    )
    draw.line([(px - round(6 * scale), cy), (px + round(6 * scale), cy)], fill=stroke, width=lw)
    draw.line([(px, cy - round(6 * scale)), (px, cy + round(6 * scale))], fill=stroke, width=lw)

    # 4. Outline Heart
    _draw_heart(
        draw, cx=cols[3], cy=cy, size=round(14 * scale), fill=None, outline=stroke, width=lw
    )

    # 5. Profile
    ux = cols[4]
    hr = round(6 * scale)
    draw.ellipse((ux - hr, cy - r, ux + hr, cy - r + hr * 2), outline=stroke, width=lw)
    draw.arc(
        (ux - r, cy - round(1 * scale), ux + r, cy + r + round(10 * scale)),
        180,
        360,
        fill=stroke,
        width=lw,
    )


def _draw_cursor_sparkle(
    draw: ImageDraw.ImageDraw,
    *,
    x: int,
    y: int,
    scale: float,
    ink_rgb: tuple[int, int, int],
) -> None:
    """Vẽ con trỏ chuột click + tia tỏa sắc nét giống mẫu Instagram Story Poster."""
    col = _rgba(ink_rgb, 240)
    # Mũi tên con trỏ nghiêng góc trên-trái
    pts = [
        (x, y),
        (x + round(6 * scale), y + round(28 * scale)),
        (x + round(13 * scale), y + round(20 * scale)),
        (x + round(22 * scale), y + round(30 * scale)),
        (x + round(27 * scale), y + round(25 * scale)),
        (x + round(18 * scale), y + round(15 * scale)),
        (x + round(27 * scale), y + round(12 * scale)),
    ]
    draw.polygon(pts, fill=col)

    # 5 tia click ngắn bao quanh đầu con trỏ
    lw = max(2, round(2.6 * scale))
    for angle_deg in (-160, -125, -90, -50, 155):
        rad = math.radians(angle_deg)
        r0 = round(10 * scale)
        r1 = round(18 * scale)
        draw.line(
            [
                (x + math.cos(rad) * r0, y + math.sin(rad) * r0),
                (x + math.cos(rad) * r1, y + math.sin(rad) * r1),
            ],
            fill=col,
            width=lw,
        )


def _draw_three_dots(
    draw: ImageDraw.ImageDraw,
    *,
    cx: int,
    cy: int,
    scale: float,
    ink_rgb: tuple[int, int, int],
) -> None:
    r = max(2, round(3.2 * scale))
    gap = round(11 * scale)
    col = _rgba(ink_rgb, 185)
    for dy in (-gap, 0, gap):
        draw.ellipse((cx - r, cy + dy - r, cx + r, cy + dy + r), fill=col)


def _draw_up_chevron(
    draw: ImageDraw.ImageDraw,
    *,
    cx: int,
    cy: int,
    scale: float,
    ink_rgb: tuple[int, int, int],
) -> None:
    w = round(14 * scale)
    h = round(8 * scale)
    draw.line(
        [(cx - w, cy + h), (cx, cy - h), (cx + w, cy + h)],
        fill=_rgba(ink_rgb, 220),
        width=max(2, round(4.0 * scale)),
        joint="curve",
    )


def _draw_verified_tick(
    draw: ImageDraw.ImageDraw,
    *,
    cx: int,
    cy: int,
    r: int,
) -> None:
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(29, 155, 240, 255))
    lw = max(2, round(r * 0.22))
    draw.line(
        [
            (cx - round(r * 0.42), cy + round(r * 0.04)),
            (cx - round(r * 0.10), cy + round(r * 0.36)),
            (cx + round(r * 0.45), cy - round(r * 0.32)),
        ],
        fill=(255, 255, 255, 255),
        width=lw,
    )


def _split_display_label(badge: str, fallback: str) -> list[str]:
    clean = (badge or fallback).strip()
    words = [w for w in clean.split() if w]
    if len(words) >= 2:
        mid = max(1, len(words) // 2)
        return [" ".join(words[:mid]), " ".join(words[mid:])]
    if len(clean) >= 7:
        cut = len(clean) // 2
        return [clean[:cut], clean[cut:]]
    return [clean or fallback]


def _make_hashtags(badge: str, product_name: str, domain: str) -> str:
    def _slug(raw: str) -> str:
        parts = [ch for ch in raw.title() if ch.isalnum()]
        return "".join(parts)[:18]

    t1 = _slug(badge or "Review")
    t2 = _slug(product_name or domain.split(".")[0])
    tags = [f"#{t}" for t in (t1, t2) if t]
    if not tags:
        return "#ProductStory #Review"
    return "  ".join(dict.fromkeys(tags))


def build_social_media_layers(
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
) -> SocialCanvasLayers:
    """Sinh lớp RGBA Social Media đa bố cục (6 layout) phong cách Instagram Story Poster."""
    del is_video_media
    output_dir.mkdir(parents=True, exist_ok=True)
    is_portrait = height > width
    scale = (width / 1080.0) if is_portrait else (height / 1080.0)
    layout = layout_plan.layout if layout_plan is not None else "hero-hook"
    heart_path: Path | None = None
    heart_mini_path: Path | None = None
    if template_effects:
        heart_path, heart_mini_path = _save_heart_assets(output_dir, scene_id, scale)

    bg_rgb = _hex_rgb(bg_hex, "#FFFFFF")
    accent_rgb = _hex_rgb(accent_hex, "#E1306C")
    card_rgb = _hex_rgb(card_hex, "#FFFFFF")
    is_light_bg = relative_luminance(bg_hex) > 0.42
    is_light_card = relative_luminance(card_hex) > 0.42

    ink_rgb = (15, 15, 18) if is_light_bg else (248, 250, 252)
    muted_ink = (75, 85, 99) if is_light_bg else (203, 213, 225)
    card_ink = (15, 15, 18) if is_light_card else (248, 250, 252)
    card_muted = (100, 116, 139) if is_light_card else (186, 198, 214)
    card_matches_accent = contrast_ratio_hex(f"#{card_hex}", f"#{accent_hex}") < 2.2
    card_accent_rgb = card_ink if card_matches_accent else accent_rgb

    pill_bg = (15, 15, 18) if is_light_bg else (248, 250, 252)
    pill_fg = (255, 255, 255) if is_light_bg else (15, 15, 18)

    domain = _domain_label(website_url, product_name)
    url_chip_text = f"https://{domain}"
    highlights = _extract_highlights(scene, override, narration, headline)
    scene_role = str(scene.get("role") or "").strip().lower()
    is_cta = scene_role == "cta" or (scene_total > 1 and scene_index >= scene_total)
    icon_offset = layout_plan.icon_offset if layout_plan is not None else 0
    bg_pattern = layout_plan.bg_pattern if layout_plan is not None else "dots-classic"
    primary_icon, secondary_icon = _pick_scene_icons(
        scene_role, badge, headline, narration, scene_index + icon_offset
    )

    bg_path = output_dir / f"{scene_id}_sm_bg.png"
    float_a_path = output_dir / f"{scene_id}_sm_fa.png"
    float_b_path = output_dir / f"{scene_id}_sm_fb.png"
    title_path = output_dir / f"{scene_id}_sm_title.png"
    card_path = output_dir / f"{scene_id}_sm_card.png"
    info_path = output_dir / f"{scene_id}_sm_info.png"
    cta_btn_path = output_dir / f"{scene_id}_sm_cta.png"
    progress_path = output_dir / f"{scene_id}_sm_prog.png"

    # 1. NỀN POSTER SOCIAL MEDIA (4 Visual DNA)
    bg_img = Image.new("RGBA", (width, height), _rgba(bg_rgb))
    _draw_graph_grid(
        bg_img,
        bg_rgb=bg_rgb,
        is_light_bg=is_light_bg,
        step=max(48, round(86 * scale)),
        bg_pattern=bg_pattern,
        accent_rgb=accent_rgb,
    )
    bg_draw = ImageDraw.Draw(bg_img)

    # Layer bay nhẹ (con trỏ chuột click + nhịp thở tinh tế — không rác khung hình)
    fa_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    fb_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    fa_draw = ImageDraw.Draw(fa_img)

    if is_portrait:
        pad_x = round(74 * scale)

        # Thanh tiến trình Instagram Stories mỏng tinh tế ở trên cùng
        seg_y = round(42 * scale)
        seg_h = max(4, round(6 * scale))
        seg_gap = round(10 * scale)
        seg_total = max(1, scene_total)
        seg_w = (width - pad_x * 2 - seg_gap * (seg_total - 1)) // seg_total
        active_seg_box: tuple[int, int, int, int] | None = None
        track_col = _rgba(_mix(ink_rgb, bg_rgb, 0.86))
        done_col = _rgba(ink_rgb, 215)
        for i in range(seg_total):
            sx = pad_x + i * (seg_w + seg_gap)
            bg_draw.rounded_rectangle(
                (sx, seg_y, sx + seg_w, seg_y + seg_h), radius=seg_h // 2, fill=track_col
            )
            if i < scene_index - 1:
                bg_draw.rounded_rectangle(
                    (sx, seg_y, sx + seg_w, seg_y + seg_h), radius=seg_h // 2, fill=done_col
                )
            elif i == scene_index - 1:
                active_seg_box = (sx, seg_y, seg_w, seg_h)

        if active_seg_box is not None:
            p_img = Image.new("RGBA", (active_seg_box[2], active_seg_box[3]), (0, 0, 0, 0))
            ImageDraw.Draw(p_img).rounded_rectangle(
                (0, 0, active_seg_box[2], active_seg_box[3]),
                radius=active_seg_box[3] // 2,
                fill=_rgba(accent_rgb),
            )
            p_img.save(progress_path, format="PNG")

        # Micro header 2 bên giống ảnh mẫu 2 ("Daily Product Story" | "Review Poster")
        meta_y = round(92 * scale)
        font_micro = _load_font(round(23 * scale), bold=False)
        bg_draw.text(
            (pad_x, meta_y),
            "Daily Product Story",
            font=font_micro,
            fill=_rgba(muted_ink),
            anchor="la",
        )
        bg_draw.text(
            (width - pad_x, meta_y),
            "Review Poster",
            font=font_micro,
            fill=_rgba(muted_ink),
            anchor="ra",
        )
        bg_img.save(bg_path, format="PNG")

        # --- LAYOUT: STAT CALLOUT (THẺ CHỈ SỐ INSTAGRAM NỔI BẬT + CHỨNG MINH SẢN PHẨM) ---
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
            card_x = pad_x
            card_w = width - pad_x * 2

            # Top strip: handle + URL pill
            title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            t_draw = ImageDraw.Draw(title_img)
            font_url = _load_italic_font(round(22 * scale))
            url_pill_w = min(
                round(420 * scale),
                int(t_draw.textlength(url_chip_text, font=font_url)) + round(44 * scale),
            )
            url_pill_h = round(44 * scale)
            py0 = round(144 * scale)
            t_draw.rounded_rectangle(
                (pad_x, py0, pad_x + url_pill_w, py0 + url_pill_h),
                radius=url_pill_h // 2,
                fill=_rgba(pill_bg),
            )
            t_draw.text(
                (pad_x + url_pill_w // 2, py0 + url_pill_h // 2),
                url_chip_text,
                font=font_url,
                fill=_rgba(pill_fg),
                anchor="mm",
            )
            t_draw.text(
                (width - pad_x, py0 + url_pill_h // 2),
                f"{scene_index:02d}/{scene_total:02d}",
                font=_load_font(round(30 * scale), bold=True),
                fill=_rgba(ink_rgb),
                anchor="rm",
            )
            title_img.save(title_path, format="PNG")

            # Thẻ Stat Callout nổi giữa khung
            info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            stat_y = round(228 * scale)
            stat_h = round(540 * scale) if media_size is not None else round(960 * scale)
            _draw_floating_card(
                info_img,
                (card_x, stat_y, card_w, stat_h),
                fill=card_rgb,
                is_light_bg=is_light_bg,
                radius=round(30 * scale),
                scale=scale,
            )
            idraw = ImageDraw.Draw(info_img)
            # Tag góc trên thẻ
            tag_txt = (badge or ui_label("metric")).upper()[:22]
            font_tag = _load_font(round(23 * scale), bold=True)
            tw = int(idraw.textlength(tag_txt, font=font_tag)) + round(40 * scale)
            th = round(42 * scale)
            ty_pill = stat_y + round(38 * scale)
            idraw.rounded_rectangle(
                (width // 2 - tw // 2, ty_pill, width // 2 + tw // 2, ty_pill + th),
                radius=th // 2,
                fill=_rgba(_mix(card_rgb, card_accent_rgb, 0.16)),
            )
            idraw.text(
                (width // 2, ty_pill + th // 2),
                tag_txt,
                font=font_tag,
                fill=_rgba(card_accent_rgb),
                anchor="mm",
            )
            # Con số siêu lớn chính giữa
            stat_sz = round(
                (176 if len(stat_val) <= 4 else 144 if len(stat_val) <= 6 else 112) * scale
            )
            font_big = _load_font(stat_sz, bold=True)
            big_y = ty_pill + th + round((34 if media_size is not None else 92) * scale)
            idraw.text(
                (width // 2, big_y),
                stat_val,
                font=font_big,
                fill=_rgba(card_accent_rgb),
                anchor="ma",
            )
            lbl_y = big_y + round(stat_sz * 1.12)
            font_lbl = _load_font(round(42 * scale), bold=True)
            lbl_lines = _wrap_text(idraw, stat_lbl, font_lbl, card_w - round(92 * scale), 2)
            for idx, line in enumerate(lbl_lines):
                idraw.text(
                    (width // 2, lbl_y + idx * round(52 * scale)),
                    line,
                    font=font_lbl,
                    fill=_rgba(card_ink),
                    anchor="ma",
                )
            sub_y = lbl_y + len(lbl_lines) * round(52 * scale) + round(14 * scale)
            font_sub = _load_font(round(25 * scale), bold=False)
            for idx, line in enumerate(
                _wrap_text(idraw, highlights[0], font_sub, card_w - round(112 * scale), 2)
            ):
                if sub_y + idx * round(34 * scale) < stat_y + stat_h - round(88 * scale):
                    idraw.text(
                        (width // 2, sub_y + idx * round(34 * scale)),
                        line,
                        font=font_sub,
                        fill=_rgba(card_muted),
                        anchor="ma",
                    )

            heart_pos_stat: tuple[int, int] | None = None
            if media_size is None:
                act_y = stat_y + stat_h - round(92 * scale)
                idraw.line(
                    [
                        (card_x + round(28 * scale), act_y - round(16 * scale)),
                        (card_x + card_w - round(28 * scale), act_y - round(16 * scale)),
                    ],
                    fill=_rgba(_mix(card_ink, card_rgb, 0.88)),
                    width=2,
                )
                heart_pos_stat = _draw_ig_action_bar(
                    idraw,
                    x=card_x + round(36 * scale),
                    y=act_y,
                    w=card_w - round(72 * scale),
                    scale=scale,
                    ink_rgb=card_ink,
                    center_script="Verified",
                    filled_bookmark=False,
                    filled_heart=not template_effects,
                )
            info_img.save(info_path, format="PNG")

            _paste_social_icon(
                fa_img,
                primary_icon,
                cx=card_x + card_w - round(14 * scale),
                cy=stat_y + round(10 * scale),
                size=round(84 * scale),
                rotate=10.0,
            )
            _paste_social_icon(
                fb_img,
                secondary_icon,
                cx=card_x + round(16 * scale),
                cy=stat_y + stat_h - round(12 * scale),
                size=round(70 * scale),
                rotate=-10.0,
            )
            fa_img.save(float_a_path, format="PNG")
            fb_img.save(float_b_path, format="PNG")

            if media_size is None:
                return SocialCanvasLayers(
                    bg_path=bg_path,
                    float_a_path=float_a_path,
                    float_b_path=float_b_path,
                    title_path=title_path,
                    card_path=None,
                    info_path=info_path,
                    cta_btn_path=None,
                    progress_path=progress_path if active_seg_box else None,
                    progress_box=active_seg_box,
                    media_box=None,
                    heart_path=heart_path,
                    heart_mini_path=heart_mini_path,
                    heart_pos=heart_pos_stat if template_effects else None,
                )

            # Khung IG Post chứng minh gọn bên dưới thẻ Stat
            card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            src_w, src_h = media_size
            pad_in = round(22 * scale)
            act_h = round(84 * scale)
            mc_y = stat_y + stat_h + round(34 * scale)
            mc_avail = round(1424 * scale) - mc_y
            fit_w, fit_h = _fit_box(
                src_w,
                src_h,
                card_w - pad_in * 2,
                max(round(260 * scale), mc_avail - act_h - pad_in * 2),
            )
            mc_h = pad_in + fit_h + act_h
            _draw_floating_card(
                card_img,
                (card_x, mc_y, card_w, mc_h),
                fill=card_rgb,
                is_light_bg=is_light_bg,
                radius=round(26 * scale),
                scale=scale,
            )
            cd = ImageDraw.Draw(card_img)
            mx = card_x + (card_w - fit_w) // 2
            my = mc_y + pad_in
            cd.rounded_rectangle(
                (mx - 2, my - 2, mx + fit_w + 2, my + fit_h + 2),
                radius=round(14 * scale),
                outline=_rgba(_mix(card_ink, card_rgb, 0.85)),
                width=2,
            )
            heart_pos_stat = _draw_ig_action_bar(
                cd,
                x=card_x + round(34 * scale),
                y=my + fit_h + round(20 * scale),
                w=card_w - round(68 * scale),
                scale=scale,
                ink_rgb=card_ink,
                center_script="Verified",
                filled_bookmark=False,
                filled_heart=not template_effects,
            )
            card_img.save(card_path, format="PNG")
            return SocialCanvasLayers(
                bg_path=bg_path,
                float_a_path=float_a_path,
                float_b_path=float_b_path,
                title_path=title_path,
                card_path=card_path,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=progress_path if active_seg_box else None,
                progress_box=active_seg_box,
                media_box=(mx, my, fit_w, fit_h),
                heart_path=heart_path,
                heart_mini_path=heart_mini_path,
                heart_pos=heart_pos_stat if template_effects else None,
            )

        # --- LAYOUT: BROWSER FOCUS (KHUNG REELS/STORY TẬP TRUNG MEDIA LỚN, KHÔNG FOOTER NẶNG) ---
        if layout == "browser-focus" and media_size is not None:
            card_x = pad_x
            card_w = width - pad_x * 2
            title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            t_draw = ImageDraw.Draw(title_img)
            font_hl = _load_font(round(52 * scale), bold=True)
            hl_lines = _wrap_text(t_draw, headline, font_hl, card_w - round(130 * scale), 2)
            hl_y = round(136 * scale)
            for idx, line in enumerate(hl_lines):
                t_draw.text(
                    (pad_x, hl_y + idx * round(60 * scale)),
                    line,
                    font=font_hl,
                    fill=_rgba(ink_rgb),
                    anchor="la",
                )
            t_draw.text(
                (width - pad_x, hl_y + round(14 * scale)),
                f"{scene_index:02d}/{scene_total:02d}",
                font=_load_font(round(28 * scale), bold=True),
                fill=_rgba(muted_ink),
                anchor="ra",
            )
            title_img.save(title_path, format="PNG")

            card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            src_w, src_h = media_size
            pad_in = round(22 * scale)
            post_hdr_h = round(84 * scale)
            post_act_h = round(148 * scale)
            zone_top = round(282 * scale)
            zone_bot = round(1418 * scale)
            max_mh = zone_bot - zone_top - post_hdr_h - post_act_h
            fit_w, fit_h = _fit_box(src_w, src_h, card_w - pad_in * 2, max_mh)
            fit_h = max(round(460 * scale), fit_h)
            card_h = post_hdr_h + fit_h + post_act_h
            card_y = zone_top + max(0, (zone_bot - zone_top - card_h) // 2)

            _paste_social_icon(
                fa_img,
                primary_icon,
                cx=card_x + card_w - round(14 * scale),
                cy=card_y - round(6 * scale),
                size=round(78 * scale),
                rotate=9.0,
            )
            fa_img.save(float_a_path, format="PNG")
            fb_img.save(float_b_path, format="PNG")

            _draw_floating_card(
                card_img,
                (card_x, card_y, card_w, card_h),
                fill=card_rgb,
                is_light_bg=is_light_bg,
                radius=round(30 * scale),
                scale=scale,
            )
            av_r = round(22 * scale)
            av_cx = card_x + round(34 * scale) + av_r
            av_cy = card_y + post_hdr_h // 2
            _draw_ig_story_avatar(
                card_img,
                cx=av_cx,
                cy=av_cy,
                radius=av_r,
                initial=(product_name[:1] or domain[:1] or "R").upper(),
                inner_bg=pill_bg,
                card_bg=card_rgb,
                scale=scale,
            )
            cd = ImageDraw.Draw(card_img)
            font_handle = _load_font(round(26 * scale), bold=True)
            hx = av_cx + av_r + round(16 * scale)
            cd.text((hx, av_cy), domain, font=font_handle, fill=_rgba(card_ink), anchor="lm")
            vx = hx + int(cd.textlength(domain, font=font_handle)) + round(14 * scale)
            _draw_verified_tick(cd, cx=vx, cy=av_cy, r=round(10 * scale))
            # Nhãn DEMO góc phải header
            demo_tag = (badge or "DEMO").upper()[:14]
            font_dt = _load_font(round(20 * scale), bold=True)
            dtw = int(cd.textlength(demo_tag, font=font_dt)) + round(28 * scale)
            dth = round(34 * scale)
            cd.rounded_rectangle(
                (
                    card_x + card_w - round(28 * scale) - dtw,
                    av_cy - dth // 2,
                    card_x + card_w - round(28 * scale),
                    av_cy + dth // 2,
                ),
                radius=dth // 2,
                fill=_rgba(_mix(card_rgb, accent_rgb, 0.16)),
            )
            cd.text(
                (card_x + card_w - round(28 * scale) - dtw // 2, av_cy),
                demo_tag,
                font=font_dt,
                fill=_rgba(accent_rgb),
                anchor="mm",
            )
            media_x = card_x + (card_w - fit_w) // 2
            media_y = card_y + post_hdr_h
            cd.rounded_rectangle(
                (media_x - 2, media_y - 2, media_x + fit_w + 2, media_y + fit_h + 2),
                radius=round(14 * scale),
                outline=_rgba(_mix(card_ink, card_rgb, 0.85)),
                width=2,
            )
            heart_pos_bf = _draw_ig_action_bar(
                cd,
                x=card_x + round(34 * scale),
                y=media_y + fit_h + round(22 * scale),
                w=card_w - round(68 * scale),
                scale=scale,
                ink_rgb=card_ink,
                center_script="Live Demo",
                filled_bookmark=False,
                filled_heart=not template_effects,
            )
            cap_y = media_y + fit_h + round(82 * scale)
            cap_txt = _wrap_text(
                cd,
                highlights[0],
                _load_font(round(25 * scale), bold=True),
                card_w - round(68 * scale),
                1,
            )
            if cap_txt:
                cd.text(
                    (card_x + round(34 * scale), cap_y),
                    cap_txt[0],
                    font=_load_font(round(25 * scale), bold=True),
                    fill=_rgba(card_muted),
                    anchor="la",
                )
            card_img.save(card_path, format="PNG")
            return SocialCanvasLayers(
                bg_path=bg_path,
                float_a_path=float_a_path,
                float_b_path=float_b_path,
                title_path=title_path,
                card_path=card_path,
                info_path=None,
                cta_btn_path=None,
                progress_path=progress_path if active_seg_box else None,
                progress_box=active_seg_box,
                media_box=(media_x, media_y, fit_w, fit_h),
                heart_path=heart_path,
                heart_mini_path=heart_mini_path,
                heart_pos=heart_pos_bf if template_effects else None,
            )

        # --- LAYOUT: SPLIT CHECKLIST (ĐẢO BỐ CỤC — CHECKLIST EDITORIAL TRÊN + IG POST DƯỚI) ---
        if layout == "split-checklist" and media_size is not None:
            card_x = pad_x
            card_w = width - pad_x * 2
            info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            idraw = ImageDraw.Draw(info_img)

            # Tiêu đề + vạch màu nhấn dọc bên trái + 2 viên thuốc checklist nổi phía trên
            hl_top = round(146 * scale)
            badge_str = (badge or ui_label("feature")).upper()[:20]
            font_bdg = _load_font(round(23 * scale), bold=True)
            bw = int(idraw.textlength(badge_str, font=font_bdg)) + round(38 * scale)
            bh = round(40 * scale)
            idraw.rounded_rectangle(
                (pad_x, hl_top, pad_x + bw, hl_top + bh), radius=bh // 2, fill=_rgba(pill_bg)
            )
            idraw.text(
                (pad_x + bw // 2, hl_top + bh // 2),
                badge_str,
                font=font_bdg,
                fill=_rgba(pill_fg),
                anchor="mm",
            )
            idraw.text(
                (width - pad_x, hl_top + bh // 2),
                f"{scene_index:02d}/{scene_total:02d}",
                font=_load_font(round(28 * scale), bold=True),
                fill=_rgba(muted_ink),
                anchor="rm",
            )
            font_hl = _load_font(round(56 * scale), bold=True)
            hl_lines = _wrap_text(idraw, headline, font_hl, card_w, 2)
            hy = hl_top + bh + round(22 * scale)
            for idx, line in enumerate(hl_lines):
                idraw.text(
                    (pad_x, hy + idx * round(64 * scale)),
                    line,
                    font=font_hl,
                    fill=_rgba(ink_rgb),
                    anchor="la",
                )
            pill_y = hy + len(hl_lines) * round(64 * scale) + round(26 * scale)
            font_pt = _load_font(round(27 * scale), bold=True)
            for pt in highlights[:2]:
                pt_lines = _wrap_text(idraw, pt, font_pt, card_w - round(92 * scale), 2)
                ph = max(round(74 * scale), len(pt_lines) * round(35 * scale) + round(30 * scale))
                _draw_floating_card(
                    info_img,
                    (pad_x, pill_y, card_w, ph),
                    fill=card_rgb,
                    is_light_bg=is_light_bg,
                    radius=round(20 * scale),
                    scale=scale * 0.6,
                )
                idraw = ImageDraw.Draw(info_img)
                r_dot = round(14 * scale)
                dcx = pad_x + round(34 * scale)
                dcy = pill_y + ph // 2
                idraw.ellipse(
                    (dcx - r_dot, dcy - r_dot, dcx + r_dot, dcy + r_dot), fill=_rgba(accent_rgb)
                )
                idraw.text(
                    (dcx, dcy),
                    "✓",
                    font=_load_font(round(18 * scale), bold=True),
                    fill=_rgba(_hex_rgb(contrast_text_for(f"#{accent_hex}"))),
                    anchor="mm",
                )
                ty0 = pill_y + (ph - len(pt_lines) * round(35 * scale)) // 2
                for li, pl in enumerate(pt_lines):
                    idraw.text(
                        (pad_x + round(64 * scale), ty0 + li * round(35 * scale)),
                        pl,
                        font=font_pt,
                        fill=_rgba(card_ink),
                        anchor="la",
                    )
                pill_y += ph + round(18 * scale)
            info_img.save(info_path, format="PNG")

            # Khung IG Post gọn phía dưới checklist
            card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            src_w, src_h = media_size
            pad_in = round(22 * scale)
            post_hdr_h = round(74 * scale)
            post_act_h = round(84 * scale)
            mc_y = max(pill_y + round(16 * scale), round(660 * scale))
            mc_avail = round(1422 * scale) - mc_y
            fit_w, fit_h = _fit_box(
                src_w,
                src_h,
                card_w - pad_in * 2,
                max(round(280 * scale), mc_avail - post_hdr_h - post_act_h),
            )
            mc_h = post_hdr_h + fit_h + post_act_h
            _draw_floating_card(
                card_img,
                (card_x, mc_y, card_w, mc_h),
                fill=card_rgb,
                is_light_bg=is_light_bg,
                radius=round(28 * scale),
                scale=scale,
            )
            av_r = round(19 * scale)
            av_cx = card_x + round(32 * scale) + av_r
            av_cy = mc_y + post_hdr_h // 2
            _draw_ig_story_avatar(
                card_img,
                cx=av_cx,
                cy=av_cy,
                radius=av_r,
                initial=(product_name[:1] or domain[:1] or "R").upper(),
                inner_bg=pill_bg,
                card_bg=card_rgb,
                scale=scale * 0.9,
            )
            cd = ImageDraw.Draw(card_img)
            cd.text(
                (av_cx + av_r + round(14 * scale), av_cy),
                domain,
                font=_load_font(round(24 * scale), bold=True),
                fill=_rgba(card_ink),
                anchor="lm",
            )
            mx = card_x + (card_w - fit_w) // 2
            my = mc_y + post_hdr_h
            cd.rounded_rectangle(
                (mx - 2, my - 2, mx + fit_w + 2, my + fit_h + 2),
                radius=round(14 * scale),
                outline=_rgba(_mix(card_ink, card_rgb, 0.85)),
                width=2,
            )
            heart_pos_sc = _draw_ig_action_bar(
                cd,
                x=card_x + round(32 * scale),
                y=my + fit_h + round(20 * scale),
                w=card_w - round(64 * scale),
                scale=scale,
                ink_rgb=card_ink,
                center_script="Highlights",
                filled_bookmark=False,
                filled_heart=not template_effects,
            )
            card_img.save(card_path, format="PNG")
            _paste_social_icon(
                fa_img,
                primary_icon,
                cx=card_x + card_w - round(16 * scale),
                cy=mc_y - round(6 * scale),
                size=round(74 * scale),
                rotate=10.0,
            )
            fa_img.save(float_a_path, format="PNG")
            fb_img.save(float_b_path, format="PNG")
            return SocialCanvasLayers(
                bg_path=bg_path,
                float_a_path=float_a_path,
                float_b_path=float_b_path,
                title_path=None,
                card_path=card_path,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=progress_path if active_seg_box else None,
                progress_box=active_seg_box,
                media_box=(mx, my, fit_w, fit_h),
                heart_path=heart_path,
                heart_mini_path=heart_mini_path,
                heart_pos=heart_pos_sc if template_effects else None,
            )

        # --- LAYOUT: COMPARE PRICING (2 THẺ SOCIAL SO SÁNH SONG SONG + MEDIA CHỨNG MINH) ---
        if layout == "compare-pricing":
            card_x = pad_x
            card_w = width - pad_x * 2
            title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            t_draw = ImageDraw.Draw(title_img)
            font_hl = _load_font(round(52 * scale), bold=True)
            hl_lines = _wrap_text(t_draw, headline, font_hl, card_w - round(130 * scale), 2)
            hl_y = round(140 * scale)
            for idx, line in enumerate(hl_lines):
                t_draw.text(
                    (pad_x, hl_y + idx * round(60 * scale)),
                    line,
                    font=font_hl,
                    fill=_rgba(ink_rgb),
                    anchor="la",
                )
            t_draw.text(
                (width - pad_x, hl_y + round(14 * scale)),
                f"{scene_index:02d}/{scene_total:02d}",
                font=_load_font(round(28 * scale), bold=True),
                fill=_rgba(muted_ink),
                anchor="ra",
            )
            title_img.save(title_path, format="PNG")

            pair = (
                layout_plan.compare_items
                if layout_plan is not None and layout_plan.compare_items is not None
                else (
                    (ui_label("starter"), highlights[0]),
                    (ui_label("pro"), highlights[1] if len(highlights) > 1 else headline),
                )
            )
            info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            cmp_y = round(296 * scale)
            cmp_h = round(430 * scale) if media_size is not None else round(680 * scale)
            gap_col = round(24 * scale)
            col_w = (card_w - gap_col) // 2
            acc_fg = _hex_rgb(contrast_text_for(f"#{accent_hex}"))
            for ci, (col_title, col_body) in enumerate(pair):
                cx = card_x + ci * (col_w + gap_col)
                _draw_floating_card(
                    info_img,
                    (cx, cmp_y, col_w, cmp_h),
                    fill=card_rgb,
                    is_light_bg=is_light_bg,
                    radius=round(26 * scale),
                    scale=scale * 0.85,
                )
                idraw = ImageDraw.Draw(info_img)
                if ci == 1:
                    idraw.rounded_rectangle(
                        (cx, cmp_y, cx + col_w, cmp_y + cmp_h),
                        radius=round(26 * scale),
                        outline=_rgba(accent_rgb),
                        width=max(3, round(4 * scale)),
                    )
                pill_fill_c = pill_bg if ci == 0 else accent_rgb
                pill_fg_c = pill_fg if ci == 0 else acc_fg
                p_font = _load_font(round(22 * scale), bold=True)
                pw = min(
                    col_w - round(36 * scale),
                    int(idraw.textlength(col_title[:18], font=p_font)) + round(32 * scale),
                )
                ph = round(42 * scale)
                py = cmp_y + round(28 * scale)
                idraw.rounded_rectangle(
                    (cx + round(24 * scale), py, cx + round(24 * scale) + pw, py + ph),
                    radius=ph // 2,
                    fill=_rgba(pill_fill_c),
                )
                idraw.text(
                    (cx + round(24 * scale) + pw // 2, py + ph // 2),
                    col_title[:18],
                    font=p_font,
                    fill=_rgba(pill_fg_c),
                    anchor="mm",
                )
                b_font = _load_font(round(27 * scale), bold=True)
                by = py + ph + round(28 * scale)
                for li, bl in enumerate(
                    _wrap_text(idraw, col_body, b_font, col_w - round(48 * scale), 5)
                ):
                    idraw.text(
                        (cx + round(24 * scale), by + li * round(39 * scale)),
                        bl,
                        font=b_font,
                        fill=_rgba(card_ink),
                        anchor="la",
                    )
            info_img.save(info_path, format="PNG")

            _paste_social_icon(
                fa_img,
                primary_icon,
                cx=card_x + card_w - round(12 * scale),
                cy=cmp_y - round(10 * scale),
                size=round(78 * scale),
                rotate=10.0,
            )
            fa_img.save(float_a_path, format="PNG")
            fb_img.save(float_b_path, format="PNG")

            if media_size is None:
                return SocialCanvasLayers(
                    bg_path=bg_path,
                    float_a_path=float_a_path,
                    float_b_path=float_b_path,
                    title_path=title_path,
                    card_path=None,
                    info_path=info_path,
                    cta_btn_path=None,
                    progress_path=progress_path if active_seg_box else None,
                    progress_box=active_seg_box,
                    media_box=None,
                    heart_path=None,
                    heart_mini_path=None,
                    heart_pos=None,
                )

            card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            src_w, src_h = media_size
            pad_in = round(22 * scale)
            act_h = round(84 * scale)
            mc_y = cmp_y + cmp_h + round(34 * scale)
            mc_avail = round(1424 * scale) - mc_y
            fit_w, fit_h = _fit_box(
                src_w,
                src_h,
                card_w - pad_in * 2,
                max(round(260 * scale), mc_avail - act_h - pad_in),
            )
            mc_h = pad_in + fit_h + act_h
            _draw_floating_card(
                card_img,
                (card_x, mc_y, card_w, mc_h),
                fill=card_rgb,
                is_light_bg=is_light_bg,
                radius=round(28 * scale),
                scale=scale,
            )
            cd = ImageDraw.Draw(card_img)
            mx = card_x + (card_w - fit_w) // 2
            my = mc_y + pad_in
            cd.rounded_rectangle(
                (mx - 2, my - 2, mx + fit_w + 2, my + fit_h + 2),
                radius=round(14 * scale),
                outline=_rgba(_mix(card_ink, card_rgb, 0.85)),
                width=2,
            )
            heart_pos_cp = _draw_ig_action_bar(
                cd,
                x=card_x + round(32 * scale),
                y=my + fit_h + round(20 * scale),
                w=card_w - round(64 * scale),
                scale=scale,
                ink_rgb=card_ink,
                center_script="Compare",
                filled_bookmark=False,
                filled_heart=not template_effects,
            )
            card_img.save(card_path, format="PNG")
            return SocialCanvasLayers(
                bg_path=bg_path,
                float_a_path=float_a_path,
                float_b_path=float_b_path,
                title_path=title_path,
                card_path=card_path,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=progress_path if active_seg_box else None,
                progress_box=active_seg_box,
                media_box=(mx, my, fit_w, fit_h),
                heart_path=heart_path,
                heart_mini_path=heart_mini_path,
                heart_pos=heart_pos_cp if template_effects else None,
            )

        # --- TRƯỜNG HỢP CTA CLOSER HOẶC KHÔNG CÓ ẢNH/CLIP: THẺ SPOTLIGHT CHỮ + ICON / THẺ CTA ---
        if layout == "cta-closer" or media_size is None:
            is_cta = is_cta or layout == "cta-closer"
            cta_card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            card_x = round(74 * scale)
            card_w = width - card_x * 2
            card_h = round(1060 * scale)
            card_y = round(270 * scale)
            _draw_floating_card(
                cta_card_img,
                (card_x, card_y, card_w, card_h),
                fill=card_rgb,
                is_light_bg=is_light_bg,
                radius=round(28 * scale),
                scale=scale,
            )
            cd = ImageDraw.Draw(cta_card_img)

            # Top Instagram app bar
            top_bar_y = card_y + round(56 * scale)
            cd.text(
                (card_x + round(44 * scale), top_bar_y),
                domain,
                font=_load_script_font(round(36 * scale)),
                fill=_rgba(card_ink),
                anchor="lm",
            )
            _draw_three_dots(
                cd,
                cx=card_x + card_w - round(44 * scale),
                cy=top_bar_y,
                scale=scale,
                ink_rgb=card_ink,
            )
            cd.line(
                [
                    (card_x + round(24 * scale), card_y + round(106 * scale)),
                    (card_x + card_w - round(24 * scale), card_y + round(106 * scale)),
                ],
                fill=_rgba(_mix(card_ink, card_rgb, 0.88)),
                width=2,
            )

            if not is_cta:
                # Thẻ Spotlight không dùng ảnh/clip: Icon lớn + Badge + Tiêu đề đậm + 2 ý nổi bật
                emblem_cy = card_y + round(232 * scale)
                halo_r = round(84 * scale)
                halo_fill = _mix(card_rgb, accent_rgb, 0.12 if is_light_card else 0.24)
                cd.ellipse(
                    (
                        width // 2 - halo_r,
                        emblem_cy - halo_r,
                        width // 2 + halo_r,
                        emblem_cy + halo_r,
                    ),
                    fill=_rgba(halo_fill),
                    outline=_rgba(_mix(accent_rgb, card_rgb, 0.45)),
                    width=3,
                )
                pasted = _paste_social_icon(
                    cta_card_img,
                    primary_icon,
                    cx=width // 2,
                    cy=emblem_cy,
                    size=round(112 * scale),
                    rotate=0.0,
                    add_shadow=False,
                )
                if not pasted:
                    _draw_ig_story_avatar(
                        cta_card_img,
                        cx=width // 2,
                        cy=emblem_cy,
                        radius=round(58 * scale),
                        initial=(product_name[:1] or domain[:1] or "R").upper(),
                        inner_bg=pill_bg,
                        card_bg=card_rgb,
                        scale=scale * 1.25,
                    )
                cd = ImageDraw.Draw(cta_card_img)

                badge_txt = (badge or ui_label("highlight")).upper()[:24]
                font_bdg = _load_font(round(22 * scale), bold=True)
                bw = int(cd.textlength(badge_txt, font=font_bdg)) + round(44 * scale)
                bh = round(42 * scale)
                by = emblem_cy + halo_r + round(30 * scale)
                cd.rounded_rectangle(
                    (width // 2 - bw // 2, by, width // 2 + bw // 2, by + bh),
                    radius=bh // 2,
                    fill=_rgba(pill_bg),
                )
                cd.text(
                    (width // 2, by + bh // 2),
                    badge_txt,
                    font=font_bdg,
                    fill=_rgba(pill_fg),
                    anchor="mm",
                )

                font_hl = _load_font(round(52 * scale), bold=True)
                hl_lines = _wrap_text(cd, headline, font_hl, card_w - round(92 * scale), 3)
                hl_y = by + bh + round(34 * scale)
                for idx, line in enumerate(hl_lines):
                    cd.text(
                        (width // 2, hl_y + idx * round(64 * scale)),
                        line,
                        font=font_hl,
                        fill=_rgba(card_ink),
                        anchor="ma",
                    )

                # Các thẻ ý nổi bật gọn sạch bên trong Post
                pt_y = hl_y + len(hl_lines) * round(64 * scale) + round(34 * scale)
                font_pt = _load_font(round(26 * scale), bold=True)
                box_x = card_x + round(44 * scale)
                box_w = card_w - round(88 * scale)
                action_y = card_y + card_h - round(100 * scale)
                pill_fill = _mix(card_rgb, card_ink, 0.04 if is_light_card else 0.12)
                for pt in highlights[:2]:
                    pt_lines = _wrap_text(cd, pt, font_pt, box_w - round(76 * scale), 2)
                    box_h = max(
                        round(68 * scale), len(pt_lines) * round(36 * scale) + round(28 * scale)
                    )
                    if pt_y + box_h > action_y - round(26 * scale):
                        break
                    cd.rounded_rectangle(
                        (box_x, pt_y, box_x + box_w, pt_y + box_h),
                        radius=round(16 * scale),
                        fill=_rgba(pill_fill),
                        outline=_rgba(_mix(card_ink, card_rgb, 0.86)),
                        width=2,
                    )
                    dot_r = round(7 * scale)
                    dot_cx = box_x + round(28 * scale)
                    dot_cy = pt_y + box_h // 2
                    cd.ellipse(
                        (dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r),
                        fill=_rgba(accent_rgb),
                    )
                    text_top_y = pt_y + (box_h - len(pt_lines) * round(34 * scale)) // 2
                    for li, pl in enumerate(pt_lines):
                        cd.text(
                            (box_x + round(52 * scale), text_top_y + li * round(34 * scale)),
                            pl,
                            font=font_pt,
                            fill=_rgba(card_ink),
                            anchor="la",
                        )
                    pt_y += box_h + round(16 * scale)

                cd.line(
                    [
                        (card_x + round(24 * scale), action_y - round(16 * scale)),
                        (card_x + card_w - round(24 * scale), action_y - round(16 * scale)),
                    ],
                    fill=_rgba(_mix(card_ink, card_rgb, 0.88)),
                    width=2,
                )
                heart_pos_spot = _draw_ig_action_bar(
                    cd,
                    x=card_x + round(36 * scale),
                    y=action_y,
                    w=card_w - round(72 * scale),
                    scale=scale,
                    ink_rgb=card_ink,
                    center_script=f"{scene_index:02d}/{scene_total:02d}",
                    filled_bookmark=False,
                    filled_heart=not template_effects,
                )
                cta_card_img.save(card_path, format="PNG")

                _paste_social_icon(
                    fa_img,
                    secondary_icon,
                    cx=card_x + card_w - round(14 * scale),
                    cy=card_y + round(6 * scale),
                    size=round(88 * scale),
                    rotate=11.0,
                )
                _paste_social_icon(
                    fb_img,
                    primary_icon,
                    cx=card_x + round(18 * scale),
                    cy=card_y + card_h - round(12 * scale),
                    size=round(74 * scale),
                    rotate=-10.0,
                )
                fa_img.save(float_a_path, format="PNG")
                fb_img.save(float_b_path, format="PNG")

                return SocialCanvasLayers(
                    bg_path=bg_path,
                    float_a_path=float_a_path,
                    float_b_path=float_b_path,
                    title_path=None,
                    card_path=card_path,
                    info_path=None,
                    cta_btn_path=None,
                    progress_path=progress_path if active_seg_box else None,
                    progress_box=active_seg_box,
                    media_box=None,
                    heart_path=heart_path,
                    heart_mini_path=heart_mini_path,
                    heart_pos=heart_pos_spot if template_effects else None,
                )

            # Khung nội dung CTA giữa thẻ
            av_r = round(68 * scale)
            av_cy = card_y + round(235 * scale)
            _draw_ig_story_avatar(
                cta_card_img,
                cx=width // 2,
                cy=av_cy,
                radius=av_r,
                initial=(product_name[:1] or domain[:1] or "R").upper(),
                inner_bg=pill_bg,
                card_bg=card_rgb,
                scale=scale * 1.45,
            )
            cd = ImageDraw.Draw(cta_card_img)

            # Pill URL đen bóng sắc nét
            font_url = _load_italic_font(round(23 * scale))
            uw = int(cd.textlength(url_chip_text, font=font_url)) + round(44 * scale)
            uh = round(44 * scale)
            uy = av_cy + av_r + round(36 * scale)
            cd.rounded_rectangle(
                (width // 2 - uw // 2, uy, width // 2 + uw // 2, uy + uh),
                radius=uh // 2,
                fill=_rgba(pill_bg),
            )
            cd.text(
                (width // 2, uy + uh // 2),
                url_chip_text,
                font=font_url,
                fill=_rgba(pill_fg),
                anchor="mm",
            )

            # Tiêu đề CTA lớn đậm
            font_hl = _load_font(round(54 * scale), bold=True)
            hl_lines = _wrap_text(cd, headline, font_hl, card_w - round(96 * scale), 3)
            hl_y = uy + uh + round(38 * scale)
            for idx, line in enumerate(hl_lines):
                cd.text(
                    (width // 2, hl_y + idx * round(66 * scale)),
                    line,
                    font=font_hl,
                    fill=_rgba(card_ink),
                    anchor="ma",
                )

            # Dòng mô tả ngắn
            font_sub = _load_font(round(26 * scale), bold=False)
            sub_y = hl_y + len(hl_lines) * round(66 * scale) + round(18 * scale)
            for idx, line in enumerate(
                _wrap_text(cd, highlights[0], font_sub, card_w - round(120 * scale), 2)
            ):
                cd.text(
                    (width // 2, sub_y + idx * round(35 * scale)),
                    line,
                    font=font_sub,
                    fill=_rgba(card_muted),
                    anchor="ma",
                )

            # Dải 4 icon mạng xã hội gọn đẹp phía trên thanh action
            action_y = card_y + card_h - round(176 * scale)
            _draw_social_platform_strip(
                cta_card_img,
                cx=width // 2,
                cy=action_y - round(44 * scale),
                icon_size=round(34 * scale),
                gap=round(20 * scale),
            )
            cd = ImageDraw.Draw(cta_card_img)

            # Thanh action Instagram + thanh nav 5 icon dưới cùng (như ảnh mẫu 1)
            cd.line(
                [
                    (card_x + round(24 * scale), action_y - round(14 * scale)),
                    (card_x + card_w - round(24 * scale), action_y - round(14 * scale)),
                ],
                fill=_rgba(_mix(card_ink, card_rgb, 0.88)),
                width=2,
            )
            heart_pos_cta = _draw_ig_action_bar(
                cd,
                x=card_x + round(36 * scale),
                y=action_y,
                w=card_w - round(72 * scale),
                scale=scale,
                ink_rgb=card_ink,
                center_script="Tap here",
                filled_bookmark=True,
                filled_heart=not template_effects,
            )
            nav_y = card_y + card_h - round(84 * scale)
            cd.line(
                [
                    (card_x + round(24 * scale), nav_y - round(14 * scale)),
                    (card_x + card_w - round(24 * scale), nav_y - round(14 * scale)),
                ],
                fill=_rgba(_mix(card_ink, card_rgb, 0.90)),
                width=2,
            )
            _draw_ig_bottom_nav(
                cd,
                x=card_x + round(24 * scale),
                y=nav_y,
                w=card_w - round(48 * scale),
                scale=scale,
                ink_rgb=card_ink,
            )
            cta_card_img.save(card_path, format="PNG")

            # Nút CTA nổi riêng để FFmpeg trượt vào mượt
            btn_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            bd = ImageDraw.Draw(btn_img)
            btn_label = format_cta_button(product_name or domain, max_len=20)
            font_btn = _load_font(round(31 * scale), bold=True)
            btn_w = min(
                card_w - round(100 * scale),
                int(bd.textlength(btn_label, font=font_btn)) + round(84 * scale),
            )
            btn_h = round(74 * scale)
            btn_x = (width - btn_w) // 2
            btn_y = action_y - btn_h - round(84 * scale)
            bd.rounded_rectangle(
                (btn_x, btn_y, btn_x + btn_w, btn_y + btn_h), radius=btn_h // 2, fill=_rgba(pill_bg)
            )
            bd.text(
                (width // 2, btn_y + btn_h // 2),
                btn_label,
                font=font_btn,
                fill=_rgba(pill_fg),
                anchor="mm",
            )
            btn_img.save(cta_btn_path, format="PNG")

            # Con trỏ chuột click + sticker icon nổi nhẹ 2 góc thẻ
            _draw_cursor_sparkle(
                fa_draw,
                x=btn_x + btn_w + round(14 * scale),
                y=btn_y + round(16 * scale),
                scale=scale * 1.1,
                ink_rgb=ink_rgb,
            )
            _paste_social_icon(
                fa_img,
                primary_icon,
                cx=card_x + card_w - round(12 * scale),
                cy=card_y + round(8 * scale),
                size=round(86 * scale),
                rotate=12.0,
            )
            _paste_social_icon(
                fb_img,
                secondary_icon,
                cx=card_x + round(16 * scale),
                cy=card_y + round(130 * scale),
                size=round(74 * scale),
                rotate=-12.0,
            )
            fa_img.save(float_a_path, format="PNG")
            fb_img.save(float_b_path, format="PNG")

            return SocialCanvasLayers(
                bg_path=bg_path,
                float_a_path=float_a_path,
                float_b_path=float_b_path,
                title_path=None,
                card_path=card_path,
                info_path=None,
                cta_btn_path=cta_btn_path,
                progress_path=progress_path if active_seg_box else None,
                progress_box=active_seg_box,
                media_box=None,
                heart_path=heart_path,
                heart_mini_path=heart_mini_path,
                heart_pos=heart_pos_cta if template_effects else None,
            )

        # --- TRƯỜNG HỢP CẢNH CÓ ẢNH/CLIP SẢN PHẨM (INSTAGRAM STORY POSTER) ---
        # 2. LAYER TITLE: Tiêu đề Editorial lớn + Black URL pill + Step counter (02/05)
        title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        t_draw = ImageDraw.Draw(title_img)

        font_url = _load_italic_font(round(22 * scale))
        url_pill_w = min(
            round(410 * scale),
            int(t_draw.textlength(url_chip_text, font=font_url)) + round(44 * scale),
        )
        url_pill_h = round(46 * scale)

        font_hl = _load_font(round(62 * scale), bold=True)
        line1_max_w = width - pad_x * 2 - url_pill_w - round(24 * scale)
        hl_lines = _wrap_text(t_draw, headline, font_hl, width - pad_x * 2 - round(155 * scale), 2)
        if not hl_lines:
            hl_lines = [product_name or "Product Review"]

        # Dòng 1 tiêu đề + URL pill đen bên phải (tự co chữ nếu dòng 1 dài để không đè)
        hl_y = round(148 * scale)
        l1_w = int(t_draw.textlength(hl_lines[0], font=font_hl))
        if l1_w <= line1_max_w:
            t_draw.text((pad_x, hl_y), hl_lines[0], font=font_hl, fill=_rgba(ink_rgb), anchor="la")
            px0 = width - pad_x - url_pill_w
            py0 = hl_y + round(14 * scale)
        else:
            # Rút cỡ chữ nhẹ để luôn gọn 2 dòng + đặt URL pill bên phải gọn không đè
            font_hl = _load_font(round(52 * scale), bold=True)
            hl_lines = _wrap_text(t_draw, headline, font_hl, line1_max_w, 2)
            t_draw.text(
                (pad_x, hl_y + round(4 * scale)),
                hl_lines[0],
                font=font_hl,
                fill=_rgba(ink_rgb),
                anchor="la",
            )
            px0 = width - pad_x - url_pill_w
            py0 = hl_y + round(12 * scale)

        t_draw.rounded_rectangle(
            (px0, py0, px0 + url_pill_w, py0 + url_pill_h),
            radius=url_pill_h // 2,
            fill=_rgba(pill_bg),
        )
        t_draw.text(
            (px0 + url_pill_w // 2, py0 + url_pill_h // 2),
            url_chip_text,
            font=font_url,
            fill=_rgba(pill_fg),
            anchor="mm",
        )

        # Dòng 2 tiêu đề + bộ đếm 02/05
        line_step = round(74 * scale)
        l2_y = hl_y + line_step
        if len(hl_lines) > 1:
            t_draw.text((pad_x, l2_y), hl_lines[1], font=font_hl, fill=_rgba(ink_rgb), anchor="la")

        step_str = f"{scene_index:02d}/{scene_total:02d}"
        font_step = _load_font(round(30 * scale), bold=False)
        step_x = width - pad_x - round(54 * scale)
        step_y = l2_y + round(36 * scale)
        t_draw.text((step_x, step_y), step_str, font=font_step, fill=_rgba(ink_rgb), anchor="rm")
        title_img.save(title_path, format="PNG")

        # Con trỏ chuột click + tia tỏa bay nhẹ bên cạnh số đếm 02/05
        _draw_cursor_sparkle(
            fa_draw,
            x=width - pad_x - round(34 * scale),
            y=l2_y + round(18 * scale),
            scale=scale * 1.12,
            ink_rgb=ink_rgb,
        )

        # 3. THẺ INSTAGRAM POST NỔI TRUNG TÂM (Header gradient + Ảnh sản phẩm + Action bar ♥)
        card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        src_w, src_h = media_size
        card_x = round(74 * scale)
        card_w = width - card_x * 2
        pad_in = round(26 * scale)
        post_hdr_h = round(92 * scale)
        post_act_h = round(92 * scale)

        max_mw = card_w - pad_in * 2
        max_mh = round(650 * scale)
        fit_w, fit_h = _fit_box(src_w, src_h, max_mw, max_mh)
        fit_h = max(round(380 * scale), fit_h)
        card_h = post_hdr_h + fit_h + post_act_h

        zone_top = round(376 * scale)
        zone_bot = round(1276 * scale)
        card_y = zone_top + max(0, (zone_bot - zone_top - card_h) // 2)

        # Gắn 2 sticker icon nổi từ kho `assets/social-media/icons/` lơ lửng ngược pha 2 góc thẻ
        _paste_social_icon(
            fa_img,
            primary_icon,
            cx=card_x + card_w - round(16 * scale),
            cy=card_y - round(10 * scale),
            size=round(82 * scale),
            rotate=9.0,
        )
        _paste_social_icon(
            fb_img,
            secondary_icon,
            cx=card_x + round(14 * scale),
            cy=card_y + card_h - round(6 * scale),
            size=round(68 * scale),
            rotate=-11.0,
        )
        fa_img.save(float_a_path, format="PNG")
        fb_img.save(float_b_path, format="PNG")

        _draw_floating_card(
            card_img,
            (card_x, card_y, card_w, card_h),
            fill=card_rgb,
            is_light_bg=is_light_bg,
            radius=round(30 * scale),
            scale=scale,
        )

        # Header Instagram Post: vòng tròn Story gradient + tên miền + tick xanh + 3 chấm ⋮
        av_r = round(24 * scale)
        av_cx = card_x + round(36 * scale) + av_r
        av_cy = card_y + post_hdr_h // 2
        _draw_ig_story_avatar(
            card_img,
            cx=av_cx,
            cy=av_cy,
            radius=av_r,
            initial=(product_name[:1] or domain[:1] or "R").upper(),
            inner_bg=pill_bg,
            card_bg=card_rgb,
            scale=scale,
        )
        cd = ImageDraw.Draw(card_img)
        font_handle = _load_font(round(27 * scale), bold=True)
        hx = av_cx + av_r + round(18 * scale)
        cd.text((hx, av_cy), domain, font=font_handle, fill=_rgba(card_ink), anchor="lm")
        vx = hx + int(cd.textlength(domain, font=font_handle)) + round(16 * scale)
        _draw_verified_tick(cd, cx=vx, cy=av_cy, r=round(11 * scale))
        _draw_three_dots(
            cd, cx=card_x + card_w - round(42 * scale), cy=av_cy, scale=scale, ink_rgb=card_ink
        )

        # Khung media ảnh/clip sản phẩm ôm gọn sạch sẽ
        media_x = card_x + (card_w - fit_w) // 2
        media_y = card_y + post_hdr_h
        cd.rounded_rectangle(
            (media_x - 2, media_y - 2, media_x + fit_w + 2, media_y + fit_h + 2),
            radius=round(14 * scale),
            fill=_rgba(_mix(card_rgb, card_ink, 0.04)),
            outline=_rgba(_mix(card_ink, card_rgb, 0.85)),
            width=2,
        )

        # Thanh tương tác Instagram chuẩn (Tim đỏ ♥ · Bình luận · Chia sẻ · Tap here · Bookmark)
        heart_pos_media = _draw_ig_action_bar(
            cd,
            x=card_x + round(34 * scale),
            y=media_y + fit_h + round(24 * scale),
            w=card_w - round(68 * scale),
            scale=scale,
            ink_rgb=card_ink,
            center_script="Tap here",
            filled_bookmark=False,
            filled_heart=not template_effects,
        )
        card_img.save(card_path, format="PNG")

        # 4. EDITORIAL FOOTER 2 CỘT (Chữ đậm xếp tầng trái + Mô tả phải + Tag đen & Hashtag)
        info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        i_draw = ImageDraw.Draw(info_img)
        foot_y = card_y + card_h + round(48 * scale)
        foot_x = pad_x
        foot_w = width - pad_x * 2

        left_w = round(foot_w * 0.34)
        right_x = foot_x + left_w + round(28 * scale)
        right_w = foot_x + foot_w - right_x

        # Cột trái: Chữ lớn đậm xếp 2 tầng (giống "Instag / ramer")
        display_lines = _split_display_label(badge, "NỔI BẬT")
        font_disp = _load_font(round(48 * scale), bold=True)
        for idx, line in enumerate(display_lines[:2]):
            # Tự co nếu từ hơi dài
            f_cur = font_disp
            if i_draw.textlength(line, font=f_cur) > left_w:
                f_cur = _load_font(round(38 * scale), bold=True)
            i_draw.text(
                (foot_x, foot_y + idx * round(52 * scale)),
                line,
                font=f_cur,
                fill=_rgba(ink_rgb),
                anchor="la",
            )

        # Cột phải: Nội dung tóm tắt editorial sạch sẽ (1–2 ý xác minh từ cảnh)
        body_parts = [p.strip().rstrip(".") for p in highlights[:2] if p and p.strip()]
        body_text = ". ".join(body_parts) + ("." if body_parts else "")
        font_body = _load_font(round(25 * scale), bold=False)
        body_lines = _wrap_text(i_draw, body_text, font_body, right_w, 4)
        for idx, line in enumerate(body_lines):
            i_draw.text(
                (right_x, foot_y + round(6 * scale) + idx * round(34 * scale)),
                line,
                font=font_body,
                fill=_rgba(ink_rgb, 230),
                anchor="la",
            )

        # Dải meta đáy: Nhãn đen "Review · domain" trái + Hashtag nghiêng phải + mũi tên ^ giữa
        bar_y = max(
            foot_y + round(154 * scale),
            foot_y + len(body_lines) * round(34 * scale) + round(22 * scale),
        )
        bar_y = min(bar_y, round(1548 * scale))
        tag_text = f"Review · {domain}"
        font_tag = _load_font(round(22 * scale), bold=True)
        tw = min(
            left_w + round(20 * scale),
            int(i_draw.textlength(tag_text, font=font_tag)) + round(32 * scale),
        )
        th = round(38 * scale)
        i_draw.rectangle((foot_x, bar_y, foot_x + tw, bar_y + th), fill=_rgba(pill_bg))
        i_draw.text(
            (foot_x + tw // 2, bar_y + th // 2),
            tag_text,
            font=font_tag,
            fill=_rgba(pill_fg),
            anchor="mm",
        )

        hashtags = _make_hashtags(badge, product_name, domain)
        i_draw.text(
            (right_x, bar_y + th // 2),
            hashtags,
            font=_load_italic_font(round(23 * scale)),
            fill=_rgba(ink_rgb, 225),
            anchor="lm",
        )
        _draw_up_chevron(
            i_draw,
            cx=width // 2,
            cy=min(bar_y + th + round(36 * scale), round(1624 * scale)),
            scale=scale,
            ink_rgb=ink_rgb,
        )
        info_img.save(info_path, format="PNG")

        return SocialCanvasLayers(
            bg_path=bg_path,
            float_a_path=float_a_path,
            float_b_path=float_b_path,
            title_path=title_path,
            card_path=card_path,
            info_path=info_path,
            cta_btn_path=None,
            progress_path=progress_path if active_seg_box else None,
            progress_box=active_seg_box,
            media_box=(media_x, media_y, fit_w, fit_h),
            heart_path=heart_path,
            heart_mini_path=heart_mini_path,
            heart_pos=heart_pos_media if template_effects else None,
        )

    # --- LANDSCAPE 16:9 (INSTAGRAM POST NỔI TRÁI + EDITORIAL POSTER TYPOGRAPHY PHẢI) ---
    pad_x = round(68 * scale)
    ls_seg_y = round(20 * scale)
    ls_seg_h = max(4, round(6 * scale))
    ls_seg_gap = round(10 * scale)
    ls_seg_total = max(1, scene_total)
    ls_seg_w = (width - pad_x * 2 - ls_seg_gap * (ls_seg_total - 1)) // ls_seg_total
    ls_active_seg: tuple[int, int, int, int] | None = None
    ls_track = _rgba(_mix(ink_rgb, bg_rgb, 0.86))
    ls_done = _rgba(ink_rgb, 215)
    for i in range(ls_seg_total):
        sx = pad_x + i * (ls_seg_w + ls_seg_gap)
        bg_draw.rounded_rectangle(
            (sx, ls_seg_y, sx + ls_seg_w, ls_seg_y + ls_seg_h),
            radius=ls_seg_h // 2,
            fill=ls_track,
        )
        if i < scene_index - 1:
            bg_draw.rounded_rectangle(
                (sx, ls_seg_y, sx + ls_seg_w, ls_seg_y + ls_seg_h),
                radius=ls_seg_h // 2,
                fill=ls_done,
            )
        elif i == scene_index - 1:
            ls_active_seg = (sx, ls_seg_y, ls_seg_w, ls_seg_h)
    if ls_active_seg is not None:
        lp_img = Image.new("RGBA", (ls_active_seg[2], ls_active_seg[3]), (0, 0, 0, 0))
        ImageDraw.Draw(lp_img).rounded_rectangle(
            (0, 0, ls_active_seg[2], ls_active_seg[3]),
            radius=ls_active_seg[3] // 2,
            fill=_rgba(accent_rgb),
        )
        lp_img.save(progress_path, format="PNG")
    meta_y = round(54 * scale)
    font_micro = _load_font(round(22 * scale), bold=False)
    bg_draw.text(
        (pad_x, meta_y), "Daily Product Story", font=font_micro, fill=_rgba(muted_ink), anchor="lm"
    )
    bg_draw.text(
        (width - pad_x, meta_y),
        f"Review Poster  ·  {scene_index:02d}/{scene_total:02d}",
        font=font_micro,
        fill=_rgba(muted_ink),
        anchor="rm",
    )
    bg_img.save(bg_path, format="PNG")

    if layout == "cta-closer" or (
        media_size is None and layout not in {"stat-callout", "compare-pricing"}
    ):
        is_cta = is_cta or layout == "cta-closer"
        cta_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        cw, ch = round(1080 * scale), round(700 * scale)
        cx, cy = (width - cw) // 2, round(130 * scale)
        _draw_floating_card(
            cta_img,
            (cx, cy, cw, ch),
            fill=card_rgb,
            is_light_bg=is_light_bg,
            radius=round(28 * scale),
            scale=scale,
        )
        _draw_ig_story_avatar(
            cta_img,
            cx=width // 2,
            cy=cy + round(118 * scale),
            radius=round(50 * scale),
            initial=(product_name[:1] or domain[:1] or "R").upper(),
            inner_bg=pill_bg,
            card_bg=card_rgb,
            scale=scale * 1.25,
        )
        cd = ImageDraw.Draw(cta_img)
        font_hl = _load_font(round(50 * scale), bold=True)
        for idx, line in enumerate(_wrap_text(cd, headline, font_hl, cw - round(120 * scale), 2)):
            cd.text(
                (width // 2, cy + round(224 * scale) + idx * round(62 * scale)),
                line,
                font=font_hl,
                fill=_rgba(card_ink),
                anchor="ma",
            )
        ls_heart_cta = _draw_ig_action_bar(
            cd,
            x=cx + round(48 * scale),
            y=cy + ch - round(82 * scale),
            w=cw - round(96 * scale),
            scale=scale * 0.9,
            ink_rgb=card_ink,
            center_script="Tap here",
            filled_bookmark=True,
            filled_heart=not template_effects,
        )
        cta_img.save(card_path, format="PNG")

        btn_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        bd = ImageDraw.Draw(btn_img)
        btn_label = format_cta_button(product_name or domain, max_len=20)
        font_btn = _load_font(round(28 * scale), bold=True)
        bw = min(
            cw - round(160 * scale),
            int(bd.textlength(btn_label, font=font_btn)) + round(80 * scale),
        )
        bh = round(66 * scale)
        bx, by = (width - bw) // 2, cy + ch - round(184 * scale)
        bd.rounded_rectangle((bx, by, bx + bw, by + bh), radius=bh // 2, fill=_rgba(pill_bg))
        bd.text(
            (width // 2, by + bh // 2), btn_label, font=font_btn, fill=_rgba(pill_fg), anchor="mm"
        )
        btn_img.save(cta_btn_path, format="PNG")

        _draw_cursor_sparkle(
            fa_draw,
            x=bx + bw + round(14 * scale),
            y=by + round(14 * scale),
            scale=scale,
            ink_rgb=ink_rgb,
        )
        _paste_social_icon(
            fa_img,
            primary_icon,
            cx=cx + cw - round(16 * scale),
            cy=cy + round(12 * scale),
            size=round(82 * scale),
            rotate=10.0,
        )
        _paste_social_icon(
            fb_img,
            secondary_icon,
            cx=cx + round(18 * scale),
            cy=cy + ch - round(24 * scale),
            size=round(68 * scale),
            rotate=-10.0,
        )
        fa_img.save(float_a_path, format="PNG")
        fb_img.save(float_b_path, format="PNG")
        return SocialCanvasLayers(
            bg_path=bg_path,
            float_a_path=float_a_path,
            float_b_path=float_b_path,
            title_path=None,
            card_path=card_path,
            info_path=None,
            cta_btn_path=cta_btn_path if is_cta else None,
            progress_path=progress_path if ls_active_seg else None,
            progress_box=ls_active_seg,
            media_box=None,
            heart_path=heart_path,
            heart_mini_path=heart_mini_path,
            heart_pos=ls_heart_cta if template_effects else None,
        )

    ls_cw = width - pad_x * 2
    ls_top = round(104 * scale)
    ls_h = round(744 * scale)

    def _render_ls_ig_post(
        *,
        box_x: int,
        box_y: int,
        max_w: int,
        max_h: int,
        center_in_w: int | None = None,
        script_txt: str = "Tap here",
    ) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int], tuple[int, int]]:
        assert media_size is not None
        c_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        sw, sh = media_size
        p_in = round(18 * scale)
        h_hdr = round(68 * scale)
        h_act = round(68 * scale)
        fw, fh = _fit_box(sw, sh, max_w - p_in * 2, max(round(200 * scale), max_h - h_hdr - h_act))
        cw_p, ch_p = fw + p_in * 2, h_hdr + fh + h_act
        cx_p = box_x + (max(0, (center_in_w - cw_p) // 2) if center_in_w is not None else 0)
        cy_p = box_y + max(0, (max_h - ch_p) // 2)
        _draw_floating_card(
            c_img,
            (cx_p, cy_p, cw_p, ch_p),
            fill=card_rgb,
            is_light_bg=is_light_bg,
            radius=round(24 * scale),
            scale=scale,
        )
        av_r = round(17 * scale)
        av_cx = cx_p + round(24 * scale) + av_r
        av_cy = cy_p + h_hdr // 2
        _draw_ig_story_avatar(
            c_img,
            cx=av_cx,
            cy=av_cy,
            radius=av_r,
            initial=(product_name[:1] or domain[:1] or "R").upper(),
            inner_bg=pill_bg,
            card_bg=card_rgb,
            scale=scale * 0.82,
        )
        cd_p = ImageDraw.Draw(c_img)
        f_hd = _load_font(round(21 * scale), bold=True)
        hx = av_cx + av_r + round(12 * scale)
        cd_p.text((hx, av_cy), domain, font=f_hd, fill=_rgba(card_ink), anchor="lm")
        _draw_verified_tick(
            cd_p,
            cx=hx + int(cd_p.textlength(domain, font=f_hd)) + round(12 * scale),
            cy=av_cy,
            r=round(8 * scale),
        )
        _draw_three_dots(
            cd_p, cx=cx_p + cw_p - round(28 * scale), cy=av_cy, scale=scale * 0.82, ink_rgb=card_ink
        )
        mx, my = cx_p + p_in, cy_p + h_hdr
        cd_p.rounded_rectangle(
            (mx - 2, my - 2, mx + fw + 2, my + fh + 2),
            radius=round(12 * scale),
            outline=_rgba(_mix(card_ink, card_rgb, 0.85)),
            width=2,
        )
        h_pos = _draw_ig_action_bar(
            cd_p,
            x=cx_p + round(24 * scale),
            y=my + fh + round(12 * scale),
            w=cw_p - round(48 * scale),
            scale=scale * 0.80,
            ink_rgb=card_ink,
            center_script=script_txt,
            filled_bookmark=False,
            filled_heart=not template_effects,
        )
        c_img.save(card_path, format="PNG")
        return (mx, my, fw, fh), (cx_p, cy_p, cw_p, ch_p), h_pos

    # --- LANDSCAPE LAYOUT: STAT CALLOUT (THẺ STAT INSTAGRAM TRÁI + IG POST PHẢI) ---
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
        st_w = round(ls_cw * (0.45 if media_size is not None else 0.70))
        st_x = pad_x if media_size is not None else (width - st_w) // 2
        st_h = round(610 * scale)
        st_y = ls_top + (ls_h - st_h) // 2
        info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        _draw_floating_card(
            info_img,
            (st_x, st_y, st_w, st_h),
            fill=card_rgb,
            is_light_bg=is_light_bg,
            radius=round(28 * scale),
            scale=scale,
        )
        idraw = ImageDraw.Draw(info_img)
        tag_txt = (badge or ui_label("metric")).upper()[:20]
        f_tag = _load_font(round(21 * scale), bold=True)
        tw = int(idraw.textlength(tag_txt, font=f_tag)) + round(36 * scale)
        th = round(38 * scale)
        ty_p = st_y + round(44 * scale)
        idraw.rounded_rectangle(
            (st_x + st_w // 2 - tw // 2, ty_p, st_x + st_w // 2 + tw // 2, ty_p + th),
            radius=th // 2,
            fill=_rgba(_mix(card_rgb, card_accent_rgb, 0.16)),
        )
        idraw.text(
            (st_x + st_w // 2, ty_p + th // 2),
            tag_txt,
            font=f_tag,
            fill=_rgba(card_accent_rgb),
            anchor="mm",
        )
        stat_sz = round((160 if len(stat_val) <= 4 else 128 if len(stat_val) <= 6 else 98) * scale)
        big_y = ty_p + th + round(36 * scale)
        idraw.text(
            (st_x + st_w // 2, big_y),
            stat_val,
            font=_load_font(stat_sz, bold=True),
            fill=_rgba(card_accent_rgb),
            anchor="ma",
        )
        ly = big_y + round(stat_sz * 1.14)
        f_lbl = _load_font(round(36 * scale), bold=True)
        lbl_lines = _wrap_text(idraw, stat_lbl, f_lbl, st_w - round(76 * scale), 2)
        for li, line in enumerate(lbl_lines):
            idraw.text(
                (st_x + st_w // 2, ly + li * round(46 * scale)),
                line,
                font=f_lbl,
                fill=_rgba(card_ink),
                anchor="ma",
            )
        sy = ly + len(lbl_lines) * round(46 * scale) + round(16 * scale)
        f_sub = _load_font(round(23 * scale), bold=False)
        for li, line in enumerate(
            _wrap_text(idraw, highlights[0], f_sub, st_w - round(84 * scale), 2)
        ):
            if sy + li * round(32 * scale) < st_y + st_h - round(86 * scale):
                idraw.text(
                    (st_x + st_w // 2, sy + li * round(32 * scale)),
                    line,
                    font=f_sub,
                    fill=_rgba(card_muted),
                    anchor="ma",
                )
        ls_h_stat: tuple[int, int] | None = None
        if media_size is None:
            ls_h_stat = _draw_ig_action_bar(
                idraw,
                x=st_x + round(34 * scale),
                y=st_y + st_h - round(78 * scale),
                w=st_w - round(68 * scale),
                scale=scale * 0.85,
                ink_rgb=card_ink,
                center_script="Verified",
                filled_bookmark=False,
                filled_heart=not template_effects,
            )
        info_img.save(info_path, format="PNG")
        _paste_social_icon(
            fa_img,
            primary_icon,
            cx=st_x + st_w - round(12 * scale),
            cy=st_y + round(8 * scale),
            size=round(74 * scale),
            rotate=10.0,
        )
        _paste_social_icon(
            fb_img,
            secondary_icon,
            cx=st_x + round(14 * scale),
            cy=st_y + st_h - round(10 * scale),
            size=round(62 * scale),
            rotate=-10.0,
        )
        fa_img.save(float_a_path, format="PNG")
        fb_img.save(float_b_path, format="PNG")

        if media_size is None:
            return SocialCanvasLayers(
                bg_path=bg_path,
                float_a_path=float_a_path,
                float_b_path=float_b_path,
                title_path=None,
                card_path=None,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=progress_path if ls_active_seg else None,
                progress_box=ls_active_seg,
                media_box=None,
                heart_path=heart_path,
                heart_mini_path=heart_mini_path,
                heart_pos=ls_h_stat if template_effects else None,
            )

        rx = st_x + st_w + round(44 * scale)
        rw = width - pad_x - rx
        m_box, _, ls_h_stat = _render_ls_ig_post(
            box_x=rx,
            box_y=ls_top,
            max_w=rw,
            max_h=ls_h - round(30 * scale),
            center_in_w=rw,
            script_txt="Verified",
        )
        return SocialCanvasLayers(
            bg_path=bg_path,
            float_a_path=float_a_path,
            float_b_path=float_b_path,
            title_path=None,
            card_path=card_path,
            info_path=info_path,
            cta_btn_path=None,
            progress_path=progress_path if ls_active_seg else None,
            progress_box=ls_active_seg,
            media_box=m_box,
            heart_path=heart_path,
            heart_mini_path=heart_mini_path,
            heart_pos=ls_h_stat if template_effects else None,
        )

    # --- LANDSCAPE LAYOUT: BROWSER FOCUS (HEADER GỌN 1 HÀNG + IG REELS POST PHÓNG ĐẠI GIỮA) ---
    if layout == "browser-focus" and media_size is not None:
        title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        t_draw = ImageDraw.Draw(title_img)
        f_hl_bf = _load_font(round(40 * scale), bold=True)
        hl_1 = _wrap_text(t_draw, headline, f_hl_bf, ls_cw - round(340 * scale), 1)
        if hl_1:
            t_draw.text(
                (pad_x, round(106 * scale)), hl_1[0], font=f_hl_bf, fill=_rgba(ink_rgb), anchor="lm"
            )
        f_url = _load_italic_font(round(19 * scale))
        uw = min(
            round(310 * scale),
            int(t_draw.textlength(url_chip_text, font=f_url)) + round(34 * scale),
        )
        uh = round(38 * scale)
        t_draw.rounded_rectangle(
            (width - pad_x - uw, round(87 * scale), width - pad_x, round(87 * scale) + uh),
            radius=uh // 2,
            fill=_rgba(pill_bg),
        )
        t_draw.text(
            (width - pad_x - uw // 2, round(106 * scale)),
            url_chip_text,
            font=f_url,
            fill=_rgba(pill_fg),
            anchor="mm",
        )
        title_img.save(title_path, format="PNG")

        m_box, c_box, ls_h_bf = _render_ls_ig_post(
            box_x=pad_x,
            box_y=round(144 * scale),
            max_w=round(ls_cw * 0.76),
            max_h=round(696 * scale),
            center_in_w=ls_cw,
            script_txt="Live Demo",
        )
        _paste_social_icon(
            fa_img,
            primary_icon,
            cx=c_box[0] + c_box[2] - round(12 * scale),
            cy=c_box[1] - round(6 * scale),
            size=round(74 * scale),
            rotate=9.0,
        )
        fa_img.save(float_a_path, format="PNG")
        fb_img.save(float_b_path, format="PNG")
        return SocialCanvasLayers(
            bg_path=bg_path,
            float_a_path=float_a_path,
            float_b_path=float_b_path,
            title_path=title_path,
            card_path=card_path,
            info_path=None,
            cta_btn_path=None,
            progress_path=progress_path if ls_active_seg else None,
            progress_box=ls_active_seg,
            media_box=m_box,
            heart_path=heart_path,
            heart_mini_path=heart_mini_path,
            heart_pos=ls_h_bf if template_effects else None,
        )

    # --- LANDSCAPE LAYOUT: COMPARE PRICING (2 THẺ SOCIAL SO SÁNH TRÁI + IG POST PHẢI) ---
    if layout == "compare-pricing":
        pair = (
            layout_plan.compare_items
            if layout_plan is not None and layout_plan.compare_items is not None
            else (
                (ui_label("starter"), highlights[0]),
                (ui_label("pro"), highlights[1] if len(highlights) > 1 else headline),
            )
        )
        left_zone_w = round(ls_cw * (0.52 if media_size is not None else 0.84))
        left_x0 = pad_x if media_size is not None else (width - left_zone_w) // 2

        title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        t_draw = ImageDraw.Draw(title_img)
        f_hl_cp = _load_font(round(44 * scale), bold=True)
        hl_lines = _wrap_text(t_draw, headline, f_hl_cp, left_zone_w, 2)
        hl_y0 = round(112 * scale)
        for li, line in enumerate(hl_lines):
            t_draw.text(
                (left_x0, hl_y0 + li * round(52 * scale)),
                line,
                font=f_hl_cp,
                fill=_rgba(ink_rgb),
                anchor="la",
            )
        title_img.save(title_path, format="PNG")

        info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        cmp_y = hl_y0 + len(hl_lines) * round(52 * scale) + round(26 * scale)
        cmp_h = round(826 * scale) - cmp_y
        gap_col = round(22 * scale)
        col_w = (left_zone_w - gap_col) // 2
        acc_fg = _hex_rgb(contrast_text_for(f"#{accent_hex}"))
        for ci, (ct, cb) in enumerate(pair):
            cx = left_x0 + ci * (col_w + gap_col)
            _draw_floating_card(
                info_img,
                (cx, cmp_y, col_w, cmp_h),
                fill=card_rgb,
                is_light_bg=is_light_bg,
                radius=round(24 * scale),
                scale=scale * 0.85,
            )
            idraw = ImageDraw.Draw(info_img)
            if ci == 1:
                idraw.rounded_rectangle(
                    (cx, cmp_y, cx + col_w, cmp_y + cmp_h),
                    radius=round(24 * scale),
                    outline=_rgba(accent_rgb),
                    width=max(3, round(4 * scale)),
                )
            p_fill = pill_bg if ci == 0 else accent_rgb
            p_fg = pill_fg if ci == 0 else acc_fg
            f_p = _load_font(round(21 * scale), bold=True)
            pw = min(
                col_w - round(36 * scale),
                int(idraw.textlength(ct[:18], font=f_p)) + round(30 * scale),
            )
            ph = round(38 * scale)
            py = cmp_y + round(28 * scale)
            idraw.rounded_rectangle(
                (cx + round(22 * scale), py, cx + round(22 * scale) + pw, py + ph),
                radius=ph // 2,
                fill=_rgba(p_fill),
            )
            idraw.text(
                (cx + round(22 * scale) + pw // 2, py + ph // 2),
                ct[:18],
                font=f_p,
                fill=_rgba(p_fg),
                anchor="mm",
            )
            f_b = _load_font(round(25 * scale), bold=True)
            for li, bl in enumerate(_wrap_text(idraw, cb, f_b, col_w - round(44 * scale), 6)):
                idraw.text(
                    (cx + round(22 * scale), py + ph + round(26 * scale) + li * round(36 * scale)),
                    bl,
                    font=f_b,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
        info_img.save(info_path, format="PNG")
        _paste_social_icon(
            fa_img,
            primary_icon,
            cx=left_x0 + left_zone_w - round(10 * scale),
            cy=cmp_y - round(10 * scale),
            size=round(70 * scale),
            rotate=9.0,
        )
        fa_img.save(float_a_path, format="PNG")
        fb_img.save(float_b_path, format="PNG")

        if media_size is None:
            return SocialCanvasLayers(
                bg_path=bg_path,
                float_a_path=float_a_path,
                float_b_path=float_b_path,
                title_path=title_path,
                card_path=None,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=progress_path if ls_active_seg else None,
                progress_box=ls_active_seg,
                media_box=None,
                heart_path=None,
                heart_mini_path=None,
                heart_pos=None,
            )

        rx = left_x0 + left_zone_w + round(38 * scale)
        rw = width - pad_x - rx
        m_box, _, ls_h_cp = _render_ls_ig_post(
            box_x=rx,
            box_y=ls_top,
            max_w=rw,
            max_h=ls_h - round(24 * scale),
            center_in_w=rw,
            script_txt="Compare",
        )
        return SocialCanvasLayers(
            bg_path=bg_path,
            float_a_path=float_a_path,
            float_b_path=float_b_path,
            title_path=title_path,
            card_path=card_path,
            info_path=info_path,
            cta_btn_path=None,
            progress_path=progress_path if ls_active_seg else None,
            progress_box=ls_active_seg,
            media_box=m_box,
            heart_path=heart_path,
            heart_mini_path=heart_mini_path,
            heart_pos=ls_h_cp if template_effects else None,
        )

    # --- LANDSCAPE LAYOUT: SPLIT CHECKLIST (ĐẢO CHIỀU: PILL CHECKLIST TRÁI + IG POST PHẢI)
    #     vs HERO HOOK (MẶC ĐỊNH: IG POST TRÁI + EDITORIAL POSTER PHẢI) ---
    if layout == "split-checklist":
        left_w = round(ls_cw * 0.43)
        right_x = pad_x + left_w + round(44 * scale)
        right_w = width - pad_x - right_x
        m_box, c_box, ls_h_sc = _render_ls_ig_post(
            box_x=right_x,
            box_y=ls_top,
            max_w=right_w,
            max_h=ls_h - round(20 * scale),
            center_in_w=right_w,
            script_txt="Highlights",
        )
        info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        idraw = ImageDraw.Draw(info_img)
        top_y = c_box[1]
        bdg_txt = (badge or ui_label("feature")).upper()[:18]
        f_bdg = _load_font(round(21 * scale), bold=True)
        bw = int(idraw.textlength(bdg_txt, font=f_bdg)) + round(34 * scale)
        bh = round(38 * scale)
        idraw.rounded_rectangle(
            (pad_x, top_y, pad_x + bw, top_y + bh), radius=bh // 2, fill=_rgba(pill_bg)
        )
        idraw.text(
            (pad_x + bw // 2, top_y + bh // 2),
            bdg_txt,
            font=f_bdg,
            fill=_rgba(pill_fg),
            anchor="mm",
        )
        f_hl = _load_font(round(46 * scale), bold=True)
        hl_lines = _wrap_text(idraw, headline, f_hl, left_w, 3)
        hy = top_y + bh + round(22 * scale)
        for li, line in enumerate(hl_lines):
            idraw.text(
                (pad_x, hy + li * round(56 * scale)),
                line,
                font=f_hl,
                fill=_rgba(ink_rgb),
                anchor="la",
            )
        py = hy + len(hl_lines) * round(56 * scale) + round(26 * scale)
        f_pt = _load_font(round(24 * scale), bold=True)
        acc_fg = _hex_rgb(contrast_text_for(f"#{accent_hex}"))
        for pt in highlights[:2]:
            pt_lines = _wrap_text(idraw, pt, f_pt, left_w - round(84 * scale), 2)
            ph = max(round(68 * scale), len(pt_lines) * round(33 * scale) + round(26 * scale))
            _draw_floating_card(
                info_img,
                (pad_x, py, left_w, ph),
                fill=card_rgb,
                is_light_bg=is_light_bg,
                radius=round(18 * scale),
                scale=scale * 0.55,
            )
            idraw = ImageDraw.Draw(info_img)
            r_d = round(13 * scale)
            dcx, dcy = pad_x + round(30 * scale), py + ph // 2
            idraw.ellipse((dcx - r_d, dcy - r_d, dcx + r_d, dcy + r_d), fill=_rgba(accent_rgb))
            idraw.text(
                (dcx, dcy),
                "✓",
                font=_load_font(round(17 * scale), bold=True),
                fill=_rgba(acc_fg),
                anchor="mm",
            )
            ty0 = py + (ph - len(pt_lines) * round(33 * scale)) // 2
            for li, pl in enumerate(pt_lines):
                idraw.text(
                    (pad_x + round(58 * scale), ty0 + li * round(33 * scale)),
                    pl,
                    font=f_pt,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
            py += ph + round(16 * scale)
        info_img.save(info_path, format="PNG")
        _paste_social_icon(
            fa_img,
            primary_icon,
            cx=c_box[0] + c_box[2] - round(10 * scale),
            cy=c_box[1] - round(8 * scale),
            size=round(72 * scale),
            rotate=9.0,
        )
        fa_img.save(float_a_path, format="PNG")
        fb_img.save(float_b_path, format="PNG")
        return SocialCanvasLayers(
            bg_path=bg_path,
            float_a_path=float_a_path,
            float_b_path=float_b_path,
            title_path=None,
            card_path=card_path,
            info_path=info_path,
            cta_btn_path=None,
            progress_path=progress_path if ls_active_seg else None,
            progress_box=ls_active_seg,
            media_box=m_box,
            heart_path=heart_path,
            heart_mini_path=heart_mini_path,
            heart_pos=ls_h_sc if template_effects else None,
        )

    # HERO HOOK mặc định 16:9: Floating Instagram Post Card Trái + Editorial Poster Phải
    assert media_size is not None
    card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    src_w, src_h = media_size
    pad_in = round(20 * scale)
    hdr_h = round(76 * scale)
    act_h = round(74 * scale)
    fit_w, fit_h = _fit_box(src_w, src_h, round(width * 0.50), round(height * 0.62))
    card_w, card_h = fit_w + pad_in * 2, hdr_h + fit_h + act_h
    card_x = pad_x
    card_y = round(108 * scale) + max(0, (round(height * 0.76) - card_h) // 2)
    _draw_floating_card(
        card_img,
        (card_x, card_y, card_w, card_h),
        fill=card_rgb,
        is_light_bg=is_light_bg,
        radius=round(26 * scale),
        scale=scale,
    )

    av_r = round(19 * scale)
    av_cx = card_x + round(28 * scale) + av_r
    av_cy = card_y + hdr_h // 2
    _draw_ig_story_avatar(
        card_img,
        cx=av_cx,
        cy=av_cy,
        radius=av_r,
        initial=(product_name[:1] or domain[:1] or "R").upper(),
        inner_bg=pill_bg,
        card_bg=card_rgb,
        scale=scale * 0.88,
    )
    cd = ImageDraw.Draw(card_img)
    l_hfont = _load_font(round(22 * scale), bold=True)
    lhx = av_cx + av_r + round(14 * scale)
    cd.text((lhx, av_cy), domain, font=l_hfont, fill=_rgba(card_ink), anchor="lm")
    _draw_verified_tick(
        cd,
        cx=lhx + int(cd.textlength(domain, font=l_hfont)) + round(14 * scale),
        cy=av_cy,
        r=round(9 * scale),
    )
    _draw_three_dots(
        cd, cx=card_x + card_w - round(32 * scale), cy=av_cy, scale=scale * 0.88, ink_rgb=card_ink
    )

    media_x, media_y = card_x + pad_in, card_y + hdr_h
    cd.rounded_rectangle(
        (media_x - 2, media_y - 2, media_x + fit_w + 2, media_y + fit_h + 2),
        radius=round(12 * scale),
        outline=_rgba(_mix(card_ink, card_rgb, 0.85)),
        width=2,
    )
    ls_heart_media = _draw_ig_action_bar(
        cd,
        x=card_x + round(26 * scale),
        y=media_y + fit_h + round(14 * scale),
        w=card_w - round(52 * scale),
        scale=scale * 0.84,
        ink_rgb=card_ink,
        center_script="Tap here",
        filled_bookmark=False,
        filled_heart=not template_effects,
    )
    card_img.save(card_path, format="PNG")

    # Right: Editorial Typography + URL Pill + Display Label + Highlights + Meta Strip
    right_x = card_x + card_w + round(62 * scale)
    right_w = width - pad_x - right_x

    title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    t_draw = ImageDraw.Draw(title_img)

    font_url = _load_italic_font(round(20 * scale))
    uw = min(
        right_w - round(80 * scale),
        int(t_draw.textlength(url_chip_text, font=font_url)) + round(38 * scale),
    )
    uh = round(40 * scale)
    t_draw.rounded_rectangle(
        (right_x, card_y, right_x + uw, card_y + uh), radius=uh // 2, fill=_rgba(pill_bg)
    )
    t_draw.text(
        (right_x + uw // 2, card_y + uh // 2),
        url_chip_text,
        font=font_url,
        fill=_rgba(pill_fg),
        anchor="mm",
    )

    _draw_cursor_sparkle(
        fa_draw,
        x=right_x + uw + round(18 * scale),
        y=card_y + round(6 * scale),
        scale=scale * 0.96,
        ink_rgb=ink_rgb,
    )
    _paste_social_icon(
        fa_img,
        primary_icon,
        cx=card_x + card_w - round(10 * scale),
        cy=card_y - round(8 * scale),
        size=round(74 * scale),
        rotate=9.0,
    )
    _paste_social_icon(
        fb_img,
        secondary_icon,
        cx=card_x + round(12 * scale),
        cy=card_y + card_h - round(6 * scale),
        size=round(62 * scale),
        rotate=-10.0,
    )
    fa_img.save(float_a_path, format="PNG")
    fb_img.save(float_b_path, format="PNG")

    font_hl = _load_font(round(52 * scale), bold=True)
    hl_lines = _wrap_text(t_draw, headline, font_hl, right_w, 3)
    hl_y = card_y + uh + round(26 * scale)
    for idx, line in enumerate(hl_lines):
        t_draw.text(
            (right_x, hl_y + idx * round(62 * scale)),
            line,
            font=font_hl,
            fill=_rgba(ink_rgb),
            anchor="la",
        )
    title_img.save(title_path, format="PNG")

    info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    i_draw = ImageDraw.Draw(info_img)
    body_y = hl_y + len(hl_lines) * round(64 * scale) + round(36 * scale)
    i_draw.line(
        [(right_x, body_y - round(16 * scale)), (right_x + right_w, body_y - round(16 * scale))],
        fill=_rgba(_mix(ink_rgb, bg_rgb, 0.80)),
        width=2,
    )

    body_parts = [p.strip().rstrip(".") for p in highlights[:2] if p and p.strip()]
    body_text = ". ".join(body_parts) + ("." if body_parts else "")
    font_body = _load_font(round(24 * scale), bold=False)
    for idx, line in enumerate(_wrap_text(i_draw, body_text, font_body, right_w, 4)):
        i_draw.text(
            (right_x, body_y + round(8 * scale) + idx * round(34 * scale)),
            line,
            font=font_body,
            fill=_rgba(ink_rgb, 230),
            anchor="la",
        )

    tag_y = card_y + card_h - round(52 * scale)
    tag_text = f"Review · {domain}"
    font_tag = _load_font(round(20 * scale), bold=True)
    tw = int(i_draw.textlength(tag_text, font=font_tag)) + round(28 * scale)
    th = round(36 * scale)
    i_draw.rectangle((right_x, tag_y, right_x + tw, tag_y + th), fill=_rgba(pill_bg))
    i_draw.text(
        (right_x + tw // 2, tag_y + th // 2),
        tag_text,
        font=font_tag,
        fill=_rgba(pill_fg),
        anchor="mm",
    )
    i_draw.text(
        (right_x + tw + round(18 * scale), tag_y + th // 2),
        _make_hashtags(badge, product_name, domain),
        font=_load_italic_font(round(21 * scale)),
        fill=_rgba(ink_rgb, 225),
        anchor="lm",
    )
    info_img.save(info_path, format="PNG")

    return SocialCanvasLayers(
        bg_path=bg_path,
        float_a_path=float_a_path,
        float_b_path=float_b_path,
        title_path=title_path,
        card_path=card_path,
        info_path=info_path,
        cta_btn_path=None,
        progress_path=progress_path if ls_active_seg else None,
        progress_box=ls_active_seg,
        media_box=(media_x, media_y, fit_w, fit_h),
        heart_path=heart_path,
        heart_mini_path=heart_mini_path,
        heart_pos=ls_heart_media if template_effects else None,
    )
