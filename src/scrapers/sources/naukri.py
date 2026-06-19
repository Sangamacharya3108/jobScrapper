"""Naukri.com scraper for India-focused roles."""

from urllib.parse import quote_plus

from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper
from src.scrapers.browser import safe_goto, scroll_to_bottom


@register_scraper
class NaukriScraper(BaseScraper):
    source_name = "naukri"

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or [
            "Machine Learning Engineer", "AI Engineer", "Data Scientist",
            "Deep Learning", "NLP Engineer", "Computer Vision",
        ]
        jobs: list[DiscoveredJob] = []
        pool = await self._get_pool()

        for keyword in keywords:
            try:
                keyword_jobs = await self._search(pool, keyword)
                jobs.extend(keyword_jobs)
            except Exception as e:
                self.logger.warning("naukri_search_failed", keyword=keyword, error=str(e))

        return jobs

    async def _search(self, pool, keyword: str) -> list[DiscoveredJob]:
        jobs: list[DiscoveredJob] = []
        url = f"https://www.naukri.com/{quote_plus(keyword.lower().replace(' ', '-'))}-jobs"

        async with pool.page() as page:
            await safe_goto(page, url)
            await page.wait_for_timeout(3000)
            await scroll_to_bottom(page, max_scrolls=3)

            listings = page.locator(".srp-jobtuple-wrapper, article.jobTuple")
            count = await listings.count()

            for i in range(min(count, 20)):
                item = listings.nth(i)
                try:
                    title = await item.locator(".title, a.title").first.inner_text()
                    company = await item.locator(".comp-name, .companyInfo a").first.inner_text()
                    location = await item.locator(".locWdth, .locationsContainer").first.inner_text()
                    link = await item.locator("a.title, .title").first.get_attribute("href") or ""

                    jobs.append(DiscoveredJob(
                        title=title.strip(),
                        company_name=company.strip(),
                        source=self.source_name,
                        source_url=link,
                        application_url=link,
                        location=location.strip(),
                        is_internship="intern" in title.lower() or "fresher" in title.lower(),
                        metadata={"keyword": keyword},
                    ))
                except Exception:
                    continue

        return jobs
