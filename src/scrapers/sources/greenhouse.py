"""Greenhouse ATS scraper — works for any company using boards.greenhouse.io."""

import re
from urllib.parse import quote

import httpx
from bs4 import BeautifulSoup

from src.core.sources_config import load_sources_config
from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper


@register_scraper
class GreenhouseScraper(BaseScraper):
    source_name = "greenhouse"

    AI_KEYWORDS = [
        "machine learning", "deep learning", "ai", "artificial intelligence",
        "data scientist", "ml engineer", "nlp", "computer vision", "genai",
        "generative", "research intern", "ml intern", "ai intern",
    ]

    # Known AI/tech companies on Greenhouse (expand via config)
    DEFAULT_BOARDS = [
        "openai", "anthropic", "scaleai", "databricks", "stripe",
        "figma", "notion", "airbnb", "coinbase", "roblox",
    ]

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or self.AI_KEYWORDS
        jobs: list[DiscoveredJob] = []
        config = load_sources_config()
        boards = config.get("greenhouse_boards", self.DEFAULT_BOARDS)

        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            for board in boards:
                try:
                    board_jobs = await self._scrape_board(client, board, keywords)
                    jobs.extend(board_jobs)
                except Exception as e:
                    self.logger.warning("greenhouse_board_failed", board=board, error=str(e))

        self.logger.info("greenhouse_scrape_complete", count=len(jobs))
        return jobs

    async def _scrape_board(
        self, client: httpx.AsyncClient, board: str, keywords: list[str]
    ) -> list[DiscoveredJob]:
        url = f"https://boards.greenhouse.io/{board}"
        resp = await client.get(url)
        if resp.status_code != 200:
            return []

        soup = BeautifulSoup(resp.text, "lxml")
        jobs: list[DiscoveredJob] = []

        for opening in soup.select(".opening, [data-mapped='true']"):
            title_el = opening.select_one("a")
            if not title_el:
                continue
            title = title_el.get_text(strip=True)
            if not self._matches_keywords(title, keywords):
                continue

            href = title_el.get("href", "")
            if href.startswith("/"):
                job_url = f"https://boards.greenhouse.io{href}"
            else:
                job_url = href

            location_el = opening.select_one(".location")
            location = location_el.get_text(strip=True) if location_el else None

            req_id = None
            match = re.search(r"jobs/(\d+)", job_url)
            if match:
                req_id = match.group(1)

            jobs.append(DiscoveredJob(
                title=title,
                company_name=board.replace("-", " ").title(),
                source=self.source_name,
                source_url=job_url,
                application_url=job_url,
                location=location,
                external_id=req_id,
                requisition_id=req_id,
                ats_url=job_url,
                is_remote=self._is_remote(location),
                metadata={"board": board, "ats": "greenhouse"},
            ))

        return jobs

    def _matches_keywords(self, text: str, keywords: list[str]) -> bool:
        text_lower = text.lower()
        return any(kw.lower() in text_lower for kw in keywords)

    def _is_remote(self, location: str | None) -> bool:
        if not location:
            return False
        loc = location.lower()
        return "remote" in loc or "anywhere" in loc or "work from home" in loc
