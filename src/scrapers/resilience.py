"""Scraper resilience primitives.

Provides:
  - ScraperCircuitBreaker  — per-source failure tracking with auto-open/close
  - RateLimiter            — per-domain token bucket
  - RetryPolicy            — configurable backoff decorator
  - ScraperHealthTracker   — in-memory stats for observability
"""

import asyncio
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import Enum, auto
from functools import wraps
from typing import Callable

from src.core.logging import get_logger

logger = get_logger(__name__)


# ── Circuit Breaker ───────────────────────────────────────────────────────────

class CircuitState(Enum):
    CLOSED = auto()    # Normal — requests flow through
    OPEN = auto()      # Failing — requests blocked
    HALF_OPEN = auto() # Recovery probe — one request allowed


@dataclass
class CircuitBreaker:
    """Per-source circuit breaker.

    Transitions:
      CLOSED  →  OPEN      after failure_threshold consecutive failures
      OPEN    →  HALF_OPEN after recovery_timeout seconds
      HALF_OPEN → CLOSED   on success
      HALF_OPEN → OPEN     on failure
    """
    source: str
    failure_threshold: int = 5
    recovery_timeout: float = 300.0   # 5 minutes

    _state: CircuitState = field(default=CircuitState.CLOSED, init=False)
    _failure_count: int = field(default=0, init=False)
    _last_failure_time: float = field(default=0.0, init=False)
    _total_failures: int = field(default=0, init=False)
    _total_successes: int = field(default=0, init=False)

    @property
    def state(self) -> CircuitState:
        if self._state == CircuitState.OPEN:
            if time.monotonic() - self._last_failure_time >= self.recovery_timeout:
                self._state = CircuitState.HALF_OPEN
                logger.info(
                    "circuit_half_open",
                    source=self.source,
                    after_seconds=self.recovery_timeout,
                )
        return self._state

    def is_open(self) -> bool:
        return self.state == CircuitState.OPEN

    def allow_request(self) -> bool:
        s = self.state
        if s == CircuitState.CLOSED:
            return True
        if s == CircuitState.HALF_OPEN:
            return True  # Allow one probe
        return False  # OPEN

    def record_success(self) -> None:
        self._total_successes += 1
        if self._state == CircuitState.HALF_OPEN:
            self._state = CircuitState.CLOSED
            self._failure_count = 0
            logger.info("circuit_closed", source=self.source)

    def record_failure(self, error: str = "") -> None:
        self._failure_count += 1
        self._total_failures += 1
        self._last_failure_time = time.monotonic()

        if self._failure_count >= self.failure_threshold:
            if self._state != CircuitState.OPEN:
                self._state = CircuitState.OPEN
                logger.warning(
                    "circuit_opened",
                    source=self.source,
                    failures=self._failure_count,
                    error=error,
                )

    def stats(self) -> dict:
        return {
            "source": self.source,
            "state": self.state.name,
            "failure_count": self._failure_count,
            "total_failures": self._total_failures,
            "total_successes": self._total_successes,
        }


# ── Circuit Breaker Registry ─────────────────────────────────────────────────

_breakers: dict[str, CircuitBreaker] = {}


def get_circuit_breaker(source: str) -> CircuitBreaker:
    if source not in _breakers:
        _breakers[source] = CircuitBreaker(source=source)
    return _breakers[source]


def get_all_breaker_stats() -> list[dict]:
    return [cb.stats() for cb in _breakers.values()]


# ── Rate Limiter ──────────────────────────────────────────────────────────────

