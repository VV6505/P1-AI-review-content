"""Dựng lớp RGBA `offset-shadow-lite`: số lớn rỗng viền, icon hero nổi và 1 thẻ trắng tâm điểm."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

from worker.render.canvas import (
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

ASSETS_ROOT = Path(__file__).resolve().parent / "assets" / "social-media"
ICONS_DIR = ASSETS_ROOT / "icons"
ILLUSTRATIONS_DIR = ASSETS_ROOT / "illustrations"

# 4 thương hiệu màu sắc nét (mỗi cảnh 1 icon/minh họa lớn làm điểm nhấn, không lặp trùng).
DISTINCT_BRAND_ICONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("instagram", ("icons8-instagram-100-2.png", "icons8-instagram-100-4.png")),
    (
        "youtube",
        ("icons8-youtube-100-2.png", "icons8-youtube-100-5.png", "icons8-youtube-100-7.png"),
    ),
    ("facebook", ("icons8-facebook-100-3.png",)),
    ("gmail", ("icons8-gmail-100.png", "icons8-gmail-100-3.png", "icons8-gmail-100-2.png")),
)

ILLUSTRATION_RULES: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (
        ("ai", "trí tuệ", "tự động", "gợi ý", "smart", "bot", "gpt", "nháp"),
        ("undraw_generating-response_y0h5.png", "undraw_project-flow_ghph.png"),
    ),
    (
        ("nhóm", "team", "cộng tác", "chia sẻ", "đồng bộ", "phối hợp", "thành viên"),
        ("undraw_co-workers_adrr.png", "undraw_connected_k5cz.png"),
    ),
    (
        ("quy trình", "lịch", "kế hoạch", "tiến độ", "bảng giá", "gói", "dự án", "flow"),
        ("undraw_project-flow_ghph.png", "undraw_sign-here_w874.png"),
    ),
    (
        ("ghi chú", "việc", "nhiệm vụ", "to-do", "task", "danh sách", "check", "note"),
        ("undraw_add-a-note_o5zw.png", "undraw_sign-here_w874.png"),
    ),
    (
        ("ảnh", "hình", "video", "thiết kế", "giao diện", "template", "media", "photo"),
        ("undraw_add-an-image_r858.png", "Online resume-cuate.png"),
    ),
    (
        ("bảo mật", "riêng tư", "cookie", "an toàn", "quyền", "privacy"),
        ("undraw_cookie-consent_tgj8.png", "undraw_wi-fi-access-point_gh1b.png"),
    ),
    (
        ("kết nối", "online", "cloud", "đám mây", "wifi", "thiết bị", "đa nền tảng"),
        ("undraw_wi-fi-access-point_gh1b.png", "undraw_connected_k5cz.png"),
    ),
    (
        ("khó khăn", "rối", "thiếu", "quên", "rải rác", "vấn đề", "lỡ", "chậm"),
        ("undraw_missing-piece_ji4z.png", "undraw_nobody-home_znfu.png"),
    ),
    (
        ("học", "khóa học", "sinh viên", "giáo dục", "tốt nghiệp", "course", "learn", "edu"),
        (
            "Muslim graduation-cuate.png",
            "Muslim graduation-bro.png",
            "Muslim graduation-rafiki.png",
        ),
    ),
    (
        ("du lịch", "chuyến đi", "máy bay", "kỳ nghỉ", "travel", "flight", "trip"),
        ("undraw_airplane_yor6.png", "undraw_vacation-photos_070r.png"),
    ),
)

DEFAULT_SCENE_ILLUSTRATIONS: tuple[str, ...] = (
    "undraw_co-workers_adrr.png",
    "undraw_add-a-note_o5zw.png",
    "undraw_project-flow_ghph.png",
    "undraw_generating-response_y0h5.png",
    "Online resume-cuate.png",
    "undraw_connected_k5cz.png",
    "undraw_sign-here_w874.png",
)

CTA_ILLUSTRATIONS: tuple[str, ...] = (
    "Online resume-cuate.png",
    "undraw_co-workers_adrr.png",
    "strelitzia plant-rafiki.png",
)


@dataclass(frozen=True)
class OffsetLiteCanvasLayers:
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
    num_box: tuple[int, int, int, int] | None = None
    underline_path: Path | None = None
    underline_box: tuple[int, int, int, int] | None = None


def _strip_outer_white(img: Image.Image) -> Image.Image:
    """Loại nền trắng dính ngoài viền (PNG unDraw) bằng flood-fill từ mép ảnh."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    if w < 4 or h < 4:
        return rgba
    px = rgba.load()
    if px is None:
        return rgba

    def _is_bg_white(x: int, y: int) -> bool:
        r, g, b, a = px[x, y]  # type: ignore[misc]
        return a >= 235 and r >= 242 and g >= 242 and b >= 242

    corners = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    if sum(1 for cx, cy in corners if _is_bg_white(cx, cy)) < 2:
        return rgba

    visited = bytearray(w * h)
    queue: deque[tuple[int, int]] = deque()
    for x in range(w):
        for y in (0, h - 1):
            if _is_bg_white(x, y):
                idx = y * w + x
                if not visited[idx]:
                    visited[idx] = 1
                    queue.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            if _is_bg_white(x, y):
                idx = y * w + x
                if not visited[idx]:
                    visited[idx] = 1
                    queue.append((x, y))

    while queue:
        cx, cy = queue.popleft()
        px[cx, cy] = (255, 255, 255, 0)
        for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
            if 0 <= nx < w and 0 <= ny < h:
                nidx = ny * w + nx
                if not visited[nidx] and _is_bg_white(nx, ny):
                    visited[nidx] = 1
                    queue.append((nx, ny))

    for y in range(1, h - 1):
        for x in range(1, w - 1):
            r, g, b, a = px[x, y]  # type: ignore[misc]
            if a > 0 and r >= 228 and g >= 228 and b >= 228:
                if (
                    visited[y * w + (x - 1)]
                    or visited[y * w + (x + 1)]
                    or visited[(y - 1) * w + x]
                    or visited[(y + 1) * w + x]
                ):
                    px[x, y] = (r, g, b, min(a, 70))
    return rgba


@lru_cache(maxsize=64)
def _load_asset_trimmed(path_str: str, max_w: int, max_h: int) -> Image.Image | None:
    path = Path(path_str)
    if not path.is_file():
        return None
    try:
        with Image.open(path) as raw:
            img = raw.convert("RGBA")
            pre_w, pre_h = max(max_w * 2, 240), max(max_h * 2, 240)
            if img.width > pre_w or img.height > pre_h:
                img.thumbnail((pre_w, pre_h), Image.Resampling.LANCZOS)
            img = _strip_outer_white(img)
            bbox = img.getbbox()
            if bbox:
                img = img.crop(bbox)
            img.thumbnail((max(8, max_w), max(8, max_h)), Image.Resampling.LANCZOS)
            return img.copy()
    except OSError:
        return None


def _available_social_icons() -> list[Path]:
    if not ICONS_DIR.is_dir():
        return []
    all_files = {
        p.name: p
        for p in sorted(ICONS_DIR.iterdir())
        if p.is_file() and p.suffix.lower() in {".png", ".webp"}
    }
    ordered: list[Path] = []
    used: set[str] = set()
    for _brand, candidates in DISTINCT_BRAND_ICONS:
        for name in candidates:
            if name in all_files:
                ordered.append(all_files[name])
                used.add(name)
                break
    for name, path in all_files.items():
        if name not in used and not name.startswith("icons8-"):
            ordered.append(path)
            used.add(name)
    return ordered


def _available_illustrations() -> dict[str, Path]:
    if not ILLUSTRATIONS_DIR.is_dir():
        return {}
    return {
        p.name: p
        for p in sorted(ILLUSTRATIONS_DIR.iterdir())
        if p.is_file() and p.suffix.lower() in {".png", ".webp"}
    }


def _pick_scene_illustration(
    *,
    role: str,
    headline: str,
    narration: str,
    scene_index: int,
    is_cta: bool,
) -> Path | None:
    pool = _available_illustrations()
    if not pool:
        return None
    if is_cta:
        for name in CTA_ILLUSTRATIONS:
            if name in pool:
                return pool[name]
    haystack = f"{role} {headline} {narration}".lower()
    matched: list[Path] = []
    for keywords, candidates in ILLUSTRATION_RULES:
        if any(kw in haystack for kw in keywords):
            for name in candidates:
                if name in pool and pool[name] not in matched:
                    matched.append(pool[name])
    if matched:
        return matched[(scene_index - 1) % len(matched)]
    defaults = [pool[name] for name in DEFAULT_SCENE_ILLUSTRATIONS if name in pool]
    if defaults:
        return defaults[(scene_index - 1) % len(defaults)]
    values = list(pool.values())
    return values[(scene_index - 1) % len(values)]


