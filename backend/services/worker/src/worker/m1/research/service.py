"""Lần 2 — AI Research bổ sung cho PKB v0.3, ưu tiên tuyệt đối dữ liệu đã cào trực tiếp từ máy.

Luồng Cào 2 lần (Two-Pass Intelligence):
1. Lần 1 (Direct Crawl): Crawl4AI cào trực tiếp website trên máy → trích xuất PKB gốc (`src_01..`).
2. Lần 2 (Research Pass): Thu thập thêm nguồn bổ trợ theo thứ tự ưu tiên:
   - Các trang cục bộ đã crawl nhưng chưa gửi ở Lần 1 (vượt quá `top_pages=10`) → `research_extra`.
   - Các URL bổ sung do người dùng nhập trên Web (`research_urls`) → `research_url`
     (ưu tiên Tavily `/extract` khi có `TAVILY_API_KEY`, fallback `httpx`).
   - Kết quả tìm kiếm web công khai → `research_web`
     (ưu tiên Tavily `/search` khi có `TAVILY_API_KEY`, fallback DuckDuckGo HTML).
3. Gọi LLM (mặc định dùng cấu hình `role="extract"`, vd. DeepSeek PGS Grove) để bóc tách CHỈ các
   thông tin còn thiếu/mỏng thành JSON theo schema `PKBResearchExtract`.
4. Hợp nhất theo luật cứng **Ưu tiên dữ liệu cào trực tiếp từ máy (`merge_direct_priority`)**:
   - Mọi trường đơn (`name`, `description`, `category`, `tagline`, `company`, `pricing.*`...) đã có
     từ Lần 1 được **giữ nguyên 100%**, Research KHÔNG BAO GIỜ ghi đè.
   - Gói giá (`pricing.plans`) cùng tên với Lần 1 bị bỏ qua — luôn giữ giá trực tiếp từ website.
   - Danh sách (`features`, `use_cases`, `audiences`, `usp`, `limitations`, `models`) giữ toàn bộ
     mục Lần 1 đứng đầu và chỉ nối thêm mục mới chưa trùng từ Lần 2.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import os
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote_plus, unquote, urlsplit

import httpx
from pydantic import BaseModel, Field, ValidationError

from worker.m1.extract.evidence import EvidenceIndex, iter_facts, norm, repair_evidence
from worker.m1.extract.schema import AudienceExtract, NameFact, UspExtract
from worker.m1.llm import LLM, CostBreakdown, LLMError
from worker.m1.models import CrawlResult
from worker.m1.pkb.models import (
    Feature,
    Limitation,
    ModelVersion,
    Pricing,
    TextFact,
    UseCase,
)
from worker.m1.pkb.validate import PKBInvalid, validate_pkb

log = logging.getLogger("worker.m1.research")

STEP = "research"
RESEARCH_PAGE_TYPES = frozenset({"research_extra", "research_url", "research_web"})
MAX_RESEARCH_DOCS = 8
MAX_DOC_CHARS = 10_000
MAX_EXTRA_URLS = 5
MAX_WEB_FETCH_URLS = 2
HTTP_TIMEOUT_S = 12.0
TAVILY_TIMEOUT_S = 20.0
TAVILY_DEFAULT_BASE_URL = "https://api.tavily.com"
_TAVILY_DEPTHS = frozenset({"basic", "advanced"})
USER_AGENT = "CodeCastAI-Research/1.0 (+https://codecast.local)"

_SRC_NUM_RE = re.compile(r"^src_(\d{2})$")
_DDG_RESULT_RE = re.compile(
    r'<a[^>]+class="result__a"[^>]+href="(?P<href>[^"]+)"[^>]*>(?P<title>.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_DDG_SNIPPET_RE = re.compile(
    r'<a[^>]+class="result__snippet"[^>]*>(?P<snippet>.*?)</a>|'
    r'<div[^>]+class="result__snippet"[^>]*>(?P<snippet2>.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")


class IdentityResearch(BaseModel):
    """Phiên bản Identity tùy chọn cho lượt Research: chỉ điền trường còn thiếu."""

    name: NameFact | None = None
    tagline: TextFact | None = None
    description: TextFact | None = None
    category: TextFact | None = None
    company: TextFact | None = None
    version: TextFact | None = None
    models: list[ModelVersion] = Field(default_factory=list)


class PKBResearchExtract(BaseModel):
    """Schema JSON trả về từ LLM ở Lần 2 Research (mọi trường đều tùy chọn)."""

    identity: IdentityResearch = Field(default_factory=IdentityResearch)
    pricing: Pricing = Field(default_factory=Pricing)
    features: list[Feature] = Field(default_factory=list)
    use_cases: list[UseCase] = Field(default_factory=list)
    limitations: list[Limitation] = Field(default_factory=list)
    audiences: list[AudienceExtract] = Field(default_factory=list)
    usp: list[UspExtract] = Field(default_factory=list)


class ResearchError(RuntimeError):
    """Lỗi của bước Research bổ sung (không làm mất PKB gốc từ máy)."""


@dataclass
class ResearchDocument:
    source_id: str
    url: str
    page_type: str
    text: str
    fetched_at: str
    content_hash: str
    title: str = ""
    region: str | None = None
    locale: str | None = None

    def to_source(self) -> dict[str, Any]:
        return {
            "id": self.source_id,
            "url": self.url,
            "page_type": self.page_type,
            "fetched_at": self.fetched_at,
            "content_hash": self.content_hash,
            "region": self.region,
            "locale": self.locale,
            "variant": "fit",
        }


@dataclass
class ResearchResult:
    data: dict[str, Any]
    sources: list[dict[str, Any]]
    cost_breakdown: dict[str, Any]
    report: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


UrlFetcher = Callable[[str], Awaitable[tuple[str, str] | None]]
WebSearcher = Callable[[str], Awaitable[list[dict[str, str]]]]


def is_research_source(source: Mapping[str, Any]) -> bool:
    return str(source.get("page_type") or "").startswith("research")


def _key(*vals: object) -> str:
    return "|".join(norm(str(v or "")) for v in vals)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _next_source_index(existing_sources: Sequence[Mapping[str, Any]]) -> int:
    highest = 0
    for src in existing_sources:
        m = _SRC_NUM_RE.match(str(src.get("id") or ""))
        if m:
            highest = max(highest, int(m.group(1)))
    return highest + 1


def _is_safe_public_url(raw_url: str) -> bool:
    try:
        parts = urlsplit(raw_url.strip())
    except ValueError:
        return False
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return False
    host = parts.hostname.lower().strip(".")
    if host in {"localhost", "0.0.0.0"} or host.endswith((".local", ".internal", ".localhost")):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False
    except ValueError:
        pass
    return "." in host


class _TextExtractor(HTMLParser):
    _SKIP = frozenset({"script", "style", "noscript", "svg", "iframe", "template"})

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self._SKIP:
            self._skip_depth += 1
        elif t == "title":
            self._in_title = True
        elif t in {"p", "div", "li", "h1", "h2", "h3", "h4", "tr", "br", "section", "article"}:
            self.chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._SKIP and self._skip_depth > 0:
            self._skip_depth -= 1
        elif t == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        text = data.strip()
        if not text:
            return
        if self._in_title:
            self.title_parts.append(text)
        else:
            self.chunks.append(text + " ")


def _html_to_text(html: str) -> tuple[str, str]:
    parser = _TextExtractor()
    parser.feed(html)
    title = " ".join(parser.title_parts).strip()[:180]
    body = "".join(parser.chunks)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in body.splitlines()]
    cleaned = "\n".join(ln for ln in lines if ln)
    return title, cleaned[:MAX_DOC_CHARS]


def _unwrap_ddg_href(href: str) -> str:
    raw = href.strip()
    if "uddg=" in raw:
        qs = parse_qs(urlsplit(raw).query)
        target = (qs.get("uddg") or [""])[0]
        if target:
            return unquote(target)
    if raw.startswith("//"):
        return "https:" + raw
    return raw


@dataclass(frozen=True)
class _TavilyConfig:
    api_key: str
    base_url: str = TAVILY_DEFAULT_BASE_URL
    search_depth: str = "basic"
    extract_depth: str = "basic"


def _load_tavily_config(env: Mapping[str, str] | None = None) -> _TavilyConfig | None:
    source = os.environ if env is None else env
    api_key = (source.get("TAVILY_API_KEY") or "").strip()
    if not api_key:
        return None
    base_url = (source.get("TAVILY_BASE_URL") or TAVILY_DEFAULT_BASE_URL).strip().rstrip("/")
    if not base_url:
        base_url = TAVILY_DEFAULT_BASE_URL
    raw_search_depth = (source.get("TAVILY_SEARCH_DEPTH") or "basic").strip().lower()
    raw_extract_depth = (source.get("TAVILY_EXTRACT_DEPTH") or "basic").strip().lower()
    return _TavilyConfig(
        api_key=api_key,
        base_url=base_url,
        search_depth=raw_search_depth if raw_search_depth in _TAVILY_DEPTHS else "basic",
        extract_depth=raw_extract_depth if raw_extract_depth in _TAVILY_DEPTHS else "basic",
    )


def tavily_configured(env: Mapping[str, str] | None = None) -> bool:
    """Trả True khi biến môi trường `TAVILY_API_KEY` đã được cấu hình."""
    return _load_tavily_config(env) is not None


async def _tavily_post(
    cfg: _TavilyConfig,
    path: str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {cfg.api_key}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=TAVILY_TIMEOUT_S) as client:
        resp = await client.post(f"{cfg.base_url}{path}", headers=headers, json=dict(payload))
        resp.raise_for_status()
        data = resp.json()
    if not isinstance(data, dict):
        raise ValueError("Tavily response is not a JSON object")
    return data


async def _tavily_search_web(
    query: str,
    cfg: _TavilyConfig,
) -> tuple[list[dict[str, str]], str | None]:
    """Tìm kiếm web qua Tavily `/search` (kèm `include_raw_content=True`)."""
    payload = {
        "query": query,
        "search_depth": cfg.search_depth,
        "topic": "general",
        "max_results": 6,
        "include_answer": False,
        "include_raw_content": True,
        "include_images": False,
    }
    try:
        data = await _tavily_post(cfg, "/search", payload)
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        log.warning("tavily /search HTTP %s, sẽ fallback về DuckDuckGo", code)
        return [], f"http_{code}"
    except Exception as exc:  # noqa: BLE001
        log.warning("tavily /search lỗi (%s), sẽ fallback về DuckDuckGo", type(exc).__name__)
        return [], type(exc).__name__

    results: list[dict[str, str]] = []
    for item in data.get("results") or []:
        if not isinstance(item, Mapping):
            continue
        url = str(item.get("url") or "").strip()
        if not _is_safe_public_url(url):
            continue
        title = re.sub(r"\s+", " ", str(item.get("title") or "")).strip()[:180]
        snippet = re.sub(r"\s+", " ", str(item.get("content") or "")).strip()[:1200]
        raw_content = str(item.get("raw_content") or "").strip()[:MAX_DOC_CHARS]
        if title or snippet or raw_content:
            results.append(
                {
                    "title": title,
                    "url": url,
                    "snippet": snippet,
                    "raw_content": raw_content,
                    "provider": "tavily",
                }
            )
    return results, None


async def _tavily_extract_urls(
    urls: Sequence[str],
    cfg: _TavilyConfig,
) -> tuple[dict[str, tuple[str, str]], str | None]:
    """Trích xuất nội dung Markdown sạch cho tối đa 5 URL bằng 1 request Tavily `/extract`."""
    safe_urls = [u for u in urls if _is_safe_public_url(u)]
    if not safe_urls:
        return {}, None
    payload = {
        "urls": safe_urls,
        "extract_depth": cfg.extract_depth,
        "format": "markdown",
        "include_images": False,
    }
    try:
        data = await _tavily_post(cfg, "/extract", payload)
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        log.warning("tavily /extract HTTP %s, sẽ fallback về httpx", code)
        return {}, f"http_{code}"
    except Exception as exc:  # noqa: BLE001
        log.warning("tavily /extract lỗi (%s), sẽ fallback về httpx", type(exc).__name__)
        return {}, type(exc).__name__

    extracted: dict[str, tuple[str, str]] = {}
    for item in data.get("results") or []:
        if not isinstance(item, Mapping):
            continue
        u = str(item.get("url") or "").strip()
        raw = str(item.get("raw_content") or "").strip()[:MAX_DOC_CHARS]
        if u and len(raw) >= 80:
            first_line = next(
                (ln.lstrip("# ").strip() for ln in raw.splitlines() if ln.strip()), ""
            )
            extracted[u.rstrip("/")] = (first_line[:180], raw)
    return extracted, None


async def _default_fetch_url(url: str) -> tuple[str, str] | None:
    if not _is_safe_public_url(url):
        return None
    try:
        async with httpx.AsyncClient(
            timeout=HTTP_TIMEOUT_S,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "vi,en;q=0.9"},
        ) as client:
            resp = await client.get(url)
            if resp.is_error:
                return None
            ctype = (resp.headers.get("content-type") or "").lower()
            if "html" in ctype or not ctype:
                title, text = _html_to_text(resp.text[:250_000])
                return (title, text) if len(text) >= 80 else None
            if "text/" in ctype or "json" in ctype:
                text = resp.text.strip()[:MAX_DOC_CHARS]
                return ("", text) if len(text) >= 80 else None
            return None
    except Exception as exc:  # noqa: BLE001
        log.debug("research fetch skipped %s: %s", url, exc)
        return None


async def _ddg_search_web(query: str) -> list[dict[str, str]]:
    """Tìm kiếm web công khai nhẹ qua DuckDuckGo HTML (không cần API key phụ)."""
    try:
        async with httpx.AsyncClient(
            timeout=HTTP_TIMEOUT_S,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9,vi;q=0.8"},
        ) as client:
            resp = await client.get("https://html.duckduckgo.com/html/", params={"q": query})
            if resp.is_error:
                return []
            html = resp.text
    except Exception as exc:  # noqa: BLE001
        log.debug("research web search failed (%s): %s", query, exc)
        return []

    links = list(_DDG_RESULT_RE.finditer(html))
    snippets = list(_DDG_SNIPPET_RE.finditer(html))
    results: list[dict[str, str]] = []
    for idx, m in enumerate(links[:8]):
        url = _unwrap_ddg_href(m.group("href"))
        if not _is_safe_public_url(url):
            continue
        title = re.sub(r"\s+", " ", _TAG_RE.sub("", m.group("title"))).strip()
        snip = ""
        if idx < len(snippets):
            raw_snip = snippets[idx].group("snippet") or snippets[idx].group("snippet2") or ""
            snip = re.sub(r"\s+", " ", _TAG_RE.sub("", raw_snip)).strip()
        if title or snip:
            results.append({"title": title, "url": url, "snippet": snip, "provider": "duckduckgo"})
    return results


async def _default_search_web(
    query: str,
    env: Mapping[str, str] | None = None,
) -> list[dict[str, str]]:
    """Tìm kiếm web: ưu tiên Tavily khi có `TAVILY_API_KEY`, fallback về DuckDuckGo HTML."""
    cfg = _load_tavily_config(env)
    if cfg is not None:
        tavily_results, _ = await _tavily_search_web(query, cfg)
        if tavily_results:
            return tavily_results
    return await _ddg_search_web(query)


def _load_extra_crawled_docs(
    crawl_dir: Path | None,
    existing_sources: Sequence[Mapping[str, Any]],
    next_idx: int,
    limit: int = 4,
) -> tuple[list[ResearchDocument], int]:
    """Lấy các trang cục bộ đã crawl (vượt top-10) chưa có trong `existing_sources`."""
    if crawl_dir is None:
        return [], next_idx
    crawl_file = crawl_dir / "crawl.json"
    if not crawl_file.is_file():
        return [], next_idx
    try:
        crawl = CrawlResult.model_validate_json(crawl_file.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return [], next_idx

    existing_urls = {str(s.get("url") or "").rstrip("/") for s in existing_sources}
    existing_hashes = {str(s.get("content_hash") or "") for s in existing_sources}
    docs: list[ResearchDocument] = []
    for page in crawl.pages:
        if len(docs) >= limit or next_idx > 99:
            break
        if page.url.rstrip("/") in existing_urls or page.content_hash in existing_hashes:
            continue
        rel = page.raw_path if page.page_type == "pricing" else (page.fit_path or page.raw_path)
        if not rel:
            continue
        fpath = crawl_dir / rel
        if not fpath.is_file():
            continue
        text = fpath.read_text(encoding="utf-8", errors="ignore").strip()[:MAX_DOC_CHARS]
        if len(text) < 80:
            continue
        sid = f"src_{next_idx:02d}"
        next_idx += 1
        existing_urls.add(page.url.rstrip("/"))
        existing_hashes.add(page.content_hash)
        docs.append(
            ResearchDocument(
                source_id=sid,
                url=page.url,
                page_type="research_extra",
                text=text,
                fetched_at=page.fetched_at or _utc_now_iso(),
                content_hash=page.content_hash or _sha256(text),
                title=f"Trang phụ đã crawl ({page.page_type})",
                region=page.region,
                locale=page.locale,
            )
        )
    return docs, next_idx


def _fact_val(node: Any) -> str:
    if isinstance(node, dict):
        return str(node.get("value") or "").strip()
    return str(node or "").strip()


def analyze_pkb_gaps(pkb_data: Mapping[str, Any]) -> list[str]:
    """Xác định các trường còn thiếu hoặc mỏng ở Lần 1 để Research Lần 2 tập trung bù đắp."""
    gaps: list[str] = []
    raw_identity = pkb_data.get("identity")
    identity: Mapping[str, Any] = raw_identity if isinstance(raw_identity, Mapping) else {}
    raw_pricing = pkb_data.get("pricing")
    pricing: Mapping[str, Any] = raw_pricing if isinstance(raw_pricing, Mapping) else {}

    for fld in ("tagline", "description", "category", "company"):
        if not _fact_val(identity.get(fld)):
            gaps.append(f"identity.{fld}")
    if not (pricing.get("plans") or []):
        gaps.append("pricing.plans")
    if len(pkb_data.get("features") or []) < 5:
        gaps.append("features")
    if len(pkb_data.get("use_cases") or []) < 3:
        gaps.append("use_cases")
    if len(pkb_data.get("audiences") or []) < 2:
        gaps.append("audiences")
    if len(pkb_data.get("usp") or []) < 2:
        gaps.append("usp")
    if len(pkb_data.get("limitations") or []) < 2:
        gaps.append("limitations")
    return gaps


def _pkb_counts(pkb_data: Mapping[str, Any]) -> dict[str, int]:
    raw_identity = pkb_data.get("identity")
    identity: Mapping[str, Any] = raw_identity if isinstance(raw_identity, Mapping) else {}
    raw_pricing = pkb_data.get("pricing")
    pricing: Mapping[str, Any] = raw_pricing if isinstance(raw_pricing, Mapping) else {}
    return {
        "features": len(pkb_data.get("features") or []),
        "plans": len(pricing.get("plans") or []),
        "usage_prices": len(pricing.get("usage_prices") or []),
        "use_cases": len(pkb_data.get("use_cases") or []),
        "audiences": len(pkb_data.get("audiences") or []),
        "usp": len(pkb_data.get("usp") or []),
        "limitations": len(pkb_data.get("limitations") or []),
        "models": len(identity.get("models") or []),
    }


def _drop_unknown_sources_in_place(data: dict[str, Any], index: EvidenceIndex) -> list[str]:
    bad = [(p, f) for p, f in iter_facts(data) if not index.known(f.get("source_id"))]
    if not bad:
        return []
    bad_ids = {id(f) for _, f in bad}

    def strip(node: Any) -> Any:
        if isinstance(node, dict):
            return {
                k: (None if isinstance(v, dict) and id(v) in bad_ids else strip(v))
                for k, v in node.items()
            }
        if isinstance(node, list):
            return [strip(v) for v in node if not (isinstance(v, dict) and id(v) in bad_ids)]
        return node

    cleaned = strip(data)
    data.clear()
    data.update(cleaned)
    return [f"research_unknown_source_id:{p}:{f.get('source_id')}" for p, f in bad]


def _drop_invalid_facts_in_place(data: dict[str, Any]) -> None:
    """Bỏ fact bị thiếu `evidence` rỗng hoặc `source_id` sai định dạng trước khi gộp."""
    bad_ids: set[int] = set()
    for _, f in iter_facts(data):
        sid = str(f.get("source_id") or "")
        ev = str(f.get("evidence") or "").strip()
        if not _SRC_NUM_RE.match(sid) or not ev:
            bad_ids.add(id(f))
    if not bad_ids:
        return

    def strip(node: Any) -> Any:
        if isinstance(node, dict):
            return {
                k: (None if isinstance(v, dict) and id(v) in bad_ids else strip(v))
                for k, v in node.items()
            }
        if isinstance(node, list):
            return [strip(v) for v in node if not (isinstance(v, dict) and id(v) in bad_ids)]
        return node

    cleaned = strip(data)
    data.clear()
    data.update(cleaned)


def merge_direct_priority(
    direct_pkb: Mapping[str, Any],
    research_patch: Mapping[str, Any],
    direct_sources: Sequence[Mapping[str, Any]],
    research_docs: Sequence[ResearchDocument],
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any], list[str]]:
    """Hợp nhất PKB theo luật cứng: **Ưu tiên tuyệt đối dữ liệu cào trực tiếp từ máy**.

    - Mọi trường đơn đã có trong `direct_pkb` được giữ nguyên 100%, không bị ghi đè.
    - Plan giá đã có tên trong `direct_pkb` được giữ nguyên 100%, không để Research đổi giá.
    - Danh sách (`features`, `use_cases`, `audiences`, `usp`, `limitations`, `models`) giữ toàn bộ
      dữ liệu máy đứng trước và chỉ nối thêm mục mới chưa trùng từ Research.
    """
    merged = deepcopy(dict(direct_pkb))
    direct_counts = _pkb_counts(merged)
    warnings: list[str] = []

    merged_identity = merged.setdefault("identity", {})
    merged_pricing = merged.setdefault(
        "pricing", {"plans": [], "usage_prices": [], "other_views": []}
    )
    raw_res_identity = research_patch.get("identity")
    res_identity = raw_res_identity if isinstance(raw_res_identity, Mapping) else {}
    raw_res_pricing = research_patch.get("pricing")
    res_pricing = raw_res_pricing if isinstance(raw_res_pricing, Mapping) else {}

    preserved_direct_fields: list[str] = []
    filled_missing_fields: list[str] = []

    # 1. Trường đơn Identity — ưu tiên tuyệt đối bản cào từ máy
    for field_name in ("name", "tagline", "description", "category", "company", "version"):
        cur = merged_identity.get(field_name)
        cand = res_identity.get(field_name)
        if _fact_val(cur):
            preserved_direct_fields.append(f"identity.{field_name}")
        elif isinstance(cand, Mapping) and _fact_val(cand):
            merged_identity[field_name] = deepcopy(dict(cand))
            filled_missing_fields.append(f"identity.{field_name}")

    # 2. Trường đơn Pricing — ưu tiên tuyệt đối bản cào từ máy
    for field_name in ("currency", "free_plan", "trial_days", "default_view"):
        cur = merged_pricing.get(field_name)
        cand = res_pricing.get(field_name)
        has_cur = cur is not None and (not isinstance(cur, str) or bool(cur.strip()))
        if has_cur:
            preserved_direct_fields.append(f"pricing.{field_name}")
        elif cand is not None and (not isinstance(cand, str) or bool(cand.strip())):
            merged_pricing[field_name] = deepcopy(cand)
            filled_missing_fields.append(f"pricing.{field_name}")

    added_counts: dict[str, int] = {
        "features": 0,
        "plans": 0,
        "usage_prices": 0,
        "use_cases": 0,
        "audiences": 0,
        "usp": 0,
        "limitations": 0,
        "models": 0,
    }

    # 3. Models — nối thêm chưa trùng
    existing_models = merged_identity.setdefault("models", [])
    seen_models = {_key(m.get("name")) for m in existing_models if isinstance(m, Mapping)}
    for m in res_identity.get("models") or []:
        if not isinstance(m, Mapping):
            continue
        k = _key(m.get("name"))
        if k and k not in seen_models:
            seen_models.add(k)
            existing_models.append(deepcopy(dict(m)))
            added_counts["models"] += 1

    # 4. Pricing plans — KHÔNG ghi đè bất kỳ plan nào đã có tên ở dữ liệu cào trực tiếp
    existing_plans = merged_pricing.setdefault("plans", [])
    seen_plan_names = {_key(p.get("name")) for p in existing_plans if isinstance(p, Mapping)}
    for pl in res_pricing.get("plans") or []:
        if not isinstance(pl, Mapping):
            continue
        pname = _key(pl.get("name"))
        if not pname or pname in seen_plan_names:
            continue
        # Đảm bảo luật Pydantic: có list_price thì phải có price_unit & billing_cycle
        if pl.get("list_price") is not None and (
            not pl.get("price_unit") or not pl.get("billing_cycle")
        ):
            continue
        seen_plan_names.add(pname)
        existing_plans.append(deepcopy(dict(pl)))
        added_counts["plans"] += 1

    # 5. Usage prices — chỉ thêm nếu chưa có cùng (name, unit)
    existing_usage = merged_pricing.setdefault("usage_prices", [])
    seen_usage = {
        _key(u.get("name"), u.get("unit")) for u in existing_usage if isinstance(u, Mapping)
    }
    for up in res_pricing.get("usage_prices") or []:
        if not isinstance(up, Mapping):
            continue
        uk = _key(up.get("name"), up.get("unit"))
        if uk and uk not in seen_usage:
            seen_usage.add(uk)
            existing_usage.append(deepcopy(dict(up)))
            added_counts["usage_prices"] += 1

    # 6. Features — giữ nguyên toàn bộ features từ máy (f1..fN), nối thêm mục mới (fN+1..)
    existing_features = merged.setdefault("features", [])
    seen_features = {_key(f.get("name")) for f in existing_features if isinstance(f, Mapping)}
    next_fid = len(existing_features) + 1
    for feat in research_patch.get("features") or []:
        if not isinstance(feat, Mapping):
            continue
        fk = _key(feat.get("name"))
        if not fk or fk in seen_features:
            continue
        seen_features.add(fk)
        item = deepcopy(dict(feat))
        item["id"] = f"f{next_fid}"
        item.setdefault("screenshot_ids", [])
        next_fid += 1
        existing_features.append(item)
        added_counts["features"] += 1

    # 7. Use cases, Audiences, USP, Limitations — nối thêm chưa trùng
    for group, key_field in (
        ("use_cases", "title"),
        ("audiences", "segment"),
        ("usp", "text"),
        ("limitations", "text"),
    ):
        existing_list = merged.setdefault(group, [])
        seen_group = {_key(x.get(key_field)) for x in existing_list if isinstance(x, Mapping)}
        for item in research_patch.get(group) or []:
            if not isinstance(item, Mapping):
                continue
            gk = _key(item.get(key_field))
            if gk and gk not in seen_group:
                seen_group.add(gk)
                existing_list.append(deepcopy(dict(item)))
                added_counts[group] += 1

    # Gộp sources: giữ toàn bộ nguồn trực tiếp từ máy đứng trước, nối nguồn Research sau
    merged_sources = [deepcopy(dict(s)) for s in direct_sources]
    known_ids = {str(s.get("id") or "") for s in merged_sources}
    for doc in research_docs:
        if doc.source_id not in known_ids:
            merged_sources.append(doc.to_source())
            known_ids.add(doc.source_id)

    try:
        validate_pkb(merged, merged_sources)
    except PKBInvalid as exc:
        # Nếu dữ liệu Research gây vi phạm v0.3, fallback an toàn về bản cào trực tiếp từ máy
        warnings.append(f"research_merge_fallback_direct:{exc}")
        fallback_sources = [deepcopy(dict(s)) for s in direct_sources]
        report = {
            "strategy": "direct_crawl_priority",
            "direct_sources_count": sum(1 for s in fallback_sources if not is_research_source(s)),
            "research_sources_count": 0,
            "preserved_direct_fields": preserved_direct_fields,
            "filled_missing_fields": [],
            "direct_counts": direct_counts,
            "added_counts": {k: 0 for k in added_counts},
            "research_sources": [],
        }
        return deepcopy(dict(direct_pkb)), fallback_sources, report, warnings

    direct_src_count = sum(1 for s in merged_sources if not is_research_source(s))
    research_src_count = sum(1 for s in merged_sources if is_research_source(s))
    report = {
        "strategy": "direct_crawl_priority",
        "direct_sources_count": direct_src_count,
        "research_sources_count": research_src_count,
        "preserved_direct_fields": preserved_direct_fields,
        "filled_missing_fields": filled_missing_fields,
        "direct_counts": direct_counts,
        "added_counts": added_counts,
        "total_added_items": sum(added_counts.values()) + len(filled_missing_fields),
        "research_sources": [
            {
                "id": d.source_id,
                "url": d.url,
                "page_type": d.page_type,
                "title": d.title,
            }
            for d in research_docs
        ],
    }
    return merged, merged_sources, report, warnings


RESEARCH_SYSTEM_PROMPT = (
    "Bạn là chuyên viên Research sản phẩm (Lần 2 — bổ sung dữ liệu cho PKB v0.3).\n"
    "Hệ thống ĐÃ cào trực tiếp website sản phẩm ở Lần 1. Dữ liệu từ máy (Lần 1) luôn có độ ưu "
    "tiên cao nhất.\n"
    "Nhiệm vụ của bạn ở Lần 2:\n"
    "1. CHỈ trích xuất các thông tin MỚI hoặc CÒN THIẾU từ các nguồn Research bên dưới để làm đầy "
    "hồ sơ sản phẩm (đặc biệt: mô tả chi tiết nếu thiếu, tính năng nổi bật mới, trường hợp sử dụng "
    "`use_cases`, nhóm khách hàng `audiences`, điểm mạnh khác biệt `usp`, hạn chế thực tế "
    "`limitations`, và gói giá nếu Lần 1 chưa có).\n"
    '2. TUYỆT ĐỐI KHÔNG bịa đặt số liệu hay giá cả. Mọi fact bắt buộc có `origin: "crawled"`, '
    "`source_id` khớp chính xác một `src_XX` nằm trong danh sách nguồn Lần 2 bên dưới, và "
    "`evidence` là câu trích NGUYÊN VĂN (≤ 200 ký tự) từ đúng nguồn đó.\n"
    "3. Không lặp lại những mục Lần 1 đã có; nếu không tìm thấy thêm thông tin mới cho trường nào "
    "thì để mảng rỗng `[]` hoặc `null`.\n"
    "4. Trả về đúng JSON tuân thủ schema."
)


def _build_research_prompt(
    *,
    product_name: str,
    website_url: str,
    direct_pkb: Mapping[str, Any],
    gaps: Sequence[str],
    docs: Sequence[ResearchDocument],
    research_focus: str | None = None,
) -> str:
    raw_identity = direct_pkb.get("identity")
    identity: Mapping[str, Any] = raw_identity if isinstance(raw_identity, Mapping) else {}
    raw_pricing = direct_pkb.get("pricing")
    pricing: Mapping[str, Any] = raw_pricing if isinstance(raw_pricing, Mapping) else {}
    existing_summary = {
        "name": _fact_val(identity.get("name")),
        "tagline": _fact_val(identity.get("tagline")),
        "description": _fact_val(identity.get("description"))[:300],
        "category": _fact_val(identity.get("category")),
        "existing_plan_names": [
            str(p.get("name") or "") for p in (pricing.get("plans") or []) if isinstance(p, Mapping)
        ],
        "existing_feature_names": [
            str(f.get("name") or "")
            for f in (direct_pkb.get("features") or [])
            if isinstance(f, Mapping)
        ],
        "existing_use_cases": [
            str(u.get("title") or "")
            for u in (direct_pkb.get("use_cases") or [])
            if isinstance(u, Mapping)
        ],
        "existing_audiences": [
            str(a.get("segment") or "")
            for a in (direct_pkb.get("audiences") or [])
            if isinstance(a, Mapping)
        ],
    }
    gap_label = ", ".join(gaps) or "bổ sung chiều sâu"
    blocks = [
        f"Sản phẩm: {product_name} ({website_url})",
        f"Các trường Lần 1 (cào trực tiếp) đang thiếu hoặc mỏng: {gap_label}",
    ]
    if research_focus and research_focus.strip():
        blocks.append(f"Trọng tâm Research người dùng yêu cầu: {research_focus.strip()}")
    blocks.append(
        "Tóm tắt dữ liệu Lần 1 đã có (KHÔNG cần lặp lại, chỉ bổ sung mới):\n"
        + json.dumps(existing_summary, ensure_ascii=False)
    )
    blocks.append("=== CÁC NGUỒN RESEARCH LẦN 2 ===")
    for doc in docs:
        blocks.append(
            f"\n--- SOURCE {doc.source_id} ({doc.page_type}) | URL: {doc.url} ---\n{doc.text}"
        )
    return "\n\n".join(blocks)


async def gather_research_docs(
    *,
    product_name: str,
    website_url: str,
    existing_sources: Sequence[Mapping[str, Any]],
    crawl_dir: Path | None = None,
    extra_urls: Sequence[str] = (),
    research_focus: str | None = None,
    fetcher: UrlFetcher | None = None,
    searcher: WebSearcher | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[list[ResearchDocument], list[str]]:
    """Thu thập tài liệu cho Lần 2 Research (trang phụ cục bộ + URL bổ sung + web search).

    Khi biến môi trường `TAVILY_API_KEY` được cấu hình (và không truyền `fetcher`/`searcher` tuỳ
    chỉnh), bước này ưu tiên dùng Tavily `/extract` (gộp batch tối đa 5 URL = 1 credit) và Tavily
    `/search` (1 credit, tận dụng sẵn `raw_content`), đồng thời tự động fallback về `httpx` +
    DuckDuckGo nếu Tavily lỗi hoặc hết quota.
    """
    fetch = fetcher or _default_fetch_url
    tavily_cfg = _load_tavily_config(env)
    warnings: list[str] = []
    next_idx = _next_source_index(existing_sources)
    region = str(existing_sources[0].get("region") or "VN") if existing_sources else "VN"
    locale = str(existing_sources[0].get("locale") or "vi") if existing_sources else "vi"

    # 1. Các trang cục bộ đã crawl vượt top-10 (vẫn là dữ liệu trực tiếp từ website gốc)
    docs, next_idx = _load_extra_crawled_docs(crawl_dir, existing_sources, next_idx, limit=4)
    seen_urls = {str(s.get("url") or "").rstrip("/") for s in existing_sources} | {
        d.url.rstrip("/") for d in docs
    }

    # 2. Các URL bổ sung do người dùng nhập trên Web (gộp batch Tavily /extract nếu có key)
    candidate_extra_urls: list[str] = []
    for raw_url in list(extra_urls)[:MAX_EXTRA_URLS]:
        u = raw_url.strip()
        if not u or u.rstrip("/") in seen_urls or u in candidate_extra_urls:
            continue
        if not _is_safe_public_url(u):
            warnings.append(f"research_url_skipped_unsafe:{u}")
            continue
        candidate_extra_urls.append(u)

    tavily_extracted: dict[str, tuple[str, str]] = {}
    if candidate_extra_urls and fetcher is None and tavily_cfg is not None:
        tavily_extracted, extract_err = await _tavily_extract_urls(candidate_extra_urls, tavily_cfg)
        if extract_err:
            warnings.append(f"research_tavily_extract_fallback:{extract_err}")

    for u in candidate_extra_urls:
        if len(docs) >= MAX_RESEARCH_DOCS or next_idx > 99:
            break
        fetched = tavily_extracted.get(u.rstrip("/"))
        if not fetched:
            fetched = await fetch(u)
        if not fetched:
            warnings.append(f"research_url_unreachable:{u}")
            continue
        title, text = fetched
        docs.append(
            ResearchDocument(
                source_id=f"src_{next_idx:02d}",
                url=u,
                page_type="research_url",
                text=text,
                fetched_at=_utc_now_iso(),
                content_hash=_sha256(text),
                title=title or "URL bổ sung từ người dùng",
                region=region,
                locale=locale,
            )
        )
        seen_urls.add(u.rstrip("/"))
        next_idx += 1

    # 3. Tìm kiếm web công khai tự động về sản phẩm (ưu tiên Tavily /search, fallback DuckDuckGo)
    domain = (urlsplit(website_url).hostname or "").removeprefix("www.")
    query_parts = [f'"{product_name}"' if product_name else domain, domain]
    if research_focus and research_focus.strip():
        query_parts.append(research_focus.strip()[:120])
    else:
        query_parts.append("features pricing review use cases pros cons")
    query = " ".join(p for p in query_parts if p).strip()

    if query and len(docs) < MAX_RESEARCH_DOCS and next_idx <= 99:
        search_provider = "custom"
        if searcher is not None:
            search_results = await searcher(query)
        elif tavily_cfg is not None:
            search_results, search_err = await _tavily_search_web(query, tavily_cfg)
            if search_results:
                search_provider = "tavily"
            else:
                if search_err:
                    warnings.append(f"research_tavily_search_fallback:{search_err}")
                search_results = await _ddg_search_web(query)
                search_provider = "duckduckgo"
        else:
            search_results = await _ddg_search_web(query)
            search_provider = "duckduckgo"

        if search_results:
            digest_lines = [f"Search query: {query}"]
            for r in search_results:
                digest_lines.append(
                    f"- {r.get('title', '')} ({r.get('url', '')}): {r.get('snippet', '')}"
                )
            digest_text = "\n".join(digest_lines).strip()[:MAX_DOC_CHARS]
            if len(digest_text) >= 60:
                if search_provider == "tavily":
                    digest_url = f"https://tavily.com/search?q={quote_plus(query)}"
                    digest_title = f"Web Research (Tavily): {product_name or domain}"
                else:
                    digest_url = f"https://duckduckgo.com/?q={quote_plus(query)}"
                    digest_title = f"Web Research: {product_name or domain}"
                docs.append(
                    ResearchDocument(
                        source_id=f"src_{next_idx:02d}",
                        url=digest_url,
                        page_type="research_web",
                        text=digest_text,
                        fetched_at=_utc_now_iso(),
                        content_hash=_sha256(digest_text),
                        title=digest_title,
                        region=region,
                        locale=locale,
                    )
                )
                next_idx += 1

            # Lấy nội dung đầy đủ của tối đa 2 trang kết quả mới (tận dụng raw_content của Tavily)
            fetched_web = 0
            for r in search_results:
                if (
                    fetched_web >= MAX_WEB_FETCH_URLS
                    or len(docs) >= MAX_RESEARCH_DOCS
                    or next_idx > 99
                ):
                    break
                rurl = str(r.get("url") or "").strip()
                if not rurl or rurl.rstrip("/") in seen_urls or not _is_safe_public_url(rurl):
                    continue
                raw_content = str(r.get("raw_content") or "").strip()[:MAX_DOC_CHARS]
                if len(raw_content) >= 80:
                    title = str(r.get("title") or "Nguồn Research Web")
                    text = raw_content
                else:
                    fetched = await fetch(rurl)
                    if not fetched:
                        continue
                    title, text = fetched
                docs.append(
                    ResearchDocument(
                        source_id=f"src_{next_idx:02d}",
                        url=rurl,
                        page_type="research_web",
                        text=text,
                        fetched_at=_utc_now_iso(),
                        content_hash=_sha256(text),
                        title=title or str(r.get("title") or "Nguồn Research Web"),
                        region=region,
                        locale=locale,
                    )
                )
                seen_urls.add(rurl.rstrip("/"))
                next_idx += 1
                fetched_web += 1
        else:
            warnings.append("research_web_search_empty")

    return docs, warnings


def _detect_search_provider(
    docs: Sequence[ResearchDocument],
    *,
    custom_searcher: bool,
) -> str:
    if any("tavily.com/search" in d.url for d in docs):
        return "tavily"
    if any("duckduckgo.com" in d.url for d in docs):
        return "custom" if custom_searcher else "duckduckgo"
    return "custom" if custom_searcher else "none"


async def research_enrich_pkb(
    *,
    direct_pkb: Mapping[str, Any],
    direct_sources: Sequence[Mapping[str, Any]],
    website_url: str,
    llm: LLM,
    crawl_dir: Path | None = None,
    extra_urls: Sequence[str] = (),
    research_focus: str | None = None,
    fetcher: UrlFetcher | None = None,
    searcher: WebSearcher | None = None,
    env: Mapping[str, str] | None = None,
) -> ResearchResult:
    """Chạy Research Lần 2 rồi gộp vào `direct_pkb` với ưu tiên tuyệt đối dữ liệu cào từ máy."""
    raw_identity = direct_pkb.get("identity")
    identity: Mapping[str, Any] = raw_identity if isinstance(raw_identity, Mapping) else {}
    product_name = _fact_val(identity.get("name")) or (
        urlsplit(website_url).hostname or website_url
    )
    gaps = analyze_pkb_gaps(direct_pkb)

    docs, warnings = await gather_research_docs(
        product_name=product_name,
        website_url=website_url,
        existing_sources=direct_sources,
        crawl_dir=crawl_dir,
        extra_urls=extra_urls,
        research_focus=research_focus,
        fetcher=fetcher,
        searcher=searcher,
        env=env,
    )
    search_provider = _detect_search_provider(docs, custom_searcher=searcher is not None)

    if not docs:
        warnings.append("research_no_additional_sources")
        direct_counts = _pkb_counts(direct_pkb)
        report = {
            "strategy": "direct_crawl_priority",
            "search_provider": search_provider,
            "gaps_detected": gaps,
            "direct_sources_count": sum(1 for s in direct_sources if not is_research_source(s)),
            "research_sources_count": 0,
            "preserved_direct_fields": [],
            "filled_missing_fields": [],
            "direct_counts": direct_counts,
            "added_counts": {k: 0 for k in direct_counts},
            "total_added_items": 0,
            "research_sources": [],
        }
        return ResearchResult(
            data=deepcopy(dict(direct_pkb)),
            sources=[deepcopy(dict(s)) for s in direct_sources],
            cost_breakdown=CostBreakdown().dump(),
            report=report,
            warnings=warnings,
        )

    prompt = _build_research_prompt(
        product_name=product_name,
        website_url=website_url,
        direct_pkb=direct_pkb,
        gaps=gaps,
        docs=docs,
        research_focus=research_focus,
    )
    try:
        res = await llm.generate_json(
            step=STEP,
            system=RESEARCH_SYSTEM_PROMPT,
            prompt=prompt,
            response_schema=PKBResearchExtract.model_json_schema(),
        )
    except LLMError as exc:
        raise ResearchError(f"LLM research thất bại ({exc.code.value}): {exc.detail}") from exc

    raw_patch = deepcopy(res.data)
    if n := repair_evidence(raw_patch):
        warnings.append(f"research_evidence_truncated:{n}")
    _drop_invalid_facts_in_place(raw_patch)

    try:
        validated = PKBResearchExtract.model_validate(raw_patch)
        patch = validated.model_dump(mode="python")
    except ValidationError as exc:
        raise ResearchError(f"output research sai schema: {str(exc)[:300]}") from exc

    index = EvidenceIndex({d.source_id: d.text for d in docs})
    warnings += _drop_unknown_sources_in_place(patch, index)

    merged_data, merged_sources, report, merge_warnings = merge_direct_priority(
        direct_pkb=direct_pkb,
        research_patch=patch,
        direct_sources=direct_sources,
        research_docs=docs,
    )
    report["gaps_detected"] = gaps
    report["search_provider"] = search_provider
    warnings += merge_warnings

    return ResearchResult(
        data=merged_data,
        sources=merged_sources,
        cost_breakdown=CostBreakdown(items=res.cost_items).dump(),
        report=report,
        warnings=warnings,
    )
