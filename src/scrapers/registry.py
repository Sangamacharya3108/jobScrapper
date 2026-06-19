"""Abstract base scraper and scraper registry."""

from abc import ABC, abstractmethod
from typing import ClassVar

from src.core.logging import get_logger
from src.scrapers.base import DiscoveredJob
from src.scrapers.browser import get_browser_pool

logger = get_logger(__name__)


class BaseScraper(ABC):
    source_name: ClassVar[str] = "unknown"
    requires_auth: ClassVar[bool] = False
    rate_limit_seconds: ClassVar[float] = 2.0

    def __init__(self):
        self.logger = get_logger(f"scraper.{self.source_name}")

    @abstractmethod
    async def scrape(self, keywords: list[str] | None = None) -> list[DiscoveredJob]:
        """Scrape jobs from this source."""

    async def _get_pool(self):
        return await get_browser_pool()


class ScraperRegistry:
    _scrapers: dict[str, type[BaseScraper]] = {}

    @classmethod
    def register(cls, scraper_cls: type[BaseScraper]) -> type[BaseScraper]:
        cls._scrapers[scraper_cls.source_name] = scraper_cls
        return scraper_cls

    @classmethod
    def get(cls, source_name: str) -> type[BaseScraper]:
        if source_name not in cls._scrapers:
            raise KeyError(f"Unknown scraper: {source_name}")
        return cls._scrapers[source_name]

    @classmethod
    def all_sources(cls) -> list[str]:
        return list(cls._scrapers.keys())

    @classmethod
    def create(cls, source_name: str) -> BaseScraper:
        return cls.get(source_name)()


def register_scraper(scraper_cls: type[BaseScraper]) -> type[BaseScraper]:
    return ScraperRegistry.register(scraper_cls)
