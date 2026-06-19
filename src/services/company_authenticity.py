"""Company authenticity scoring."""

import re
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

OFFICIAL_ATS = {"greenhouse", "lever", "ashby", "workday", "smartrecruiters", "bamboohr"}
AGGREGATOR_SOURCES = {"remoteok", "indeed", "glassdoor", "foundit", "linkedin"}


@dataclass
class AuthenticityResult:
    score: float
    has_domain: bool
    has_careers_page: bool
    has_valid_ssl: bool
    ats_verified: bool
    signals: list[str]


class CompanyAuthenticityScorer:
    async def score(
        self,
        company_name: str,
        website: str | None,
        careers_url: str | None,
        ats_url: str | None,
        source: str,
        is_official: bool,
    ) -> AuthenticityResult:
        signals: list[str] = []
        points = 0.0

        best_url = careers_url or ats_url or website

        # ATS official source (40 pts)
        if source in OFFICIAL_ATS or is_official:
            points += 40
            signals.append("official_ats")
            ats_verified = True
        elif ats_url and self._is_ats_url(ats_url):
            points += 35
            signals.append("ats_url")
            ats_verified = True
        elif best_url and self._is_ats_url(best_url):
            points += 30
            signals.append("ats_apply_url")
            ats_verified = True
        elif source in AGGREGATOR_SOURCES:
            points += 10
            signals.append("aggregator_source")
            ats_verified = False
        else:
            ats_verified = False

        # Domain / careers page (30 pts)
        url = best_url
        has_domain = bool(url)
        has_careers = bool(careers_url or ats_url or "career" in (url or "").lower())

        if has_careers:
            points += 30
            signals.append("careers_page")
        elif has_domain:
            points += 15
            signals.append("has_url")

        # SSL check (15 pts)
        has_ssl = await self._check_ssl(url)
        if has_ssl:
            points += 15
            signals.append("valid_ssl")

        # Known company name quality (15 pts)
        if company_name and len(company_name) > 2 and company_name.lower() != "unknown":
            points += 15
            signals.append("valid_name")

        return AuthenticityResult(
            score=min(points, 100.0),
            has_domain=has_domain,
            has_careers_page=has_careers,
            has_valid_ssl=has_ssl,
            ats_verified=ats_verified,
            signals=signals,
        )

    def _is_ats_url(self, url: str) -> bool:
        patterns = [
            r"greenhouse\.io", r"lever\.co", r"ashbyhq\.com", r"myworkdayjobs\.com",
            r"smartrecruiters\.com", r"bamboohr\.com", r"jobvite\.com",
        ]
        return any(re.search(p, url, re.I) for p in patterns)

    async def _check_ssl(self, url: str | None) -> bool:
        if not url or not url.startswith("http"):
            return False
        try:
            async with httpx.AsyncClient(timeout=8.0, verify=True) as client:
                resp = await client.head(url, follow_redirects=True)
                return resp.status_code < 500
        except Exception:
            return False
