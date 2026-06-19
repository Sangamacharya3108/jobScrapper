"""CompanyDiscoveryEngine — find a company's official website, careers page, and ATS type.

Discovery strategy (in order):
  1. Already stored on Company record  → return immediately (cache hit)
  2. Known ATS URL pattern in job data  → parse domain, derive careers URL
  3. DuckDuckGo HTML search            → "CompanyName careers jobs site" — parse first results
  4. Common subdomain probing          → careers.company.com / jobs.company.com
  5. Homepage scrape                   → look for <a href> containing "career|jobs|hiring"

Results are persisted back to Company so the same company is never re-discovered.
"""

import re
from datetime import datetime, timezone
from urllib.parse import urlparse, urljoin

import httpx
from bs4 import BeautifulSoup
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.logging import get_logger
from src.models import Company

logger = get_logger(__name__)

# ── ATS detection patterns ───────────────────────────────────────────────────
ATS_PATTERNS: dict[str, str] = {
    "greenhouse": r"boards\.greenhouse\.io|greenhouse\.io/(?!blog)",
    "lever": r"jobs\.lever\.co",
    "ashby": r"jobs\.ashbyhq\.com",
    "workday": r"myworkdayjobs\.com",
    "smartrecruiters": r"jobs\.smartrecruiters\.com",
    "bamboohr": r"bamboohr\.com/careers",
    "teamtailor": r"teamtailor\.com|jobs\.teamtailor\.com",
    "jobvite": r"jobs\.jobvite\.com",
    "icims": r"\.icims\.com",
    "oracle": r"oracle\.taleo\.net|oraclecloud\.com/hcm",
    "sap_successfactors": r"successfactors\.(eu|com)",
    "freshteam": r"\.freshteam\.com",
    "zoho_recruit": r"recruit\.zoho\.(com|in)",
    "careerplug": r"apply\.careerplug\.com",
    "rippling": r"jobs\.rippling\.com",
    "paylocity": r"recruiting\.paylocity\.com",
    "pinpoint": r"app\.pinpointhq\.com",
    "workable": r"apply\.workable\.com",
    "breezy": r"breezy\.hr",
    "recruitee": r"recruitee\.com",
}

# Aggregators — these should NOT be treated as official company pages
AGGREGATOR_DOMAINS = frozenset({
    "linkedin.com", "naukri.com", "indeed.com", "glassdoor.com",
    "foundit.in", "monster.com", "shine.com", "timesjobs.com",
    "instahyre.com", "hirist.com", "cutshort.io", "internshala.com",
    "wellfound.com", "angellist.com", "workatastartup.com", "remoteok.com",
    "weworkremotely.com", "simplyhired.com", "ziprecruiter.com",
})

# Standard careers path patterns to probe
CAREERS_PATHS = [
    "/careers",
    "/jobs",
    "/about/careers",
    "/company/careers",
    "/en/careers",
    "/work-with-us",
    "/join-us",
    "/join-our-team",
    "/openings",
    "/opportunities",
    "/careers/open-positions",
]

_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

_TIMEOUT = httpx.Timeout(15.0, connect=8.0)


