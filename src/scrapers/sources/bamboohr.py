"""BambooHR careers page scraper."""

import httpx
from bs4 import BeautifulSoup

from src.core.sources_config import load_sources_config
from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper


@register_scraper
class BambooHRScraper(BaseScraper):
    source_name = "bamboohr"

    AI_KEYWORDS = [
        "machine learning", "ai", "data", "engineer", "software",
        "python", "research",
    ]

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or self.AI_KEYWORDS
        config = load_sources_config()
        companies = config.get("bamboohr_companies", [])
        jobs: list[DiscoveredJob] = []

        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            for company in companies:
                try:
                    url = company.get("url", "")
                    if not url:
                        continue
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        continue

                    soup = BeautifulSoup(resp.text, "lxml")
                    for item in soup.select(".BambooHR-ATS-Jobs-Item, .jobOpening, li a"):
                        title_el = item.select_one("a, .jobTitle") or item
                        title = title_el.get_text(strip=True)
                        if not title or len(title) < 5:
                            continue
                        if not any(kw in title.lower() for kw in keywords):
                            continue

                        link = title_el.get("href", "") if title_el.name == "a" else ""
                        if not link:
                            a = item.select_one("a")
                            link = a.get("href", "") if a else url

                        jobs.append(DiscoveredJob(
                            title=title,
                            company_name=company.get("name", company.get("slug", "Company")),
                            source=self.source_name,
                            source_url=link,
                            application_url=link,
                            ats_url=link,
                            metadata={"company": company.get("slug"), "ats": "bamboohr"},
                        ))
                except Exception as e:
                    self.logger.warning("bamboohr_failed", company=company, error=str(e))

        return jobs
