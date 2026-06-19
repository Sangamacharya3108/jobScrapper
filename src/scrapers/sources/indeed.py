"""Indeed India scraper."""

from urllib.parse import quote_plus

from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper
from src.scrapers.browser import safe_goto, scroll_to_bottom


@register_scraper
class IndeedScraper(BaseScraper):
    source_name = "indeed"

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or ["machine learning engineer", "AI engineer", "data scientist"]
        jobs: list[DiscoveredJob] = []
        pool = await self._get_pool()

        for keyword in keywords:
            try:
                jobs.extend(await self._search(pool, keyword))
            except Exception as e:
                self.logger.warning("indeed_search_failed", keyword=keyword, error=str(e))

        return jobs

    async def _search(self, pool, keyword: str) -> list[DiscoveredJob]:
        jobs: list[DiscoveredJob] = []
        url = (
            f"https://in.indeed.com/jobs?q={quote_plus(keyword)}"
            f"&l=India&fromage=7&sort=date"
        )

        async with pool.page() as page:
            await safe_goto(page, url)
            await page.wait_for_timeout(2000)
            await scroll_to_bottom(page, max_scrolls=3)

            cards = page.locator(".job_seen_beacon, .resultContent")
            count = await cards.count()

            for i in range(min(count, 20)):
                card = cards.nth(i)
                try:
                    title = await card.locator("h2.jobTitle span, .jobTitle").first.inner_text()
                    company = await card.locator("[data-testid='company-name'], .companyName").first.inner_text()
                    location = await card.locator("[data-testid='text-location'], .companyLocation").first.inner_text()
                    link_el = card.locator("h2.jobTitle a, a.jcs-JobTitle").first
                    href = await link_el.get_attribute("href") or ""
                    if href.startswith("/"):
                        href = f"https://in.indeed.com{href}"

                    jobs.append(DiscoveredJob(
                        title=title.strip(),
                        company_name=company.strip(),
                        source=self.source_name,
                        source_url=href,
                        application_url=href,
                        location=location.strip(),
                        is_internship="intern" in title.lower(),
                        metadata={"keyword": keyword},
                    ))
                except Exception:
                    continue

        return jobs
