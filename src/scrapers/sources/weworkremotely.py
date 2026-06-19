"""WeWorkRemotely scraper."""

import httpx
from bs4 import BeautifulSoup

from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper


@register_scraper
class WeWorkRemotelyScraper(BaseScraper):
    source_name = "weworkremotely"

    CATEGORIES = [
        "remote-programming-jobs",
        "remote-devops-sysadmin-jobs",
        "remote-data-jobs",
    ]

    AI_KEYWORDS = [
        "machine learning", "ai", "data", "python", "ml",
        "deep learning", "nlp", "engineer",
    ]

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or self.AI_KEYWORDS
        jobs: list[DiscoveredJob] = []

        async with httpx.AsyncClient(timeout=30.0) as client:
            for category in self.CATEGORIES:
                try:
                    url = f"https://weworkremotely.com/categories/{category}"
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        continue

                    soup = BeautifulSoup(resp.text, "lxml")
                    for li in soup.select("li.feature, section.jobs li"):
                        title_el = li.select_one("span.title")
                        company_el = li.select_one("span.company")
                        link_el = li.select_one("a")

                        if not title_el or not link_el:
                            continue

                        title = title_el.get_text(strip=True)
                        if not any(kw in title.lower() for kw in keywords):
                            continue

                        href = link_el.get("href", "")
                        if href.startswith("/"):
                            href = f"https://weworkremotely.com{href}"

                        region_el = li.select_one("span.region")
                        location = region_el.get_text(strip=True) if region_el else "Remote"

                        jobs.append(DiscoveredJob(
                            title=title,
                            company_name=company_el.get_text(strip=True) if company_el else "Unknown",
                            source=self.source_name,
                            source_url=href,
                            application_url=href,
                            location=location,
                            is_remote=True,
                            metadata={"category": category},
                        ))
                except Exception as e:
                    self.logger.warning("wwr_category_failed", category=category, error=str(e))

        return jobs
