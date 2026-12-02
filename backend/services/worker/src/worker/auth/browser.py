"""Phát hiện login wall và mở Chromium thật để owner tự đăng nhập.

Mật khẩu không đi qua API/AI. API chỉ lưu Playwright storage state sau khi owner xác nhận.
Manager chạy một asyncio event loop riêng với `async_playwright` để luôn bơm sự kiện CDP
liên tục — tránh treo các cửa sổ popup (OAuth Google/SSO, `window.open`) ở `about:blank`.
"""

from __future__ import annotations

import asyncio
import re
import threading
import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright

LOGIN_PATH = re.compile(
    r"(^|/)(log-?in|sign-?in|signin|auth|account/login|dang-?nhap|đăng-?nhập)(/|$|\.)",
    re.IGNORECASE,
)
TIMEOUT_S = 600


def is_login_url(url: str) -> bool:
    return bool(LOGIN_PATH.search(urlparse(url).path or "/"))


async def page_has_login(page: Page) -> bool:
    try:
        if await page.locator("input[type=password]:visible").count() > 0:
            return True
    except Exception:
        pass
    return is_login_url(page.url)


@dataclass(frozen=True)
class LoginProbe:
    requires_login: bool
    login_url: str | None = None
    reason: str | None = None


@dataclass
class _Window:
    browser: Browser
    context: BrowserContext
    page: Page
    opened: float = field(default_factory=time.monotonic)


