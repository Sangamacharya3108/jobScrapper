"""SmartRecruiters public job board API."""

import httpx

from src.core.sources_config import load_sources_config
from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper


@register_scraper
class SmartRecruitersScraper(BaseScraper):
    source_name = "smartrecruiters"

    AI_KEYWORDS = [
        "machine learning", "deep learning", "ai", "data scientist",
        "ml engineer", "nlp", "computer vision", "research",
    ]

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or self.AI_KEYWORDS
        config = load_sources_config()
        companies = config.get("smartrecruiters_companies", ["visa", "bosch"])
        jobs: list[DiscoveredJob] = []

        async with httpx.AsyncClient(timeout=30.0) as client:
            for company in companies:
                try:
                    url = f"https://api.smartrecruiters.com/v1/companies/{company}/postings"
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        continue

                    for posting in resp.json().get("content", []):
                        title = posting.get("name", "")
                        if not any(kw in title.lower() for kw in keywords):
                            continue

                        location = posting.get("location", {})
                        loc_str = location.get("city", "") or location.get("country", "")

                        ref = posting.get("ref", "")
                        apply_url = posting.get("applyUrl", ref)

                        jobs.append(DiscoveredJob(
                            title=title,
                            company_name=company.title(),
                            source=self.source_name,
                            source_url=ref,
                            application_url=apply_url,
                            location=loc_str,
                            external_id=posting.get("id"),
                            requisition_id=posting.get("id"),
                            ats_url=ref,
                            is_remote=posting.get("location", {}).get("remote", False),
                            employment_type=posting.get("typeOfEmployment", {}).get("label"),
                            metadata={"company": company, "ats": "smartrecruiters"},
                        ))
                except Exception as e:
                    self.logger.warning("smartrecruiters_failed", company=company, error=str(e))

        return jobs
