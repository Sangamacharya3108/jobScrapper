"""RemoteOK scraper — public JSON API, no auth required."""

import httpx

from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper


@register_scraper
class RemoteOKScraper(BaseScraper):
    source_name = "remoteok"

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or [
            "machine learning", "ai engineer", "data scientist", "ml engineer",
            "deep learning", "nlp engineer", "computer vision", "genai",
        ]
        jobs: list[DiscoveredJob] = []

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(
                "https://remoteok.com/api",
                headers={"User-Agent": "JobDiscoveryPlatform/1.0"},
            )
            if resp.status_code != 200:
                self.logger.error("remoteok_fetch_failed", status=resp.status_code)
                return []

            data = resp.json()
            for item in data[1:]:  # First item is metadata
                tags = item.get("tags", []) or []
                position = item.get("position", "")
                description = item.get("description", "")

                searchable = f"{position} {' '.join(tags)}".lower()
                if not any(kw.lower() in searchable for kw in keywords):
                    continue

                jobs.append(DiscoveredJob(
                    title=position,
                    company_name=item.get("company", "Unknown"),
                    source=self.source_name,
                    source_url=item.get("url", f"https://remoteok.com/remote-jobs/{item.get('slug', '')}"),
                    application_url=item.get("apply_url") or item.get("url", ""),
                    ats_url=item.get("apply_url") if item.get("apply_url") else None,
                    location=item.get("location", "Remote"),
                    description=description,
                    external_id=str(item.get("id", "")),
                    is_remote=True,
                    salary_min=float(item.get("salary_min")) if item.get("salary_min") else None,
                    salary_max=float(item.get("salary_max")) if item.get("salary_max") else None,
                    salary_currency="USD",
                    posted_at=self._parse_date(item.get("date")),
                    keywords=tags,
                    metadata={"slug": item.get("slug"), "tags": tags},
                ))

        self.logger.info("remoteok_scrape_complete", count=len(jobs))
        return jobs

    @staticmethod
    def _parse_date(date_str: str | None):
        if not date_str:
            return None
        from dateutil import parser
        try:
            return parser.parse(date_str)
        except (ValueError, TypeError):
            return None
