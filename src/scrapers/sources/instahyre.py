"""Instahyre.com scraper — India-focused tech hiring."""

from urllib.parse import quote_plus

from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper
from src.scrapers.browser import safe_goto, scroll_to_bottom


@register_scraper
class InstahyreScraper(BaseScraper):
    source_name = "instahyre"

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or [
            "machine learning", "artificial intelligence", "data scientist",
            "deep learning", "nlp", "computer vision",
        ]
        jobs: list[DiscoveredJob] = []
        pool = await self._get_pool()

        for keyword in keywords:
            url = f"https://www.instahyre.com/search-jobs/?skills={quote_plus(keyword)}"
            try:
                async with pool.page() as page:
                    await safe_goto(page, url)
                    await page.wait_for_timeout(3000)
                    await scroll_to_bottom(page, max_scrolls=3)

                    cards = page.locator(".job-card, .job-listing, [class*='JobCard']")
                    count = await cards.count()
                    for i in range(min(count, 20)):
                        card = cards.nth(i)
                        try:
                            title = await card.locator("h2, .job-title, .title").first.inner_text()
                            company = await card.locator(".company-name, .company").first.inner_text()
                            location = await card.locator(".location, .job-location").first.inner_text()
                            link = await card.locator("a").first.get_attribute("href") or ""
                            if link and not link.startswith("http"):
                                link = f"https://www.instahyre.com{link}"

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
                self.logger.warning("instahyre_search_failed", keyword=keyword, error=str(e))

        return jobs
