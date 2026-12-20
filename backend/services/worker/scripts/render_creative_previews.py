"""Render all 12 real preview MP4s. Offline: original demo images, local music/SFX, no AI calls.

Run from worker: python scripts/render_creative_previews.py [--template ID] [--ratio 9:16]
Requires installed Playwright Chromium, ffmpeg/ffprobe on PATH (or Settings env).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, cast

from PIL import Image, ImageDraw, ImageFont

from worker.render.creative_registry import registry
from worker.render.ffmpeg import render_video
from worker.render.tts import Synthesizer
from worker.settings import Settings


def demo_dashboard(path: Path, published: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (1350, 780), "#18211b")
    draw = ImageDraw.Draw(image)
    font_path = Path("C:/Windows/Fonts/arial.ttf")
    font = (
        ImageFont.truetype(str(font_path), 32)
        if font_path.is_file()
        else ImageFont.load_default(size=32)
    )
    large = (
        ImageFont.truetype(str(font_path), 57)
        if font_path.is_file()
        else ImageFont.load_default(size=57)
    )
    draw.rectangle((0, 0, 272, 780), fill="#111914")
    draw.text((38, 42), "Sprintboard", font=font, fill="#d3ff76")
    for index, word in enumerate(["Tổng quan", "Chiến dịch", "Lịch đăng", "Báo cáo"]):
        top = 145 + index * 68
        if index == 1:
            draw.rounded_rectangle((22, top - 12, 247, top + 46), 14, fill="#2b4127")
        draw.text((38, top), word, font=font, fill="#deebdf")
    draw.text((325, 58), "Chiến dịch tháng 12", font=large, fill="#f0f8ef")
    draw.rounded_rectangle((1001, 72, 1295, 137), 30, fill="#d3ff76")
    draw.text((1037, 86), "Đã đăng" if published else "Lên lịch đăng", font=font, fill="#18211b")
    for index, (title, value) in enumerate(
        [("Lượt xem", "24.8K"), ("Tương tác", "8.4%"), ("Đã xuất bản", "12" if published else "11")]
    ):
        x = 325 + index * 329
        fill = "#d3ff76" if index == 0 else "#26352a"
        ink = "#18211b" if index == 0 else "#f0f8ef"
        draw.rounded_rectangle((x, 193, x + 310, 370), 20, fill=fill)
        draw.text((x + 24, 214), title, font=font, fill=ink)
        draw.text((x + 24, 271), value, font=large, fill=ink)
    draw.rounded_rectangle((325, 398, 1295, 730), 22, fill="#202c23")
    draw.text((354, 424), "Hiệu suất nội dung", font=font, fill="#f0f8ef")
    for y in (515, 560, 605, 650):
        draw.line((355, y, 1260, y), fill="#344639", width=2)
    points = [
        (355, 649),
        (510, 616),
        (660, 628),
        (810, 565),
        (960, 587),
        (1110, 529),
        (1260, 488 if published else 521),
    ]
    draw.polygon(points + [(1260, 695), (355, 695)], fill="#324b32")
    draw.line(points, fill="#d3ff76", width=8, joint="curve")
    image.save(path)


DEMO_PRODUCTS = {
    "bento-saas-showcase": (
        "Sprintboard",
        "Quản lý cả chiến dịch ở một nơi",
        ["Lập kế hoạch", "Theo dõi hiệu suất", "Xuất bản nội dung"],
        ["board-draft.png", "board-live.png"],
        1.50,
    ),
    "viral-screen-demo": (
        "Lên lịch trong 10 giây",
        "Từ bản nháp đến lịch đăng ngay trong một màn hình",
        ["Chọn lịch đăng", "Theo dõi chiến dịch"],
        ["board-draft.png", "board-live.png"],
        1.25,
    ),
    "cinematic-ai-launch": (
        "Aurora One",
        "Một cách mới để biến dữ liệu thành ý tưởng",
        ["Tư duy liền mạch", "Tăng tốc sáng tạo"],
        ["aurora.jpg", "aurora-detail.jpg"],
        1.42,
    ),
    "before-after": (
        "Đánh thức màu sắc",
        "Bản gốc và bản đã cân chỉnh màu",
        ["Giữ nguyên từng chi tiết", "Cân bằng ánh sáng"],
        ["cabin-original.jpg", "cabin-graded.jpg"],
        1.05,
    ),
    "premium-minimal": (
        "Form & Field",
        "Ánh sáng dịu từ gốm thủ công",
        ["Từng lớp men gốm", "Ánh sáng cho nhà"],
        ["ceramic-lamp.jpg"],
        1.57,
    ),
    "prompt-to-result": (
        "Từ chữ thành ảnh",
        "Minh họa quy trình từ prompt đến ảnh đã chọn",
        ["Nhập ý tưởng", "Xem ảnh đã chọn"],
        ["greenhouse.jpg"],
        1.55,
    ),
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--template")
    parser.add_argument("--ratio", choices=["9:16", "16:9"])
    args = parser.parse_args()
    settings = Settings.from_env()
    worker = Path(__file__).resolve().parents[1]
    root = worker.parents[2]
    pages = worker / "data/creative-preview-pages"
    output = worker / "data/creative-preview-renders"
    public = root / "frontend/public/creative-templates"
    public.mkdir(parents=True, exist_ok=True)
    pages.mkdir(parents=True, exist_ok=True)
    demo_dashboard(pages / "board-draft.png", False)
    demo_dashboard(pages / "board-live.png", True)
    sources = Path(__file__).with_name("creative_preview_assets")
    for source in sources.glob("*.jpg"):
        shutil.copyfile(source, pages / source.name)
    subprocess.run(
        [
            settings.ffmpeg_bin,
            "-y",
            "-i",
            str(pages / "cabin-graded.jpg"),
            "-vf",
            "eq=contrast=0.78:saturation=0.32:brightness=0.045",
            "-frames:v",
            "1",
            "-update",
            "1",
            str(pages / "cabin-original.jpg"),
        ],
        check=True,
        capture_output=True,
    )
    settings = settings.model_copy(update={"page_store_dir": str(pages), "render_scene_workers": 2})
    options: dict[str, Any] = {
        "resolution": "720p",
        "audio_mode": "music-sfx",
        "target_duration_s": 8,
        "creative_inputs": {
            "before_asset_id": "cabin-original.jpg",
            "after_asset_id": "cabin-graded.jpg",
            "creative_prompt": "Nhà kính giữa rừng thông, sương sớm và ánh đèn vàng",
            "result_asset_id": "greenhouse.jpg",
        },
        "bgm_preset": "upbeat-social",
        "sfx_preset": "ui-minimal",
    }
    results = []
    for template in registry().templates:
        if args.template and template.id != args.template:
            continue
        name, tagline, features, assets, poster_time = DEMO_PRODUCTS[template.id]
        product_options = {
            "product_name": name,
            "website_url": f"https://{template.id}.example",
            "pkb": {
                "identity": {"name": {"value": name}, "tagline": {"value": tagline}},
                "features": [{"name": feature} for feature in features],
            },
            "asset_paths": {filename: str(pages / filename) for filename in assets},
        }
        for ratio in template.ratios:
            if args.ratio and ratio != args.ratio:
                continue
            suffix = "portrait" if ratio == "9:16" else "landscape"
            name = f"{template.id}-{suffix}"
            result = render_video(
                {},
                {**options, **product_options, "template": template.id, "aspect_ratio": ratio},
                output / name,
                settings,
                cast(Synthesizer, None),
            )
            assert result.manifest["qa"]["passed"], result.manifest
            destination = public / f"{name}.mp4"
            shutil.copyfile(result.video, destination)
            subprocess.run(
                [
                    settings.ffmpeg_bin,
                    "-y",
                    "-ss",
                    str(poster_time),
                    "-i",
                    str(destination),
                    "-frames:v",
                    "1",
                    "-q:v",
                    "3",
                    "-update",
                    "1",
                    str(public / f"{name}.jpg"),
                ],
                check=True,
                capture_output=True,
            )
            results.append(
                {
                    "template": template.id,
                    "ratio": ratio,
                    "qa": result.manifest["qa"],
                    "duration_s": result.manifest["duration_s"],
                    "video": str(destination),
                }
            )
            print(json.dumps(results[-1]), flush=True)
    # A filtered rerender must retain the verification entries of the other templates.
    all_results = []
    for manifest_path in sorted(output.glob("*/result_manifest.json")):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        all_results.append(
            {
                "template": manifest["template"],
                "ratio": manifest["ratio"],
                "duration_s": manifest["duration_s"],
                "qa": manifest["qa"],
            }
        )
    (output / "verification.json").write_text(json.dumps(all_results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
