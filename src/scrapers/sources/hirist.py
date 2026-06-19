"""Hirist.com scraper — India tech jobs."""

from urllib.parse import quote_plus

from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper
from src.scrapers.browser import safe_goto, scroll_to_bottom


@register_scraper
class HiristScraper(BaseScraper):
    source_name = "hirist"

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or ["machine learning", "artificial intelligence", "data scientist", "python"]
        jobs: list[DiscoveredJob] = []
        pool = await self._get_pool()

        for keyword in keywords:
            url = f"https://www.hirist.com/search/{quote_plus(keyword)}"
            try:
                async with pool.page() as page:
                    await safe_goto(page, url)
                    await page.wait_for_timeout(2000)
                    await scroll_to_bottom(page, max_scrolls=3)

                    listings = page.locator(".joblist-row, .jobTuple")
                    count = await listings.count()
                    for i in range(min(count, 20)):
                        item = listings.nth(i)
                        try:
                            title = await item.locator("h3, .job-title").first.inner_text()
                            company = await item.locator(".company-name, .comp-name").first.inner_text()
                            location = await item.locator(".location, .loc").first.inner_text()
                            link = await item.locator("a").first.get_attribute("href") or ""
                            if link and not link.startswith("http"):
                                link = f"https://www.hirist.com{link}"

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
                self.logger.warning("hirist_search_failed", keyword=keyword, error=str(e))

        return jobs
