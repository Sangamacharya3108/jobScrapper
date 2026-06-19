"""Interactive LinkedIn login — saves browser session for scraper reuse."""

import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

from src.core.config import get_settings

settings = get_settings()


async def login():
    state_path = Path(settings.playwright_storage_state_path)
    state_path.parent.mkdir(parents=True, exist_ok=True)

    print("Opening LinkedIn login in a browser window.")
    print("Log in manually, then press Enter in this terminal to save the session.")
    print(f"Session will be saved to: {state_path}")

    playwright = await async_playwright().start()
    browser = await playwright.chromium.launch(headless=False)
    context = await browser.new_context(
        viewport={"width": 1280, "height": 800},
        locale="en-US",
    )
    page = await context.new_page()
    await page.goto("https://www.linkedin.com/login")

    input("\n>>> Press Enter after you have logged in successfully...\n")

    await context.storage_state(path=str(state_path))
    print(f"Session saved to {state_path}")
    print("LinkedIn scraper will reuse this session on next crawl.")

    await browser.close()
    await playwright.stop()


if __name__ == "__main__":
    asyncio.run(login())
