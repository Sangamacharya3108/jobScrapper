"""Unstop (formerly Dare2Compete) internship scraper."""

from urllib.parse import quote_plus

from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper
from src.scrapers.browser import safe_goto


@register_scraper
class UnstopScraper(BaseScraper):
    source_name = "unstop"

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or ["machine learning", "data science", "artificial intelligence"]
        jobs: list[DiscoveredJob] = []
        pool = await self._get_pool()

        url = "https://unstop.com/internships"
        try:
            async with pool.page() as page:
                await safe_goto(page, url)
                await page.wait_for_timeout(2000)

                cards = page.locator(".internship_card, [class*='internship']")
                count = await cards.count()
                for i in range(min(count, 30)):
                    card = cards.nth(i)
                    try:
                        title = await card.locator("h3, .title, .internship_title").first.inner_text()
                        if not any(kw in title.lower() for kw in keywords):
                            continue
                        company = await card.locator(".company, .org_name").first.inner_text()
                        link = await card.locator("a").first.get_attribute("href") or ""
                        if link and not link.startswith("http"):
                            link = f"https://unstop.com{link}"

                        jobs.append(DiscoveredJob(
                            title=title.strip(),
                            company_name=company.strip(),
                            source=self.source_name,
                            source_url=link,
                            application_url=link,
                            location="India",
                            is_internship=True,
                        ))
                    except Exception:
                        continue
        except Exception as e:
            self.logger.warning("unstop_scrape_failed", error=str(e))

        return jobs
