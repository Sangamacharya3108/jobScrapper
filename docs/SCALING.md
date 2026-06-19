# Scaling Strategy

## Current Design: Single Laptop

The platform is designed to run entirely on a personal laptop:

- 2 concurrent Playwright browsers
- 2 Celery workers
- Local Ollama LLM
- Local FAISS index
- PostgreSQL + Redis in Docker

This handles ~10 sources, ~500 jobs/day, ~10 applications/day comfortably on 8GB RAM.

## Vertical Scaling (Better Laptop / Desktop)

| Resource | Current | Scaled |
|----------|---------|--------|
| `SCRAPE_CONCURRENT_BROWSERS` | 2 | 4-6 |
| Celery `--concurrency` | 2 | 4-8 |
| PostgreSQL `pool_size` | 10 | 20 |
| Ollama model | llama3.2 | llama3.1:70b (needs 32GB+ RAM) |

## Horizontal Scaling (Future)

If moving beyond a single machine:

```mermaid
flowchart LR
    LB[Load Balancer] --> API1[API Instance]
    LB --> API2[API Instance]
    W1[Celery Worker 1] --> Redis[(Redis Cluster)]
    W2[Celery Worker 2] --> Redis
    W3[Scraper Worker] --> Redis
    API1 --> PG[(PostgreSQL Primary)]
    API2 --> PG
    W1 --> PG
    PG --> REPLICA[(Read Replica)]
    OLL[Ollama Server] --> W1
    OLL --> W2
```

### Component Split

1. **API servers**: Stateless FastAPI instances behind load balancer
2. **Scraper workers**: Dedicated machines with Playwright + Chromium
3. **Matching workers**: CPU/GPU instances for embedding computation
4. **Ollama server**: Single GPU node for cover letter generation
5. **PostgreSQL**: Primary + read replica for dashboard queries
6. **Redis**: Cluster mode for Celery broker + caching

## Source Scaling

Adding new job sources:

1. Create adapter in `src/scrapers/sources/new_source.py`
2. Extend `BaseScraper`, set `source_name`
3. Decorate with `@register_scraper`
4. Import in `src/scrapers/sources/__init__.py`
5. Celery Beat picks it up automatically

Priority sources to add next:
- Wellfound (AngelList)
- Hirist, Cutshort, Instahyre (India)
- Workday (generic board pattern)
- SmartRecruiters, BambooHR, Teamtailor

## Database Scaling

- Partition `jobs` by `discovered_at` month for large datasets
- Archive expired jobs to cold storage after 90 days
- Materialized view for dashboard stats (refresh every 5 min)

## Crawl Scheduling

Current: all sources every 6 hours.

Optimized schedule:
- ATS APIs (Greenhouse, Lever, RemoteOK): every 2 hours
- India boards (Naukri, Internshala): every 4 hours
- Playwright-heavy (LinkedIn, Indeed): every 12 hours
- Stagger source starts to avoid burst load

## Monitoring (Future)

- Prometheus metrics: crawl duration, jobs/min, verification pass rate
- Grafana dashboard: source health, match score distribution
- Sentry for error tracking (self-hosted alternative: GlitchTip)

## Cost: $0

All components are open-source and self-hosted. No paid APIs or SaaS required at any scale tier — only hardware costs increase.
