"""Dựng lớp RGBA cho template `review-pro`: SaaS Keynote kính tối đa bố cục (6 layout)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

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


@dataclass(frozen=True)
class ReviewProCanvasLayers:
    bg_path: Path
    title_path: Path | None
    card_path: Path | None
    info_path: Path | None
    cta_btn_path: Path | None
    progress_path: Path | None
    progress_box: tuple[int, int, int, int] | None
    media_box: tuple[int, int, int, int] | None
    chrome_bar_box: tuple[int, int, int, int] | None = None
    ripple_pos: tuple[int, int] | None = None


def _fit_box(src_w: int, src_h: int, max_w: int, max_h: int) -> tuple[int, int]:
    ratio = min(max_w / max(1, src_w), max_h / max(1, src_h))
    fw = max(2, int(round(src_w * ratio)) // 2 * 2)
    fh = max(2, int(round(src_h * ratio)) // 2 * 2)
    return fw, fh


def _draw_keynote_bg(
    width: int,
    height: int,
    bg_rgb: tuple[int, int, int],
    accent_rgb: tuple[int, int, int],
    *,
    scale: float,
    surface: str,
    bg_pattern: str = "dots-classic",
) -> Image.Image:
    """Nền dark/light glass hiện đại với quầng sáng accent mềm và 4 Visual DNA pattern."""
    bg = Image.new("RGBA", (width, height), _rgba(bg_rgb))
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    # Quầng sáng chính + phụ xoay vị trí nhẹ theo pattern và surface
    shift = bg_pattern in {"blueprint-grid", "clean-framed"}
    gx = round(width * (0.22 if (surface == "inverted") ^ shift else 0.78))
    gy = round(height * (0.26 if surface == "inverted" else 0.18))
    gr = round(min(width, height) * (0.62 if bg_pattern == "clean-framed" else 0.56))
    gd.ellipse((gx - gr, gy - gr, gx + gr, gy + gr), fill=(*accent_rgb, 44))
    g2x = round(width * (0.82 if (surface == "inverted") ^ shift else 0.16))
    g2y = round(height * (0.76 if bg_pattern != "diagonal-stripes" else 0.84))
    g2r = round(min(width, height) * 0.44)
    gd.ellipse((g2x - g2r, g2y - g2r, g2x + g2r, g2y + g2r), fill=(*accent_rgb, 26))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=max(32, round(110 * scale))))
    bg = Image.alpha_composite(bg, glow)

    draw = ImageDraw.Draw(bg, "RGBA")
    is_light = relative_luminance(f"#{bg_rgb[0]:02x}{bg_rgb[1]:02x}{bg_rgb[2]:02x}") > 0.42
    line_col = (15, 23, 42, 20) if is_light else (255, 255, 255, 18)
    dot_col = (15, 23, 42, 24) if is_light else (255, 255, 255, 22)

    if bg_pattern == "blueprint-grid":
        step = max(56, round(86 * scale))
        for x in range(0, width, step):
            draw.line((x, 0, x, height), fill=line_col, width=1)
        for y in range(0, height, step):
            draw.line((0, y, width, y), fill=line_col, width=1)
        # Dấu cộng giao điểm mảnh kiểu Keynote blueprint
        cr = max(3, round(5 * scale))
        cross_col = (*accent_rgb, 46)
        for y in range(step, height, step * 2):
            for x in range(step, width, step * 2):
                draw.line((x - cr, y, x + cr, y), fill=cross_col, width=1)
                draw.line((x, y - cr, x, y + cr), fill=cross_col, width=1)
    elif bg_pattern == "diagonal-stripes":
        band = max(72, round(110 * scale))
        stripe_col = (*accent_rgb, 18) if not is_light else (*accent_rgb, 14)
        for offset in range(-height, width + height, band):
            draw.line(
                (offset, 0, offset - height, height),
                fill=stripe_col,
                width=max(2, round(3 * scale)),
            )
    elif bg_pattern == "clean-framed":
        inset = max(18, round(28 * scale))
        frame_col = (*accent_rgb, 56) if not is_light else (*accent_rgb, 72)
        draw.rounded_rectangle(
            (inset, inset, width - inset, height - inset),
            radius=max(14, round(22 * scale)),
            outline=frame_col,
            width=max(2, round(2 * scale)),
        )
    else:
        step = max(36, round(54 * scale))
        r = max(1, round(1.5 * scale))
        for y in range(step // 2, height, step):
            for x in range(step // 2, width, step):
                draw.ellipse((x - r, y - r, x + r, y + r), fill=dot_col)
    return bg


def _draw_glass_panel_impl(
    canvas: Image.Image,
    box: tuple[int, int, int, int],
    *,
    fill_rgb: tuple[int, int, int],
    border_rgba: tuple[int, int, int, int],
    radius: int,
    scale: float,
    accent_top: tuple[int, int, int] | None = None,
    card_style: str = "balanced",
) -> None:
    """Thẻ kính SaaS có bóng sâu, viền mảnh và tùy biến hình học theo `card_style`."""
    x, y, w, h = box
    eff_radius = (
        max(8, round(radius * 0.45))
        if card_style == "sharp"
        else round(radius * 1.28)
        if card_style == "soft"
        else radius
    )
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    dy = round((10 if card_style == "sharp" else 18 if card_style == "soft" else 14) * scale)
    sd.rounded_rectangle(
        (x - round(4 * scale), y + dy, x + w + round(4 * scale), y + h + dy + round(8 * scale)),
        radius=eff_radius + round(4 * scale),
        fill=(2, 6, 14, 115 if card_style == "sharp" else 142),
    )
    blur_r = max(
        8, round((16 if card_style == "sharp" else 30 if card_style == "soft" else 24) * scale)
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=blur_r))
    canvas.alpha_composite(shadow)

    cd = ImageDraw.Draw(canvas)
    border_w = max(2, round((2.8 if card_style == "sharp" else 2.2) * scale))
    cd.rounded_rectangle(
        (x, y, x + w, y + h),
        radius=eff_radius,
        fill=(*fill_rgb, 244),
        outline=border_rgba,
        width=border_w,
    )
    if accent_top is not None:
        bar_ratio = 0.68 if card_style == "sharp" else 0.30 if card_style == "soft" else 0.42
        bar_w = max(round(w * bar_ratio), round(120 * scale))
        bx = x + (w - bar_w) // 2
        cd.rounded_rectangle(
            (bx, y + 1, bx + bar_w, y + max(4, round(5 * scale))),
            radius=3,
            fill=_rgba(accent_top),
        )


def _draw_macos_chrome_impl(
    draw: ImageDraw.ImageDraw,
    *,
    x: int,
    y: int,
    w: int,
    h: int,
    domain: str,
    chrome_rgb: tuple[int, int, int],
    muted_rgb: tuple[int, int, int],
    border_rgba: tuple[int, int, int, int],
    radius: int,
    scale: float,
    card_style: str = "balanced",
    accent_rgb: tuple[int, int, int] | None = None,
) -> tuple[int, int, int, int]:
    """Thanh tiêu đề cửa sổ trình duyệt thích ứng theo `card_style` (balanced/sharp/soft)."""
    eff_radius = (
        max(8, round(radius * 0.45))
        if card_style == "sharp"
        else round(radius * 1.28)
        if card_style == "soft"
        else radius
    )
    draw.rounded_rectangle(
        (x, y, x + w, y + h + eff_radius), radius=eff_radius, fill=(*chrome_rgb, 250)
    )
    draw.rectangle((x, y + h, x + w, y + h + eff_radius), fill=(0, 0, 0, 0))
    draw.line((x + 2, y + h, x + w - 2, y + h), fill=border_rgba, width=max(1, round(1.8 * scale)))

    dot_y = y + h // 2
    dot_r = max(5, round(7 * scale))
    if card_style == "sharp":
        # Chấm viền tối giản kiểu Linear/Arc window
        for i in range(3):
            dx = x + round(28 * scale) + i * round(22 * scale)
            draw.ellipse(
                (dx - dot_r, dot_y - dot_r, dx + dot_r, dot_y + dot_r),
                outline=(*muted_rgb, 180),
                width=max(2, round(2 * scale)),
            )
    else:
        for i, col in enumerate(((255, 95, 86), (255, 189, 46), (39, 201, 63))):
            dx = x + round(28 * scale) + i * round(24 * scale)
            draw.ellipse((dx - dot_r, dot_y - dot_r, dx + dot_r, dot_y + dot_r), fill=_rgba(col))

    addr_w = min(round(w * 0.52), round(420 * scale))
    addr_h = round(32 * scale)
    ax = (x + round(108 * scale)) if card_style == "sharp" else (x + (w - addr_w) // 2)
    ay = dot_y - addr_h // 2
    addr_r = max(6, round(8 * scale)) if card_style == "sharp" else (addr_h // 2)
    draw.rounded_rectangle(
        (ax, ay, ax + addr_w, ay + addr_h),
        radius=addr_r,
        fill=(255, 255, 255, 22 if card_style == "soft" else 18),
        outline=(*(accent_rgb or muted_rgb), 72) if card_style == "soft" else (255, 255, 255, 28),
        width=1,
    )
    if card_style == "soft" and accent_rgb is not None:
        ind_r = max(4, round(5 * scale))
        draw.ellipse(
            (
                ax + round(16 * scale) - ind_r,
                dot_y - ind_r,
                ax + round(16 * scale) + ind_r,
                dot_y + ind_r,
            ),
            fill=_rgba(accent_rgb),
        )
    draw.text(
        (ax + addr_w // 2, dot_y),
        f"https://{domain}",
        font=_load_font(round(19 * scale), bold=False),
        fill=_rgba(muted_rgb),
        anchor="mm",
    )
    return (x, y, w, h)


def build_review_pro_layers(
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
) -> ReviewProCanvasLayers:
    """Sinh lớp RGBA Review Pro (6 bố cục Keynote + Glass Sheen + Cursor Ripple)."""
    del is_video_media
    output_dir.mkdir(parents=True, exist_ok=True)
    is_portrait = height > width
    scale = (width / 1080.0) if is_portrait else (height / 1080.0)
    layout = layout_plan.layout if layout_plan is not None else "hero-hook"
    surface = layout_plan.surface if layout_plan is not None else "base"
    bg_pattern = layout_plan.bg_pattern if layout_plan is not None else "dots-classic"
    card_style = layout_plan.card_style if layout_plan is not None else "balanced"

    bg_rgb = _hex_rgb(bg_hex, "#090F17")
    accent_rgb = _hex_rgb(accent_hex, "#10B981")
    card_rgb = _hex_rgb(card_hex, "#111827")
    is_light_bg = relative_luminance(f"#{bg_hex}") > 0.42
    is_light_card = relative_luminance(f"#{card_hex}") > 0.42

    ink_rgb = (15, 23, 42) if is_light_bg else (248, 250, 252)
    muted_rgb = (71, 85, 105) if is_light_bg else (156, 174, 196)
    card_ink = (15, 23, 42) if is_light_card else (248, 250, 252)
    card_muted = (71, 85, 105) if is_light_card else (164, 180, 200)
    border_rgba = (15, 23, 42, 40) if is_light_card else (255, 255, 255, 38)
    chrome_rgb = _mix(card_rgb, (255, 255, 255) if not is_light_card else (15, 23, 42), 0.06)
    acc_fg = _hex_rgb(contrast_text_for(f"#{accent_hex}"))
    card_matches_accent = contrast_ratio_hex(f"#{card_hex}", f"#{accent_hex}") < 2.2
    card_accent_rgb: tuple[int, int, int] = card_ink if card_matches_accent else accent_rgb
    card_btn_bg: tuple[int, int, int] = card_ink if card_matches_accent else accent_rgb
    card_btn_fg: tuple[int, int, int] = card_rgb if card_matches_accent else acc_fg

    domain = _domain_label(website_url, product_name)
    highlights = _extract_highlights(scene, override, narration, headline)

    bg_path = output_dir / f"{scene_id}_rp_bg.png"
    title_path = output_dir / f"{scene_id}_rp_title.png"
    card_path = output_dir / f"{scene_id}_rp_card.png"
    info_path = output_dir / f"{scene_id}_rp_info.png"
    cta_btn_path = output_dir / f"{scene_id}_rp_cta.png"
    progress_path = output_dir / f"{scene_id}_rp_prog.png"

    bg_img = _draw_keynote_bg(
        width,
        height,
        bg_rgb,
        accent_rgb,
        scale=scale,
        surface=surface,
        bg_pattern=bg_pattern,
    )
    _draw_glass_panel = partial(_draw_glass_panel_impl, card_style=card_style)
    _draw_macos_chrome = partial(
        _draw_macos_chrome_impl, card_style=card_style, accent_rgb=accent_rgb
    )
    bg_draw = ImageDraw.Draw(bg_img)

    pad_x = round((62 if is_portrait else 72) * scale)
    content_w = width - pad_x * 2

    # Thanh tiến độ chia phân đoạn mảnh ở mép trên
    seg_y = round((42 if is_portrait else 24) * scale)
    seg_h = max(4, round(6 * scale))
    seg_gap = round(10 * scale)
    seg_total = max(1, scene_total)
    seg_w = (content_w - seg_gap * (seg_total - 1)) // seg_total
    active_seg_box: tuple[int, int, int, int] | None = None
    track_col = (15, 23, 42, 42) if is_light_bg else (255, 255, 255, 36)
    done_col = _rgba(accent_rgb, 200)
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
    bg_img.save(bg_path, format="PNG")

    def _draw_top_header(
        canvas_img: Image.Image, *, compact: bool = False
    ) -> tuple[int, tuple[int, int, int, int] | None]:
        t_draw = ImageDraw.Draw(canvas_img)
        pill_y = round(84 * scale)
        badge_txt = f"{scene_index:02d}/{scene_total:02d} · {(badge or 'REVIEW').upper()[:18]}"
        font_bdg = _load_font(round(22 * scale), bold=True)
        bw = min(content_w, int(t_draw.textlength(badge_txt, font=font_bdg)) + round(36 * scale))
        bh = round(40 * scale)
        t_draw.rounded_rectangle(
            (pad_x, pill_y, pad_x + bw, pill_y + bh),
            radius=bh // 2,
            fill=(*accent_rgb, 34),
            outline=(*accent_rgb, 185),
            width=max(2, round(2 * scale)),
        )
        t_draw.text(
            (pad_x + bw // 2, pill_y + bh // 2),
            badge_txt,
            font=font_bdg,
            fill=_rgba(accent_rgb),
            anchor="mm",
        )
        # Tên sản phẩm căn phải
        t_draw.text(
            (width - pad_x, pill_y + bh // 2),
            domain,
            font=_load_font(round(22 * scale), bold=False),
            fill=_rgba(muted_rgb),
            anchor="rm",
        )
        font_hl = _load_font(round((48 if compact else 58) * scale), bold=True)
        hl_lines = _wrap_text(t_draw, headline, font_hl, content_w, 2)
        hl_y = pill_y + bh + round(22 * scale)
        lh = round((58 if compact else 68) * scale)
        for idx, line in enumerate(hl_lines):
            t_draw.text(
                (pad_x, hl_y + idx * lh),
                line,
                font=font_hl,
                fill=_rgba(ink_rgb),
                anchor="la",
            )
        return hl_y + len(hl_lines) * lh, (pad_x, pill_y, content_w, bh)

    if is_portrait:
        radius = round(26 * scale)
        chrome_h = round(58 * scale)

        # --- 1. CTA CLOSER ---
        if layout == "cta-closer" or (
            media_size is None and layout not in {"stat-callout", "compare-pricing"}
        ):
            cta_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            cta_y = round(280 * scale)
            cta_h = round(920 * scale)
            _draw_glass_panel(
                cta_img,
                (pad_x, cta_y, content_w, cta_h),
                fill_rgb=card_rgb,
                border_rgba=border_rgba,
                radius=round(32 * scale),
                scale=scale,
                accent_top=card_accent_rgb,
            )
            cd = ImageDraw.Draw(cta_img)
            # Tag pill giữa trên
            tag_txt = (badge or ui_label("try_now")).upper()[:24]
            font_tag = _load_font(round(24 * scale), bold=True)
            tw = int(cd.textlength(tag_txt, font=font_tag)) + round(44 * scale)
            th = round(44 * scale)
            ty = cta_y + round(96 * scale)
            cd.rounded_rectangle(
                (width // 2 - tw // 2, ty, width // 2 + tw // 2, ty + th),
                radius=th // 2,
                fill=(*card_accent_rgb, 36),
                outline=(*card_accent_rgb, 190),
                width=2,
            )
            cd.text(
                (width // 2, ty + th // 2),
                tag_txt,
                font=font_tag,
                fill=_rgba(card_accent_rgb),
                anchor="mm",
            )
            font_hl = _load_font(round(68 * scale), bold=True)
            hl_lines = _wrap_text(cd, headline, font_hl, content_w - round(96 * scale), 3)
            if len(hl_lines) >= 3:
                font_hl = _load_font(round(56 * scale), bold=True)
                hl_lines = _wrap_text(cd, headline, font_hl, content_w - round(96 * scale), 3)
            hy = ty + th + round(52 * scale)
            hl_lh = round((80 if len(hl_lines) <= 2 else 68) * scale)
            for idx, line in enumerate(hl_lines):
                cd.text(
                    (width // 2, hy + idx * hl_lh),
                    line,
                    font=font_hl,
                    fill=_rgba(card_ink),
                    anchor="ma",
                )
            sy = hy + len(hl_lines) * hl_lh + round(32 * scale)
            font_sub = _load_font(round(30 * scale), bold=False)
            for idx, line in enumerate(
                _wrap_text(cd, highlights[0], font_sub, content_w - round(120 * scale), 2)
            ):
                cd.text(
                    (width // 2, sy + idx * round(42 * scale)),
                    line,
                    font=font_sub,
                    fill=_rgba(card_muted),
                    anchor="ma",
                )
            cd.text(
                (width // 2, cta_y + cta_h - round(76 * scale)),
                f"https://{domain}",
                font=_load_font(round(26 * scale), bold=True),
                fill=_rgba(card_accent_rgb),
                anchor="mm",
            )
            cta_img.save(info_path, format="PNG")

            btn_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            bd = ImageDraw.Draw(btn_img)
            btn_txt = format_cta_button(product_name, max_len=20)
            font_btn = _load_font(round(32 * scale), bold=True)
            btn_w = min(
                content_w - round(96 * scale),
                int(bd.textlength(btn_txt, font=font_btn)) + round(96 * scale),
            )
            btn_h = round(88 * scale)
            btn_x = (width - btn_w) // 2
            btn_y = cta_y + cta_h - round(226 * scale)
            bd.rounded_rectangle(
                (btn_x, btn_y, btn_x + btn_w, btn_y + btn_h),
                radius=btn_h // 2,
                fill=_rgba(card_btn_bg),
            )
            bd.text(
                (width // 2, btn_y + btn_h // 2),
                btn_txt,
                font=font_btn,
                fill=_rgba(card_btn_fg),
                anchor="mm",
            )
            btn_img.save(cta_btn_path, format="PNG")
            return ReviewProCanvasLayers(
                bg_path=bg_path,
                title_path=None,
                card_path=None,
                info_path=info_path,
                cta_btn_path=cta_btn_path,
                progress_path=progress_path if active_seg_box else None,
                progress_box=active_seg_box,
                media_box=None,
                chrome_bar_box=(pad_x, cta_y, content_w, round(72 * scale))
                if template_effects
                else None,
                ripple_pos=(btn_x + round(btn_w * 0.72), btn_y + btn_h // 2)
                if template_effects
                else None,
            )

        # --- 2. STAT CALLOUT (KEYNOTE GIANT METRIC SLIDE + PROOF WINDOW) ---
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
            info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            st_y = round(102 * scale)
            st_h = round(560 * scale) if media_size is not None else round(980 * scale)
            _draw_glass_panel(
                info_img,
                (pad_x, st_y, content_w, st_h),
                fill_rgb=card_rgb,
                border_rgba=_rgba(card_accent_rgb, 110),
                radius=round(30 * scale),
                scale=scale,
                accent_top=card_accent_rgb,
            )
            idraw = ImageDraw.Draw(info_img)
            metric_lbl = (badge or ui_label("metric")).upper()[:20]
            tag_txt = f"{scene_index:02d}/{scene_total:02d} · {metric_lbl}"
            font_tag = _load_font(round(23 * scale), bold=True)
            tw = int(idraw.textlength(tag_txt, font=font_tag)) + round(40 * scale)
            th = round(42 * scale)
            ty = st_y + round(42 * scale)
            idraw.rounded_rectangle(
                (width // 2 - tw // 2, ty, width // 2 + tw // 2, ty + th),
                radius=th // 2,
                fill=(*card_accent_rgb, 34),
            )
            idraw.text(
                (width // 2, ty + th // 2),
                tag_txt,
                font=font_tag,
                fill=_rgba(card_accent_rgb),
                anchor="mm",
            )
            stat_sz = round(
                (196 if len(stat_val) <= 4 else 156 if len(stat_val) <= 6 else 120) * scale
            )
            big_y = ty + th + round((34 if media_size is not None else 110) * scale)
            idraw.text(
                (width // 2, big_y),
                stat_val,
                font=_load_font(stat_sz, bold=True),
                fill=_rgba(card_accent_rgb),
                anchor="ma",
            )
            ly = big_y + round(stat_sz * 1.12)
            font_lbl = _load_font(round(44 * scale), bold=True)
            lbl_lines = _wrap_text(idraw, stat_lbl, font_lbl, content_w - round(88 * scale), 2)
            for idx, line in enumerate(lbl_lines):
                idraw.text(
                    (width // 2, ly + idx * round(54 * scale)),
                    line,
                    font=font_lbl,
                    fill=_rgba(card_ink),
                    anchor="ma",
                )
            sy = ly + len(lbl_lines) * round(54 * scale) + round(14 * scale)
            font_sub = _load_font(round(25 * scale), bold=False)
            for idx, line in enumerate(
                _wrap_text(idraw, highlights[0], font_sub, content_w - round(108 * scale), 2)
            ):
                if sy + idx * round(34 * scale) < st_y + st_h - round(30 * scale):
                    idraw.text(
                        (width // 2, sy + idx * round(34 * scale)),
                        line,
                        font=font_sub,
                        fill=_rgba(card_muted),
                        anchor="ma",
                    )
            info_img.save(info_path, format="PNG")

            if media_size is None:
                return ReviewProCanvasLayers(
                    bg_path=bg_path,
                    title_path=None,
                    card_path=None,
                    info_path=info_path,
                    cta_btn_path=None,
                    progress_path=progress_path if active_seg_box else None,
                    progress_box=active_seg_box,
                    media_box=None,
                    chrome_bar_box=(pad_x, st_y, content_w, round(68 * scale))
                    if template_effects
                    else None,
                    ripple_pos=None,
                )

            card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            src_w, src_h = media_size
            mc_y = st_y + st_h + round(36 * scale)
            mc_avail = round(1418 * scale) - mc_y
            pad_in = round(18 * scale)
            fit_w, fit_h = _fit_box(
                src_w,
                src_h,
                content_w - pad_in * 2,
                max(round(280 * scale), mc_avail - chrome_h - pad_in * 2),
            )
            mc_h = chrome_h + fit_h + pad_in * 2
            _draw_glass_panel(
                card_img,
                (pad_x, mc_y, content_w, mc_h),
                fill_rgb=card_rgb,
                border_rgba=border_rgba,
                radius=radius,
                scale=scale,
            )
            cd = ImageDraw.Draw(card_img)
            bar_box = _draw_macos_chrome(
                cd,
                x=pad_x,
                y=mc_y,
                w=content_w,
                h=chrome_h,
                domain=domain,
                chrome_rgb=chrome_rgb,
                muted_rgb=card_muted,
                border_rgba=border_rgba,
                radius=radius,
                scale=scale,
            )
            mx = pad_x + (content_w - fit_w) // 2
            my = mc_y + chrome_h + pad_in
            card_img.save(card_path, format="PNG")
            return ReviewProCanvasLayers(
                bg_path=bg_path,
                title_path=None,
                card_path=card_path,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=progress_path if active_seg_box else None,
                progress_box=active_seg_box,
                media_box=(mx, my, fit_w, fit_h),
                chrome_bar_box=bar_box if template_effects else None,
                ripple_pos=(mx + round(fit_w * 0.62), my + round(fit_h * 0.44))
                if template_effects
                else None,
            )

        # --- 3. BROWSER FOCUS (OVERSIZED MACOS SHOWCASE 65% + SLIM CAPTION PILL) ---
        if layout == "browser-focus" and media_size is not None:
            title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            hdr_bot, _ = _draw_top_header(title_img, compact=True)
            title_img.save(title_path, format="PNG")

            card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            src_w, src_h = media_size
            pad_in = round(18 * scale)
            foot_h = round(92 * scale)
            bf_top = max(round(276 * scale), hdr_bot + round(24 * scale))
            bf_avail = round(1418 * scale) - bf_top
            fit_w, fit_h = _fit_box(
                src_w,
                src_h,
                content_w - pad_in * 2,
                max(round(460 * scale), bf_avail - chrome_h - foot_h - pad_in),
            )
            bf_h = chrome_h + fit_h + pad_in + foot_h
            bf_y = bf_top + max(0, (bf_avail - bf_h) // 2)
            _draw_glass_panel(
                card_img,
                (pad_x, bf_y, content_w, bf_h),
                fill_rgb=card_rgb,
                border_rgba=border_rgba,
                radius=radius,
                scale=scale,
                accent_top=accent_rgb,
            )
            cd = ImageDraw.Draw(card_img)
            bar_box = _draw_macos_chrome(
                cd,
                x=pad_x,
                y=bf_y,
                w=content_w,
                h=chrome_h,
                domain=domain,
                chrome_rgb=chrome_rgb,
                muted_rgb=card_muted,
                border_rgba=border_rgba,
                radius=radius,
                scale=scale,
            )
            mx = pad_x + (content_w - fit_w) // 2
            my = bf_y + chrome_h + round(10 * scale)
            cap_y = my + fit_h + round(20 * scale)
            cd.line(
                (
                    pad_x + round(24 * scale),
                    cap_y - round(10 * scale),
                    pad_x + content_w - round(24 * scale),
                    cap_y - round(10 * scale),
                ),
                fill=border_rgba,
                width=1,
            )
            font_cap = _load_font(round(26 * scale), bold=True)
            cap_lines = _wrap_text(cd, highlights[0], font_cap, content_w - round(72 * scale), 2)
            for idx, line in enumerate(cap_lines):
                cd.text(
                    (pad_x + round(32 * scale), cap_y + idx * round(34 * scale)),
                    line,
                    font=font_cap,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
            card_img.save(card_path, format="PNG")
            return ReviewProCanvasLayers(
                bg_path=bg_path,
                title_path=title_path,
                card_path=card_path,
                info_path=None,
                cta_btn_path=None,
                progress_path=progress_path if active_seg_box else None,
                progress_box=active_seg_box,
                media_box=(mx, my, fit_w, fit_h),
                chrome_bar_box=bar_box if template_effects else None,
                ripple_pos=(mx + round(fit_w * 0.58), my + round(fit_h * 0.42))
                if template_effects
                else None,
            )

        # --- 4. SPLIT CHECKLIST (BENTO KÍNH 2 Ô TRÊN + CỬA SỔ MACOS DƯỚI) ---
        if layout == "split-checklist" and media_size is not None:
            title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            hdr_bot, _ = _draw_top_header(title_img, compact=True)
            title_img.save(title_path, format="PNG")

            info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            row_y = max(round(274 * scale), hdr_bot + round(24 * scale))
            gap_b = round(20 * scale)
            col_w = (content_w - gap_b) // 2
            bento_h = round(276 * scale)
            pts = list(highlights[:2])
            while len(pts) < 2:
                pts.append(headline)
            for ci, pt in enumerate(pts):
                bx = pad_x + ci * (col_w + gap_b)
                _draw_glass_panel(
                    info_img,
                    (bx, row_y, col_w, bento_h),
                    fill_rgb=card_rgb,
                    border_rgba=(*accent_rgb, 110) if ci == 0 else border_rgba,
                    radius=round(22 * scale),
                    scale=scale * 0.8,
                )
                idraw = ImageDraw.Draw(info_img)
                idraw.text(
                    (bx + round(24 * scale), row_y + round(24 * scale)),
                    f"0{ci + 1}",
                    font=_load_font(round(28 * scale), bold=True),
                    fill=_rgba(accent_rgb),
                    anchor="la",
                )
                font_pt = _load_font(round(26 * scale), bold=True)
                for li, pl in enumerate(
                    _wrap_text(idraw, pt, font_pt, col_w - round(48 * scale), 4)
                ):
                    idraw.text(
                        (
                            bx + round(24 * scale),
                            row_y + round(72 * scale) + li * round(36 * scale),
                        ),
                        pl,
                        font=font_pt,
                        fill=_rgba(card_ink),
                        anchor="la",
                    )
            info_img.save(info_path, format="PNG")

            card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            src_w, src_h = media_size
            pad_in = round(18 * scale)
            mc_y = row_y + bento_h + round(32 * scale)
            mc_avail = round(1418 * scale) - mc_y
            fit_w, fit_h = _fit_box(
                src_w,
                src_h,
                content_w - pad_in * 2,
                max(round(300 * scale), mc_avail - chrome_h - pad_in * 2),
            )
            mc_h = chrome_h + fit_h + pad_in * 2
            _draw_glass_panel(
                card_img,
                (pad_x, mc_y, content_w, mc_h),
                fill_rgb=card_rgb,
                border_rgba=border_rgba,
                radius=radius,
                scale=scale,
            )
            cd = ImageDraw.Draw(card_img)
            bar_box = _draw_macos_chrome(
                cd,
                x=pad_x,
                y=mc_y,
                w=content_w,
                h=chrome_h,
                domain=domain,
                chrome_rgb=chrome_rgb,
                muted_rgb=card_muted,
                border_rgba=border_rgba,
                radius=radius,
                scale=scale,
            )
            mx = pad_x + (content_w - fit_w) // 2
            my = mc_y + chrome_h + pad_in
            card_img.save(card_path, format="PNG")
            return ReviewProCanvasLayers(
                bg_path=bg_path,
                title_path=title_path,
                card_path=card_path,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=progress_path if active_seg_box else None,
                progress_box=active_seg_box,
                media_box=(mx, my, fit_w, fit_h),
                chrome_bar_box=bar_box if template_effects else None,
                ripple_pos=(mx + round(fit_w * 0.48), my + round(fit_h * 0.50))
                if template_effects
                else None,
            )

        # --- 5. COMPARE PRICING (2 THẺ KÍNH SO SÁNH SONG SONG + PROOF WINDOW) ---
        if layout == "compare-pricing":
            title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            hdr_bot, _ = _draw_top_header(title_img, compact=True)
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
            cmp_y = max(round(274 * scale), hdr_bot + round(24 * scale))
            cmp_h = round(420 * scale) if media_size is not None else round(680 * scale)
            gap_col = round(22 * scale)
            col_w = (content_w - gap_col) // 2
            for ci, (col_title, col_body) in enumerate(pair):
                cx = pad_x + ci * (col_w + gap_col)
                _draw_glass_panel(
                    info_img,
                    (cx, cmp_y, col_w, cmp_h),
                    fill_rgb=card_rgb,
                    border_rgba=(*accent_rgb, 185) if ci == 1 else border_rgba,
                    radius=round(24 * scale),
                    scale=scale * 0.85,
                    accent_top=accent_rgb if ci == 1 else None,
                )
                idraw = ImageDraw.Draw(info_img)
                font_ct = _load_font(round(22 * scale), bold=True)
                pw = min(
                    col_w - round(36 * scale),
                    int(idraw.textlength(col_title[:18], font=font_ct)) + round(30 * scale),
                )
                ph = round(40 * scale)
                py = cmp_y + round(28 * scale)
                idraw.rounded_rectangle(
                    (cx + round(24 * scale), py, cx + round(24 * scale) + pw, py + ph),
                    radius=ph // 2,
                    fill=_rgba(accent_rgb) if ci == 1 else (255, 255, 255, 22),
                )
                idraw.text(
                    (cx + round(24 * scale) + pw // 2, py + ph // 2),
                    col_title[:18],
                    font=font_ct,
                    fill=_rgba(acc_fg if ci == 1 else card_ink),
                    anchor="mm",
                )
                font_b = _load_font(round(27 * scale), bold=True)
                by = py + ph + round(28 * scale)
                for li, bl in enumerate(
                    _wrap_text(idraw, col_body, font_b, col_w - round(48 * scale), 5)
                ):
                    idraw.text(
                        (cx + round(24 * scale), by + li * round(39 * scale)),
                        bl,
                        font=font_b,
                        fill=_rgba(card_ink),
                        anchor="la",
                    )
            info_img.save(info_path, format="PNG")

            if media_size is None:
                return ReviewProCanvasLayers(
                    bg_path=bg_path,
                    title_path=title_path,
                    card_path=None,
                    info_path=info_path,
                    cta_btn_path=None,
                    progress_path=progress_path if active_seg_box else None,
                    progress_box=active_seg_box,
                    media_box=None,
                    chrome_bar_box=(pad_x, cmp_y, content_w, round(60 * scale))
                    if template_effects
                    else None,
                    ripple_pos=None,
                )

            card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            src_w, src_h = media_size
            pad_in = round(18 * scale)
            mc_y = cmp_y + cmp_h + round(32 * scale)
            mc_avail = round(1418 * scale) - mc_y
            fit_w, fit_h = _fit_box(
                src_w,
                src_h,
                content_w - pad_in * 2,
                max(round(260 * scale), mc_avail - chrome_h - pad_in * 2),
            )
            mc_h = chrome_h + fit_h + pad_in * 2
            _draw_glass_panel(
                card_img,
                (pad_x, mc_y, content_w, mc_h),
                fill_rgb=card_rgb,
                border_rgba=border_rgba,
                radius=radius,
                scale=scale,
            )
            cd = ImageDraw.Draw(card_img)
            bar_box = _draw_macos_chrome(
                cd,
                x=pad_x,
                y=mc_y,
                w=content_w,
                h=chrome_h,
                domain=domain,
                chrome_rgb=chrome_rgb,
                muted_rgb=card_muted,
                border_rgba=border_rgba,
                radius=radius,
                scale=scale,
            )
            mx = pad_x + (content_w - fit_w) // 2
            my = mc_y + chrome_h + pad_in
            card_img.save(card_path, format="PNG")
            return ReviewProCanvasLayers(
                bg_path=bg_path,
                title_path=title_path,
                card_path=card_path,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=progress_path if active_seg_box else None,
                progress_box=active_seg_box,
                media_box=(mx, my, fit_w, fit_h),
                chrome_bar_box=bar_box if template_effects else None,
                ripple_pos=(mx + round(fit_w * 0.64), my + round(fit_h * 0.46))
                if template_effects
                else None,
            )

        # --- 6. HERO HOOK (MẶC ĐỊNH: TIÊU ĐỀ KEYNOTE LỚN + CỬA SỔ MACOS + THẺ KÍNH ĐIỂM NHẤN) ---
        title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        hdr_bot, _ = _draw_top_header(title_img, compact=False)
        title_img.save(title_path, format="PNG")

        card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        assert media_size is not None
        src_w, src_h = media_size
        pad_in = round(18 * scale)
        win_y = max(round(318 * scale), hdr_bot + round(28 * scale))
        fit_w, fit_h = _fit_box(src_w, src_h, content_w - pad_in * 2, round(610 * scale))
        win_h = chrome_h + fit_h + pad_in * 2
        _draw_glass_panel(
            card_img,
            (pad_x, win_y, content_w, win_h),
            fill_rgb=card_rgb,
            border_rgba=border_rgba,
            radius=radius,
            scale=scale,
            accent_top=accent_rgb,
        )
        cd = ImageDraw.Draw(card_img)
        bar_box = _draw_macos_chrome(
            cd,
            x=pad_x,
            y=win_y,
            w=content_w,
            h=chrome_h,
            domain=domain,
            chrome_rgb=chrome_rgb,
            muted_rgb=card_muted,
            border_rgba=border_rgba,
            radius=radius,
            scale=scale,
        )
        mx = pad_x + (content_w - fit_w) // 2
        my = win_y + chrome_h + pad_in
        card_img.save(card_path, format="PNG")

        info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        idraw_m = ImageDraw.Draw(info_img)
        font_h = _load_font(round(27 * scale), bold=True)
        wrapped_pts: list[list[str]] = [
            _wrap_text(idraw_m, pt, font_h, content_w - round(84 * scale), 2)
            for pt in highlights[:2]
        ]
        total_lines = sum(len(lines) for lines in wrapped_pts)
        inf_y = win_y + win_h + round(28 * scale)
        desired_h = round(56 * scale) + total_lines * round(40 * scale)
        inf_h = min(max(round(108 * scale), desired_h), round(1418 * scale) - inf_y)
        if inf_h >= round(96 * scale):
            _draw_glass_panel(
                info_img,
                (pad_x, inf_y, content_w, inf_h),
                fill_rgb=card_rgb,
                border_rgba=border_rgba,
                radius=round(22 * scale),
                scale=scale * 0.75,
            )
            idraw = ImageDraw.Draw(info_img)
            # Vạch nhấn dọc trái
            idraw.rounded_rectangle(
                (
                    pad_x + round(24 * scale),
                    inf_y + round(24 * scale),
                    pad_x + round(31 * scale),
                    inf_y + inf_h - round(24 * scale),
                ),
                radius=4,
                fill=_rgba(accent_rgb),
            )
            hy0 = inf_y + round(28 * scale)
            for lines in wrapped_pts:
                for pl in lines:
                    if hy0 + round(34 * scale) <= inf_y + inf_h - round(16 * scale):
                        idraw.text(
                            (pad_x + round(52 * scale), hy0),
                            pl,
                            font=font_h,
                            fill=_rgba(card_ink),
                            anchor="la",
                        )
                        hy0 += round(38 * scale)
                hy0 += round(6 * scale)
            info_img.save(info_path, format="PNG")
            info_out: Path | None = info_path
        else:
            info_out = None

        return ReviewProCanvasLayers(
            bg_path=bg_path,
            title_path=title_path,
            card_path=card_path,
            info_path=info_out,
            cta_btn_path=None,
            progress_path=progress_path if active_seg_box else None,
            progress_box=active_seg_box,
            media_box=(mx, my, fit_w, fit_h),
            chrome_bar_box=bar_box if template_effects else None,
            ripple_pos=(mx + round(fit_w * 0.62), my + round(fit_h * 0.44))
            if template_effects
            else None,
        )

    # --- LANDSCAPE 16:9 (6 BỐ CỤC KEYNOTE ĐA DẠNG) ---
    radius = round(22 * scale)
    chrome_h = round(48 * scale)
    ls_top = round(74 * scale)
    ls_h = round(758 * scale)

    def _render_ls_macos(
        *,
        box_x: int,
        box_y: int,
        max_w: int,
        max_h: int,
        center_in_w: int | None = None,
        foot_caption: str | None = None,
    ) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
        assert media_size is not None
        c_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        sw, sh = media_size
        p_in = round(16 * scale)
        f_h = round(68 * scale) if foot_caption else 0
        fw, fh = _fit_box(
            sw, sh, max_w - p_in * 2, max(round(200 * scale), max_h - chrome_h - p_in * 2 - f_h)
        )
        w_w = min(max_w, fw + p_in * 2) if center_in_w is not None else max_w
        w_h = chrome_h + fh + p_in * 2 + f_h
        wx = box_x + (max(0, (center_in_w - w_w) // 2) if center_in_w is not None else 0)
        wy = box_y + max(0, (max_h - w_h) // 2)
        _draw_glass_panel(
            c_img,
            (wx, wy, w_w, w_h),
            fill_rgb=card_rgb,
            border_rgba=border_rgba,
            radius=radius,
            scale=scale,
            accent_top=accent_rgb,
        )
        cd_w = ImageDraw.Draw(c_img)
        b_box = _draw_macos_chrome(
            cd_w,
            x=wx,
            y=wy,
            w=w_w,
            h=chrome_h,
            domain=domain,
            chrome_rgb=chrome_rgb,
            muted_rgb=card_muted,
            border_rgba=border_rgba,
            radius=radius,
            scale=scale,
        )
        mx = wx + (w_w - fw) // 2
        my = wy + chrome_h + p_in
        if foot_caption:
            cap_y = my + fh + round(16 * scale)
            cd_w.line(
                (
                    wx + round(20 * scale),
                    cap_y - round(8 * scale),
                    wx + w_w - round(20 * scale),
                    cap_y - round(8 * scale),
                ),
                fill=border_rgba,
                width=1,
            )
            c1 = _wrap_text(
                cd_w,
                foot_caption,
                _load_font(round(23 * scale), bold=True),
                w_w - round(52 * scale),
                1,
            )
            if c1:
                cd_w.text(
                    (wx + round(26 * scale), cap_y + round(6 * scale)),
                    c1[0],
                    font=_load_font(round(23 * scale), bold=True),
                    fill=_rgba(card_ink),
                    anchor="la",
                )
        c_img.save(card_path, format="PNG")
        return (mx, my, fw, fh), b_box

    # --- 1. LANDSCAPE CTA CLOSER ---
    if layout == "cta-closer" or (
        media_size is None and layout not in {"stat-callout", "compare-pricing"}
    ):
        cta_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        cw, ch = round(width * 0.68), round(height * 0.62)
        cx, cy = (width - cw) // 2, round(height * 0.16)
        _draw_glass_panel(
            cta_img,
            (cx, cy, cw, ch),
            fill_rgb=card_rgb,
            border_rgba=border_rgba,
            radius=round(28 * scale),
            scale=scale,
            accent_top=card_accent_rgb,
        )
        cd = ImageDraw.Draw(cta_img)
        tag_txt = (badge or ui_label("try_now")).upper()[:22]
        f_tag = _load_font(round(22 * scale), bold=True)
        tw = int(cd.textlength(tag_txt, font=f_tag)) + round(40 * scale)
        th = round(40 * scale)
        ty = cy + round(56 * scale)
        cd.rounded_rectangle(
            (width // 2 - tw // 2, ty, width // 2 + tw // 2, ty + th),
            radius=th // 2,
            fill=(*card_accent_rgb, 34),
            outline=(*card_accent_rgb, 185),
            width=2,
        )
        cd.text(
            (width // 2, ty + th // 2),
            tag_txt,
            font=f_tag,
            fill=_rgba(card_accent_rgb),
            anchor="mm",
        )
        font_hl = _load_font(round(56 * scale), bold=True)
        hl_lines = _wrap_text(cd, headline, font_hl, cw - round(108 * scale), 2)
        hy = ty + th + round(36 * scale)
        for idx, line in enumerate(hl_lines):
            cd.text(
                (width // 2, hy + idx * round(68 * scale)),
                line,
                font=font_hl,
                fill=_rgba(card_ink),
                anchor="ma",
            )
        sy = hy + len(hl_lines) * round(68 * scale) + round(18 * scale)
        f_sub = _load_font(round(26 * scale), bold=False)
        for idx, line in enumerate(
            _wrap_text(cd, highlights[0], f_sub, cw - round(140 * scale), 2)
        ):
            cd.text(
                (width // 2, sy + idx * round(36 * scale)),
                line,
                font=f_sub,
                fill=_rgba(card_muted),
                anchor="ma",
            )
        cd.text(
            (width // 2, cy + ch - round(52 * scale)),
            f"https://{domain}",
            font=_load_font(round(24 * scale), bold=True),
            fill=_rgba(card_accent_rgb),
            anchor="mm",
        )
        cta_img.save(info_path, format="PNG")

        btn_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        bd = ImageDraw.Draw(btn_img)
        btn_txt = format_cta_button(product_name, max_len=20)
        f_btn = _load_font(round(28 * scale), bold=True)
        btn_w = min(
            cw - round(140 * scale), int(bd.textlength(btn_txt, font=f_btn)) + round(84 * scale)
        )
        btn_h = round(74 * scale)
        btn_x, btn_y = (width - btn_w) // 2, cy + ch - round(168 * scale)
        bd.rounded_rectangle(
            (btn_x, btn_y, btn_x + btn_w, btn_y + btn_h), radius=btn_h // 2, fill=_rgba(card_btn_bg)
        )
        bd.text(
            (width // 2, btn_y + btn_h // 2),
            btn_txt,
            font=f_btn,
            fill=_rgba(card_btn_fg),
            anchor="mm",
        )
        btn_img.save(cta_btn_path, format="PNG")
        return ReviewProCanvasLayers(
            bg_path=bg_path,
            title_path=None,
            card_path=None,
            info_path=info_path,
            cta_btn_path=cta_btn_path,
            progress_path=progress_path if active_seg_box else None,
            progress_box=active_seg_box,
            media_box=None,
            chrome_bar_box=(cx, cy, cw, round(60 * scale)) if template_effects else None,
            ripple_pos=(btn_x + round(btn_w * 0.72), btn_y + btn_h // 2)
            if template_effects
            else None,
        )

    # --- 2. LANDSCAPE STAT CALLOUT (KEYNOTE GIANT MINT STAT TRÁI + MACOS WINDOW PHẢI) ---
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
        st_w = round(content_w * (0.44 if media_size is not None else 0.70))
        st_x = pad_x if media_size is not None else (width - st_w) // 2
        st_h = round(600 * scale)
        st_y = ls_top + (ls_h - st_h) // 2
        info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        _draw_glass_panel(
            info_img,
            (st_x, st_y, st_w, st_h),
            fill_rgb=card_rgb,
            border_rgba=_rgba(card_accent_rgb, 110),
            radius=round(28 * scale),
            scale=scale,
            accent_top=card_accent_rgb,
        )
        idraw = ImageDraw.Draw(info_img)
        tag_txt = (
            f"{scene_index:02d}/{scene_total:02d} · {(badge or ui_label('metric')).upper()[:18]}"
        )
        f_tag = _load_font(round(21 * scale), bold=True)
        tw = int(idraw.textlength(tag_txt, font=f_tag)) + round(36 * scale)
        th = round(38 * scale)
        ty = st_y + round(44 * scale)
        idraw.rounded_rectangle(
            (st_x + st_w // 2 - tw // 2, ty, st_x + st_w // 2 + tw // 2, ty + th),
            radius=th // 2,
            fill=(*card_accent_rgb, 34),
        )
        idraw.text(
            (st_x + st_w // 2, ty + th // 2),
            tag_txt,
            font=f_tag,
            fill=_rgba(card_accent_rgb),
            anchor="mm",
        )
        stat_sz = round((166 if len(stat_val) <= 4 else 132 if len(stat_val) <= 6 else 102) * scale)
        big_y = ty + th + round(38 * scale)
        idraw.text(
            (st_x + st_w // 2, big_y),
            stat_val,
            font=_load_font(stat_sz, bold=True),
            fill=_rgba(card_accent_rgb),
            anchor="ma",
        )
        ly = big_y + round(stat_sz * 1.12)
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
            if sy + li * round(32 * scale) < st_y + st_h - round(32 * scale):
                idraw.text(
                    (st_x + st_w // 2, sy + li * round(32 * scale)),
                    line,
                    font=f_sub,
                    fill=_rgba(card_muted),
                    anchor="ma",
                )
        info_img.save(info_path, format="PNG")

        if media_size is None:
            return ReviewProCanvasLayers(
                bg_path=bg_path,
                title_path=None,
                card_path=None,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=progress_path if active_seg_box else None,
                progress_box=active_seg_box,
                media_box=None,
                chrome_bar_box=(st_x, st_y, st_w, round(60 * scale)) if template_effects else None,
                ripple_pos=None,
            )

        rx = st_x + st_w + round(40 * scale)
        rw = width - pad_x - rx
        m_box, b_box = _render_ls_macos(box_x=rx, box_y=ls_top, max_w=rw, max_h=ls_h)
        return ReviewProCanvasLayers(
            bg_path=bg_path,
            title_path=None,
            card_path=card_path,
            info_path=info_path,
            cta_btn_path=None,
            progress_path=progress_path if active_seg_box else None,
            progress_box=active_seg_box,
            media_box=m_box,
            chrome_bar_box=b_box if template_effects else None,
            ripple_pos=(m_box[0] + round(m_box[2] * 0.62), m_box[1] + round(m_box[3] * 0.44))
            if template_effects
            else None,
        )

    # --- 3. LANDSCAPE BROWSER FOCUS (HEADER GỌN 1 HÀNG + CỬA SỔ MACOS PHÓNG ĐẠI GIỮA 78%) ---
    if layout == "browser-focus" and media_size is not None:
        title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        td = ImageDraw.Draw(title_img)
        badge_txt = f"{scene_index:02d}/{scene_total:02d} · {(badge or 'DEMO').upper()[:14]}"
        f_bdg = _load_font(round(20 * scale), bold=True)
        bw = int(td.textlength(badge_txt, font=f_bdg)) + round(32 * scale)
        bh = round(38 * scale)
        ty = round(68 * scale)
        td.rounded_rectangle(
            (pad_x, ty, pad_x + bw, ty + bh),
            radius=bh // 2,
            fill=(*accent_rgb, 36),
            outline=(*accent_rgb, 185),
            width=2,
        )
        td.text(
            (pad_x + bw // 2, ty + bh // 2),
            badge_txt,
            font=f_bdg,
            fill=_rgba(accent_rgb),
            anchor="mm",
        )
        f_hl_bf = _load_font(round(38 * scale), bold=True)
        hl_1 = _wrap_text(td, headline, f_hl_bf, content_w - bw - round(180 * scale), 1)
        if hl_1:
            td.text(
                (pad_x + bw + round(22 * scale), ty + bh // 2),
                hl_1[0],
                font=f_hl_bf,
                fill=_rgba(ink_rgb),
                anchor="lm",
            )
        td.text(
            (width - pad_x, ty + bh // 2),
            domain,
            font=_load_font(round(21 * scale), bold=False),
            fill=_rgba(muted_rgb),
            anchor="rm",
        )
        title_img.save(title_path, format="PNG")

        m_box, b_box = _render_ls_macos(
            box_x=pad_x,
            box_y=round(128 * scale),
            max_w=round(content_w * 0.78),
            max_h=round(714 * scale),
            center_in_w=content_w,
            foot_caption=highlights[0],
        )
        return ReviewProCanvasLayers(
            bg_path=bg_path,
            title_path=title_path,
            card_path=card_path,
            info_path=None,
            cta_btn_path=None,
            progress_path=progress_path if active_seg_box else None,
            progress_box=active_seg_box,
            media_box=m_box,
            chrome_bar_box=b_box if template_effects else None,
            ripple_pos=(m_box[0] + round(m_box[2] * 0.58), m_box[1] + round(m_box[3] * 0.44))
            if template_effects
            else None,
        )

    # --- 4. LANDSCAPE COMPARE PRICING (2 THẺ KÍNH SO SÁNH TRÁI + MACOS WINDOW PHẢI) ---
    if layout == "compare-pricing":
        pair = (
            layout_plan.compare_items
            if layout_plan is not None and layout_plan.compare_items is not None
            else (
                (ui_label("starter"), highlights[0]),
                (ui_label("pro"), highlights[1] if len(highlights) > 1 else headline),
            )
        )
        left_zone_w = round(content_w * (0.52 if media_size is not None else 0.84))
        left_x0 = pad_x if media_size is not None else (width - left_zone_w) // 2

        title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        td = ImageDraw.Draw(title_img)
        badge_txt = (
            f"{scene_index:02d}/{scene_total:02d} · {(badge or ui_label('pricing')).upper()[:16]}"
        )
        f_bdg = _load_font(round(20 * scale), bold=True)
        bw = int(td.textlength(badge_txt, font=f_bdg)) + round(32 * scale)
        bh = round(36 * scale)
        td.rounded_rectangle(
            (left_x0, ls_top, left_x0 + bw, ls_top + bh),
            radius=bh // 2,
            fill=(*accent_rgb, 36),
            outline=(*accent_rgb, 180),
            width=2,
        )
        td.text(
            (left_x0 + bw // 2, ls_top + bh // 2),
            badge_txt,
            font=f_bdg,
            fill=_rgba(accent_rgb),
            anchor="mm",
        )
        f_hl_cp = _load_font(round(42 * scale), bold=True)
        hl_lines = _wrap_text(td, headline, f_hl_cp, left_zone_w, 2)
        hy = ls_top + bh + round(18 * scale)
        for li, line in enumerate(hl_lines):
            td.text(
                (left_x0, hy + li * round(50 * scale)),
                line,
                font=f_hl_cp,
                fill=_rgba(ink_rgb),
                anchor="la",
            )
        title_img.save(title_path, format="PNG")

        info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        cmp_y = hy + len(hl_lines) * round(50 * scale) + round(24 * scale)
        cmp_h = ls_top + ls_h - cmp_y - round(16 * scale)
        gap_col = round(22 * scale)
        col_w = (left_zone_w - gap_col) // 2
        for ci, (ct, cb) in enumerate(pair):
            cx = left_x0 + ci * (col_w + gap_col)
            _draw_glass_panel(
                info_img,
                (cx, cmp_y, col_w, cmp_h),
                fill_rgb=card_rgb,
                border_rgba=(*accent_rgb, 185) if ci == 1 else border_rgba,
                radius=round(22 * scale),
                scale=scale * 0.85,
                accent_top=accent_rgb if ci == 1 else None,
            )
            idraw = ImageDraw.Draw(info_img)
            f_ct = _load_font(round(21 * scale), bold=True)
            pw = min(
                col_w - round(34 * scale),
                int(idraw.textlength(ct[:18], font=f_ct)) + round(28 * scale),
            )
            ph = round(38 * scale)
            py = cmp_y + round(26 * scale)
            idraw.rounded_rectangle(
                (cx + round(22 * scale), py, cx + round(22 * scale) + pw, py + ph),
                radius=ph // 2,
                fill=_rgba(accent_rgb) if ci == 1 else (255, 255, 255, 22),
            )
            idraw.text(
                (cx + round(22 * scale) + pw // 2, py + ph // 2),
                ct[:18],
                font=f_ct,
                fill=_rgba(acc_fg if ci == 1 else card_ink),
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

        if media_size is None:
            return ReviewProCanvasLayers(
                bg_path=bg_path,
                title_path=title_path,
                card_path=None,
                info_path=info_path,
                cta_btn_path=None,
                progress_path=progress_path if active_seg_box else None,
                progress_box=active_seg_box,
                media_box=None,
                chrome_bar_box=(left_x0, cmp_y, left_zone_w, round(54 * scale))
                if template_effects
                else None,
                ripple_pos=None,
            )

        rx = left_x0 + left_zone_w + round(36 * scale)
        rw = width - pad_x - rx
        m_box, b_box = _render_ls_macos(box_x=rx, box_y=ls_top, max_w=rw, max_h=ls_h)
        return ReviewProCanvasLayers(
            bg_path=bg_path,
            title_path=title_path,
            card_path=card_path,
            info_path=info_path,
            cta_btn_path=None,
            progress_path=progress_path if active_seg_box else None,
            progress_box=active_seg_box,
            media_box=m_box,
            chrome_bar_box=b_box if template_effects else None,
            ripple_pos=(m_box[0] + round(m_box[2] * 0.64), m_box[1] + round(m_box[3] * 0.46))
            if template_effects
            else None,
        )

    # --- 5. LANDSCAPE SPLIT CHECKLIST (MACOS WINDOW TRÁI + 2 Ô BENTO KÍNH XẾP CHỒNG PHẢI)
    #     vs 6. HERO HOOK (TIÊU ĐỀ KEYNOTE TRÁI + CỬA SỔ MACOS PHẢI) ---
    flip = layout == "split-checklist"
    left_w = round(content_w * 0.40)
    right_w = content_w - left_w - round(38 * scale)
    text_x = (pad_x + right_w + round(38 * scale)) if flip else pad_x
    win_x = pad_x if flip else (pad_x + left_w + round(38 * scale))
    top_y = round(92 * scale)
    panel_h = round(height * 0.66)

    title_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    td = ImageDraw.Draw(title_img)
    badge_txt = f"{scene_index:02d}/{scene_total:02d} · {(badge or 'REVIEW').upper()[:16]}"
    font_bdg = _load_font(round(20 * scale), bold=True)
    bw = min(left_w, int(td.textlength(badge_txt, font=font_bdg)) + round(32 * scale))
    bh = round(36 * scale)
    td.rounded_rectangle(
        (text_x, top_y, text_x + bw, top_y + bh),
        radius=bh // 2,
        fill=(*accent_rgb, 36),
        outline=(*accent_rgb, 180),
        width=2,
    )
    td.text(
        (text_x + bw // 2, top_y + bh // 2),
        badge_txt,
        font=font_bdg,
        fill=_rgba(accent_rgb),
        anchor="mm",
    )
    font_hl = _load_font(round(46 * scale), bold=True)
    hl_lines = _wrap_text(td, headline, font_hl, left_w, 3)
    hy = top_y + bh + round(22 * scale)
    for idx, line in enumerate(hl_lines):
        td.text(
            (text_x, hy + idx * round(56 * scale)),
            line,
            font=font_hl,
            fill=_rgba(ink_rgb),
            anchor="la",
        )

    info_out_ls: Path | None = None
    if flip:
        # 2 thẻ Bento kính xếp dọc bên dưới tiêu đề cho `split-checklist`
        info_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        by = hy + len(hl_lines) * round(56 * scale) + round(24 * scale)
        pts = list(highlights[:2])
        while len(pts) < 2:
            pts.append(headline)
        b_h = min(
            round(160 * scale),
            max(round(118 * scale), (top_y + panel_h - by - round(18 * scale)) // 2),
        )
        f_pt = _load_font(round(24 * scale), bold=True)
        for ci, pt in enumerate(pts):
            cy_b = by + ci * (b_h + round(18 * scale))
            _draw_glass_panel(
                info_img,
                (text_x, cy_b, left_w, b_h),
                fill_rgb=card_rgb,
                border_rgba=(*accent_rgb, 120) if ci == 0 else border_rgba,
                radius=round(18 * scale),
                scale=scale * 0.75,
            )
            idraw = ImageDraw.Draw(info_img)
            idraw.text(
                (text_x + round(22 * scale), cy_b + round(20 * scale)),
                f"0{ci + 1}",
                font=_load_font(round(24 * scale), bold=True),
                fill=_rgba(accent_rgb),
                anchor="la",
            )
            for li, pl in enumerate(_wrap_text(idraw, pt, f_pt, left_w - round(44 * scale), 2)):
                idraw.text(
                    (text_x + round(22 * scale), cy_b + round(56 * scale) + li * round(32 * scale)),
                    pl,
                    font=f_pt,
                    fill=_rgba(card_ink),
                    anchor="la",
                )
        info_img.save(info_path, format="PNG")
        info_out_ls = info_path
    else:
        py = hy + len(hl_lines) * round(56 * scale) + round(24 * scale)
        font_pt = _load_font(round(24 * scale), bold=False)
        for pt in highlights[:2]:
            for pl in _wrap_text(td, f"• {pt}", font_pt, left_w, 2):
                if py < top_y + panel_h - round(20 * scale):
                    td.text((text_x, py), pl, font=font_pt, fill=_rgba(muted_rgb), anchor="la")
                    py += round(34 * scale)
            py += round(10 * scale)
    title_img.save(title_path, format="PNG")

    m_box, bar_box = _render_ls_macos(box_x=win_x, box_y=top_y, max_w=right_w, max_h=panel_h)
    return ReviewProCanvasLayers(
        bg_path=bg_path,
        title_path=title_path,
        card_path=card_path,
        info_path=info_out_ls,
        cta_btn_path=None,
        progress_path=progress_path if active_seg_box else None,
        progress_box=active_seg_box,
        media_box=m_box,
        chrome_bar_box=bar_box if template_effects else None,
        ripple_pos=(m_box[0] + round(m_box[2] * 0.62), m_box[1] + round(m_box[3] * 0.44))
        if template_effects
        else None,
    )
