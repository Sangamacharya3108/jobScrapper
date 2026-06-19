"""Lever ATS scraper."""

import httpx

from src.core.sources_config import load_sources_config
from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper


@register_scraper
class LeverScraper(BaseScraper):
    source_name = "lever"

    DEFAULT_COMPANIES = [
        "netflix", "palantir", "spotify", "atlassian", "canva",
    ]

    AI_KEYWORDS = [
        "machine learning", "deep learning", "ai", "data scientist",
        "ml engineer", "nlp", "computer vision", "research",
    ]

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or self.AI_KEYWORDS
        config = load_sources_config()
        companies = config.get("lever_companies", self.DEFAULT_COMPANIES)
        jobs: list[DiscoveredJob] = []

        async with httpx.AsyncClient(timeout=30.0) as client:
            for company in companies:
                try:
                    url = f"https://api.lever.co/v0/postings/{company}?mode=json"
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        continue

                    for posting in resp.json():
                        title = posting.get("text", "")
                        if not any(kw in title.lower() for kw in keywords):
                            continue

                        categories = posting.get("categories", {})
                        location = categories.get("location", "")
                        team = categories.get("team", "")

                        jobs.append(DiscoveredJob(
                            title=title,
                            company_name=company.title(),
                            source=self.source_name,
                            source_url=posting.get("hostedUrl", ""),
                            application_url=posting.get("applyUrl", posting.get("hostedUrl", "")),
                            location=location,
                            external_id=posting.get("id"),
                            requisition_id=posting.get("id"),
                            description=posting.get("descriptionPlain"),
                            ats_url=posting.get("hostedUrl"),
                            is_remote="remote" in location.lower() if location else False,
                            employment_type=categories.get("commitment"),
                            metadata={"company": company, "team": team, "ats": "lever"},
                        ))
                except Exception as e:
                    self.logger.warning("lever_company_failed", company=company, error=str(e))

        return jobs
