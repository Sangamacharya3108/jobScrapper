"""Glassdoor India job search scraper."""

from urllib.parse import quote_plus

from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import BaseScraper, register_scraper
from src.scrapers.browser import safe_goto, scroll_to_bottom


@register_scraper
class GlassdoorScraper(BaseScraper):
    source_name = "glassdoor"

    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        keywords = keywords or ["machine learning", "ai engineer", "data scientist"]
        jobs: list[DiscoveredJob] = []
        pool = await self._get_pool()

        for keyword in keywords:
            url = (
                f"https://www.glassdoor.co.in/Job/india-{quote_plus(keyword)}-jobs.htm"
            )
            try:
                async with pool.page() as page:
                    await safe_goto(page, url)
                    await page.wait_for_timeout(3000)
                    await scroll_to_bottom(page, max_scrolls=3)

                    cards = page.locator("[data-test='jobListing'], .react-job-listing, li.JobCard")
                    count = await cards.count()
                    for i in range(min(count, 15)):
                        card = cards.nth(i)
                        try:
                            title = await card.locator("[data-test='job-title'], .JobCard_jobTitle").first.inner_text()
                            company = await card.locator("[data-test='employer-name'], .EmployerProfile_employerName").first.inner_text()
                            location = await card.locator("[data-test='emp-location'], .JobCard_location").first.inner_text()
                            link = await card.locator("a").first.get_attribute("href") or ""
                            if link and not link.startswith("http"):
                                link = f"https://www.glassdoor.co.in{link}"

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
                self.logger.warning("glassdoor_search_failed", keyword=keyword, error=str(e))

        return jobs
