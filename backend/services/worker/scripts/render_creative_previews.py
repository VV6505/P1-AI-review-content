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


def demo_image(path: Path, after: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (1400, 1000), "#f6f7fc")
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
    draw.rectangle((0, 0, 280, 1000), fill="#15172c")
    draw.text((35, 45), "codecast.", font=font, fill="#fff")
    for i, word in enumerate(["Workspace", "Projects", "Library", "Insights"]):
        draw.text((35, 165 + i * 95), word, font=font, fill="#b4b8dc")
    draw.text((330, 70), "Your next creative idea.", font=large, fill="#20223c")
    draw.text((330, 155), "Original demo workspace / fictional product", font=font, fill="#6b6e85")
    for i, title in enumerate(["Research", "Storyboard", "Publish"]):
        x = 330 + i * 345
        draw.rounded_rectangle(
            (x, 270, x + 315, 470), radius=22, fill=["#635bff", "#d9f5b7", "#ffe1c5"][i]
        )
        draw.text((x + 25, 305), title, font=font, fill="#fff" if i == 0 else "#20223c")
        draw.text(
            (x + 25, 380),
            "Ready" if after else "Draft",
            font=large,
            fill="#fff" if i == 0 else "#20223c",
        )
    draw.rounded_rectangle(
        (330, 520, 1335, 920), radius=22, fill="#fff", outline="#e1e3f2", width=3
    )
    draw.text(
        (365, 550),
        "Weekly creative board" if after else "Ideas to organize",
        font=font,
        fill="#20223c",
    )
    for i in range(6):
        x = 380 + i * 150
        top = 680 - (i % 3) * 40 if after else 750 - (i % 2) * 20
        draw.rounded_rectangle(
            (x, top, x + 85, 860), radius=10, fill="#8a81ed" if after else "#d5d8e8"
        )
    image.save(path)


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
    demo_image(pages / "before.png", False)
    demo_image(pages / "after.png", True)
    settings = settings.model_copy(update={"page_store_dir": str(pages), "render_scene_workers": 2})
    options: dict[str, Any] = {
        "resolution": "720p",
        "audio_mode": "music-sfx",
        "target_duration_s": 8,
        "product_name": "CodeCast Demo",
        "website_url": "https://example.com",
        "pkb": {
            "identity": {
                "name": {"value": "CodeCast Demo"},
                "tagline": {"value": "A workspace for your creative ideas"},
            },
            "features": [
                {"name": "Organize your ideas"},
                {"name": "Build a storyboard"},
                {"name": "Share your work"},
            ],
        },
        "asset_paths": {"before": str(pages / "before.png"), "after": str(pages / "after.png")},
        "creative_inputs": {
            "before_asset_id": "before",
            "after_asset_id": "after",
            "creative_prompt": "Organize my ideas into a creative board",
            "result_asset_id": "after",
        },
        "bgm_preset": "upbeat-social",
        "sfx_preset": "ui-minimal",
    }
    results = []
    for template in registry().templates:
        if args.template and template.id != args.template:
            continue
        for ratio in template.ratios:
            if args.ratio and ratio != args.ratio:
                continue
            suffix = "portrait" if ratio == "9:16" else "landscape"
            name = f"{template.id}-{suffix}"
            result = render_video(
                {},
                {**options, "template": template.id, "aspect_ratio": ratio},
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
                    "1.4",
                    "-i",
                    str(destination),
                    "-frames:v",
                    "1",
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
