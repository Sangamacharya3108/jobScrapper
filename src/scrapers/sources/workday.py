"""Workday ATS scraper — myworkdayjobs.com pattern."""

import re

import httpx
from bs4 import BeautifulSoup

from src.core.sources_config import load_sources_config
from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper


@register_scraper
class WorkdayScraper(BaseScraper):
    source_name = "workday"

    AI_KEYWORDS = [
        "machine learning", "deep learning", "ai", "data scientist",
        "ml engineer", "nlp", "computer vision", "artificial intelligence",
    ]

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or self.AI_KEYWORDS
        config = load_sources_config()
        sites = config.get("workday_sites", [])
        jobs: list[DiscoveredJob] = []

        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            for site in sites:
                try:
                    site_jobs = await self._scrape_site(client, site, keywords)
                    jobs.extend(site_jobs)
                except Exception as e:
                    self.logger.warning("workday_site_failed", site=site.get("name"), error=str(e))

        return jobs

    async def _scrape_site(
        self, client: httpx.AsyncClient, site: dict, keywords: list[str]
    ) -> list[DiscoveredJob]:
        base_url = site.get("url", "")
        if not base_url:
            return []

        resp = await client.get(base_url)
        if resp.status_code != 200:
            return []

        soup = BeautifulSoup(resp.text, "lxml")
        jobs: list[DiscoveredJob] = []
        company_name = site.get("name", "Company")

        for link in soup.select("a[href*='job'], a[data-automation-id='jobTitle']"):
            title = link.get_text(strip=True)
            if not title or not any(kw in title.lower() for kw in keywords):
                continue

            href = link.get("href", "")
            if href.startswith("/"):
                parsed = re.match(r"(https://[^/]+)", base_url)
                origin = parsed.group(1) if parsed else base_url.rstrip("/")
                href = f"{origin}{href}"

            jobs.append(DiscoveredJob(
                title=title,
                company_name=company_name,
                source=self.source_name,
                source_url=href,
                application_url=href,
                ats_url=href,
                metadata={"site": site.get("slug"), "ats": "workday"},
            ))

        return jobs
