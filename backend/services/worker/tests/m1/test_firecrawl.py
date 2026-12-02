"""Unit test cho Firecrawl fallback ở Crawl Lần 1 & chụp ảnh dự phòng (M1)."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw

from tests.m1.fakes import FakeFetcher, MemoryStore, challenge_page, page, run_crawl
from worker.m1.config import CrawlSettings
from worker.m1.crawl import firecrawl as fc
from worker.m1.crawl.errors import CrawlErrorCode
from worker.m1.crawl.fetcher import FetchResult
from worker.m1.crawl.firecrawl import (
    FallbackPageFetcher,
    FirecrawlConfig,
    FirecrawlFetcher,
    capture_screenshots_with_firecrawl,
    crawl_site_with_firecrawl,
    firecrawl_configured,
    load_firecrawl_config,
    should_retry_crawl_with_firecrawl,
    wrap_with_firecrawl_fallback,
)
from worker.m1.models import CrawlResult

ROOT = "https://acme.example.com"
HOME = f"{ROOT}/"


def test_load_firecrawl_config_and_wrapper() -> None:
    assert not firecrawl_configured({})
    assert not firecrawl_configured({"FIRECRAWL_API_KEY": "  "})

    cfg = load_firecrawl_config(
        {
            "FIRECRAWL_API_KEY": "fc-test-123",
            "FIRECRAWL_MAX_PAGES": "6",
            "FIRECRAWL_ONLY_MAIN_CONTENT": "0",
        }
    )
    assert cfg is not None
    assert cfg.api_key == "fc-test-123"
    assert cfg.max_pages == 6
    assert cfg.only_main_content is False

    primary = FakeFetcher({})
    settings = CrawlSettings()
    assert wrap_with_firecrawl_fallback(primary, settings, env={}) is primary
    wrapped = wrap_with_firecrawl_fallback(
        primary, settings, env={"FIRECRAWL_API_KEY": "fc-test-123"}
    )
    assert isinstance(wrapped, FallbackPageFetcher)


def test_firecrawl_fetcher_parses_v2_scrape_response(monkeypatch: Any) -> None:
    captured: list[tuple[str, dict[str, Any]]] = []

    async def fake_post(cfg: FirecrawlConfig, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        assert cfg.api_key == "fc-secret-key"
        captured.append((path, dict(payload)))
        return {
            "success": True,
            "data": {
                "markdown": "# Acme AI\n\n" + "Automate video creation with AI workflows. " * 10,
                "links": [f"{ROOT}/pricing", f"{ROOT}/features", f"{ROOT}/pricing"],
                "metadata": {
                    "title": "Acme AI — Home",
                    "ogSiteName": "Acme AI",
                    "sourceURL": HOME,
                    "statusCode": 200,
                },
            },
        }

    monkeypatch.setattr(fc, "_firecrawl_post", fake_post)
    fetcher = FirecrawlFetcher(FirecrawlConfig(api_key="fc-secret-key"))
    res = asyncio.run(fetcher.fetch(HOME))

    assert captured == [
        (
            "/v2/scrape",
            {"url": HOME, "formats": ["markdown", "links"], "onlyMainContent": True},
        )
    ]
    assert res.success is True
    assert res.status_code == 200
    assert res.title == "Acme AI — Home"
    assert res.site_name == "Acme AI"
    assert "Automate video creation" in res.raw_markdown
    assert res.fit_markdown == res.raw_markdown
    assert res.internal_links == [(f"{ROOT}/pricing", ""), (f"{ROOT}/features", "")]


def test_firecrawl_fetcher_handles_http_error_cleanly(monkeypatch: Any) -> None:
    async def failing_post(
        cfg: FirecrawlConfig, path: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        req = httpx.Request("POST", f"{cfg.base_url}{path}")
        resp = httpx.Response(402, request=req)
        raise httpx.HTTPStatusError("payment required", request=req, response=resp)

    monkeypatch.setattr(fc, "_firecrawl_post", failing_post)
    fetcher = FirecrawlFetcher(FirecrawlConfig(api_key="fc-do-not-leak"))
    res = asyncio.run(fetcher.fetch(HOME))

    assert res.success is False
    assert res.status_code == 402
    assert res.error_message == "firecrawl_http_402"
    assert "fc-do-not-leak" not in res.error_message


def test_fallback_rescues_blank_homepage_403_and_render_failure_in_crawl_product() -> None:
    # Crawl4AI trả trang chủ 403 chặn + crash ở /pricing
    primary = FakeFetcher(
        {
            HOME: challenge_page(HOME, 403),
            f"{ROOT}/features": page(f"{ROOT}/features"),
        },
        fail=[f"{ROOT}/pricing"],
    )
    fallback = FakeFetcher(
        {
            HOME: page(HOME, [f"{ROOT}/pricing", f"{ROOT}/features"]),
            f"{ROOT}/pricing": page(f"{ROOT}/pricing"),
            f"{ROOT}/features": page(f"{ROOT}/features"),
        }
    )
    wrapped = FallbackPageFetcher(primary, fallback, min_chars=200, max_fallback_pages=10)

    result, _, _, _ = run_crawl(ROOT, {}, fetcher=wrapped)

    assert result.status == "completed"
    assert [p.url for p in result.pages] == [HOME, f"{ROOT}/pricing", f"{ROOT}/features"]
    # Chỉ gọi Firecrawl cho 2 trang bị chặn/lỗi; /features Crawl4AI lấy ổn nên KHÔNG tốn credit
    assert fallback.calls == [HOME, f"{ROOT}/pricing"]
    assert wrapped.fallback_attempts == 2
    assert wrapped.fallback_rescued == 2


def test_fallback_skips_404_401_login_and_respects_cap() -> None:
    primary = FakeFetcher(
        {
            f"{ROOT}/missing": FetchResult(url=f"{ROOT}/missing", status_code=404),
            f"{ROOT}/private": FetchResult(url=f"{ROOT}/private", status_code=401),
            f"{ROOT}/login": page(f"{ROOT}/login", redirected_url=f"{ROOT}/signin"),
            f"{ROOT}/blank1": page(f"{ROOT}/blank1", body=""),
            f"{ROOT}/blank2": page(f"{ROOT}/blank2", body=""),
        }
    )
    fallback = FakeFetcher(
        {
            f"{ROOT}/missing": page(f"{ROOT}/missing"),
            f"{ROOT}/private": page(f"{ROOT}/private"),
            f"{ROOT}/login": page(f"{ROOT}/login"),
            f"{ROOT}/blank1": page(f"{ROOT}/blank1"),
            f"{ROOT}/blank2": page(f"{ROOT}/blank2"),
        }
    )
    wrapped = FallbackPageFetcher(primary, fallback, min_chars=200, max_fallback_pages=1)

    r_404 = asyncio.run(wrapped.fetch(f"{ROOT}/missing"))
    r_401 = asyncio.run(wrapped.fetch(f"{ROOT}/private"))
    r_login = asyncio.run(wrapped.fetch(f"{ROOT}/login"))
    r_blank1 = asyncio.run(wrapped.fetch(f"{ROOT}/blank1"))
    r_blank2 = asyncio.run(wrapped.fetch(f"{ROOT}/blank2"))

    assert r_404.status_code == 404
    assert r_401.status_code == 401
    assert r_login.redirected_url == f"{ROOT}/signin"
    assert len(r_blank1.raw_markdown) >= 200
    assert r_blank2.raw_markdown == ""
    assert fallback.calls == [f"{ROOT}/blank1"]


def test_crawl_site_with_firecrawl_rescues_blocked_job() -> None:
    failed_waf = CrawlResult(
        status="failed",
        error_code=CrawlErrorCode.WAF_CHALLENGE,
        error_message="waf_challenge",
        root_url=HOME,
        started_at="2026-11-28T00:00:00Z",
        finished_at="2026-11-28T00:00:01Z",
    )
    failed_disallow = CrawlResult(
        status="failed",
        error_code=CrawlErrorCode.ROBOTS_DISALLOW,
        error_message="robots_disallow",
        root_url=HOME,
        started_at="2026-11-28T00:00:00Z",
        finished_at="2026-11-28T00:00:01Z",
    )
    env = {"FIRECRAWL_API_KEY": "fc-test-key", "FIRECRAWL_MAX_PAGES": "3"}
    assert should_retry_crawl_with_firecrawl(failed_waf, env=env) is True
    assert should_retry_crawl_with_firecrawl(failed_disallow, env=env) is False
    assert should_retry_crawl_with_firecrawl(failed_waf, env={}) is False

    fake_fc = FakeFetcher(
        {
            HOME: page(HOME, [f"{ROOT}/pricing", f"{ROOT}/features", f"{ROOT}/docs"]),
            f"{ROOT}/pricing": page(f"{ROOT}/pricing"),
            f"{ROOT}/features": page(f"{ROOT}/features"),
            f"{ROOT}/docs": page(f"{ROOT}/docs"),
        }
    )
    store = MemoryStore()
    rescued = asyncio.run(
        crawl_site_with_firecrawl(
            ROOT,
            store,
            CrawlSettings(),
            fetcher=fake_fc,
            env=env,
        )
    )
    assert rescued is not None
    assert rescued.status == "completed"
    assert rescued.warning == "crawl_fallback:firecrawl"
    assert len(rescued.pages) == 3  # tôn trọng trần FIRECRAWL_MAX_PAGES=3
    assert rescued.pages[0].url == HOME
    assert f"{ROOT}/pricing" in [p.url for p in rescued.pages]


def test_capture_screenshots_with_firecrawl_slices_fullpage(
    tmp_path: Path, monkeypatch: Any
) -> None:
    img = Image.new("RGB", (1280, 2400), color=(24, 28, 40))
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 40, 1200, 620], fill=(99, 102, 241))
    draw.rectangle([40, 900, 1200, 1500], fill=(16, 185, 129))
    draw.rectangle([40, 1750, 1200, 2320], fill=(245, 158, 11))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    async def fake_post(cfg: FirecrawlConfig, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        assert path == "/v2/scrape"
        return {
            "success": True,
            "data": {"screenshot": "https://storage.googleapis.com/firecrawl/shot.png"},
        }

    async def fake_download(url: str, timeout_s: float = 30.0) -> bytes:
        assert url == "https://storage.googleapis.com/firecrawl/shot.png"
        return png_bytes

    monkeypatch.setattr(fc, "_firecrawl_post", fake_post)
    monkeypatch.setattr(fc, "_download_bytes", fake_download)

    shots = asyncio.run(
        capture_screenshots_with_firecrawl(
            HOME,
            tmp_path / "media",
            env={"FIRECRAWL_API_KEY": "fc-test-key"},
        )
    )
    assert len(shots) == 3
    assert [name for name, _, _ in shots] == [
        "firecrawl-top",
        "firecrawl-middle",
        "firecrawl-bottom",
    ]
    assert all(path.is_file() for _, path, _ in shots)
