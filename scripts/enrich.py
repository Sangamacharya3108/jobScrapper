"""Re-enrich verified jobs (experience, location, visa, authenticity)."""

import argparse
import asyncio

from sqlalchemy import select

from src.core.database import AsyncSessionLocal, engine
from src.models import Company, Job, JobStatus
from src.services.job_enrichment import JobEnrichmentService
from src.services.matching import MatchingEngine


async def main(rescore: bool = False) -> None:
    enricher = JobEnrichmentService()
    matching = MatchingEngine()
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Job, Company).join(Company).where(Job.status == JobStatus.VERIFIED)
        )
        rows = result.all()
        print(f"Enriching {len(rows)} jobs (rescore={rescore})...")
        for i, (job, company) in enumerate(rows, 1):
            await enricher.enrich_job(db, job, company)
            if rescore:
                await matching.score_job_against_all_resumes(db, job)
            if i % 20 == 0:
                print(f"  {i}/{len(rows)}")
        await db.commit()
        fresher = sum(1 for j, _ in rows if j.is_fresher_friendly)
        official = sum(1 for j, _ in rows if j.verified_link)
        unknown = sum(1 for j, _ in rows if j.experience_level in (None, "unknown"))
        print(f"Done: fresher={fresher}, verified_links={official}, unknown_exp={unknown}")
    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rescore", action="store_true", help="Also rescore against resumes")
    args = parser.parse_args()
    asyncio.run(main(rescore=args.rescore))