def _draw_dot_grid_and_vignette(
    bg_img: Image.Image,
    bg_rgb: tuple[int, int, int],
    *,
    scale: float,
    bg_pattern: str = "dots-classic",
    accent_rgb: tuple[int, int, int] = (250, 204, 21),
) -> None:
    """Vẽ nền Offset Shadow Lite theo 4 Visual DNA + vignette tối nhẹ đáy khung cho phụ đề."""
    w, h = bg_img.size
    draw = ImageDraw.Draw(bg_img, "RGBA")
    is_light = relative_luminance(f"#{bg_rgb[0]:02x}{bg_rgb[1]:02x}{bg_rgb[2]:02x}") > 0.42
    line_col = (15, 23, 42, 24) if is_light else (255, 255, 255, 26)
    acc_soft = (*accent_rgb, 42 if is_light else 48)

    if bg_pattern == "blueprint-grid":
        step = max(40, round(68 * scale))
        for x in range(step, w, step):
            draw.line((x, 0, x, h), fill=line_col, width=1)
        for y in range(step, h, step):
            draw.line((0, y, w, y), fill=line_col, width=1)
        cross = max(4, round(8 * scale))
        for y in range(step * 2, h, step * 3):
            for x in range(step * 2, w, step * 3):
                draw.line((x - cross, y, x + cross, y), fill=acc_soft, width=2)
                draw.line((x, y - cross, x, y + cross), fill=acc_soft, width=2)
    elif bg_pattern == "diagonal-stripes":
        step = max(32, round(48 * scale))
        for offset in range(-h, w + h, step):
            draw.line((offset, 0, offset - h, h), fill=line_col, width=max(1, round(2 * scale)))
        r = round(180 * scale)
        draw.ellipse((w - r, -r // 2, w + r // 2, r), fill=acc_soft)
    elif bg_pattern == "clean-framed":
        pad = round(22 * scale)
        draw.rounded_rectangle(
            (pad, pad, w - pad, h - pad),
            radius=round(24 * scale),
            outline=line_col,
            width=max(2, round(3 * scale)),
        )
        r = round(160 * scale)
        draw.ellipse((-r // 2, -r // 2, r, r), fill=acc_soft)
    else:
        step = max(24, round(36 * scale))
        r = max(1, round(2.2 * scale))
        for y in range(step // 2, h, step):
            for x in range(step // 2, w, step):
                draw.ellipse((x - r, y - r, x + r, y + r), fill=line_col)

    # Dải vignette tối dần ở 26% đáy khung giúp phụ đề trắng/vàng đọc cực nét trên mọi nền
    grad_h = round(h * 0.28)
    y0 = h - grad_h
    max_alpha = 195 if not is_light else 155
    for i in range(grad_h):
        t = (i / max(1, grad_h - 1)) ** 1.7
        alpha = int(max_alpha * t)
        if alpha > 0:
            draw.line((0, y0 + i, w, y0 + i), fill=(5, 10, 18, alpha))


def _draw_bold_hero_number(
    canvas: Image.Image,
    *,
    num_text: str,
    x: int,
    y: int,
    font_size: int,
    stroke_rgb: tuple[int, int, int],
    fill_rgb: tuple[int, int, int],
    scale: float,
) -> tuple[int, int, int, int]:
    """Vẽ số thứ tự khổng lồ kiểu rỗng viền đậm + vệt tốc độ đứt đoạn (đập vào mắt ngay!)."""
    draw = ImageDraw.Draw(canvas)
    font = _load_font(font_size, bold=True)
    stroke_w = max(5, round(10 * scale))
    # Vẽ lớp viền đậm + ruột đồng màu nền (tạo hiệu ứng số hollow outline hiện đại)
    draw.text(
        (x, y),
        num_text,
        font=font,
        fill=_rgba(fill_rgb),
        stroke_width=stroke_w,
        stroke_fill=_rgba(stroke_rgb),
        anchor="la",
    )
    bbox = draw.textbbox((x, y), num_text, font=font, stroke_width=stroke_w, anchor="la")
    bx0, by0, bx1, by1 = (int(v) for v in bbox)

    # Đường gạch tốc độ đứt đoạn kéo ngang từ đỉnh số (giống ảnh mẫu!)
    line_y = by0 + round(14 * scale)
    line_w = max(5, round(9 * scale))
    seg1_x0 = bx1 + round(14 * scale)
    seg1_x1 = seg1_x0 + round(135 * scale)
    seg2_x0 = seg1_x1 + round(22 * scale)
    seg2_x1 = seg2_x0 + round(36 * scale)
    draw.line((seg1_x0, line_y, seg1_x1, line_y), fill=_rgba(stroke_rgb), width=line_w)
    draw.line((seg2_x0, line_y, seg2_x1, line_y), fill=_rgba(stroke_rgb), width=line_w)
    return bx0, by0, bx1, by1


def _paste_hero_badge_visual(
    canvas: Image.Image,
    *,
    illus_path: Path | None,
    icon_path: Path | None,
    cx: int,
    cy: int,
    size: int,
    angle_deg: float,
    scale: float,
) -> None:
    """Đặt 1 visual điểm nhấn LỚN (~220px) ở góc trên phải: bóng mềm nhẹ + nghiêng sống động."""
    # Nếu có tranh minh họa phù hợp → ưu tiên hiển thị lớn gọn trong đĩa tròn trắng thoáng;
    # hoặc icon mạng xã hội lớn thật nổi bật (như chiếc bút chì to trong ảnh mẫu!).
    target = illus_path or icon_path
    if target is None:
        return
    is_icon = target == icon_path and illus_path is None
    visual = _load_asset_trimmed(
        str(target),
        round(size * (0.76 if is_icon else 0.86)),
        round(size * (0.76 if is_icon else 0.86)),
    )
    if visual is None:
        return

    pad = round(24 * scale)
    tile_s = size + pad * 2
    tile = Image.new("RGBA", (tile_s, tile_s), (0, 0, 0, 0))
    td = ImageDraw.Draw(tile)
    r = size // 2
    t_cx = tile_s // 2
    t_cy = tile_s // 2

    # Nền đĩa trắng kem mờ nhẹ để tranh minh họa/icon nổi rõ trên mọi nền màu đậm
    td.ellipse(
        (
            t_cx - r + round(6 * scale),
            t_cy - r + round(10 * scale),
            t_cx + r + round(6 * scale),
            t_cy + r + round(10 * scale),
        ),
        fill=(10, 15, 26, 75),
    )
    tile = tile.filter(ImageFilter.GaussianBlur(radius=max(3, round(7 * scale))))
    td = ImageDraw.Draw(tile)
    td.ellipse(
        (t_cx - r, t_cy - r, t_cx + r, t_cy + r),
        fill=(255, 255, 255, 245),
        outline=(15, 23, 42, 235),
        width=max(3, round(4.5 * scale)),
    )
    if abs(angle_deg) > 0.5:
        visual = visual.rotate(angle_deg, resample=Image.Resampling.BICUBIC, expand=True)
        visual.thumbnail((round(size * 0.78), round(size * 0.78)), Image.Resampling.LANCZOS)
    tile.alpha_composite(visual, (t_cx - visual.width // 2, t_cy - visual.height // 2))

    # Gắn 1 badge icon mạng xã hội nhỏ (~68px) chồm nhẹ ở góc dưới phải đĩa minh họa nếu có cả 2
    if illus_path is not None and icon_path is not None:
        mini = _load_asset_trimmed(str(icon_path), round(46 * scale), round(46 * scale))
        if mini is not None:
            mr = round(34 * scale)
            mx = t_cx + round(r * 0.68)
            my = t_cy + round(r * 0.62)
            td.ellipse((mx - mr + 3, my - mr + 5, mx + mr + 3, my + mr + 5), fill=(10, 15, 26, 85))
            td.ellipse(
                (mx - mr, my - mr, mx + mr, my + mr),
                fill=(255, 255, 255, 255),
                outline=(15, 23, 42, 220),
                width=max(2, round(3.5 * scale)),
            )
            tile.alpha_composite(mini, (mx - mini.width // 2, my - mini.height // 2))

    canvas.alpha_composite(tile, (cx - t_cx, cy - t_cy))


def _draw_punchy_card(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    *,
    fill: tuple[int, int, int],
    border_rgb: tuple[int, int, int],
    radius: int,
    offset_px: int,
    border_w: int,
) -> None:
    """Thẻ trắng viền đen sắc nét + bóng cứng lệch góc (tâm điểm cực mạnh kiểu ảnh mẫu)."""
    x, y, w, h = box
    draw.rounded_rectangle(
        (x + offset_px, y + offset_px, x + w + offset_px, y + h + offset_px),
        radius=radius,
        fill=_rgba(border_rgb),
    )
    draw.rounded_rectangle(
        (x, y, x + w, y + h),
        radius=radius,
        fill=_rgba(fill),
        outline=_rgba(border_rgb),
        width=border_w,
    )


def _save_accent_underline(
    path: Path,
    width_px: int,
    height_px: int,
    accent_rgb: tuple[int, int, int],
) -> tuple[Path, int, int]:
    """Tạo thanh gạch chân bo tròn màu nhấn để FFmpeg quét ngang trong 0.35s."""
    uw = max(24, int(width_px))
    uh = max(6, int(height_px))
    bar = Image.new("RGBA", (uw, uh), (0, 0, 0, 0))
    ImageDraw.Draw(bar).rounded_rectangle(
        (0, 0, uw - 1, uh - 1),
        radius=uh // 2,
        fill=_rgba(accent_rgb),
    )
    bar.save(path, format="PNG")
    return path, uw, uh


def _padded_bbox(img: Image.Image, pad: int = 6) -> tuple[int, int, int, int] | None:
    bbox = img.getbbox()
    if not bbox:
        return None
    x0, y0, x1, y1 = bbox
    nx = max(0, x0 - pad)
    ny = max(0, y0 - pad)
    nx1 = min(img.width, x1 + pad)
    ny1 = min(img.height, y1 + pad)
    return (nx, ny, max(2, nx1 - nx), max(2, ny1 - ny))


def build_offset_lite_layers(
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
) -> OffsetLiteCanvasLayers:
    """Sinh lớp RGBA Offset Shadow Lite đa bố cục (6 layout) với số lớn rỗng viền + gạch chân."""
    del website_url, is_video_media
    output_dir.mkdir(parents=True, exist_ok=True)
    is_portrait = height > width
    scale = (width / 1080.0) if is_portrait else (height / 1080.0)
    layout = layout_plan.layout if layout_plan is not None else "hero-hook"

    # Mặc định nếu nền chưa được chọn hoặc quá trắng nhạt (#F9F7F4), giữ nền người dùng chọn;
    # còn nếu người dùng chọn nền màu đậm (teal/indigo/coral), toàn bộ độ tương phản tự khớp!
    bg_rgb = _hex_rgb(bg_hex, "#0F766E")
    accent_rgb = _hex_rgb(accent_hex, "#FACC15")
    card_rgb = _hex_rgb(card_hex, "#FFFFFF")
    bg_lum = relative_luminance(f"#{bg_hex}")
    is_light_card = relative_luminance(f"#{card_hex}") > 0.42

    # Viền số & thẻ: đen sâu trên nền sáng/trung bình (như teal #0F766E trong ảnh mẫu),
    # sáng trắng trên nền cực tối (< 0.06 luminance).
    stroke_rgb = (11, 18, 28) if bg_lum >= 0.06 else (248, 250, 252)
    card_ink = (15, 18, 28) if is_light_card else (248, 250, 252)
    card_muted = _mix(card_ink, card_rgb, 0.44)
    card_matches_accent = contrast_ratio_hex(f"#{card_hex}", f"#{accent_hex}") < 2.2
    card_accent_rgb = card_ink if card_matches_accent else accent_rgb
    badge_bg_hex = accent_hex if relative_luminance(f"#{accent_hex}") < 0.65 else "111827"
    badge_bg_rgb = card_ink if card_matches_accent else _hex_rgb(badge_bg_hex)
    badge_fg_rgb = (
        card_rgb if card_matches_accent else _hex_rgb(contrast_text_for(f"#{badge_bg_hex}"))
    )

    highlights = _extract_highlights(scene, override, narration, headline)
    role = str(scene.get("role") or "")
    bg_pattern = layout_plan.bg_pattern if layout_plan is not None else "dots-classic"
    card_style = layout_plan.card_style if layout_plan is not None else "balanced"
    icon_offset = layout_plan.icon_offset if layout_plan is not None else 0
    real_icons = _available_social_icons()
    hero_icon = (
        real_icons[(scene_index - 1 + icon_offset) % len(real_icons)] if real_icons else None
    )
    scene_illus = _pick_scene_illustration(
        role=role,
        headline=headline,
        narration=narration,
        scene_index=scene_index + icon_offset,
        is_cta=media_size is None,
    )

    bg_path = output_dir / f"{scene_id}_ol_bg.png"
    float_a_path = output_dir / f"{scene_id}_ol_fa.png"
    float_b_path = output_dir / f"{scene_id}_ol_fb.png"
    title_path = output_dir / f"{scene_id}_ol_title.png"
    card_path = output_dir / f"{scene_id}_ol_card.png"
    info_path = output_dir / f"{scene_id}_ol_info.png"
    cta_btn_path = output_dir / f"{scene_id}_ol_ctabtn.png"
    progress_path = output_dir / f"{scene_id}_ol_prog.png"
    underline_path = output_dir / f"{scene_id}_ol_ul.png"
    num_label = f"{scene_index:02d}"

    # 1. NỀN MÀU KHỐI + VISUAL DNA + VIGNETTE ĐÁY KHUNG (để phụ đề bật cực rõ!)
    bg_img = Image.new("RGB", (width, height), bg_rgb)
    _draw_dot_grid_and_vignette(
        bg_img, bg_rgb, scale=scale, bg_pattern=bg_pattern, accent_rgb=accent_rgb
    )
    bg_draw = ImageDraw.Draw(bg_img, "RGBA")

    # Thanh tiến độ mảnh sát mép trên cùng
    pad_x = round(64 * scale)
    content_w = width - pad_x * 2
    active_seg_box: tuple[int, int, int, int] | None = None
    if is_portrait:
        seg_y = round(42 * scale)
        seg_h = max(6, round(8 * scale))
        seg_gap = round(10 * scale)
        seg_w = (content_w - seg_gap * max(0, scene_total - 1)) // max(1, scene_total)
        for i in range(scene_total):
            sx = pad_x + i * (seg_w + seg_gap)
            completed = i < scene_index - 1
            seg_fill = _rgba(accent_rgb) if completed else (*stroke_rgb, 48)
            bg_draw.rounded_rectangle(
                (sx, seg_y, sx + seg_w, seg_y + seg_h), radius=seg_h // 2, fill=seg_fill
            )
            if i == scene_index - 1:
                active_seg_box = (sx, seg_y, seg_w, seg_h)
        prog_img = Image.new("RGBA", (seg_w, seg_h), (0, 0, 0, 0))
        p_draw = ImageDraw.Draw(prog_img)
        p_draw.rounded_rectangle(
            (0, 0, seg_w - 1, seg_h - 1), radius=seg_h // 2, fill=_rgba(accent_rgb)
        )
        prog_img.save(progress_path, format="PNG")
    bg_img.save(bg_path, format="PNG")

    # 2. LỚP TITLE (SỐ KHỔNG LỒ RỖNG VIỀN + ĐƯỜNG GẠCH TỐC ĐỘ) & LỚP FLOAT A (1 ICON/MINH HỌA LỚN)
    title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    fa_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    fb_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))

    if is_portrait:
        border_w = max(
            4, round((7 if card_style == "sharp" else 5 if card_style == "soft" else 6) * scale)
        )
        offset_px = round(
            (18 if card_style == "sharp" else 12 if card_style == "soft" else 16) * scale
        )
        card_radius = round(
            (8 if card_style == "sharp" else 36 if card_style == "soft" else 28) * scale
        )
        bg_ink = _hex_rgb(contrast_text_for(f"#{bg_hex}"))
        card_w = content_w - offset_px

        # --- LAYOUT 1: CTA CLOSER (hoặc cảnh thuần chữ không phải stat/compare) ---
        if layout == "cta-closer" or (
            media_size is None and layout not in {"stat-callout", "compare-pricing"}
        ):
            _draw_bold_hero_number(
                title_img,
                num_text=num_label,
                x=pad_x - round(4 * scale),
                y=round(88 * scale),
                font_size=round(256 * scale),
                stroke_rgb=stroke_rgb,
                fill_rgb=bg_rgb,
                scale=scale,
            )
            num_box = _padded_bbox(title_img) if template_effects else None
            _paste_hero_badge_visual(
                fa_img,
                illus_path=scene_illus,
                icon_path=hero_icon,
                cx=width - pad_x - round(122 * scale),
                cy=round(256 * scale),
                size=round(224 * scale),
                angle_deg=-6.0 if scene_index % 2 == 0 else 6.0,
                scale=scale,
            )
            title_img.save(title_path, format="PNG")
            fa_img.save(float_a_path, format="PNG")
            fb_img.save(float_b_path, format="PNG")

            cta_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            c_draw = ImageDraw.Draw(cta_img)
            cta_y = round(486 * scale)
            cta_h = round(700 * scale)
            _draw_punchy_card(
                c_draw,
                (pad_x, cta_y, card_w, cta_h),
                fill=card_rgb,
                border_rgb=stroke_rgb,
                radius=card_radius,
                offset_px=offset_px,
                border_w=border_w,
            )
            inner_x = pad_x + round(54 * scale)
            inner_w = card_w - round(108 * scale)
            font_eye = _load_font(round(30 * scale), bold=True)
            c_draw.text(
                (inner_x, cta_y + round(56 * scale)),
                (badge or ui_label("try")).upper(),
                font=font_eye,
                fill=_rgba(card_muted),
                anchor="la",
            )
            font_hl = _load_font(round(78 * scale), bold=True)
            hl_lines = _wrap_text(c_draw, headline, font_hl, inner_w, 3)
            if len(hl_lines) >= 3:
                font_hl = _load_font(round(64 * scale), bold=True)
                hl_lines = _wrap_text(c_draw, headline, font_hl, inner_w, 3)
            hl_y = cta_y + round(108 * scale)
            hl_lh = round((88 if len(hl_lines) <= 2 else 74) * scale)
            for idx, line in enumerate(hl_lines):
                c_draw.text(
                    (inner_x, hl_y + idx * hl_lh),
                    line,
                    font=font_hl,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
            ul_y = hl_y + len(hl_lines) * hl_lh + round(8 * scale)
            ul_saved: Path | None = None
            ul_box: tuple[int, int, int, int] | None = None
            if template_effects and hl_lines:
                ul_w = min(
                    inner_w,
                    max(round(inner_w * 0.42), int(c_draw.textlength(hl_lines[-1], font=font_hl))),
                )
                ul_saved, uw_px, uh_px = _save_accent_underline(
                    underline_path, ul_w, round(11 * scale), card_accent_rgb
                )
                ul_box = (inner_x, ul_y, uw_px, uh_px)
            sub_y = ul_y + round(28 * scale)
            font_sub = _load_font(round(34 * scale), bold=True)
            for idx, line in enumerate(_wrap_text(c_draw, highlights[0], font_sub, inner_w, 2)):
                c_draw.text(
                    (inner_x, sub_y + idx * round(46 * scale)),
                    line,
                    font=font_sub,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
            cta_img.save(info_path, format="PNG")

            btn_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            b_draw = ImageDraw.Draw(btn_img)
            btn_font = _load_font(round(32 * scale), bold=True)
            btn_text = format_cta_button(product_name, max_len=18)
            btn_w = min(
                inner_w, int(b_draw.textlength(btn_text, font=btn_font)) + round(84 * scale)
            )
            btn_h = round(84 * scale)
            btn_x = inner_x
            btn_y = cta_y + cta_h - btn_h - round(52 * scale)
            _draw_punchy_card(
                b_draw,
                (btn_x, btn_y, btn_w, btn_h),
                fill=badge_bg_rgb,
                border_rgb=stroke_rgb,
                radius=round(20 * scale),
                offset_px=round(8 * scale),
                border_w=max(3, round(4.5 * scale)),
            )
            b_draw.text(
                (btn_x + btn_w // 2, btn_y + btn_h // 2),
                btn_text,
                font=btn_font,
                fill=_rgba(badge_fg_rgb),
                anchor="mm",
            )
            btn_img.save(cta_btn_path, format="PNG")

            return OffsetLiteCanvasLayers(
                bg_path=bg_path,
                float_a_path=float_a_path,
                float_b_path=float_b_path,
                title_path=title_path,
                card_path=None,
                info_path=info_path,
                cta_btn_path=cta_btn_path,
                progress_path=progress_path,
                progress_box=active_seg_box,
                media_box=None,
                num_box=num_box,
                underline_path=ul_saved,
                underline_box=ul_box,
            )

        # --- LAYOUT 2: STAT CALLOUT (CHỈ SỐ KHỔNG LỒ WIPE REVEAL + THẺ CHỨNG MINH) ---
        if layout == "stat-callout":
            stat_val = (
                layout_plan.stat_value
                if layout_plan is not None and layout_plan.stat_value
                else num_label
            )
            stat_lbl = (
                layout_plan.stat_label
                if layout_plan is not None and layout_plan.stat_label
                else headline
            )
            stat_font_sz = round(
                (216 if len(stat_val) <= 4 else 172 if len(stat_val) <= 6 else 134) * scale
            )
            t_draw = ImageDraw.Draw(title_img)
            font_stat = _load_font(stat_font_sz, bold=True)
            t_draw.text(
                (pad_x, round(108 * scale)),
                stat_val,
                font=font_stat,
                fill=_rgba(accent_rgb),
                stroke_width=max(5, round(8 * scale)),
                stroke_fill=_rgba(stroke_rgb),
                anchor="la",
            )
            num_box = _padded_bbox(title_img) if template_effects else None
            _paste_hero_badge_visual(
                fa_img,
                illus_path=scene_illus,
                icon_path=hero_icon,
                cx=width - pad_x - round(98 * scale),
                cy=round(218 * scale),
                size=round(176 * scale),
                angle_deg=7.0,
                scale=scale,
            )
            title_img.save(title_path, format="PNG")
            fa_img.save(float_a_path, format="PNG")
            fb_img.save(float_b_path, format="PNG")

            inner_pad = round(36 * scale)
            inner_w = card_w - inner_pad * 2
            info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            i_draw = ImageDraw.Draw(info_img)
            stat_card_y = round(386 * scale)
            stat_card_h = round(410 * scale) if media_size is not None else round(640 * scale)
            _draw_punchy_card(
                i_draw,
                (pad_x, stat_card_y, card_w, stat_card_h),
                fill=card_rgb,
                border_rgb=stroke_rgb,
                radius=card_radius,
                offset_px=offset_px,
                border_w=border_w,
            )
            tx = pad_x + inner_pad
            pill_txt = f"{num_label} · {(badge or ui_label('metric')).upper()[:18]}"
            font_pill = _load_font(round(24 * scale), bold=True)
            pw = min(inner_w, int(i_draw.textlength(pill_txt, font=font_pill)) + round(36 * scale))
            ph = round(44 * scale)
            py = stat_card_y + round(32 * scale)
            i_draw.rounded_rectangle(
                (tx, py, tx + pw, py + ph), radius=ph // 2, fill=_rgba(badge_bg_rgb)
            )
            i_draw.text(
                (tx + pw // 2, py + ph // 2),
                pill_txt,
                font=font_pill,
                fill=_rgba(badge_fg_rgb),
                anchor="mm",
            )
            font_hl = _load_font(round(52 * scale), bold=True)
            hl_lines = _wrap_text(i_draw, stat_lbl, font_hl, inner_w, 2)
            hl_y = py + ph + round(24 * scale)
            hl_lh = round(64 * scale)
            for idx, line in enumerate(hl_lines):
                i_draw.text(
                    (tx, hl_y + idx * hl_lh),
                    line,
                    font=font_hl,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
            ul_y = hl_y + len(hl_lines) * hl_lh + round(6 * scale)
            ul_saved_s: Path | None = None
            ul_box_s: tuple[int, int, int, int] | None = None
            if template_effects and hl_lines:
                ul_w = min(inner_w, max(round(inner_w * 0.48), round(inner_w * 0.64)))
                ul_saved_s, uw_px, uh_px = _save_accent_underline(
                    underline_path, ul_w, round(10 * scale), accent_rgb
                )
                ul_box_s = (tx, ul_y, uw_px, uh_px)
            sub_y = ul_y + round(24 * scale)
            font_sub = _load_font(round(28 * scale), bold=False)
            for idx, line in enumerate(_wrap_text(i_draw, highlights[0], font_sub, inner_w, 2)):
                i_draw.text(
                    (tx, sub_y + idx * round(38 * scale)),
                    line,
                    font=font_sub,
                    fill=_rgba(card_muted),
                    anchor="la",
                )
            info_img.save(info_path, format="PNG")

            if media_size is None:
                return OffsetLiteCanvasLayers(
                    bg_path=bg_path,
                    float_a_path=float_a_path,
                    float_b_path=float_b_path,
                    title_path=title_path,
                    card_path=None,
                    info_path=info_path,
                    cta_btn_path=None,
                    progress_path=progress_path,
                    progress_box=active_seg_box,
                    media_box=None,
                    num_box=num_box,
                    underline_path=ul_saved_s,
                    underline_box=ul_box_s,
                )

            card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            cd_draw = ImageDraw.Draw(card_img)
            src_w, src_h = media_size
            m_pad = round(22 * scale)
            max_mw = card_w - m_pad * 2
            max_mh = round(500 * scale)
            fit_scale = min(max_mw / max(1, src_w), max_mh / max(1, src_h))
            fit_w = max(2, int(round(src_w * fit_scale)) // 2 * 2)
            fit_h = max(2, int(round(src_h * fit_scale)) // 2 * 2)
            mc_y = stat_card_y + stat_card_h + round(36 * scale)
            mc_h = min(fit_h + m_pad * 2, round(1400 * scale) - mc_y)
            fit_h = max(2, (mc_h - m_pad * 2) // 2 * 2)
            _draw_punchy_card(
                cd_draw,
                (pad_x, mc_y, card_w, mc_h),
                fill=card_rgb,
                border_rgb=stroke_rgb,
                radius=round(24 * scale),
                offset_px=round(14 * scale),
                border_w=border_w,
            )
            mx = pad_x + (card_w - fit_w) // 2
            my = mc_y + (mc_h - fit_h) // 2
            cd_draw.rectangle(
                (mx - 2, my - 2, mx + fit_w + 2, my + fit_h + 2),
                outline=(*stroke_rgb, 65),
                width=2,
            )
            card_img.save(card_path, format="PNG")
            return OffsetLiteCanvasLayers(
                bg_path=bg_path,
                float_a_path=float_a_path,
                float_b_path=float_b_path,
                title_path=title_path,
                card_path=card_path,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=progress_path,
                progress_box=active_seg_box,
                media_box=(mx, my, fit_w, fit_h),
                num_box=num_box,
                underline_path=ul_saved_s,
                underline_box=ul_box_s,
            )

        # --- LAYOUT 3: BROWSER FOCUS (HEADER GỌN + KHUNG MEDIA PHÓNG ĐẠI 65% KHUNG HÌNH) ---
        if layout == "browser-focus" and media_size is not None:
            t_draw = ImageDraw.Draw(title_img)
            # Chip số gọn + tiêu đề trực tiếp trên nền để nhường 65% chiều cao cho media
            chip_txt = f"{num_label} · {(badge or ui_label('demo_live')).upper()[:18]}"
            font_chip = _load_font(round(26 * scale), bold=True)
            cw = min(
                content_w - round(190 * scale),
                int(t_draw.textlength(chip_txt, font=font_chip)) + round(44 * scale),
            )
            ch = round(50 * scale)
            cy_top = round(84 * scale)
            t_draw.rounded_rectangle(
                (pad_x, cy_top, pad_x + cw, cy_top + ch),
                radius=ch // 2,
                fill=_rgba(accent_rgb),
                outline=_rgba(stroke_rgb),
                width=max(3, round(4 * scale)),
            )
            t_draw.text(
                (pad_x + cw // 2, cy_top + ch // 2),
                chip_txt,
                font=font_chip,
                fill=_rgba(_hex_rgb(contrast_text_for(f"#{accent_hex}"))),
                anchor="mm",
            )
            font_hl = _load_font(round(52 * scale), bold=True)
            hl_max_w = content_w - round(196 * scale)
            hl_lines = _wrap_text(t_draw, headline, font_hl, hl_max_w, 2)
            hl_y = cy_top + ch + round(20 * scale)
            for idx, line in enumerate(hl_lines):
                t_draw.text(
                    (pad_x, hl_y + idx * round(60 * scale)),
                    line,
                    font=font_hl,
                    fill=_rgba(bg_ink),
                    anchor="la",
                )
            num_box = _padded_bbox(title_img) if template_effects else None
            _paste_hero_badge_visual(
                fa_img,
                illus_path=scene_illus,
                icon_path=hero_icon,
                cx=width - pad_x - round(82 * scale),
                cy=round(170 * scale),
                size=round(156 * scale),
                angle_deg=-5.0,
                scale=scale,
            )
            title_img.save(title_path, format="PNG")
            fa_img.save(float_a_path, format="PNG")
            fb_img.save(float_b_path, format="PNG")

            card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            cd_draw = ImageDraw.Draw(card_img)
            src_w, src_h = media_size
            chrome_h = round(58 * scale)
            foot_h = round(108 * scale)
            m_pad = round(20 * scale)
            bf_top = round(298 * scale)
            bf_max_h = round(1096 * scale)
            max_mw = card_w - m_pad * 2
            max_mh = bf_max_h - chrome_h - foot_h - m_pad
            fit_scale = min(max_mw / max(1, src_w), max_mh / max(1, src_h))
            fit_w = max(2, int(round(src_w * fit_scale)) // 2 * 2)
            fit_h = max(2, int(round(src_h * fit_scale)) // 2 * 2)
            bf_h = chrome_h + fit_h + m_pad + foot_h
            bf_y = bf_top + max(0, (bf_max_h - bf_h) // 2)
            _draw_punchy_card(
                cd_draw,
                (pad_x, bf_y, card_w, bf_h),
                fill=card_rgb,
                border_rgb=stroke_rgb,
                radius=card_radius,
                offset_px=offset_px,
                border_w=border_w,
            )
            # Thanh browser dots tối giản đầu thẻ
            dot_y = bf_y + chrome_h // 2
            for di, dcol in enumerate(((239, 68, 68), (245, 158, 11), (34, 197, 94))):
                dx = pad_x + round(32 * scale) + di * round(26 * scale)
                dr = round(7 * scale)
                cd_draw.ellipse((dx - dr, dot_y - dr, dx + dr, dot_y + dr), fill=_rgba(dcol))
            cd_draw.text(
                (pad_x + card_w - round(28 * scale), dot_y),
                (product_name or "DEMO").upper()[:22],
                font=_load_font(round(21 * scale), bold=True),
                fill=_rgba(card_muted),
                anchor="rm",
            )
            cd_draw.line(
                (pad_x + 4, bf_y + chrome_h, pad_x + card_w - 4, bf_y + chrome_h),
                fill=(*stroke_rgb, 60),
                width=2,
            )
            mx = pad_x + (card_w - fit_w) // 2
            my = bf_y + chrome_h + round(10 * scale)
            cd_draw.rectangle(
                (mx - 2, my - 2, mx + fit_w + 2, my + fit_h + 2),
                outline=(*stroke_rgb, 65),
                width=2,
            )
            cap_y = my + fit_h + round(22 * scale)
            font_cap = _load_font(round(27 * scale), bold=True)
            cap_lines = _wrap_text(cd_draw, highlights[0], font_cap, card_w - round(64 * scale), 2)
            for idx, line in enumerate(cap_lines):
                cd_draw.text(
                    (pad_x + round(32 * scale), cap_y + idx * round(36 * scale)),
                    line,
                    font=font_cap,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
            ul_saved_bf: Path | None = None
            ul_box_bf: tuple[int, int, int, int] | None = None
            if template_effects:
                ul_w = min(card_w - round(64 * scale), round(card_w * 0.46))
                ul_saved_bf, uw_px, uh_px = _save_accent_underline(
                    underline_path, ul_w, round(9 * scale), accent_rgb
                )
                ul_box_bf = (
                    pad_x + round(32 * scale),
                    bf_y + bf_h - round(22 * scale),
                    uw_px,
                    uh_px,
                )
            card_img.save(card_path, format="PNG")
            return OffsetLiteCanvasLayers(
                bg_path=bg_path,
                float_a_path=float_a_path,
                float_b_path=float_b_path,
                title_path=title_path,
                card_path=card_path,
                info_path=None,
                cta_btn_path=None,
                progress_path=progress_path,
                progress_box=active_seg_box,
                media_box=(mx, my, fit_w, fit_h),
                num_box=num_box,
                underline_path=ul_saved_bf,
                underline_box=ul_box_bf,
            )

        # --- LAYOUT 4: SPLIT CHECKLIST (2 THẺ SO LE — CHECKLIST ĐẬM TRÊN + MEDIA DƯỚI) ---
        if layout == "split-checklist" and media_size is not None:
            _draw_bold_hero_number(
                title_img,
                num_text=num_label,
                x=pad_x - round(4 * scale),
                y=round(74 * scale),
                font_size=round(164 * scale),
                stroke_rgb=stroke_rgb,
                fill_rgb=bg_rgb,
                scale=scale,
            )
            num_box = _padded_bbox(title_img) if template_effects else None
            _paste_hero_badge_visual(
                fa_img,
                illus_path=scene_illus,
                icon_path=hero_icon,
                cx=width - pad_x - round(88 * scale),
                cy=round(168 * scale),
                size=round(168 * scale),
                angle_deg=6.0,
                scale=scale,
            )
            title_img.save(title_path, format="PNG")
            fa_img.save(float_a_path, format="PNG")
            fb_img.save(float_b_path, format="PNG")

            # Thẻ 1 (trên): Tiêu đề + gạch chân vàng + 2 dòng checklist đậm
            info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            i_draw = ImageDraw.Draw(info_img)
            top_y = round(280 * scale)
            top_h = round(472 * scale)
            inner_pad = round(34 * scale)
            inner_w = card_w - inner_pad * 2
            _draw_punchy_card(
                i_draw,
                (pad_x, top_y, card_w, top_h),
                fill=card_rgb,
                border_rgb=stroke_rgb,
                radius=card_radius,
                offset_px=offset_px,
                border_w=border_w,
            )
            tx = pad_x + inner_pad
            i_draw.text(
                (tx, top_y + round(28 * scale)),
                (badge or ui_label("highlight")).upper(),
                font=_load_font(round(24 * scale), bold=True),
                fill=_rgba(card_muted),
                anchor="la",
            )
            font_hl = _load_font(round(50 * scale), bold=True)
            hl_lines = _wrap_text(i_draw, headline, font_hl, inner_w, 2)
            hl_y = top_y + round(64 * scale)
            hl_lh = round(60 * scale)
            for idx, line in enumerate(hl_lines):
                i_draw.text(
                    (tx, hl_y + idx * hl_lh),
                    line,
                    font=font_hl,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
            ul_y = hl_y + len(hl_lines) * hl_lh + round(6 * scale)
            ul_saved_sc: Path | None = None
            ul_box_sc: tuple[int, int, int, int] | None = None
            if template_effects and hl_lines:
                ul_w = min(
                    inner_w,
                    max(round(inner_w * 0.44), int(i_draw.textlength(hl_lines[-1], font=font_hl))),
                )
                ul_saved_sc, uw_px, uh_px = _save_accent_underline(
                    underline_path, ul_w, round(10 * scale), accent_rgb
                )
                ul_box_sc = (tx, ul_y, uw_px, uh_px)

            row_y = ul_y + round(28 * scale)
            font_pt = _load_font(round(27 * scale), bold=True)
            chk_fg = _hex_rgb(contrast_text_for(f"#{accent_hex}"))
            for pt in highlights[:2]:
                pt_lines = _wrap_text(i_draw, pt, font_pt, inner_w - round(58 * scale), 2)
                if row_y + len(pt_lines) * round(35 * scale) > top_y + top_h - round(20 * scale):
                    break
                r_dot = round(16 * scale)
                dcx = tx + r_dot
                dcy = row_y + round(18 * scale)
                i_draw.ellipse(
                    (dcx - r_dot, dcy - r_dot, dcx + r_dot, dcy + r_dot),
                    fill=_rgba(accent_rgb),
                    outline=_rgba(stroke_rgb),
                    width=2,
                )
                i_draw.text(
                    (dcx, dcy),
                    "✓",
                    font=_load_font(round(20 * scale), bold=True),
                    fill=_rgba(chk_fg),
                    anchor="mm",
                )
                for li, pl in enumerate(pt_lines):
                    i_draw.text(
                        (tx + round(46 * scale), row_y + li * round(34 * scale)),
                        pl,
                        font=font_pt,
                        fill=_rgba(card_ink),
                        anchor="la",
                    )
                row_y += max(
                    round(52 * scale), len(pt_lines) * round(35 * scale) + round(16 * scale)
                )
            info_img.save(info_path, format="PNG")

            # Thẻ 2 (dưới): Khung sản phẩm nổi tách biệt
            card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            cd_draw = ImageDraw.Draw(card_img)
            src_w, src_h = media_size
            m_pad = round(22 * scale)
            bot_y = top_y + top_h + round(36 * scale)
            bot_max_h = round(1408 * scale) - bot_y
            max_mw = card_w - m_pad * 2
            max_mh = max(round(280 * scale), bot_max_h - m_pad * 2)
            fit_scale = min(max_mw / max(1, src_w), max_mh / max(1, src_h))
            fit_w = max(2, int(round(src_w * fit_scale)) // 2 * 2)
            fit_h = max(2, int(round(src_h * fit_scale)) // 2 * 2)
            bot_h = fit_h + m_pad * 2
            _draw_punchy_card(
                cd_draw,
                (pad_x, bot_y, card_w, bot_h),
                fill=card_rgb,
                border_rgb=stroke_rgb,
                radius=round(24 * scale),
                offset_px=offset_px,
                border_w=border_w,
            )
            mx = pad_x + (card_w - fit_w) // 2
            my = bot_y + m_pad
            cd_draw.rectangle(
                (mx - 2, my - 2, mx + fit_w + 2, my + fit_h + 2),
                outline=(*stroke_rgb, 65),
                width=2,
            )
            card_img.save(card_path, format="PNG")
            return OffsetLiteCanvasLayers(
                bg_path=bg_path,
                float_a_path=float_a_path,
                float_b_path=float_b_path,
                title_path=title_path,
                card_path=card_path,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=progress_path,
                progress_box=active_seg_box,
                media_box=(mx, my, fit_w, fit_h),
                num_box=num_box,
                underline_path=ul_saved_sc,
                underline_box=ul_box_sc,
            )

        # --- LAYOUT 5: COMPARE PRICING (2 THẺ SO SÁNH SONG SONG + MEDIA CHỨNG MINH) ---
        if layout == "compare-pricing":
            _draw_bold_hero_number(
                title_img,
                num_text=num_label,
                x=pad_x - round(4 * scale),
                y=round(66 * scale),
                font_size=round(134 * scale),
                stroke_rgb=stroke_rgb,
                fill_rgb=bg_rgb,
                scale=scale,
            )
            t_draw = ImageDraw.Draw(title_img)
            font_hl = _load_font(round(44 * scale), bold=True)
            hl_lines = _wrap_text(t_draw, headline, font_hl, content_w - round(180 * scale), 2)
            hl_y = round(232 * scale)
            for idx, line in enumerate(hl_lines):
                t_draw.text(
                    (pad_x, hl_y + idx * round(52 * scale)),
                    line,
                    font=font_hl,
                    fill=_rgba(bg_ink),
                    anchor="la",
                )
            num_box = _padded_bbox(title_img) if template_effects else None
            _paste_hero_badge_visual(
                fa_img,
                illus_path=scene_illus,
                icon_path=hero_icon,
                cx=width - pad_x - round(84 * scale),
                cy=round(166 * scale),
                size=round(160 * scale),
                angle_deg=-7.0,
                scale=scale,
            )
            title_img.save(title_path, format="PNG")
            fa_img.save(float_a_path, format="PNG")
            fb_img.save(float_b_path, format="PNG")

            ul_y = hl_y + len(hl_lines) * round(56 * scale) + round(6 * scale)
            ul_saved_cp: Path | None = None
            ul_box_cp: tuple[int, int, int, int] | None = None
            if template_effects and hl_lines:
                ul_w = min(content_w - round(120 * scale), round(content_w * 0.48))
                ul_saved_cp, uw_px, uh_px = _save_accent_underline(
                    underline_path, ul_w, round(10 * scale), accent_rgb
                )
                ul_box_cp = (pad_x, ul_y, uw_px, uh_px)

            # 2 thẻ so sánh đặt cạnh nhau (trái: nền tối header, phải: header màu accent nổi bật)
            pair = (
                layout_plan.compare_items
                if layout_plan is not None and layout_plan.compare_items is not None
                else (
                    (ui_label("starter"), highlights[0]),
                    (ui_label("pro"), highlights[1] if len(highlights) > 1 else headline),
                )
            )
            info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            i_draw = ImageDraw.Draw(info_img)
            gap_col = round(26 * scale)
            col_off = round(12 * scale)
            col_w = (content_w - gap_col - col_off * 2) // 2
            cmp_y = max(round(392 * scale), ul_y + round(32 * scale))
            cmp_h = round(428 * scale) if media_size is not None else round(640 * scale)
            hdr_h = round(74 * scale)
            acc_fg = _hex_rgb(contrast_text_for(f"#{accent_hex}"))
            for ci, (col_title, col_body) in enumerate(pair):
                cx = pad_x + ci * (col_w + gap_col + col_off)
                _draw_punchy_card(
                    i_draw,
                    (cx, cmp_y, col_w, cmp_h),
                    fill=card_rgb,
                    border_rgb=stroke_rgb,
                    radius=round(24 * scale),
                    offset_px=col_off,
                    border_w=border_w,
                )
                hdr_fill = stroke_rgb if ci == 0 else accent_rgb
                hdr_txt_col = (255, 255, 255) if ci == 0 else acc_fg
                i_draw.rounded_rectangle(
                    (
                        cx + border_w // 2,
                        cmp_y + border_w // 2,
                        cx + col_w - border_w // 2,
                        cmp_y + hdr_h,
                    ),
                    radius=round(20 * scale),
                    fill=_rgba(hdr_fill),
                )
                i_draw.rectangle(
                    (
                        cx + border_w // 2,
                        cmp_y + hdr_h - round(18 * scale),
                        cx + col_w - border_w // 2,
                        cmp_y + hdr_h,
                    ),
                    fill=_rgba(hdr_fill),
                )
                i_draw.text(
                    (cx + col_w // 2, cmp_y + hdr_h // 2),
                    col_title[:18],
                    font=_load_font(round(25 * scale), bold=True),
                    fill=_rgba(hdr_txt_col),
                    anchor="mm",
                )
                font_body = _load_font(round(28 * scale), bold=True)
                b_lines = _wrap_text(i_draw, col_body, font_body, col_w - round(44 * scale), 5)
                by = cmp_y + hdr_h + round(28 * scale)
                for li, bl in enumerate(b_lines):
                    i_draw.text(
                        (cx + round(22 * scale), by + li * round(40 * scale)),
                        bl,
                        font=font_body,
                        fill=_rgba(card_ink),
                        anchor="la",
                    )
            info_img.save(info_path, format="PNG")

            if media_size is None:
                return OffsetLiteCanvasLayers(
                    bg_path=bg_path,
                    float_a_path=float_a_path,
                    float_b_path=float_b_path,
                    title_path=title_path,
                    card_path=None,
                    info_path=info_path,
                    cta_btn_path=None,
                    progress_path=progress_path,
                    progress_box=active_seg_box,
                    media_box=None,
                    num_box=num_box,
                    underline_path=ul_saved_cp,
                    underline_box=ul_box_cp,
                )

            card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            cd_draw = ImageDraw.Draw(card_img)
            src_w, src_h = media_size
            m_pad = round(20 * scale)
            mc_y = cmp_y + cmp_h + round(36 * scale)
            mc_max_h = round(1408 * scale) - mc_y
            max_mw = card_w - m_pad * 2
            max_mh = max(round(260 * scale), mc_max_h - m_pad * 2)
            fit_scale = min(max_mw / max(1, src_w), max_mh / max(1, src_h))
            fit_w = max(2, int(round(src_w * fit_scale)) // 2 * 2)
            fit_h = max(2, int(round(src_h * fit_scale)) // 2 * 2)
            mc_h = fit_h + m_pad * 2
            _draw_punchy_card(
                cd_draw,
                (pad_x, mc_y, card_w, mc_h),
                fill=card_rgb,
                border_rgb=stroke_rgb,
                radius=round(24 * scale),
                offset_px=offset_px,
                border_w=border_w,
            )
            mx = pad_x + (card_w - fit_w) // 2
            my = mc_y + m_pad
            cd_draw.rectangle(
                (mx - 2, my - 2, mx + fit_w + 2, my + fit_h + 2),
                outline=(*stroke_rgb, 65),
                width=2,
            )
            card_img.save(card_path, format="PNG")
            return OffsetLiteCanvasLayers(
                bg_path=bg_path,
                float_a_path=float_a_path,
                float_b_path=float_b_path,
                title_path=title_path,
                card_path=card_path,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=progress_path,
                progress_box=active_seg_box,
                media_box=(mx, my, fit_w, fit_h),
                num_box=num_box,
                underline_path=ul_saved_cp,
                underline_box=ul_box_cp,
            )

        # --- LAYOUT 6 (MẶC ĐỊNH): HERO HOOK — SỐ KHỔNG LỒ RỖNG VIỀN + 1 THẺ TRẮNG TÂM ĐIỂM ---
        _draw_bold_hero_number(
            title_img,
            num_text=num_label,
            x=pad_x - round(4 * scale),
            y=round(88 * scale),
            font_size=round(256 * scale),
            stroke_rgb=stroke_rgb,
            fill_rgb=bg_rgb,
            scale=scale,
        )
        num_box = _padded_bbox(title_img) if template_effects else None
        _paste_hero_badge_visual(
            fa_img,
            illus_path=scene_illus,
            icon_path=hero_icon,
            cx=width - pad_x - round(122 * scale),
            cy=round(256 * scale),
            size=round(224 * scale),
            angle_deg=-6.0 if scene_index % 2 == 0 else 6.0,
            scale=scale,
        )
        title_img.save(title_path, format="PNG")
        fa_img.save(float_a_path, format="PNG")
        fb_img.save(float_b_path, format="PNG")

        card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        cd_draw = ImageDraw.Draw(card_img)
        inner_pad = round(34 * scale)
        inner_w = card_w - inner_pad * 2

        font_eye = _load_font(round(26 * scale), bold=True)
        font_hl = _load_font(round(58 * scale), bold=True)
        hl_lines = _wrap_text(cd_draw, headline, font_hl, inner_w, 2)
        if len(hl_lines) == 2 and cd_draw.textlength(hl_lines[1], font=font_hl) > inner_w * 0.94:
            font_hl = _load_font(round(50 * scale), bold=True)
            hl_lines = _wrap_text(cd_draw, headline, font_hl, inner_w, 2)
        hl_lh = round(68 * scale)

        font_sub = _load_font(round(26 * scale), bold=False)
        sub_lines = _wrap_text(cd_draw, highlights[0], font_sub, inner_w, 1)

        header_block_h = (
            round(32 * scale)
            + round(38 * scale)
            + len(hl_lines) * hl_lh
            + round(24 * scale)
            + len(sub_lines) * round(34 * scale)
            + round(24 * scale)
        )

        assert media_size is not None
        src_w, src_h = media_size
        max_media_w = inner_w
        max_media_h = round(540 * scale)
        fit_scale = min(max_media_w / max(1, src_w), max_media_h / max(1, src_h))
        fit_w = max(2, int(round(src_w * fit_scale)) // 2 * 2)
        fit_h = max(2, int(round(src_h * fit_scale)) // 2 * 2)

        card_h = header_block_h + fit_h + inner_pad
        card_x = pad_x
        card_y = round(436 * scale) + max(0, (round(970 * scale) - card_h) // 2)

        _draw_punchy_card(
            cd_draw,
            (card_x, card_y, card_w, card_h),
            fill=card_rgb,
            border_rgb=stroke_rgb,
            radius=card_radius,
            offset_px=offset_px,
            border_w=border_w,
        )

        tx = card_x + inner_pad
        ey_y = card_y + round(32 * scale)
        cd_draw.text(
            (tx, ey_y),
            (badge or ui_label("highlight")).upper(),
            font=font_eye,
            fill=_rgba(card_muted),
            anchor="la",
        )
        hl_y = ey_y + round(40 * scale)
        for idx, line in enumerate(hl_lines):
            cd_draw.text(
                (tx, hl_y + idx * hl_lh),
                line,
                font=font_hl,
                fill=_rgba(card_ink),
                anchor="la",
            )
        ul_y = hl_y + len(hl_lines) * hl_lh + round(4 * scale)
        ul_saved_m: Path | None = None
        ul_box_m: tuple[int, int, int, int] | None = None
        if template_effects and hl_lines:
            ul_w = min(
                inner_w,
                max(round(inner_w * 0.45), int(cd_draw.textlength(hl_lines[-1], font=font_hl))),
            )
            ul_saved_m, uw_px, uh_px = _save_accent_underline(
                underline_path, ul_w, round(10 * scale), accent_rgb
            )
            ul_box_m = (tx, ul_y, uw_px, uh_px)
        sub_y = ul_y + round(20 * scale)
        for idx, line in enumerate(sub_lines):
            cd_draw.text(
                (tx, sub_y + idx * round(34 * scale)),
                line,
                font=font_sub,
                fill=_rgba(card_muted),
                anchor="la",
            )

        media_x = card_x + (card_w - fit_w) // 2
        media_y = card_y + header_block_h
        cd_draw.rectangle(
            (media_x - 2, media_y - 2, media_x + fit_w + 2, media_y + fit_h + 2),
            outline=(*stroke_rgb, 65),
            width=2,
        )
        card_img.save(card_path, format="PNG")

        return OffsetLiteCanvasLayers(
            bg_path=bg_path,
            float_a_path=float_a_path,
            float_b_path=float_b_path,
            title_path=title_path,
            card_path=card_path,
            info_path=None,
            cta_btn_path=None,
            progress_path=progress_path,
            progress_box=active_seg_box,
            media_box=(media_x, media_y, fit_w, fit_h),
            num_box=num_box,
            underline_path=ul_saved_m,
            underline_box=ul_box_m,
        )

    # --- LANDSCAPE 16:9 (6 BỐ CỤC ĐA DẠNG) ---
    border_w = max(
        4, round((6.5 if card_style == "sharp" else 4.5 if card_style == "soft" else 5.5) * scale)
    )
    offset_px = round((16 if card_style == "sharp" else 10 if card_style == "soft" else 14) * scale)
    card_radius = round(
        (8 if card_style == "sharp" else 32 if card_style == "soft" else 24) * scale
    )
    bg_ink_ls = _hex_rgb(contrast_text_for(f"#{bg_hex}"))
    ls_w = width - pad_x * 2 - offset_px

    # --- 1. LANDSCAPE CTA CLOSER ---
    if layout == "cta-closer" or (
        media_size is None and layout not in {"stat-callout", "compare-pricing"}
    ):
        _draw_bold_hero_number(
            title_img,
            num_text=num_label,
            x=pad_x,
            y=round(34 * scale),
            font_size=round(156 * scale),
            stroke_rgb=stroke_rgb,
            fill_rgb=bg_rgb,
            scale=scale,
        )
        ls_num_box = _padded_bbox(title_img) if template_effects else None
        _paste_hero_badge_visual(
            fa_img,
            illus_path=scene_illus,
            icon_path=hero_icon,
            cx=width - pad_x - round(98 * scale),
            cy=round(145 * scale),
            size=round(168 * scale),
            angle_deg=-6.0 if scene_index % 2 == 0 else 6.0,
            scale=scale,
        )
        title_img.save(title_path, format="PNG")
        fa_img.save(float_a_path, format="PNG")
        fb_img.save(float_b_path, format="PNG")

        cta_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        c_draw = ImageDraw.Draw(cta_img)
        cta_w, cta_h = round(width * 0.66), round(height * 0.54)
        cta_x, cta_y = (width - cta_w) // 2, round(height * 0.25)
        _draw_punchy_card(
            c_draw,
            (cta_x, cta_y, cta_w, cta_h),
            fill=card_rgb,
            border_rgb=stroke_rgb,
            radius=card_radius,
            offset_px=offset_px,
            border_w=border_w,
        )
        tx = cta_x + round(56 * scale)
        tw = cta_w - round(112 * scale)
        c_draw.text(
            (tx, cta_y + round(48 * scale)),
            (badge or ui_label("try")).upper(),
            font=_load_font(round(26 * scale), bold=True),
            fill=_rgba(card_muted),
            anchor="la",
        )
        font_hl = _load_font(round(62 * scale), bold=True)
        hl_lines = _wrap_text(c_draw, headline, font_hl, tw, 2)
        for idx, line in enumerate(hl_lines):
            c_draw.text(
                (tx, cta_y + round(96 * scale) + idx * round(72 * scale)),
                line,
                font=font_hl,
                fill=_rgba(card_ink),
                anchor="la",
            )
        ls_ul_c_y = cta_y + round(96 * scale) + len(hl_lines) * round(72 * scale) + round(6 * scale)
        ls_ul_c: Path | None = None
        ls_ul_c_box: tuple[int, int, int, int] | None = None
        if template_effects and hl_lines:
            uw_c = min(tw, round(tw * 0.52))
            ls_ul_c, uw_px, uh_px = _save_accent_underline(
                underline_path, uw_c, round(9 * scale), card_accent_rgb
            )
            ls_ul_c_box = (tx, ls_ul_c_y, uw_px, uh_px)
        cta_img.save(info_path, format="PNG")

        btn_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        b_draw = ImageDraw.Draw(btn_img)
        btn_font = _load_font(round(28 * scale), bold=True)
        btn_text = format_cta_button(product_name, max_len=20)
        btn_w = min(tw, int(b_draw.textlength(btn_text, font=btn_font)) + round(76 * scale))
        btn_h = round(74 * scale)
        btn_x, btn_y = tx, cta_y + cta_h - btn_h - round(48 * scale)
        _draw_punchy_card(
            b_draw,
            (btn_x, btn_y, btn_w, btn_h),
            fill=badge_bg_rgb,
            border_rgb=stroke_rgb,
            radius=round(18 * scale),
            offset_px=round(7 * scale),
            border_w=max(3, round(4 * scale)),
        )
        b_draw.text(
            (btn_x + btn_w // 2, btn_y + btn_h // 2),
            btn_text,
            font=btn_font,
            fill=_rgba(badge_fg_rgb),
            anchor="mm",
        )
        btn_img.save(cta_btn_path, format="PNG")
        return OffsetLiteCanvasLayers(
            bg_path=bg_path,
            float_a_path=float_a_path,
            float_b_path=float_b_path,
            title_path=title_path,
            card_path=None,
            info_path=info_path,
            cta_btn_path=cta_btn_path,
            progress_path=None,
            progress_box=None,
            media_box=None,
            num_box=ls_num_box,
            underline_path=ls_ul_c,
            underline_box=ls_ul_c_box,
        )

    # --- 2. LANDSCAPE STAT CALLOUT (CON SỐ KHỔNG LỒ WIPE REVEAL TRÁI + MEDIA PHẢI) ---
    if layout == "stat-callout":
        stat_val = (
            layout_plan.stat_value
            if layout_plan is not None and layout_plan.stat_value
            else num_label
        )
        stat_lbl = (
            layout_plan.stat_label
            if layout_plan is not None and layout_plan.stat_label
            else headline
        )
        stat_sz = round((164 if len(stat_val) <= 4 else 132 if len(stat_val) <= 6 else 104) * scale)
        t_draw = ImageDraw.Draw(title_img)
        t_draw.text(
            (pad_x, round(54 * scale)),
            stat_val,
            font=_load_font(stat_sz, bold=True),
            fill=_rgba(accent_rgb),
            stroke_width=max(5, round(7 * scale)),
            stroke_fill=_rgba(stroke_rgb),
            anchor="la",
        )
        ls_num_box = _padded_bbox(title_img) if template_effects else None
        _paste_hero_badge_visual(
            fa_img,
            illus_path=scene_illus,
            icon_path=hero_icon,
            cx=width - pad_x - round(84 * scale),
            cy=round(132 * scale),
            size=round(150 * scale),
            angle_deg=7.0,
            scale=scale,
        )
        title_img.save(title_path, format="PNG")
        fa_img.save(float_a_path, format="PNG")
        fb_img.save(float_b_path, format="PNG")

        card_y = round(258 * scale)
        card_h = round(574 * scale)
        left_cw = round(ls_w * (0.44 if media_size is not None else 0.74))
        left_cx = pad_x if media_size is not None else (width - left_cw) // 2

        info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        i_draw = ImageDraw.Draw(info_img)
        _draw_punchy_card(
            i_draw,
            (left_cx, card_y, left_cw, card_h),
            fill=card_rgb,
            border_rgb=stroke_rgb,
            radius=card_radius,
            offset_px=offset_px,
            border_w=border_w,
        )
        tx = left_cx + round(36 * scale)
        tw = left_cw - round(72 * scale)
        pill_txt = f"{num_label} · {(badge or ui_label('metric')).upper()[:18]}"
        f_pill = _load_font(round(22 * scale), bold=True)
        pw = min(tw, int(i_draw.textlength(pill_txt, font=f_pill)) + round(34 * scale))
        ph = round(40 * scale)
        py = card_y + round(36 * scale)
        i_draw.rounded_rectangle(
            (tx, py, tx + pw, py + ph), radius=ph // 2, fill=_rgba(badge_bg_rgb)
        )
        i_draw.text(
            (tx + pw // 2, py + ph // 2),
            pill_txt,
            font=f_pill,
            fill=_rgba(badge_fg_rgb),
            anchor="mm",
        )
        f_hl = _load_font(round(46 * scale), bold=True)
        hl_lines = _wrap_text(i_draw, stat_lbl, f_hl, tw, 3)
        hy = py + ph + round(28 * scale)
        for idx, line in enumerate(hl_lines):
            i_draw.text(
                (tx, hy + idx * round(56 * scale)),
                line,
                font=f_hl,
                fill=_rgba(card_ink),
                anchor="la",
            )
        ul_y = hy + len(hl_lines) * round(56 * scale) + round(8 * scale)
        ls_ul_s: Path | None = None
        ls_ul_s_box: tuple[int, int, int, int] | None = None
        if template_effects and hl_lines:
            ls_ul_s, uw_px, uh_px = _save_accent_underline(
                underline_path, min(tw, round(tw * 0.60)), round(9 * scale), accent_rgb
            )
            ls_ul_s_box = (tx, ul_y, uw_px, uh_px)
        sy = ul_y + round(24 * scale)
        f_sub = _load_font(round(26 * scale), bold=False)
        for idx, line in enumerate(_wrap_text(i_draw, highlights[0], f_sub, tw, 3)):
            if sy + idx * round(36 * scale) < card_y + card_h - round(32 * scale):
                i_draw.text(
                    (tx, sy + idx * round(36 * scale)),
                    line,
                    font=f_sub,
                    fill=_rgba(card_muted),
                    anchor="la",
                )
        info_img.save(info_path, format="PNG")

        if media_size is None:
            return OffsetLiteCanvasLayers(
                bg_path=bg_path,
                float_a_path=float_a_path,
                float_b_path=float_b_path,
                title_path=title_path,
                card_path=None,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=None,
                progress_box=None,
                media_box=None,
                num_box=ls_num_box,
                underline_path=ls_ul_s,
                underline_box=ls_ul_s_box,
            )

        card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        cd_draw = ImageDraw.Draw(card_img)
        rx = left_cx + left_cw + round(34 * scale)
        rw = pad_x + ls_w - rx
        m_pad = round(22 * scale)
        _draw_punchy_card(
            cd_draw,
            (rx, card_y, rw, card_h),
            fill=card_rgb,
            border_rgb=stroke_rgb,
            radius=card_radius,
            offset_px=offset_px,
            border_w=border_w,
        )
        src_w, src_h = media_size
        fsc = min((rw - m_pad * 2) / max(1, src_w), (card_h - m_pad * 2) / max(1, src_h))
        fw = max(2, int(round(src_w * fsc)) // 2 * 2)
        fh = max(2, int(round(src_h * fsc)) // 2 * 2)
        mx = rx + (rw - fw) // 2
        my = card_y + (card_h - fh) // 2
        cd_draw.rectangle(
            (mx - 2, my - 2, mx + fw + 2, my + fh + 2), outline=(*stroke_rgb, 65), width=2
        )
        card_img.save(card_path, format="PNG")
        return OffsetLiteCanvasLayers(
            bg_path=bg_path,
            float_a_path=float_a_path,
            float_b_path=float_b_path,
            title_path=title_path,
            card_path=card_path,
            info_path=info_path,
            cta_btn_path=None,
            progress_path=None,
            progress_box=None,
            media_box=(mx, my, fw, fh),
            num_box=ls_num_box,
            underline_path=ls_ul_s,
            underline_box=ls_ul_s_box,
        )

    # --- 3. LANDSCAPE BROWSER FOCUS (HEADER GỌN 1 HÀNG + THẺ MEDIA PHÓNG ĐẠI 78% CHIỀU RỘNG) ---
    if layout == "browser-focus" and media_size is not None:
        t_draw = ImageDraw.Draw(title_img)
        chip_txt = f"{num_label} · {(badge or ui_label('demo_live')).upper()[:16]}"
        f_chip = _load_font(round(23 * scale), bold=True)
        cw = int(t_draw.textlength(chip_txt, font=f_chip)) + round(36 * scale)
        ch = round(44 * scale)
        cy_top = round(42 * scale)
        t_draw.rounded_rectangle(
            (pad_x, cy_top, pad_x + cw, cy_top + ch),
            radius=ch // 2,
            fill=_rgba(accent_rgb),
            outline=_rgba(stroke_rgb),
            width=max(2, round(3.5 * scale)),
        )
        t_draw.text(
            (pad_x + cw // 2, cy_top + ch // 2),
            chip_txt,
            font=f_chip,
            fill=_rgba(_hex_rgb(contrast_text_for(f"#{accent_hex}"))),
            anchor="mm",
        )
        f_hl_bf = _load_font(round(42 * scale), bold=True)
        hl_1 = _wrap_text(t_draw, headline, f_hl_bf, ls_w - cw - round(180 * scale), 1)
        if hl_1:
            t_draw.text(
                (pad_x + cw + round(26 * scale), cy_top + ch // 2),
                hl_1[0],
                font=f_hl_bf,
                fill=_rgba(bg_ink_ls),
                anchor="lm",
            )
        ls_num_box = _padded_bbox(title_img) if template_effects else None
        _paste_hero_badge_visual(
            fa_img,
            illus_path=scene_illus,
            icon_path=hero_icon,
            cx=width - pad_x - round(66 * scale),
            cy=round(82 * scale),
            size=round(118 * scale),
            angle_deg=-5.0,
            scale=scale,
        )
        title_img.save(title_path, format="PNG")
        fa_img.save(float_a_path, format="PNG")
        fb_img.save(float_b_path, format="PNG")

        card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        cd_draw = ImageDraw.Draw(card_img)
        bf_w = round(ls_w * 0.78)
        bf_x = (width - bf_w - offset_px) // 2
        chrome_h = round(48 * scale)
        foot_h = round(74 * scale)
        m_pad = round(16 * scale)
        max_mh = round(724 * scale) - chrome_h - foot_h - m_pad
        src_w, src_h = media_size
        fsc = min((bf_w - m_pad * 2) / max(1, src_w), max_mh / max(1, src_h))
        fw = max(2, int(round(src_w * fsc)) // 2 * 2)
        fh = max(2, int(round(src_h * fsc)) // 2 * 2)
        bf_h = chrome_h + fh + m_pad + foot_h
        bf_y = round(120 * scale) + max(0, (round(724 * scale) - bf_h) // 2)
        _draw_punchy_card(
            cd_draw,
            (bf_x, bf_y, bf_w, bf_h),
            fill=card_rgb,
            border_rgb=stroke_rgb,
            radius=card_radius,
            offset_px=offset_px,
            border_w=border_w,
        )
        dot_y = bf_y + chrome_h // 2
        for di, dcol in enumerate(((239, 68, 68), (245, 158, 11), (34, 197, 94))):
            dx = bf_x + round(26 * scale) + di * round(22 * scale)
            dr = round(6 * scale)
            cd_draw.ellipse((dx - dr, dot_y - dr, dx + dr, dot_y + dr), fill=_rgba(dcol))
        cd_draw.line(
            (bf_x + 4, bf_y + chrome_h, bf_x + bf_w - 4, bf_y + chrome_h),
            fill=(*stroke_rgb, 60),
            width=2,
        )
        mx = bf_x + (bf_w - fw) // 2
        my = bf_y + chrome_h + round(8 * scale)
        cd_draw.rectangle(
            (mx - 2, my - 2, mx + fw + 2, my + fh + 2), outline=(*stroke_rgb, 65), width=2
        )
        cap_1 = _wrap_text(
            cd_draw,
            highlights[0],
            _load_font(round(24 * scale), bold=True),
            bf_w - round(60 * scale),
            1,
        )
        if cap_1:
            cd_draw.text(
                (bf_x + round(28 * scale), my + fh + round(20 * scale)),
                cap_1[0],
                font=_load_font(round(24 * scale), bold=True),
                fill=_rgba(card_ink),
                anchor="la",
            )
        ls_ul_bf: Path | None = None
        ls_ul_bf_box: tuple[int, int, int, int] | None = None
        if template_effects:
            ls_ul_bf, uw_px, uh_px = _save_accent_underline(
                underline_path, round(bf_w * 0.36), round(8 * scale), accent_rgb
            )
            ls_ul_bf_box = (bf_x + round(28 * scale), bf_y + bf_h - round(18 * scale), uw_px, uh_px)
        card_img.save(card_path, format="PNG")
        return OffsetLiteCanvasLayers(
            bg_path=bg_path,
            float_a_path=float_a_path,
            float_b_path=float_b_path,
            title_path=title_path,
            card_path=card_path,
            info_path=None,
            cta_btn_path=None,
            progress_path=None,
            progress_box=None,
            media_box=(mx, my, fw, fh),
            num_box=ls_num_box,
            underline_path=ls_ul_bf,
            underline_box=ls_ul_bf_box,
        )

    # --- 4. LANDSCAPE COMPARE PRICING (2 THẺ SO SÁNH SONG SONG TRÁI + MEDIA PHẢI) ---
    if layout == "compare-pricing":
        _draw_bold_hero_number(
            title_img,
            num_text=num_label,
            x=pad_x,
            y=round(28 * scale),
            font_size=round(126 * scale),
            stroke_rgb=stroke_rgb,
            fill_rgb=bg_rgb,
            scale=scale,
        )
        t_draw = ImageDraw.Draw(title_img)
        f_hl_cp = _load_font(round(38 * scale), bold=True)
        hl_x_cp = pad_x + round(385 * scale)
        hl_lines = _wrap_text(t_draw, headline, f_hl_cp, ls_w - round(550 * scale), 1)
        if hl_lines:
            t_draw.text(
                (hl_x_cp, round(88 * scale)),
                hl_lines[0],
                font=f_hl_cp,
                fill=_rgba(bg_ink_ls),
                anchor="lm",
            )
        ls_num_box = _padded_bbox(title_img) if template_effects else None
        _paste_hero_badge_visual(
            fa_img,
            illus_path=scene_illus,
            icon_path=hero_icon,
            cx=width - pad_x - round(74 * scale),
            cy=round(96 * scale),
            size=round(128 * scale),
            angle_deg=-6.0,
            scale=scale,
        )
        title_img.save(title_path, format="PNG")
        fa_img.save(float_a_path, format="PNG")
        fb_img.save(float_b_path, format="PNG")

        ls_ul_cp: Path | None = None
        ls_ul_cp_box: tuple[int, int, int, int] | None = None
        if template_effects and hl_lines:
            ls_ul_cp, uw_px, uh_px = _save_accent_underline(
                underline_path, round(ls_w * 0.28), round(8 * scale), accent_rgb
            )
            ls_ul_cp_box = (hl_x_cp, round(122 * scale), uw_px, uh_px)

        pair = (
            layout_plan.compare_items
            if layout_plan is not None and layout_plan.compare_items is not None
            else (
                (ui_label("starter"), highlights[0]),
                (ui_label("pro"), highlights[1] if len(highlights) > 1 else headline),
            )
        )
        left_zone_w = round(ls_w * (0.52 if media_size is not None else 0.84))
        left_x0 = pad_x if media_size is not None else (width - left_zone_w) // 2
        cmp_y = round(212 * scale)
        cmp_h = round(616 * scale)
        gap_col = round(22 * scale)
        col_off = round(10 * scale)
        col_w = (left_zone_w - gap_col - col_off * 2) // 2
        hdr_h = round(68 * scale)
        acc_fg = _hex_rgb(contrast_text_for(f"#{accent_hex}"))
        info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        i_draw = ImageDraw.Draw(info_img)
        for ci, (ct, cb) in enumerate(pair):
            cx = left_x0 + ci * (col_w + gap_col + col_off)
            _draw_punchy_card(
                i_draw,
                (cx, cmp_y, col_w, cmp_h),
                fill=card_rgb,
                border_rgb=stroke_rgb,
                radius=round(22 * scale),
                offset_px=col_off,
                border_w=border_w,
            )
            h_fill = stroke_rgb if ci == 0 else accent_rgb
            h_txt = (255, 255, 255) if ci == 0 else acc_fg
            i_draw.rounded_rectangle(
                (
                    cx + border_w // 2,
                    cmp_y + border_w // 2,
                    cx + col_w - border_w // 2,
                    cmp_y + hdr_h,
                ),
                radius=round(18 * scale),
                fill=_rgba(h_fill),
            )
            i_draw.rectangle(
                (
                    cx + border_w // 2,
                    cmp_y + hdr_h - round(16 * scale),
                    cx + col_w - border_w // 2,
                    cmp_y + hdr_h,
                ),
                fill=_rgba(h_fill),
            )
            i_draw.text(
                (cx + col_w // 2, cmp_y + hdr_h // 2),
                ct[:18],
                font=_load_font(round(23 * scale), bold=True),
                fill=_rgba(h_txt),
                anchor="mm",
            )
            f_b = _load_font(round(26 * scale), bold=True)
            for li, bl in enumerate(_wrap_text(i_draw, cb, f_b, col_w - round(44 * scale), 6)):
                i_draw.text(
                    (
                        cx + round(22 * scale),
                        cmp_y + hdr_h + round(32 * scale) + li * round(38 * scale),
                    ),
                    bl,
                    font=f_b,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
        info_img.save(info_path, format="PNG")

        if media_size is None:
            return OffsetLiteCanvasLayers(
                bg_path=bg_path,
                float_a_path=float_a_path,
                float_b_path=float_b_path,
                title_path=title_path,
                card_path=None,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=None,
                progress_box=None,
                media_box=None,
                num_box=ls_num_box,
                underline_path=ls_ul_cp,
                underline_box=ls_ul_cp_box,
            )

        card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        cd_draw = ImageDraw.Draw(card_img)
        rx = left_x0 + left_zone_w + round(30 * scale)
        rw = pad_x + ls_w - rx
        m_pad = round(20 * scale)
        _draw_punchy_card(
            cd_draw,
            (rx, cmp_y, rw, cmp_h),
            fill=card_rgb,
            border_rgb=stroke_rgb,
            radius=card_radius,
            offset_px=offset_px,
            border_w=border_w,
        )
        src_w, src_h = media_size
        fsc = min((rw - m_pad * 2) / max(1, src_w), (cmp_h - m_pad * 2) / max(1, src_h))
        fw = max(2, int(round(src_w * fsc)) // 2 * 2)
        fh = max(2, int(round(src_h * fsc)) // 2 * 2)
        mx = rx + (rw - fw) // 2
        my = cmp_y + (cmp_h - fh) // 2
        cd_draw.rectangle(
            (mx - 2, my - 2, mx + fw + 2, my + fh + 2), outline=(*stroke_rgb, 65), width=2
        )
        card_img.save(card_path, format="PNG")
        return OffsetLiteCanvasLayers(
            bg_path=bg_path,
            float_a_path=float_a_path,
            float_b_path=float_b_path,
            title_path=title_path,
            card_path=card_path,
            info_path=info_path,
            cta_btn_path=None,
            progress_path=None,
            progress_box=None,
            media_box=(mx, my, fw, fh),
            num_box=ls_num_box,
            underline_path=ls_ul_cp,
            underline_box=ls_ul_cp_box,
        )

    # --- 5. LANDSCAPE SPLIT CHECKLIST (2 THẺ RỜI: MEDIA TRÁI + CHECKLIST ĐẬM PHẢI)
    #     vs 6. HERO HOOK (1 THẺ TÂM ĐIỂM LỚN: CHỮ TRÁI + MEDIA PHẢI) ---
    _draw_bold_hero_number(
        title_img,
        num_text=num_label,
        x=pad_x,
        y=round(34 * scale),
        font_size=round(156 * scale),
        stroke_rgb=stroke_rgb,
        fill_rgb=bg_rgb,
        scale=scale,
    )
    ls_num_box = _padded_bbox(title_img) if template_effects else None
    _paste_hero_badge_visual(
        fa_img,
        illus_path=scene_illus,
        icon_path=hero_icon,
        cx=width - pad_x - round(98 * scale),
        cy=round(145 * scale),
        size=round(168 * scale),
        angle_deg=-6.0 if scene_index % 2 == 0 else 6.0,
        scale=scale,
    )
    title_img.save(title_path, format="PNG")
    fa_img.save(float_a_path, format="PNG")
    fb_img.save(float_b_path, format="PNG")

    assert media_size is not None
    src_w, src_h = media_size
    inner_pad = round(28 * scale)

    if layout == "split-checklist":
        card_y = round(height * 0.24)
        card_h = round(height * 0.57)
        media_w = round(ls_w * 0.52)
        chk_x = pad_x + media_w + round(32 * scale)
        chk_w = pad_x + ls_w - chk_x

        card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        cd_draw = ImageDraw.Draw(card_img)
        _draw_punchy_card(
            cd_draw,
            (pad_x, card_y, media_w, card_h),
            fill=card_rgb,
            border_rgb=stroke_rgb,
            radius=card_radius,
            offset_px=offset_px,
            border_w=border_w,
        )
        fsc = min(
            (media_w - inner_pad * 2) / max(1, src_w), (card_h - inner_pad * 2) / max(1, src_h)
        )
        fw = max(2, int(round(src_w * fsc)) // 2 * 2)
        fh = max(2, int(round(src_h * fsc)) // 2 * 2)
        mx = pad_x + (media_w - fw) // 2
        my = card_y + (card_h - fh) // 2
        cd_draw.rectangle(
            (mx - 2, my - 2, mx + fw + 2, my + fh + 2), outline=(*stroke_rgb, 65), width=2
        )
        card_img.save(card_path, format="PNG")

        info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        i_draw = ImageDraw.Draw(info_img)
        _draw_punchy_card(
            i_draw,
            (chk_x, card_y, chk_w, card_h),
            fill=card_rgb,
            border_rgb=stroke_rgb,
            radius=card_radius,
            offset_px=offset_px,
            border_w=border_w,
        )
        tx = chk_x + round(34 * scale)
        tw = chk_w - round(68 * scale)
        i_draw.text(
            (tx, card_y + round(34 * scale)),
            (badge or ui_label("highlight")).upper(),
            font=_load_font(round(23 * scale), bold=True),
            fill=_rgba(card_muted),
            anchor="la",
        )
        f_hl = _load_font(round(44 * scale), bold=True)
        hl_lines = _wrap_text(i_draw, headline, f_hl, tw, 2)
        hy = card_y + round(74 * scale)
        for idx, line in enumerate(hl_lines):
            i_draw.text(
                (tx, hy + idx * round(52 * scale)),
                line,
                font=f_hl,
                fill=_rgba(card_ink),
                anchor="la",
            )
        ul_y = hy + len(hl_lines) * round(52 * scale) + round(6 * scale)
        ls_ul_sc: Path | None = None
        ls_ul_sc_box: tuple[int, int, int, int] | None = None
        if template_effects and hl_lines:
            ls_ul_sc, uw_px, uh_px = _save_accent_underline(
                underline_path, min(tw, round(tw * 0.56)), round(9 * scale), accent_rgb
            )
            ls_ul_sc_box = (tx, ul_y, uw_px, uh_px)
        ry = ul_y + round(32 * scale)
        f_pt = _load_font(round(26 * scale), bold=True)
        chk_fg = _hex_rgb(contrast_text_for(f"#{accent_hex}"))
        for pt in highlights[:2]:
            pt_lines = _wrap_text(i_draw, pt, f_pt, tw - round(52 * scale), 2)
            r_dot = round(15 * scale)
            dcx = tx + r_dot
            dcy = ry + round(16 * scale)
            i_draw.ellipse(
                (dcx - r_dot, dcy - r_dot, dcx + r_dot, dcy + r_dot),
                fill=_rgba(accent_rgb),
                outline=_rgba(stroke_rgb),
                width=2,
            )
            i_draw.text(
                (dcx, dcy),
                "✓",
                font=_load_font(round(19 * scale), bold=True),
                fill=_rgba(chk_fg),
                anchor="mm",
            )
            for li, pl in enumerate(pt_lines):
                i_draw.text(
                    (tx + round(44 * scale), ry + li * round(34 * scale)),
                    pl,
                    font=f_pt,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
            ry += max(round(56 * scale), len(pt_lines) * round(35 * scale) + round(22 * scale))
        info_img.save(info_path, format="PNG")
        return OffsetLiteCanvasLayers(
            bg_path=bg_path,
            float_a_path=float_a_path,
            float_b_path=float_b_path,
            title_path=title_path,
            card_path=card_path,
            info_path=info_path,
            cta_btn_path=None,
            progress_path=None,
            progress_box=None,
            media_box=(mx, my, fw, fh),
            num_box=ls_num_box,
            underline_path=ls_ul_sc,
            underline_box=ls_ul_sc_box,
        )

    # HERO HOOK mặc định 16:9: 1 thẻ trắng tâm điểm (chữ trái + media phải)
    card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    cd_draw = ImageDraw.Draw(card_img)
    card_w = ls_w
    card_h = round(height * 0.56)
    card_x = pad_x
    card_y = round(height * 0.25)

    _draw_punchy_card(
        cd_draw,
        (card_x, card_y, card_w, card_h),
        fill=card_rgb,
        border_rgb=stroke_rgb,
        radius=card_radius,
        offset_px=offset_px,
        border_w=border_w,
    )

    left_w = round(card_w * 0.42) - inner_pad
    tx = card_x + round(40 * scale)
    cd_draw.text(
        (tx, card_y + round(44 * scale)),
        (badge or ui_label("highlight")).upper(),
        font=_load_font(round(24 * scale), bold=True),
        fill=_rgba(card_muted),
        anchor="la",
    )
    font_hl = _load_font(round(50 * scale), bold=True)
    hl_lines = _wrap_text(cd_draw, headline, font_hl, left_w, 3)
    for idx, line in enumerate(hl_lines):
        cd_draw.text(
            (tx, card_y + round(90 * scale) + idx * round(60 * scale)),
            line,
            font=font_hl,
            fill=_rgba(card_ink),
            anchor="la",
        )
    ls_ul_y = card_y + round(90 * scale) + len(hl_lines) * round(60 * scale) + round(6 * scale)
    ls_ul_saved: Path | None = None
    ls_ul_box: tuple[int, int, int, int] | None = None
    if template_effects and hl_lines:
        ls_ul_w = min(
            left_w,
            max(round(left_w * 0.48), int(cd_draw.textlength(hl_lines[-1], font=font_hl))),
        )
        ls_ul_saved, uw_px, uh_px = _save_accent_underline(
            underline_path, ls_ul_w, round(9 * scale), accent_rgb
        )
        ls_ul_box = (tx, ls_ul_y, uw_px, uh_px)
    sub_y = ls_ul_y + round(22 * scale)
    font_sub = _load_font(round(26 * scale), bold=False)
    for idx, line in enumerate(_wrap_text(cd_draw, highlights[0], font_sub, left_w, 2)):
        cd_draw.text(
            (tx, sub_y + idx * round(36 * scale)),
            line,
            font=font_sub,
            fill=_rgba(card_muted),
            anchor="la",
        )

    right_x = card_x + round(card_w * 0.44)
    max_mw = card_x + card_w - right_x - inner_pad
    max_mh = card_h - inner_pad * 2
    fit_scale = min(max_mw / max(1, src_w), max_mh / max(1, src_h))
    fit_w = max(2, int(round(src_w * fit_scale)) // 2 * 2)
    fit_h = max(2, int(round(src_h * fit_scale)) // 2 * 2)
    media_x = right_x + (max_mw - fit_w) // 2
    media_y = card_y + (card_h - fit_h) // 2
    cd_draw.rectangle(
        (media_x - 2, media_y - 2, media_x + fit_w + 2, media_y + fit_h + 2),
        outline=(*stroke_rgb, 65),
        width=2,
    )
    card_img.save(card_path, format="PNG")

    return OffsetLiteCanvasLayers(
        bg_path=bg_path,
        float_a_path=float_a_path,
        float_b_path=float_b_path,
        title_path=title_path,
        card_path=card_path,
        info_path=None,
        cta_btn_path=None,
        progress_path=None,
        progress_box=None,
        media_box=(media_x, media_y, fit_w, fit_h),
        num_box=ls_num_box,
        underline_path=ls_ul_saved,
        underline_box=ls_ul_box,
    )
