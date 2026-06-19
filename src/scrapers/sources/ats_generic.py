"""Generic ATS scraper for Ashby, Workday, SmartRecruiters patterns."""

import re

import httpx

from src.core.sources_config import load_sources_config
from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper


@register_scraper
class AshbyScraper(BaseScraper):
    source_name = "ashby"

    DEFAULT_ORGS = ["linear", "ramp", "vercel", "retool"]

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or ["machine learning", "ai", "data", "engineer"]
        config = load_sources_config()
        orgs = config.get("ashby_orgs", self.DEFAULT_ORGS)
        jobs: list[DiscoveredJob] = []

        async with httpx.AsyncClient(timeout=30.0) as client:
            for org in orgs:
                try:
                    url = f"https://api.ashbyhq.com/posting-api/job-board/{org}"
                    resp = await client.post(url, json={})
                    if resp.status_code != 200:
                        continue

                    data = resp.json()
                    for posting in data.get("jobs", []):
                        title = posting.get("title", "")
                        if not any(kw in title.lower() for kw in keywords):
                            continue

                        location = posting.get("location", "")
                        if isinstance(location, dict):
                            location = location.get("name", "")

                        job_url = posting.get("jobUrl", "")
                        jobs.append(DiscoveredJob(
                            title=title,
                            company_name=org.title(),
                            source=self.source_name,
                            source_url=job_url,
                            application_url=job_url,
                            location=location,
                            external_id=posting.get("id"),
                            requisition_id=posting.get("id"),
                            description=posting.get("descriptionPlain"),
                            ats_url=job_url,
                            is_remote=posting.get("isRemote", False),
                            employment_type=posting.get("employmentType"),
                            metadata={"org": org, "ats": "ashby"},
                        ))
                except Exception as e:
                    self.logger.warning("ashby_org_failed", org=org, error=str(e))

        return jobs


@register_scraper
class YCJobsScraper(BaseScraper):
    source_name = "yc_jobs"

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or ["machine learning", "ai", "data scientist", "ml"]
        jobs: list[DiscoveredJob] = []

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get("https://www.workatastartup.com/api/jobs")
            if resp.status_code != 200:
                # Fallback to scraping
                return await self._scrape_html(client, keywords)

            for item in resp.json():
                title = item.get("title", "")
                if not any(kw in title.lower() for kw in keywords):
                    continue

                jobs.append(DiscoveredJob(
                    title=title,
                    company_name=item.get("company_name", "YC Startup"),
                    source=self.source_name,
                    source_url=item.get("url", "https://www.workatastartup.com"),
                    application_url=item.get("apply_url", item.get("url", "")),
                    location=item.get("location", ""),
                    description=item.get("description"),
                    is_remote="remote" in (item.get("location") or "").lower(),
                    metadata={"company_id": item.get("company_id")},
                ))

        return jobs

    async def _scrape_html(self, client, keywords: list[str]) -> list[DiscoveredJob]:
        from bs4 import BeautifulSoup

        jobs: list[DiscoveredJob] = []
        resp = await client.get("https://www.ycombinator.com/jobs/role/engineer")
        if resp.status_code != 200:
            return jobs

        soup = BeautifulSoup(resp.text, "lxml")
        for link in soup.select("a[href*='/companies/'][href*='/jobs/']"):
            title = link.get_text(strip=True)
            if not title or not any(kw in title.lower() for kw in keywords):
                continue
            href = link.get("href", "")
            if href.startswith("/"):
                href = f"https://www.ycombinator.com{href}"

            company_match = re.search(r"/companies/([^/]+)/", href)
            company = company_match.group(1).replace("-", " ").title() if company_match else "YC Company"

            jobs.append(DiscoveredJob(
                title=title,
                company_name=company,
                source=self.source_name,
                source_url=href,
                application_url=href,
                metadata={"ats": "yc"},
            ))

        return jobs
