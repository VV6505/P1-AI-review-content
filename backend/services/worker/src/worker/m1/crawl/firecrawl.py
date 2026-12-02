"""Adapter fallback bằng Firecrawl (`/v2/scrape`) cho Lần 1 Crawl & chụp ảnh (M1).

Vai trò:
- Giữ **Crawl4AI cục bộ** làm bộ cào chính (0 đồng, nhanh, giữ nguyên chuẩn `crawl_product`).
- Khi Crawl4AI bị lỗi/chặn (`success=False`, `403`/`429`/`5xx`, hoặc trang trắng `< min_chars`),
  `FallbackPageFetcher` tự động chuyển sang Firecrawl `POST /v2/scrape` để lấy Markdown sạch +
  danh sách link nội bộ.
- Nếu cả bước `crawl_product` ban đầu dừng do bị chặn ở host gốc (`WAF_CHALLENGE`,
  `ROBOTS_UNAVAILABLE`, `NO_CONTENT`, `HOME_UNREACHABLE` — trừ `ROBOTS_DISALLOW`, `INVALID_URL`,
  `LOGIN_REDIRECT`), `crawl_site_with_firecrawl` sẽ cào trang chủ + các trang nội bộ điểm cao nhất
  qua Firecrawl để pipeline Automation vẫn chạy tiếp thay vì dừng.
- Nếu bước chụp ảnh trang chủ cục bộ (Playwright) bị chặn/trắng,
  `capture_screenshots_with_firecrawl` lấy ảnh chụp full-page từ Firecrawl và cắt thành các khung
  hình 16:9 (`top`/`middle`/`bottom`) để video pipeline vẫn đủ tư liệu.
- Không gọi Firecrawl cho trang `401`, `404`/`410`, hay trang chuyển hướng đăng nhập thật
  (`login_redirect`); giới hạn tối đa `FIRECRAWL_MAX_PAGES` (mặc định 10 trang/job) để bảo vệ
  credit gói Free.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import time
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from worker.m1.config import CrawlOptions, CrawlSettings
from worker.m1.crawl.blocks import LOGIN_URL
from worker.m1.crawl.content import content_hash, normalize_text
from worker.m1.crawl.discover import Frontier
from worker.m1.crawl.errors import CrawlErrorCode
from worker.m1.crawl.fetcher import FetchResult, PageFetcher
from worker.m1.crawl.store import PageStore, header_value
from worker.m1.models import CrawlResult, PageRecord
from worker.m1.url import InvalidUrlError, normalize_page_url, normalize_product_url

log = logging.getLogger("worker.m1.crawl.firecrawl")

FIRECRAWL_DEFAULT_BASE_URL = "https://api.firecrawl.dev"
FIRECRAWL_TIMEOUT_S = 40.0
FIRECRAWL_DEFAULT_MAX_PAGES = 10
_FALLBACK_STATUS_CODES = frozenset({403, 429, 500, 502, 503, 504})
_NON_FALLBACK_STATUS_CODES = frozenset({401, 404, 410})
_JOB_FALLBACK_ERROR_CODES = frozenset(
    {
        CrawlErrorCode.WAF_CHALLENGE,
        CrawlErrorCode.ROBOTS_UNAVAILABLE,
        CrawlErrorCode.NO_CONTENT,
        CrawlErrorCode.HOME_UNREACHABLE,
    }
)


@dataclass(frozen=True)
class FirecrawlConfig:
    api_key: str
    base_url: str = FIRECRAWL_DEFAULT_BASE_URL
    max_pages: int = FIRECRAWL_DEFAULT_MAX_PAGES
    only_main_content: bool = True
    timeout_s: float = FIRECRAWL_TIMEOUT_S


def load_firecrawl_config(env: Mapping[str, str] | None = None) -> FirecrawlConfig | None:
    """Đọc cấu hình Firecrawl từ biến môi trường; trả `None` nếu chưa đặt `FIRECRAWL_API_KEY`."""
    source = os.environ if env is None else env
    api_key = (source.get("FIRECRAWL_API_KEY") or "").strip()
    if not api_key:
        return None
    base_url = (source.get("FIRECRAWL_BASE_URL") or FIRECRAWL_DEFAULT_BASE_URL).strip().rstrip("/")
    if not base_url:
        base_url = FIRECRAWL_DEFAULT_BASE_URL
    try:
        max_pages = max(
            1, int((source.get("FIRECRAWL_MAX_PAGES") or str(FIRECRAWL_DEFAULT_MAX_PAGES)).strip())
        )
    except ValueError:
        max_pages = FIRECRAWL_DEFAULT_MAX_PAGES
    raw_main = (source.get("FIRECRAWL_ONLY_MAIN_CONTENT") or "1").strip().lower()
    only_main = raw_main in ("1", "true", "yes", "on")
    return FirecrawlConfig(
        api_key=api_key,
        base_url=base_url,
        max_pages=max_pages,
        only_main_content=only_main,
    )


def firecrawl_configured(env: Mapping[str, str] | None = None) -> bool:
    """Trả True khi biến môi trường `FIRECRAWL_API_KEY` đã được cấu hình."""
    return load_firecrawl_config(env) is not None


async def _firecrawl_post(
    cfg: FirecrawlConfig,
    path: str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {cfg.api_key}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=cfg.timeout_s) as client:
        resp = await client.post(f"{cfg.base_url}{path}", headers=headers, json=dict(payload))
        resp.raise_for_status()
        data = resp.json()
    if not isinstance(data, dict):
        raise ValueError("Firecrawl response is not a JSON object")
    return data


async def _download_bytes(url: str, timeout_s: float = FIRECRAWL_TIMEOUT_S) -> bytes:
    async with httpx.AsyncClient(timeout=timeout_s, follow_redirects=True) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        return resp.content


def _extract_internal_links(links: Any) -> list[tuple[str, str]]:
    if not isinstance(links, list):
        return []
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in links:
        if not isinstance(raw, str):
            continue
        href = raw.strip()
        if not href or href in seen:
            continue
        seen.add(href)
        out.append((href, ""))
    return out


class FirecrawlFetcher:
    """Adapter `PageFetcher` gọi Firecrawl `POST /v2/scrape` để lấy Markdown sạch + links."""

    def __init__(self, config: FirecrawlConfig) -> None:
        self._cfg = config

    async def fetch(self, url: str) -> FetchResult:
        payload: dict[str, Any] = {
            "url": url,
            "formats": ["markdown", "links"],
            "onlyMainContent": self._cfg.only_main_content,
        }
        try:
            body = await _firecrawl_post(self._cfg, "/v2/scrape", payload)
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            log.warning("firecrawl /v2/scrape HTTP %s cho %s", code, url)
            return FetchResult(
                url=url,
                success=False,
                status_code=code,
                error_message=f"firecrawl_http_{code}",
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("firecrawl /v2/scrape lỗi (%s) cho %s", type(exc).__name__, url)
            return FetchResult(
                url=url,
                success=False,
                error_message=f"firecrawl_{type(exc).__name__}",
            )

        if not body.get("success", False):
            err = str(body.get("error") or "firecrawl_unsuccessful")[:200]
            return FetchResult(url=url, success=False, error_message=err)

        data = body.get("data")
        if not isinstance(data, Mapping):
            return FetchResult(url=url, success=False, error_message="firecrawl_missing_data")

        markdown = str(data.get("markdown") or "").strip()
        raw_metadata = data.get("metadata")
        metadata: Mapping[str, Any] = raw_metadata if isinstance(raw_metadata, Mapping) else {}
        raw_status = metadata.get("statusCode")
        status_code = int(raw_status) if isinstance(raw_status, int) else 200
        title = str(metadata.get("title") or "").strip()
        site_name = str(metadata.get("ogSiteName") or metadata.get("og:site_name") or "").strip()
        redirected_url = str(metadata.get("url") or metadata.get("sourceURL") or "").strip() or None
        links = _extract_internal_links(data.get("links"))

        return FetchResult(
            url=url,
            success=bool(markdown) and status_code < 400,
            error_message="" if markdown else "firecrawl_empty_markdown",
            status_code=status_code,
            redirected_url=redirected_url,
            html="",
            title=title,
            site_name=site_name,
            raw_markdown=markdown,
            fit_markdown=markdown,
            internal_links=links,
        )


def _should_fallback_to_firecrawl(result: FetchResult, min_chars: int) -> str | None:
    """Trả lý do nếu nên gọi Firecrawl cứu trang lỗi/chặn/trắng từ Crawl4AI, ngược lại None."""
    status = result.status_code
    if status in _NON_FALLBACK_STATUS_CODES:
        return None
    final = result.redirected_url or result.url
    if final and LOGIN_URL.search(urlsplit(final).netloc + urlsplit(final).path):
        return None
    if not result.success:
        return "crawl_failed"
    if status in _FALLBACK_STATUS_CODES:
        return f"http_{status}"
    raw = result.raw_markdown.strip()
    if len(raw) < min_chars:
        return f"blank_or_thin:{len(raw)}"
    return None


class FallbackPageFetcher:
    """Ưu tiên `primary` (Crawl4AI), tự động fallback sang `fallback` (Firecrawl) khi lỗi/trắng."""

    def __init__(
        self,
        primary: PageFetcher,
        fallback: PageFetcher,
        *,
        min_chars: int = 200,
        max_fallback_pages: int = FIRECRAWL_DEFAULT_MAX_PAGES,
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._min_chars = max(1, min_chars)
        self._max_fallback_pages = max(1, max_fallback_pages)
        self.fallback_attempts = 0
        self.fallback_rescued = 0

    async def fetch(self, url: str) -> FetchResult:
        try:
            primary_res = await self._primary.fetch(url)
        except Exception as exc:  # noqa: BLE001
            primary_res = FetchResult(
                url=url,
                success=False,
                error_message=f"{type(exc).__name__}: {exc}",
            )

        reason = _should_fallback_to_firecrawl(primary_res, self._min_chars)
        if reason is None:
            return primary_res
        if self.fallback_attempts >= self._max_fallback_pages:
            log.info(
                "bỏ qua Firecrawl fallback cho %s (đã chạm trần %d trang/job)",
                url,
                self._max_fallback_pages,
            )
            return primary_res

        self.fallback_attempts += 1
        log.info(
            "Crawl4AI %s tại %s → gọi Firecrawl fallback (%d/%d)",
            reason,
            url,
            self.fallback_attempts,
            self._max_fallback_pages,
        )
        fb_res = await self._fallback.fetch(url)
        if fb_res.success and len(fb_res.raw_markdown.strip()) > len(
            primary_res.raw_markdown.strip()
        ):
            self.fallback_rescued += 1
            return fb_res
        return primary_res


def wrap_with_firecrawl_fallback(
    primary: PageFetcher,
    settings: CrawlSettings,
    env: Mapping[str, str] | None = None,
) -> PageFetcher:
    """Bọc `primary` với `FirecrawlFetcher` nếu `FIRECRAWL_API_KEY` đã cấu hình."""
    cfg = load_firecrawl_config(env)
    if cfg is None:
        return primary
    return FallbackPageFetcher(
        primary,
        FirecrawlFetcher(cfg),
        min_chars=settings.min_home_chars,
        max_fallback_pages=cfg.max_pages,
    )


def should_retry_crawl_with_firecrawl(
    result: CrawlResult,
    env: Mapping[str, str] | None = None,
) -> bool:
    """True khi Crawl4AI thất bại do bị chặn/trắng/lỗi host và đã cấu hình `FIRECRAWL_API_KEY`."""
    if result.status != "failed" or not firecrawl_configured(env):
        return False
    return result.error_code in _JOB_FALLBACK_ERROR_CODES


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


async def crawl_site_with_firecrawl(
    url: str,
    store: PageStore,
    settings: CrawlSettings,
    *,
    options: CrawlOptions | None = None,
    fetcher: PageFetcher | None = None,
    env: Mapping[str, str] | None = None,
) -> CrawlResult | None:
    """Fallback cấp job khi `crawl_product` dừng sớm vì host chặn `urllib`/Crawl4AI.

    Cào trang chủ + tối đa `FIRECRAWL_MAX_PAGES` trang nội bộ điểm cao nhất qua Firecrawl, ghi vào
    `store` đúng cấu trúc `src_01..` của PKB v0.3. Trả `None` nếu Firecrawl không lấy được trang
    chủ.
    """
    cfg = load_firecrawl_config(env)
    if fetcher is None and cfg is None:
        return None
    active_fetcher: PageFetcher = fetcher or FirecrawlFetcher(cfg)  # type: ignore[arg-type]
    max_pages = min(
        cfg.max_pages if cfg is not None else FIRECRAWL_DEFAULT_MAX_PAGES,
        settings.max_pages,
    )
    opts = options or CrawlOptions()
    started_at, t0 = _now_iso(), time.monotonic()

    try:
        root_url = normalize_product_url(url)
    except InvalidUrlError:
        return None

    root_host = urlsplit(root_url).netloc.lower()
    allowed = {root_host, *(h.lower() for h in opts.extra_hosts)}
    suffix = "." + root_host.removeprefix("www.") if opts.allow_subdomains else None

    def host_ok(host: str) -> bool:
        return host in allowed or bool(suffix and host.endswith(suffix))

    frontier = Frontier(root_host, host_ok, settings)
    frontier.add(root_url, "home")

    pages: list[PageRecord] = []
    used_by_type: Counter[str] = Counter()
    seen_hashes: dict[str, str] = {}
    tried: set[str] = set()

    while len(tried) < max_pages:
        cand = frontier.pick_next(tried, used_by_type, set())
        if cand is None:
            break
        tried.add(cand.url)
        t_page = time.monotonic()
        res = await active_fetcher.fetch(cand.url)
        render_s = round(time.monotonic() - t_page, 2)

        raw_md = normalize_text(res.raw_markdown)
        fit_md = normalize_text(res.fit_markdown or res.raw_markdown)
        min_len = settings.min_home_chars if cand.source == "home" else 80
        if not res.success or len(raw_md) < min_len:
            if cand.source == "home":
                return None
            continue

        final_url = normalize_page_url(res.redirected_url or res.url)
        if not host_ok(urlsplit(final_url).netloc):
            if cand.source == "home":
                return None
            continue

        raw_hash, fit_hash = content_hash(raw_md), content_hash(fit_md)
        if raw_hash in seen_hashes:
            continue
        seen_hashes[raw_hash] = cand.url

        for href, text in res.internal_links:
            frontier.add(href, f"link:{cand.url}", text)

        source_id = f"src_{len(pages) + 1:02d}"
        fetched_at = _now_iso()
        stored = store.save_page(
            source_id=source_id,
            url=cand.url,
            page_type=cand.page_type,
            fetched_at=fetched_at,
            raw_md=raw_md,
            fit_md=fit_md,
            title=res.title,
            site_name=res.site_name,
        )
        pages.append(
            PageRecord(
                source_id=source_id,
                url=cand.url,
                page_type=cand.page_type,
                content_hash=raw_hash,
                fetched_at=fetched_at,
                region=settings.region,
                locale=settings.locale,
                raw_path=stored.raw_path,
                fit_path=stored.fit_path,
                raw_hash=raw_hash,
                fit_hash=fit_hash,
                final_url=final_url,
                score=cand.score,
                found_via=cand.source,
                anchor_text=cand.text,
                http_status=res.status_code,
                robots_rule="firecrawl_fallback",
                render_seconds=render_s,
                raw_chars=len(raw_md),
                fit_chars=len(fit_md),
                unchanged=False,
                title=header_value(res.title) or None,
                site_name=header_value(res.site_name) or None,
            )
        )
        used_by_type[cand.page_type] += 1

    if not pages:
        return None

    return CrawlResult(
        status="completed",
        error_code=None,
        error_message="",
        retryable=None,
        partial=False,
        warning="crawl_fallback:firecrawl",
        root_url=root_url,
        pages=pages,
        skipped=[],
        skipped_counts={},
        robots={},
        pages_found=len(frontier.candidates),
        pages_used=len(pages),
        started_at=started_at,
        finished_at=_now_iso(),
        crawl_seconds=round(time.monotonic() - t0, 2),
        min_observed_interval_s={},
        requests=[],
    )


async def capture_screenshots_with_firecrawl(
    url: str,
    media_dir: Path,
    *,
    env: Mapping[str, str] | None = None,
) -> list[tuple[str, Path, dict[str, str]]]:
    """Chụp ảnh dự phòng qua Firecrawl `/v2/scrape` (`screenshot` fullPage) khi Playwright bị chặn.

    Tốn 1 credit Firecrawl, tải ảnh về và cắt thành tối đa 3 khung 16:9 (`top`, `middle`, `bottom`)
    để video pipeline vẫn có đủ ảnh giao diện thật của sản phẩm.
    """
    cfg = load_firecrawl_config(env)
    if cfg is None:
        return []

    payload: dict[str, Any] = {
        "url": url,
        "formats": [{"type": "screenshot", "fullPage": True}],
    }
    try:
        body = await _firecrawl_post(cfg, "/v2/scrape", payload)
    except Exception as exc:  # noqa: BLE001
        log.warning("firecrawl screenshot lỗi (%s) cho %s", type(exc).__name__, url)
        return []

    raw_data = body.get("data")
    data: Mapping[str, Any] = raw_data if isinstance(raw_data, Mapping) else {}
    screenshot_url = str(data.get("screenshot") or "").strip()
    if not screenshot_url or not screenshot_url.startswith(("http://", "https://")):
        return []

    try:
        raw_bytes = await _download_bytes(screenshot_url, timeout_s=cfg.timeout_s)
    except Exception as exc:  # noqa: BLE001
        log.warning("không tải được ảnh chụp Firecrawl (%s): %s", type(exc).__name__, url)
        return []

    from PIL import Image, ImageStat

    from worker.m2.assets_match import classify_section

    media_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(raw_bytes)) as img:
        rgb = img.convert("RGB")
        width, height = rgb.size
        if width < 200 or height < 120:
            return []
        crop_h = min(height, max(120, int(round(width * 9 / 16))))
        if height <= int(crop_h * 1.2):
            slices = [("top", 0)]
        else:
            slices = [
                ("top", 0),
                ("middle", max(0, (height - crop_h) // 2)),
                ("bottom", max(0, height - crop_h)),
            ]

        captured: list[tuple[str, Path, dict[str, str]]] = []
        seen: set[str] = set()
        for pos_name, y0 in slices:
            cropped = rgb.crop((0, y0, width, min(height, y0 + crop_h)))
            target = media_dir / f"homepage-firecrawl-{pos_name}.png"
            cropped.save(target, format="PNG")
            stat = ImageStat.Stat(cropped)
            variance = sum(stat.var) / len(stat.var)
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
            if variance < 4 or digest in seen:
                target.unlink(missing_ok=True)
                continue
            seen.add(digest)
            sec_type, sec_label = classify_section(url=url, position_hint=pos_name)
            captured.append(
                (
                    f"firecrawl-{pos_name}",
                    target,
                    {
                        "section_type": sec_type,
                        "label": sec_label,
                        "page_url": url,
                        "visible_text": "",
                    },
                )
            )
    return captured
