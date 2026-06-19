"""Cutshort.io scraper."""

from urllib.parse import quote_plus

from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper
from src.scrapers.browser import safe_goto


@register_scraper
class CutshortScraper(BaseScraper):
    source_name = "cutshort"

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or ["machine-learning", "data-science", "artificial-intelligence"]
        jobs: list[DiscoveredJob] = []
        pool = await self._get_pool()

        for keyword in keywords:
            url = f"https://cutshort.io/jobs/{quote_plus(keyword)}"
            try:
                async with pool.page() as page:
                    await safe_goto(page, url)
                    await page.wait_for_timeout(2000)

                    cards = page.locator("[data-test='job-card'], .job-card, .job_list_item")
                    count = await cards.count()
                    for i in range(min(count, 20)):
                        card = cards.nth(i)
                        try:
                            title = await card.locator("h2, .job-title, .title").first.inner_text()
                            company = await card.locator(".company, .company-name").first.inner_text()
                            link = await card.locator("a").first.get_attribute("href") or ""

                            jobs.append(DiscoveredJob(
                                title=title.strip(),
                                company_name=company.strip(),
                                source=self.source_name,
                                source_url=link,
                                application_url=link,
                                location="India",
                                metadata={"keyword": keyword},
                            ))
                        except Exception:
                            continue
            except Exception as e:
                self.logger.warning("cutshort_search_failed", keyword=keyword, error=str(e))

        return jobs
