"""Internshala scraper for internships in India."""

from urllib.parse import quote_plus

from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper
from src.scrapers.browser import safe_goto


@register_scraper
class InternshalaScraper(BaseScraper):
    source_name = "internshala"

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or [
            "machine learning", "artificial intelligence", "data science",
            "deep learning", "python", "computer vision",
        ]
        jobs: list[DiscoveredJob] = []
        pool = await self._get_pool()

        for keyword in keywords:
            try:
                jobs.extend(await self._search(pool, keyword))
            except Exception as e:
                self.logger.warning("internshala_search_failed", keyword=keyword, error=str(e))

        return jobs

    async def _search(self, pool, keyword: str) -> list[DiscoveredJob]:
        jobs: list[DiscoveredJob] = []
        url = f"https://internshala.com/internships/{quote_plus(keyword)}-internship"

        async with pool.page() as page:
            await safe_goto(page, url)
            await page.wait_for_timeout(2000)

            listings = page.locator(".individual_internship, .internship_meta")
            count = await listings.count()

            for i in range(min(count, 20)):
                item = listings.nth(i)
                try:
                    title = await item.locator("h3 a, .heading_4_5").first.inner_text()
                except Exception:
                    try:
                        title = await item.locator("a.view_detail_button, h3 a").first.inner_text()
                    except Exception:
                        continue

                try:
                    company = await item.locator(".company_name, .heading_6").first.inner_text()
                    location = await item.locator(".locations, .location_link").first.inner_text()
                    link = await item.locator("a.view_detail_button, h3 a").first.get_attribute("href") or ""
                    if link and not link.startswith("http"):
                        link = f"https://internshala.com{link}"

                    jobs.append(DiscoveredJob(
                        title=title.strip(),
                        company_name=company.strip(),
                        source=self.source_name,
                        source_url=link,
                        application_url=link,
                        location=location.strip() if location else "India",
                        is_internship=True,
                        metadata={"keyword": keyword},
                    ))
                except Exception:
                    continue

        return jobs