class CompanyDiscoveryEngine:
    """Discover and cache official company website + careers URL + ATS type."""

    # ── Public API ────────────────────────────────────────────────────────────

    async def discover(
        self,
        session: AsyncSession,
        company: Company,
        hint_url: str | None = None,
    ) -> dict:
        """Return discovery result dict and persist findings to *company*.

        Returns:
            {
                "website": str | None,
                "careers_url": str | None,
                "ats_type": str | None,
                "discovery_state": "found" | "failed",
            }
        """
        # 1. Cache hit
        if company.discovery_state == "found" and company.official_careers_url:
            return {
                "website": company.website,
                "careers_url": company.official_careers_url,
                "ats_type": company.ats_type,
                "discovery_state": "found",
            }

        # 2. ATS URL supplied directly in hint
        if hint_url:
            ats = self._detect_ats(hint_url)
            if ats and not self._is_aggregator(hint_url):
                careers_url = self._normalize_careers_url(hint_url, ats)
                await self._persist(session, company, company.website, careers_url, ats, "found")
                return {
                    "website": company.website,
                    "careers_url": careers_url,
                    "ats_type": ats,
                    "discovery_state": "found",
                }

        # Mark attempt
        company.discovery_attempted_at = datetime.now(timezone.utc)
        company.discovery_state = "pending"

        async with httpx.AsyncClient(
            headers=_HTTP_HEADERS,
            timeout=_TIMEOUT,
            follow_redirects=True,
        ) as client:
            # 3. DuckDuckGo search
            result = await self._search_ddg(client, company.name)

            # 4. Subdomain probing if we found a base domain
            if result.get("website") and not result.get("careers_url"):
                result["careers_url"] = await self._probe_careers_path(
                    client, result["website"]
                )

            # 5. Homepage link scraping as final fallback
            if result.get("website") and not result.get("careers_url"):
                result["careers_url"] = await self._scrape_homepage_careers_link(
                    client, result["website"]
                )

        state = "found" if (result.get("website") or result.get("careers_url")) else "failed"
        result["discovery_state"] = state

        await self._persist(
            session, company,
            result.get("website"),
            result.get("careers_url"),
            result.get("ats_type"),
            state,
        )

        logger.info(
            "company_discovery_complete",
            company=company.name,
            state=state,
            careers_url=result.get("careers_url"),
        )
        return result

    # ── Internal helpers ──────────────────────────────────────────────────────

    async def _search_ddg(self, client: httpx.AsyncClient, company_name: str) -> dict:
        """Search DuckDuckGo HTML for company careers page."""
        query = f"{company_name} careers jobs official site"
        url = f"https://html.duckduckgo.com/html/?q={httpx.URL(path='', params={'q': query}).params}"
        try:
            resp = await client.get(
                "https://html.duckduckgo.com/html/",
                params={"q": query},
            )
            if resp.status_code != 200:
                return {}

            soup = BeautifulSoup(resp.text, "lxml")
            results: list[dict] = []

            for result in soup.select(".result__body")[:8]:
                link_el = result.select_one(".result__url, .result__a")
                if not link_el:
                    continue
                href = link_el.get("href") or link_el.get_text(strip=True)
                if not href.startswith("http"):
                    href = "https://" + href.lstrip("/")

                # Skip aggregators
                if self._is_aggregator(href):
                    continue

                # Detect ATS
                ats = self._detect_ats(href)
                if ats:
                    return {
                        "website": self._extract_base_domain(href),
                        "careers_url": self._normalize_careers_url(href, ats),
                        "ats_type": ats,
                    }

                # Look for careers keywords in the URL path
                if any(kw in href.lower() for kw in ("/careers", "/jobs", "/work-with-us", "/join")):
                    base = self._extract_base_domain(href)
                    return {
                        "website": base,
                        "careers_url": href,
                        "ats_type": None,
                    }

                results.append(href)

            # Use first non-aggregator result as website
            if results:
                base = self._extract_base_domain(results[0])
                return {"website": base, "careers_url": None, "ats_type": None}

        except Exception as e:
            logger.warning("ddg_search_failed", company=company_name, error=str(e))

        return {}

    async def _probe_careers_path(
        self, client: httpx.AsyncClient, base_url: str
    ) -> str | None:
        """Try common /careers and /jobs paths on the company domain."""
        parsed = urlparse(base_url)
        origin = f"{parsed.scheme}://{parsed.netloc}"

        for path in CAREERS_PATHS:
            probe_url = origin + path
            try:
                resp = await client.head(probe_url)
                if resp.status_code in (200, 301, 302, 303, 307, 308):
                    # Follow redirects to final URL
                    if resp.status_code in (301, 302, 303, 307, 308):
                        location = resp.headers.get("location", "")
                        if location and not self._is_aggregator(location):
                            final = urljoin(probe_url, location)
                            ats = self._detect_ats(final)
                            if ats:
                                return self._normalize_careers_url(final, ats)
                            return final
                    return probe_url
            except Exception:
                continue

        # Also try careers.company.com and jobs.company.com subdomains
        host = parsed.netloc.lstrip("www.")
        for subdomain in ("careers", "jobs", "join"):
            probe_url = f"https://{subdomain}.{host}"
            try:
                resp = await client.head(probe_url)
                if resp.status_code < 400:
                    return probe_url
            except Exception:
                continue

        return None

    async def _scrape_homepage_careers_link(
        self, client: httpx.AsyncClient, base_url: str
    ) -> str | None:
        """Scrape homepage and find any careers/jobs link."""
        try:
            resp = await client.get(base_url)
            if resp.status_code != 200:
                return None

            soup = BeautifulSoup(resp.text, "lxml")
            careers_keywords = re.compile(
                r"career|jobs?|hiring|join.?us|work.?with.?us|openings?|vacancies",
                re.IGNORECASE,
            )

            for a in soup.find_all("a", href=True):
                text = a.get_text(strip=True)
                href = a["href"]
                if careers_keywords.search(text) or careers_keywords.search(href):
                    full_url = urljoin(base_url, href)
                    if not self._is_aggregator(full_url):
                        ats = self._detect_ats(full_url)
                        if ats:
                            return self._normalize_careers_url(full_url, ats)
                        return full_url
        except Exception as e:
            logger.debug("homepage_scrape_failed", url=base_url, error=str(e))

        return None

    # ── Utilities ─────────────────────────────────────────────────────────────

    def detect_ats_from_url(self, url: str) -> str | None:
        """Public alias used by VerificationEngine."""
        return self._detect_ats(url)

    def _detect_ats(self, url: str) -> str | None:
        for name, pattern in ATS_PATTERNS.items():
            if re.search(pattern, url, re.IGNORECASE):
                return name
        return None

    def _is_aggregator(self, url: str) -> bool:
        try:
            host = urlparse(url).netloc.lower().lstrip("www.")
            return any(agg in host for agg in AGGREGATOR_DOMAINS)
        except Exception:
            return False

    def _extract_base_domain(self, url: str) -> str | None:
        try:
            parsed = urlparse(url)
            if parsed.scheme and parsed.netloc:
                return f"{parsed.scheme}://{parsed.netloc}"
        except Exception:
            pass
        return None

    def _normalize_careers_url(self, url: str, ats: str) -> str:
        """Return a clean board/listing URL for known ATS providers."""
        # Greenhouse — strip per-job path, keep board root
        if ats == "greenhouse":
            m = re.match(r"(https://boards\.greenhouse\.io/[^/]+)", url)
            if m:
                return m.group(1)
        # Lever — keep company board root
        if ats == "lever":
            m = re.match(r"(https://jobs\.lever\.co/[^/]+)", url)
            if m:
                return m.group(1)
        # Ashby — keep org root
        if ats == "ashby":
            m = re.match(r"(https://jobs\.ashbyhq\.com/[^/]+)", url)
            if m:
                return m.group(1)
        return url

    async def _persist(
        self,
        session: AsyncSession,
        company: Company,
        website: str | None,
        careers_url: str | None,
        ats_type: str | None,
        state: str,
    ) -> None:
        if website and not company.website:
            company.website = website
        if careers_url:
            company.official_careers_url = careers_url
            company.careers_url = careers_url  # keep legacy field in sync
        if ats_type and not company.ats_type:
            company.ats_type = ats_type
        company.discovery_state = state
        company.discovery_attempted_at = datetime.now(timezone.utc)
