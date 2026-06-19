# Architecture

## System Overview

```mermaid
flowchart TB
    subgraph Sources["Job Sources"]
        LI[LinkedIn]
        NK[Naukri]
        IN[Indeed]
        GH[Greenhouse]
        LV[Lever]
        AB[Ashby]
        RO[RemoteOK]
        IS[Internshala]
        OTHER[30+ ATS/Boards]
    end

    subgraph Ingestion["Ingestion Pipeline"]
        SCR[Playwright Scrapers]
        DED[Deduplication Engine]
        VER[Verification Gate]
        MAT[Matching Engine]
    end

    subgraph Storage["Data Layer"]
        PG[(PostgreSQL)]
        RD[(Redis)]
        FAISS[(FAISS Index)]
    end

    subgraph AI["Local AI"]
        OLL[Ollama LLM]
        ST[Sentence Transformers]
    end

    subgraph Apply["Application Layer"]
        AA[Auto-Apply Engine]
        CL[Cover Letter Generator]
        RS[Resume Selector]
    end

    subgraph Output["Output"]
        DASH[Dashboard]
        ALERT[Email/Telegram/Discord]
        API[FastAPI REST]
    end

    Sources --> SCR
    SCR --> DED
    DED --> VER
    VER -->|Verified Only| PG
    VER --> MAT
    MAT --> PG
    MAT --> FAISS
    ST --> FAISS
    MAT --> RS
    RS --> AA
    OLL --> CL
    CL --> AA
    AA --> PG
    PG --> DASH
    PG --> API
    MAT -->|Score 90+| ALERT
    RD --> SCR
```

## Verification Gate Flow

```mermaid
flowchart LR
    A[Discover Job] --> B[Extract Metadata]
    B --> C[Find Company Website]
    C --> D[Locate Careers Page]
    D --> E[Confirm Vacancy Exists]
    E --> F[Validate Application Link]
    F -->|Pass| G[Verified → Database]
    F -->|Fail| H[Rejected → Log]
```

## Matching Pipeline

```mermaid
flowchart TD
    J[Job Description] --> E1[Skill Extraction]
    R1[Resume PDFs x6] --> E2[Text + Skills]
    E1 --> S1[ATS Score 20%]
    E2 --> S1
    J --> S2[Semantic Similarity 25%]
    R1 --> S2
    E1 --> S3[Skill Overlap 25%]
    E2 --> S3
    J --> S4[Title Relevance 15%]
    R1 --> S4
    J --> S5[Location Score 10%]
    J --> S6[Experience Score 5%]
    S1 & S2 & S3 & S4 & S5 & S6 --> OS[Overall Score 0-100]
    OS -->|≥75| REC[Recommend]
    OS -->|≥85| AUTO[Auto-Apply]
    OS -->|≥90| ALERT[Alert]
```

## Folder Structure

```
jobScrapper/
├── docker-compose.yml          # Postgres, Redis, Ollama, API, Worker, Beat
├── Dockerfile
├── requirements.txt
├── .env.example
├── README.md
├── docs/
│   ├── ARCHITECTURE.md         # This file
│   ├── DEPLOYMENT.md
│   ├── SECURITY.md
│   └── SCALING.md
├── data/
│   ├── resumes/                # PDF resume versions
│   ├── faiss/                  # Embedding index
│   ├── screenshots/            # Application screenshots
│   └── browser_state.json      # Playwright session persistence
├── src/
│   ├── main.py                 # FastAPI entry
│   ├── core/
│   │   ├── config.py           # Settings
│   │   ├── database.py         # SQLAlchemy async
│   │   ├── redis_client.py
│   │   └── logging.py
│   ├── models/                 # ORM models
│   ├── schemas/                # Pydantic DTOs
│   ├── api/
│   │   └── routes.py           # REST endpoints
│   ├── scrapers/
│   │   ├── base.py             # DiscoveredJob DTO
│   │   ├── browser.py          # Playwright pool
│   │   ├── registry.py         # Scraper registry
│   │   └── sources/            # Per-source adapters
│   ├── services/
│   │   ├── ingestion.py        # Pipeline orchestrator
│   │   ├── verification.py     # Official verification gate
│   │   ├── deduplication.py
│   │   ├── matching.py         # Score engine
│   │   ├── embeddings.py       # FAISS + Sentence Transformers
│   │   ├── skill_extractor.py
│   │   ├── resume_service.py
│   │   ├── cover_letter.py     # Ollama cover letters
│   │   ├── auto_apply.py       # Playwright form filling
│   │   └── alerting.py
│   ├── workers/
│   │   ├── celery_app.py
│   │   └── tasks.py
│   └── dashboard/
│       ├── templates/
│       └── static/
└── tests/
```

## Database Schema

### Core Tables

| Table | Purpose |
|-------|---------|
| `companies` | Normalized company records with careers URL, ATS type |
| `jobs` | Verified job postings with match scores |
| `resumes` | Multi-version resumes with skills and embeddings |
| `match_scores` | Per job-resume scoring breakdown |
| `applications` | Application records with status tracking |
| `application_history` | Audit trail for each application |
| `verification_logs` | Step-by-step verification evidence |
| `crawl_logs` | Scraper run metrics |
| `user_preferences` | Configurable preferences |
| `skills` | Skill taxonomy with aliases |

### Key Indexes

- `jobs.dedup_hash` — Fast duplicate detection
- `jobs.match_score` — Dashboard sorting
- `jobs.status + match_score` — Filtered queries
- `companies.normalized_name` — Company dedup

## Component Details

### Playwright Scraping Framework

- Async browser pool with configurable concurrency
- Context reuse and session persistence (`browser_state.json`)
- Rate limiting (default 2s between requests)
- Tenacity retries with exponential backoff
- Infinite scroll handler
- Anti-detection: realistic user agent, viewport, timezone

### Verification Engine

Jobs from aggregators (LinkedIn, Indeed, Naukri) must link to an official ATS page OR pass direct URL confirmation. Jobs failing any verification step are rejected with logged evidence.

### Resume Selection Engine

Role detection from job title + description maps to specialized resumes:

| Role Signal | Resume |
|-------------|--------|
| computer vision, cnn | Resume_CV.pdf |
| nlp, llm | Resume_NLP.pdf |
| data scientist | Resume_Data_Scientist.pdf |
| genai, rag | Resume_GenAI.pdf |
| ml engineer | Resume_ML_Engineer.pdf |
| ai engineer | Resume_AI_Engineer.pdf |

### Auto-Application Engine

- Greenhouse and Lever: full form automation
- Generic ATS: fills common fields, uploads resume, screenshots for review
- Dry-run mode by default
- Duplicate prevention via unique constraint on `job_id`
- Daily application cap

## Known Limitations

1. **Coverage**: Major accessible sources only — not exhaustive
2. **Verification**: Aggregator listings without ATS links may fail verification (by design)
3. **Anti-bot**: LinkedIn, Indeed may rate-limit or block — session persistence helps but isn't guaranteed
4. **Auto-apply**: Complex multi-page applications (Workday, Taleo) need custom handlers
5. **LLM quality**: Cover letters depend on local Ollama model and hardware
6. **Legal**: Users must comply with each platform's Terms of Service
