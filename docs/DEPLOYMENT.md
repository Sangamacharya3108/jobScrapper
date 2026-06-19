# Deployment Guide

## Prerequisites

- Docker Desktop (Windows/Mac) or Docker + Docker Compose (Linux)
- Python 3.11+ (for local development)
- 8GB+ RAM (16GB recommended for Ollama)
- 10GB free disk space

## Production Deployment (Docker)

### Step 1: Environment

```bash
cp .env.example .env
```

Edit `.env`:

| Variable | Action |
|----------|--------|
| `SECRET_KEY` | Generate random 64-char string |
| `USER_NAME`, `USER_EMAIL`, `USER_PHONE` | Your details |
| `USER_LINKEDIN`, `USER_GITHUB` | Profile URLs |
| `AUTO_APPLY_ENABLED` | Set `true` only when ready |
| `AUTO_APPLY_DRY_RUN` | Keep `true` until tested |
| Alert credentials | Configure as needed |

### Step 2: Resumes

Place PDF files in `data/resumes/`:

```
data/resumes/
├── Resume_AI_Engineer.pdf
├── Resume_ML_Engineer.pdf
├── Resume_Data_Scientist.pdf
├── Resume_GenAI.pdf
├── Resume_CV.pdf
└── Resume_NLP.pdf
```

### Step 3: Start Services

```bash
docker compose up -d postgres redis ollama
docker compose ps   # Wait for healthy status
```

### Step 4: Pull LLM Models

```bash
docker exec jobscout-ollama ollama pull llama3.2
docker exec jobscout-ollama ollama pull nomic-embed-text
```

For low-RAM laptops, use a smaller model:

```bash
docker exec jobscout-ollama ollama pull phi3:mini
# Set OLLAMA_MODEL=phi3:mini in .env
```

### Step 5: Start Application

```bash
docker compose up -d api worker beat flower
```

### Step 6: Verify

- Dashboard: http://localhost:8000
- API docs: http://localhost:8000/docs
- Celery monitor: http://localhost:5555
- Health: http://localhost:8000/health

### Step 7: Initial Crawl

```bash
curl -X POST http://localhost:8000/api/v1/crawl/trigger
```

Or use the dashboard "Run Crawl" button.

## Local Development (No Docker for App)

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium

# Start only infra
docker compose up -d postgres redis ollama

# Run services locally
uvicorn src.main:app --reload
celery -A src.workers.celery_app worker --loglevel=info
celery -A src.workers.celery_app beat --loglevel=info
```

## Database Migrations

Tables are auto-created on startup via SQLAlchemy `create_all`. For production migrations, use Alembic:

```bash
alembic upgrade head
```

## Ollama Without Docker

Install Ollama natively from https://ollama.com, then:

```bash
ollama pull llama3.2
ollama pull nomic-embed-text
```

Set `OLLAMA_BASE_URL=http://localhost:11434` in `.env`.

## Scheduled Crawls

Celery Beat runs crawls every 6 hours by default. Modify schedule in `src/workers/celery_app.py`.

## Troubleshooting

| Issue | Fix |
|-------|-----|
| Playwright crash | Increase Docker memory; set `SCRAPE_CONCURRENT_BROWSERS=1` |
| Ollama timeout | Use smaller model; increase timeout in cover_letter.py |
| DB connection refused | Wait for postgres healthcheck; verify DATABASE_URL |
| Empty job list | Run crawl; check crawl logs at `/api/v1/crawl/logs` |
| Verification rejects all | Normal for aggregator-only listings; ATS sources work best |

## Enabling Auto-Apply

1. Test with `AUTO_APPLY_DRY_RUN=true` first
2. Review dry-run applications in dashboard
3. Set `AUTO_APPLY_ENABLED=true`, `AUTO_APPLY_DRY_RUN=false`
4. Start with `MAX_APPLICATIONS_PER_DAY=5`
