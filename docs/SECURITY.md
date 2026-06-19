# Security Considerations

## Credential Management

- Never commit `.env` — it's in `.gitignore`
- Store SMTP, Telegram, Discord credentials only in environment variables
- Playwright session state (`browser_state.json`) may contain cookies — restrict file permissions
- Resume PDFs contain PII — keep `data/` directory local

## Application Safety

| Control | Default | Purpose |
|---------|---------|---------|
| `AUTO_APPLY_ENABLED=false` | Off | Prevents accidental submissions |
| `AUTO_APPLY_DRY_RUN=true` | On | Simulates without submitting |
| `MAX_APPLICATIONS_PER_DAY=10` | 10 | Rate limiting |
| Unique constraint on `applications.job_id` | Enforced | No duplicate applications |

## Network Security

- API binds to `0.0.0.0` in Docker — use reverse proxy (nginx/Caddy) with TLS in production
- Do not expose PostgreSQL or Redis ports publicly
- Flower (Celery monitor) on port 5555 should be internal-only

## Scraping Ethics

- Respect `robots.txt` where feasible
- Built-in rate limiting (2s default between requests)
- User-agent identifies as `JobDiscoveryPlatform/1.0` for API sources
- Users must comply with platform Terms of Service
- No credential stuffing or CAPTCHA bypass

## Data Privacy

- All data stored locally (PostgreSQL on your machine)
- No data sent to paid APIs
- Ollama runs locally — cover letter prompts stay on-device
- Sentence Transformers runs locally — embeddings never leave machine

## Input Validation

- Pydantic schemas validate all API inputs
- SQLAlchemy ORM prevents SQL injection
- Application URLs validated before storage (no shortened/suspicious links)

## Verification as Security

The verification gate prevents:
- Expired/scam job postings
- Broken application links
- Duplicate listings from untrusted aggregators
- Jobs that cannot be confirmed on official sources

## Recommendations for Production

1. Change `SECRET_KEY` to a cryptographically random value
2. Run API behind HTTPS reverse proxy
3. Restrict Docker port exposure
4. Regularly rotate alerting credentials
5. Review application screenshots before enabling live auto-apply
6. Monitor crawl logs for unusual failure patterns
