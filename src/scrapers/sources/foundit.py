"""Foundit (formerly Monster India) scraper."""

from urllib.parse import quote_plus

from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper
from src.scrapers.browser import safe_goto, scroll_to_bottom


@register_scraper
class FounditScraper(BaseScraper):
    source_name = "foundit"

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or [
            "machine learning engineer", "ai engineer", "data scientist",
            "deep learning engineer", "nlp engineer",
        ]
        jobs: list[DiscoveredJob] = []
        pool = await self._get_pool()

        for keyword in keywords:
            url = (
                f"https://www.foundit.in/srp/results?"
                f"query={quote_plus(keyword)}&locations=India"
            )
            try:
                async with pool.page() as page:
                    await safe_goto(page, url)
                    await page.wait_for_timeout(3000)
                    await scroll_to_bottom(page, max_scrolls=3)

                    cards = page.locator(".jobCard, .srp-jobtuple-wrapper, article")
                    count = await cards.count()
                    for i in range(min(count, 20)):
                        card = cards.nth(i)
                        try:
                            title = await card.locator("h2, .jobTitle, .title").first.inner_text()
                            company = await card.locator(".companyName, .company-info").first.inner_text()
                            location = await card.locator(".location, .loc").first.inner_text()
                            link = await card.locator("a").first.get_attribute("href") or ""

                            jobs.append(DiscoveredJob(
                                title=title.strip(),
                                company_name=company.strip(),
                                source=self.source_name,
                                source_url=link,
                                application_url=link,
                                location=location.strip() if location else "India",
                                metadata={"keyword": keyword},
                            ))
                        except Exception:
                            continue
            except Exception as e:
                self.logger.warning("foundit_search_failed", keyword=keyword, error=str(e))

        return jobs
