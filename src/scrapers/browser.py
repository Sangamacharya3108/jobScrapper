"""Playwright browser pool with context reuse, rate limiting, and retries."""

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator, Optional

from playwright.async_api import Browser, BrowserContext, Page, async_playwright
from tenacity import retry, stop_after_attempt, wait_exponential

from src.core.config import get_settings
from src.core.logging import get_logger

logger = get_logger(__name__)
settings = get_settings()


class BrowserPool:
    """Manages shared Playwright browser instances with rate limiting."""

    def __init__(self, max_contexts: int | None = None, headless: bool | None = None):
        self.max_contexts = max_contexts or settings.scrape_concurrent_browsers
        self.headless = headless if headless is not None else settings.playwright_headless
        self._playwright = None
        self._browser: Browser | None = None
        self._semaphore = asyncio.Semaphore(self.max_contexts)
        self._rate_lock = asyncio.Lock()
        self._last_request = 0.0

    async def start(self) -> None:
        if self._browser is not None:
            return
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(
            headless=self.headless,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
        )
        logger.info("browser_pool_started", headless=self.headless)

    async def stop(self) -> None:
        if self._browser:
            await self._browser.close()
            self._browser = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None
        logger.info("browser_pool_stopped")

    async def _rate_limit(self) -> None:
        async with self._rate_lock:
            loop = asyncio.get_running_loop()
            now = loop.time()
            elapsed = now - self._last_request
            if elapsed < settings.scrape_rate_limit_seconds:
                await asyncio.sleep(settings.scrape_rate_limit_seconds - elapsed)
            self._last_request = asyncio.get_running_loop().time()

    def _load_storage_state(self) -> Optional[dict]:
        path = Path(settings.playwright_storage_state_path)
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                return None
        return None

    async def save_storage_state(self, context: BrowserContext) -> None:
        path = Path(settings.playwright_storage_state_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        state = await context.storage_state()
        path.write_text(json.dumps(state), encoding="utf-8")

    @asynccontextmanager
    async def context(
        self,
        user_agent: str | None = None,
        persist_session: bool = False,
    ) -> AsyncGenerator[BrowserContext, None]:
        if self._browser is None:
            await self.start()

        storage = self._load_storage_state() if persist_session else None
        context = await self._browser.new_context(
            user_agent=user_agent or (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1920, "height": 1080},
            storage_state=storage,
            locale="en-US",
            timezone_id="Asia/Kolkata",
        )
        context.set_default_timeout(30000)
        context.set_default_navigation_timeout(45000)

        try:
            yield context
        finally:
            if persist_session:
                await self.save_storage_state(context)
            await context.close()

    @asynccontextmanager
    async def page(
        self,
        persist_session: bool = False,
    ) -> AsyncGenerator[Page, None]:
        async with self._semaphore:
            await self._rate_limit()
            async with self.context(persist_session=persist_session) as context:
                page = await context.new_page()
                try:
                    yield page
                finally:
                    await page.close()


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    reraise=True,
)
async def safe_goto(page: Page, url: str, wait_until: str = "domcontentloaded") -> None:
    await page.goto(url, wait_until=wait_until)


async def scroll_to_bottom(page: Page, max_scrolls: int = 10, delay: float = 1.0) -> None:
    """Handle infinite scroll pages."""
    previous_height = 0
    for _ in range(max_scrolls):
        current_height = await page.evaluate("document.body.scrollHeight")
        if current_height == previous_height:
            break
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await asyncio.sleep(delay)
        previous_height = current_height


async def extract_text(page: Page, selector: str) -> str | None:
    element = page.locator(selector).first
    if await element.count() == 0:
        return None
    return (await element.inner_text()).strip()


_pool: BrowserPool | None = None


async def get_browser_pool() -> BrowserPool:
    global _pool
    if _pool is None:
        _pool = BrowserPool()
        await _pool.start()
    return _pool


async def close_browser_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.stop()
        _pool = None
