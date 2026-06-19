# Architecture, deployment, security, and scaling documentation

See `docs/ARCHITECTURE.md` for the full system design.

## Quick Start

```bash
# 1. Clone and configure
cp .env.example .env
# Edit .env with your profile, resume paths, alerting credentials

# 2. Add resumes to data/resumes/
# Resume_AI_Engineer.pdf, Resume_ML_Engineer.pdf, etc.

# 3. Start infrastructure
docker compose up -d postgres redis ollama

# 4. Pull Ollama model
docker exec jobscout-ollama ollama pull llama3.2
docker exec jobscout-ollama ollama pull nomic-embed-text

# 5. Install Python deps (local dev)
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -r requirements.txt
playwright install chromium

# 6. Run API
uvicorn src.main:app --reload --port 8000

# 7. Run worker (separate terminal)
celery -A src.workers.celery_app worker --loglevel=info

# 8. Run beat scheduler (separate terminal)
celery -A src.workers.celery_app beat --loglevel=info

# Or run everything via Docker:
docker compose up -d
```

## Dashboard

Open http://localhost:8000

## API

- `GET /api/v1/dashboard/stats` — Dashboard metrics
- `GET /api/v1/jobs?min_score=75` — Verified jobs
- `POST /api/v1/crawl/trigger` — Trigger crawl
- `POST /api/v1/jobs/{id}/apply` — Auto-apply

## Safety Defaults

- `AUTO_APPLY_ENABLED=false` — Must explicitly enable
- `AUTO_APPLY_DRY_RUN=true` — Simulates applications by default
- `MAX_APPLICATIONS_PER_DAY=10` — Rate limit

## Supported Sources (20 scrapers)

| Category | Sources |
|----------|---------|
| **ATS APIs** | Greenhouse, Lever, Ashby, SmartRecruiters, BambooHR, Workday |
| **Remote boards** | RemoteOK, WeWorkRemotely, YC Jobs |
| **India** | Naukri, Hirist, Cutshort, Instahyre, Foundit, Internshala, Unstop |
| **Global** | LinkedIn, Indeed India, Wellfound, Glassdoor |

Expand company lists in `config/sources.yaml` (no code changes needed for Greenhouse/Lever/Ashby boards).

## CLI (without Celery)

```powershell
.venv\Scripts\python scripts/crawl.py list-sources
.venv\Scripts\python scripts/crawl.py crawl --sources remoteok greenhouse
.venv\Scripts\python scripts/crawl.py sync-resumes
.venv\Scripts\python scripts/linkedin_login.py   # Save LinkedIn session
```

## Limitations

- Cannot discover every job on the internet
- Aggregator sources (LinkedIn, Indeed) require official ATS confirmation for verification
- Some sites block automated access — scrapers may fail intermittently
- Auto-apply works best on Greenhouse/Lever; generic forms need manual review
- Local LLM quality depends on hardware (8GB+ RAM recommended for Ollama)