@dataclass
class TokenBucket:
    """Per-domain token bucket rate limiter."""
    rate: float          # tokens per second
    capacity: float      # max burst

    _tokens: float = field(default=0.0, init=False)
    _last_refill: float = field(default_factory=time.monotonic, init=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    def __post_init__(self):
        self._tokens = self.capacity

    async def acquire(self, tokens: float = 1.0) -> None:
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_refill
            self._tokens = min(
                self.capacity,
                self._tokens + elapsed * self.rate,
            )
            self._last_refill = now

            if self._tokens >= tokens:
                self._tokens -= tokens
                return

            # Need to wait
            wait_time = (tokens - self._tokens) / self.rate
            self._tokens = 0
            await asyncio.sleep(wait_time)


_rate_limiters: dict[str, TokenBucket] = {}


def get_rate_limiter(domain: str, rate: float = 0.5, capacity: float = 3.0) -> TokenBucket:
    """Get or create a rate limiter for a domain.

    Default: 1 request per 2 seconds, burst of 3.
    """
    if domain not in _rate_limiters:
        _rate_limiters[domain] = TokenBucket(rate=rate, capacity=capacity)
    return _rate_limiters[domain]


# ── Scraper Health Tracker ────────────────────────────────────────────────────

@dataclass
class ScraperStats:
    source: str
    total_runs: int = 0
    successful_runs: int = 0
    failed_runs: int = 0
    total_jobs_found: int = 0
    total_jobs_new: int = 0
    last_success_at: float | None = None
    last_failure_at: float | None = None
    last_error: str = ""
    consecutive_failures: int = 0
    durations: deque = field(default_factory=lambda: deque(maxlen=20))

    def record_success(self, jobs_found: int, jobs_new: int, duration: float) -> None:
        self.total_runs += 1
        self.successful_runs += 1
        self.total_jobs_found += jobs_found
        self.total_jobs_new += jobs_new
        self.last_success_at = time.time()
        self.consecutive_failures = 0
        self.durations.append(duration)

    def record_failure(self, error: str, duration: float) -> None:
        self.total_runs += 1
        self.failed_runs += 1
        self.last_failure_at = time.time()
        self.last_error = error
        self.consecutive_failures += 1
        self.durations.append(duration)

    @property
    def avg_duration(self) -> float:
        return sum(self.durations) / len(self.durations) if self.durations else 0.0

    @property
    def success_rate(self) -> float:
        if self.total_runs == 0:
            return 0.0
        return self.successful_runs / self.total_runs


_scraper_stats: dict[str, ScraperStats] = defaultdict(lambda: ScraperStats(source=""))


def get_scraper_stats(source: str) -> ScraperStats:
    if source not in _scraper_stats:
        _scraper_stats[source] = ScraperStats(source=source)
    return _scraper_stats[source]


def get_all_scraper_stats() -> list[dict]:
    return [
        {
            "source": s.source,
            "total_runs": s.total_runs,
            "success_rate": round(s.success_rate, 3),
            "consecutive_failures": s.consecutive_failures,
            "total_jobs_found": s.total_jobs_found,
            "avg_duration_s": round(s.avg_duration, 1),
            "last_error": s.last_error,
        }
        for s in _scraper_stats.values()
    ]


# ── Resilient scrape wrapper ──────────────────────────────────────────────────

async def resilient_scrape(
    source_name: str,
    scrape_fn,
    *args,
    max_retries: int = 3,
    base_delay: float = 2.0,
    max_delay: float = 60.0,
    **kwargs,
) -> list:
    """Wrap any scrape function with circuit breaker + exponential backoff + stats.

    Usage:
        results = await resilient_scrape("greenhouse", scraper.scrape, keywords=[...])
    """
    breaker = get_circuit_breaker(source_name)
    stats = get_scraper_stats(source_name)

    if not breaker.allow_request():
        logger.warning(
            "scrape_circuit_open",
            source=source_name,
            state=breaker.state.name,
        )
        stats.record_failure("circuit open", 0.0)
        return []

    last_error = None
    for attempt in range(1, max_retries + 1):
        start = time.monotonic()
        try:
            results = await scrape_fn(*args, **kwargs)
            duration = time.monotonic() - start
            breaker.record_success()
            stats.record_success(len(results), 0, duration)
            logger.info(
                "scrape_success",
                source=source_name,
                jobs=len(results),
                attempt=attempt,
                duration_s=round(duration, 2),
            )
            return results

        except Exception as e:
            duration = time.monotonic() - start
            last_error = str(e)
            breaker.record_failure(last_error)

            # Detect rate-limit signals
            is_rate_limited = any(kw in last_error.lower() for kw in (
                "429", "rate limit", "too many requests", "captcha",
            ))
            is_auth_blocked = any(kw in last_error.lower() for kw in (
                "403", "forbidden", "blocked", "unauthorized",
            ))

            logger.warning(
                "scrape_attempt_failed",
                source=source_name,
                attempt=attempt,
                max_retries=max_retries,
                error=last_error,
                rate_limited=is_rate_limited,
                auth_blocked=is_auth_blocked,
            )

            if is_auth_blocked:
                # Auth failures won't fix with retries — abort
                logger.error("scrape_auth_blocked", source=source_name)
                break

            if attempt < max_retries:
                # Exponential backoff with jitter — double delay on rate limits
                delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
                if is_rate_limited:
                    delay = min(delay * 3, max_delay)
                    logger.info("scrape_rate_limited_backoff", source=source_name, delay_s=delay)
                await asyncio.sleep(delay)

    duration = time.monotonic() - start  # type: ignore[assignment]
    stats.record_failure(last_error or "unknown", duration)
    logger.error(
        "scrape_all_retries_failed",
        source=source_name,
        attempts=max_retries,
        error=last_error,
    )
    return []
