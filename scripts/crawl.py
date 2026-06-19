"""CLI for running crawls without Celery."""

import argparse
import asyncio
import sys

from src.core.logging import setup_logging, get_logger
from src.core.database import AsyncSessionLocal
import src.scrapers.sources  # noqa: F401
from src.scrapers.registry import ScraperRegistry
from src.services.ingestion import IngestionPipeline
from src.services.resume_service import ResumeService

logger = get_logger(__name__)


async def run_crawl(sources: list[str] | None) -> None:
    pipeline = IngestionPipeline()
    sources = sources or ScraperRegistry.all_sources()

    for source in sources:
        logger.info("crawl_start", source=source)
        async with AsyncSessionLocal() as session:
            log = await pipeline.run_source(session, source)
            await session.commit()
            logger.info(
                "crawl_done",
                source=source,
                found=log.jobs_found,
                new=log.jobs_new,
                status=log.status.value,
            )


async def sync_resumes() -> None:
    service = ResumeService()
    async with AsyncSessionLocal() as session:
        resumes = await service.sync_resumes(session)
        await session.commit()
        print(f"Synced {len(resumes)} resumes: {[r.name for r in resumes]}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Job Discovery Platform CLI")
    sub = parser.add_subparsers(dest="command")

    crawl_parser = sub.add_parser("crawl", help="Run job crawlers")
    crawl_parser.add_argument(
        "--sources",
        nargs="*",
        help="Source names (default: all). Use 'list' to see available.",
    )

    sub.add_parser("sync-resumes", help="Sync resume PDFs from data/resumes/")
    sub.add_parser("list-sources", help="List registered scraper sources")

    args = parser.parse_args()
    setup_logging(debug=True)

    if args.command == "list-sources":
        print("\nRegistered sources:")
        for s in sorted(ScraperRegistry.all_sources()):
            print(f"  - {s}")
        return

    if args.command == "sync-resumes":
        asyncio.run(sync_resumes())
        return

    if args.command == "crawl":
        if args.sources and args.sources[0] == "list":
            for s in sorted(ScraperRegistry.all_sources()):
                print(f"  - {s}")
            return
        asyncio.run(run_crawl(args.sources))
        return

    parser.print_help()


if __name__ == "__main__":
    main()
