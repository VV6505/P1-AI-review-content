import json
import urllib.error
import wave
from pathlib import Path

import pytest
from PIL import Image
from pydantic import SecretStr

from worker.render import elevenlabs_audio, music_mv
from worker.render.catalog import TEMPLATE_IDS
from worker.render.ffmpeg import SUPPORTED_TEMPLATES, render_video
from worker.render.product_spotlight import build_spotlight_script
from worker.settings import Settings


def product(name="Example"):
    return {
        "identity": {"name": {"value": name}, "tagline": {"value": "Lập kế hoạch"}},
        "features": [
            {"name": "Lịch tuần", "description": "Xem công việc theo tuần"},
            {"name": "Ghi chú", "description": "Lưu ghi chú cá nhân"},
        ],
    }


def test_public_catalog_supported_and_spotlight_has_only_real_claims():
    assert TEMPLATE_IDS <= SUPPORTED_TEMPLATES
    script = build_spotlight_script({"pkb": product(), "website_url": "https://example.com"})
    assert len(script["scenes"]) == 4
    assert [s["data"]["headline"] for s in script["scenes"]][1:3] == ["Lịch tuần", "Ghi chú"]
    assert "0đ" not in json.dumps(script, ensure_ascii=False)
    assert "24/7" not in json.dumps(script, ensure_ascii=False)
    with pytest.raises(ValueError, match="ít nhất một"):
        build_spotlight_script({"pkb": {}})


@pytest.mark.parametrize("code", [401, 402, 403, 429])
def test_music_provider_errors_are_actionable_and_not_retried(monkeypatch, tmp_path, code):
    monkeypatch.setattr(elevenlabs_audio, "CACHE_DIR", tmp_path)
    calls = []

    def denied(*args, **kwargs):
        calls.append(1)
        raise urllib.error.HTTPError("https://example.invalid", code, "denied", None, None)

    monkeypatch.setattr(elevenlabs_audio.urllib.request, "urlopen", denied)
    with pytest.raises(elevenlabs_audio.MusicGenerationError, match=str(code)):
        elevenlabs_audio.fetch_elevenlabs_vocal_song(
            Settings(elevenlabs_api_key=SecretStr("test-only")),
            composition_plan={"sections": [{"lines": ["hello"]}]},
            prompt="test song",
        )
    assert len(calls) == 1


def test_music_failure_cannot_silently_render_instrumental(monkeypatch, tmp_path):
    monkeypatch.setattr(music_mv, "fetch_elevenlabs_vocal_song", lambda *a, **k: None)
    with pytest.raises(RuntimeError, match="không tự thay"):
        music_mv.render_music_mv({}, {"music_source": "elevenlabs"}, tmp_path, Settings())
    assert not (tmp_path / "video.mp4").exists()


def test_missing_music_key_and_missing_upload_are_clear(tmp_path):
    with pytest.raises(elevenlabs_audio.MusicGenerationError, match="ELEVENLABS_API_KEY"):
        elevenlabs_audio.fetch_elevenlabs_vocal_song(Settings(), prompt="hello")
    with pytest.raises(ValueError, match="upload hợp lệ"):
        music_mv.render_music_mv({}, {"music_source": "upload"}, tmp_path, Settings())


def test_fit_text_preserves_readable_vietnamese_headings():
    from playwright.sync_api import sync_playwright

    from worker.render.scene_renderer import STAGE_UTILS_PATH

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_content(
            '<h1 data-fit-text data-fit-max-lines="3" '
            'style="font: bold 92px/1.08 system-ui; width:936px; margin:0">Ứng dụng Lịch</h1>'
            '<div data-fit-text data-fit-max-lines="2" '
            'style="font: bold 92px/1.08 system-ui; width:180px; height:160px; overflow:hidden">'
            "Nội dung rất dài cần thu nhỏ để vừa khung</div>"
        )
        page.add_script_tag(path=str(STAGE_UTILS_PATH))
        page.evaluate("window.StageUtils.fitText(document.body)")
        headline = page.locator("h1").evaluate("e => parseFloat(getComputedStyle(e).fontSize)")
        assert headline >= 85
        assert page.locator("div").evaluate(
            "e => e.scrollWidth <= e.clientWidth + 2 && e.scrollHeight <= e.clientHeight + 5"
        )
        browser.close()


class LocalTestVoice:
    provider = "test-tone"

    def synthesize(self, scene_id, text, output_dir):
        output_dir.mkdir(parents=True, exist_ok=True)
        target = output_dir / f"{scene_id}.wav"
        with wave.open(str(target), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(48000)
            audio.writeframes(b"\x00\x04" * 48000)
        return target, 1.0


@pytest.mark.parametrize("ratio,name", [("9:16", "Ứng dụng Lịch"), ("16:9", "Notebook")])
def test_spotlight_renders_real_mp4(tmp_path: Path, ratio, name):
    pages = tmp_path / "pages"
    pages.mkdir()
    image = pages / "product.png"
    Image.new("RGB", (800, 500), "#2563eb").save(image)
    result = render_video(
        {},
        {
            "template": "product-spotlight",
            "pkb": product(name),
            "website_url": "https://example.com",
            "product_name": name,
            "aspect_ratio": ratio,
            "resolution": "720p",
            "asset_paths": {"hero": str(image)},
            "bgm_preset": "none",
            "sfx_preset": "none",
        },
        tmp_path / "render",
        Settings(page_store_dir=str(pages), render_scene_workers=2),
        LocalTestVoice(),
    )
    assert result.video.is_file()
    assert result.manifest["template"] == "product-spotlight"
    assert result.manifest["qa"]["passed"]
    assert result.manifest["qa"]["product_media_present"]
    assert result.manifest["ratio"] == ratio
    assert any(s["codec_type"] == "audio" for s in result.manifest["probe"]["streams"])
