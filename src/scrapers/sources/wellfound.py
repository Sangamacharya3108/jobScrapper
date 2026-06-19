"""Wellfound (formerly AngelList) scraper."""

import httpx
from bs4 import BeautifulSoup

from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper


@register_scraper
class WellfoundScraper(BaseScraper):
    source_name = "wellfound"

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or ["machine learning", "ai", "data scientist"]
        jobs: list[DiscoveredJob] = []

        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            for keyword in keywords:
                url = f"https://wellfound.com/role/l/{keyword.replace(' ', '-')}"
                try:
                    resp = await client.get(url, headers={"User-Agent": "JobDiscoveryPlatform/1.0"})
                    if resp.status_code != 200:
                        continue

                    soup = BeautifulSoup(resp.text, "lxml")
                    for card in soup.select("[data-test='JobCard'], .job_listing"):
                        title_el = card.select_one("h3, .job-title")
                        company_el = card.select_one(".company-name, .startup-link")
                        link_el = card.select_one("a[href*='/jobs/']")

                        if not title_el:
                            continue

                        title = title_el.get_text(strip=True)
                        href = link_el.get("href", "") if link_el else ""
                        if href.startswith("/"):
                            href = f"https://wellfound.com{href}"

                        jobs.append(DiscoveredJob(
                            title=title,
                            company_name=company_el.get_text(strip=True) if company_el else "Startup",
                            source=self.source_name,
                            source_url=href,
                            application_url=href,
                            is_remote=True,
                            metadata={"keyword": keyword},
                        ))
                except Exception as e:
                    self.logger.warning("wellfound_search_failed", keyword=keyword, error=str(e))

        return jobs