class LoginWindows:
    def __init__(self, timeout_s: float = TIMEOUT_S) -> None:
        self.timeout_s = timeout_s
        self._windows: dict[str, _Window] = {}
        self._status: dict[str, str] = {}
        self._ready = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._playwright: Playwright | None = None
        self._stop_event: asyncio.Event | None = None
        self._startup_error: BaseException | None = None
        self._thread = threading.Thread(
            target=self._run_thread, name="p1-login-windows", daemon=True
        )
        self._thread.start()
        self._ready.wait(timeout=30)
        if self._startup_error is not None:
            raise RuntimeError(f"không khởi tạo được Playwright: {self._startup_error}")

    def _run_thread(self) -> None:
        try:
            asyncio.run(self._async_main())
        except BaseException as exc:  # noqa: BLE001
            self._startup_error = exc
            self._ready.set()

    async def _async_main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        async with async_playwright() as playwright:
            self._playwright = playwright
            self._ready.set()
            try:
                while not self._stop_event.is_set():
                    try:
                        await asyncio.wait_for(self._stop_event.wait(), timeout=5.0)
                    except TimeoutError:
                        await self._expire()
            finally:
                for key in list(self._windows):
                    await self._close(key, "closed")
                self._playwright = None

    def _submit(self, coro_factory: Callable[[Playwright], Coroutine[Any, Any, Any]]) -> Any:
        loop = self._loop
        if loop is None or loop.is_closed():
            raise RuntimeError("luồng trình duyệt đăng nhập đã dừng")

        async def _runner() -> Any:
            pw = self._playwright
            if pw is None:
                raise RuntimeError("Playwright chưa sẵn sàng")
            return await coro_factory(pw)

        future = asyncio.run_coroutine_threadsafe(_runner(), loop)
        return future.result(timeout=90)

    async def _close(self, key: str, status: str) -> None:
        window = self._windows.pop(key, None)
        if window is not None:
            try:
                await window.context.close()
            except Exception:
                pass
            finally:
                try:
                    await window.browser.close()
                except Exception:
                    pass
        self._status[key] = status

    async def _expire(self) -> None:
        now = time.monotonic()
        for key, window in list(self._windows.items()):
            if now - window.opened >= self.timeout_s:
                await self._close(key, "timeout")

    def probe(self, url: str) -> LoginProbe:
        async def call(playwright: Playwright) -> LoginProbe:
            browser = await playwright.chromium.launch(headless=True)
            try:
                page = await browser.new_page(viewport={"width": 1280, "height": 800})
                response = await page.goto(url, wait_until="domcontentloaded", timeout=45_000)
                status = response.status if response is not None else None
                if status in {401, 403}:
                    target_url = url if "__cf_chl_" in page.url else page.url
                    return LoginProbe(True, target_url, f"http_{status}")
                if await page_has_login(page):
                    reason = "password_field" if not is_login_url(url) else "login_page"
                    return LoginProbe(True, page.url, reason)
                return LoginProbe(False)
            finally:
                await browser.close()

        return self._submit(call)  # type: ignore[no-any-return]

    def open(self, key: str, url: str) -> None:
        async def call(playwright: Playwright) -> None:
            await self._close(key, "closed")
            try:
                # Ưu tiên Chrome cài trên máy để tương thích JS/SSO tốt hơn Chromium đóng gói.
                browser = await playwright.chromium.launch(channel="chrome", headless=False)
            except Exception:  # noqa: BLE001 - máy không có Chrome thì dùng Chromium Playwright
                browser = await playwright.chromium.launch(headless=False)
            context = await browser.new_context(no_viewport=True)
            page = await context.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=45_000)
            self._windows[key] = _Window(browser, context, page)
            self._status[key] = "browser_open"

        self._submit(call)

    def status(self, key: str) -> str:
        return "browser_open" if key in self._windows else self._status.get(key, "none")

    def finish(self, key: str, state_path: Path) -> dict[str, Any]:
        async def call(_playwright: Playwright) -> dict[str, Any]:
            window = self._windows.get(key)
            if window is None:
                raise RuntimeError("cửa sổ đăng nhập không còn mở")
            live_pages = [
                p
                for p in window.context.pages
                if not p.is_closed() and not p.url.startswith("about:")
            ]
            page = live_pages[-1] if live_pages else window.page
            if await page_has_login(page):
                return {"ok": False, "final_url": page.url}
            state_path.parent.mkdir(parents=True, exist_ok=True)
            await window.context.storage_state(path=str(state_path), indexed_db=True)
            # Một số SPA demo chỉ ẩn login trong DOM, không tạo cookie/localStorage. Lưu lại
            # chính DOM đã được owner mở khóa để runner vẫn đọc/chụp được nội dung đã xác nhận.
            body_text = (await page.locator("body").inner_text()).strip()
            if body_text:
                (state_path.parent / "authenticated-page.txt").write_text(
                    body_text, encoding="utf-8"
                )
                (state_path.parent / "authenticated-page.html").write_text(
                    await page.content(), encoding="utf-8"
                )
            await page.add_style_tag(
                content=(
                    "input, textarea, [data-private], [class*='avatar'], [class*='email']"
                    "{filter:blur(10px)!important}"
                )
            )
            capture_dir = state_path.parent / "captured-media"
            capture_dir.mkdir(parents=True, exist_ok=True)
            height = int(await page.evaluate("Math.max(document.body.scrollHeight, 720)"))
            positions = {
                "top": 0,
                "middle": max(0, height // 2 - 360),
                "bottom": max(0, height - 720),
            }
            for name, y in positions.items():
                await page.evaluate("y => window.scrollTo(0, y)", y)
                await page.wait_for_timeout(500)
                await page.screenshot(path=str(capture_dir / f"owner-{name}.png"), full_page=False)
            final_url = page.url
            await self._close(key, "closed")
            return {"ok": True, "final_url": final_url}

        return self._submit(call)  # type: ignore[no-any-return]

    def close(self, key: str) -> None:
        async def call(_playwright: Playwright) -> None:
            await self._close(key, "closed")

        self._submit(call)

    def shutdown(self) -> None:
        loop = self._loop
        stop_event = self._stop_event
        if loop is not None and stop_event is not None and not loop.is_closed():
            loop.call_soon_threadsafe(stop_event.set)
        self._thread.join(timeout=15)
