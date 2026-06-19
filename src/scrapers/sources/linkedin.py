"""LinkedIn Jobs scraper — Playwright-based, public job search."""

import re
from urllib.parse import quote_plus

from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper
from src.scrapers.browser import scroll_to_bottom, safe_goto


@register_scraper
class LinkedInScraper(BaseScraper):
    source_name = "linkedin"
    requires_auth = False  # Public guest search works with limits

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or ["AI Engineer", "ML Engineer", "Data Scientist"]
        jobs: list[DiscoveredJob] = []
        pool = await self._get_pool()

        for keyword in keywords:
            try:
                keyword_jobs = await self._search_keyword(pool, keyword)
                jobs.extend(keyword_jobs)
            except Exception as e:
                self.logger.warning("linkedin_keyword_failed", keyword=keyword, error=str(e))

        return jobs

    async def _search_keyword(self, pool, keyword: str) -> list[DiscoveredJob]:
        jobs: list[DiscoveredJob] = []
        location = "India"
        url = (
            f"https://www.linkedin.com/jobs/search/"
            f"?keywords={quote_plus(keyword)}&location={quote_plus(location)}"
            f"&f_TPR=r604800"  # Past week
        )

        async with pool.page(persist_session=True) as page:
            await safe_goto(page, url)
            await page.wait_for_timeout(2000)
            await scroll_to_bottom(page, max_scrolls=5)

            cards = page.locator(".job-search-card, .base-card")
            count = await cards.count()

            for i in range(min(count, 25)):
                card = cards.nth(i)
                try:
                    title = await card.locator(".base-search-card__title, h3").first.inner_text()
                    company = await card.locator(".base-search-card__subtitle, h4").first.inner_text()
                    location_text = await card.locator(".job-search-card__location").first.inner_text()
                    link_el = card.locator("a.base-card__full-link, a").first
                    href = await link_el.get_attribute("href") or ""

                    job_id = None
                    match = re.search(r"currentJobId=(\d+)", href) or re.search(r"jobs/view/(\d+)", href)
                    if match:
                        job_id = match.group(1)

                    jobs.append(DiscoveredJob(
                        title=title.strip(),
                        company_name=company.strip(),
                        source=self.source_name,
                        source_url=href.split("?")[0] if href else url,
                        application_url=href.split("?")[0] if href else url,
                        location=location_text.strip() if location_text else location,
                        external_id=job_id,
                        is_internship="intern" in title.lower(),
                        metadata={"keyword": keyword},
                    ))
                except Exception:
                    continue

        return jobs
