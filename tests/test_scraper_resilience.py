"""Tests for scraper resilience: circuit breaker, rate limiter, retry logic."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from src.scrapers.resilience import (
    CircuitBreaker,
    CircuitState,
    ScraperStats,
    TokenBucket,
    get_circuit_breaker,
    resilient_scrape,
)


class TestCircuitBreaker:
    def _breaker(self, threshold=3, recovery=5.0) -> CircuitBreaker:
        return CircuitBreaker(source="test_source", failure_threshold=threshold, recovery_timeout=recovery)

    def test_starts_closed(self):
        cb = self._breaker()
        assert cb.state == CircuitState.CLOSED
        assert cb.allow_request() is True

    def test_opens_after_threshold_failures(self):
        cb = self._breaker(threshold=3)
        for _ in range(3):
            cb.record_failure("timeout")
        assert cb.state == CircuitState.OPEN
        assert cb.allow_request() is False

    def test_does_not_open_before_threshold(self):
        cb = self._breaker(threshold=5)
        for _ in range(4):
            cb.record_failure("timeout")
        assert cb.state == CircuitState.CLOSED

    def test_transitions_to_half_open_after_recovery(self):
        import time
        cb = self._breaker(threshold=1, recovery=0.01)
        cb.record_failure("error")
        assert cb.state == CircuitState.OPEN
        time.sleep(0.02)
        assert cb.state == CircuitState.HALF_OPEN
        assert cb.allow_request() is True

    def test_half_open_success_closes_circuit(self):
        import time
        cb = self._breaker(threshold=1, recovery=0.01)
        cb.record_failure("error")
        time.sleep(0.02)
        assert cb.state == CircuitState.HALF_OPEN
        cb.record_success()
        assert cb.state == CircuitState.CLOSED

    def test_half_open_failure_reopens(self):
        import time
        cb = self._breaker(threshold=1, recovery=0.01)
        cb.record_failure("error1")
        time.sleep(0.02)
        assert cb.state == CircuitState.HALF_OPEN
        cb.record_failure("error2")
        assert cb.state == CircuitState.OPEN

    def test_stats_tracks_counts(self):
        cb = self._breaker(threshold=10)
        cb.record_success()
        cb.record_success()
        cb.record_failure("err")
        stats = cb.stats()
        assert stats["total_failures"] == 1
        assert stats["total_successes"] == 2


@pytest.mark.asyncio
class TestTokenBucket:
    async def test_acquire_immediately_when_tokens_available(self):
        bucket = TokenBucket(rate=10.0, capacity=10.0)
        import time
        start = time.monotonic()
        await bucket.acquire(1.0)
        elapsed = time.monotonic() - start
        assert elapsed < 0.1  # Should be near-instant

    async def test_multiple_acquires_within_capacity(self):
        bucket = TokenBucket(rate=10.0, capacity=5.0)
        for _ in range(5):
            await bucket.acquire(1.0)  # Should not wait

    async def test_acquire_waits_when_empty(self):
        bucket = TokenBucket(rate=2.0, capacity=1.0)
        await bucket.acquire(1.0)  # Use the one token
        import time
        start = time.monotonic()
        await bucket.acquire(1.0)  # Should wait ~0.5s
        elapsed = time.monotonic() - start
        assert elapsed >= 0.4  # At rate=2.0, 1 token = 0.5s


@pytest.mark.asyncio
class TestResilientScrape:
    async def test_success_on_first_attempt(self):
        async def good_scraper():
            return [{"title": "ML Engineer"}]

        results = await resilient_scrape("test_src", good_scraper)
        assert len(results) == 1

    async def test_retries_on_failure_then_succeeds(self):
        call_count = 0

        async def flaky_scraper():
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise ConnectionError("network error")
            return [{"title": "ML Engineer"}]

        results = await resilient_scrape(
            "flaky_src", flaky_scraper, max_retries=3, base_delay=0.01
        )
        assert len(results) == 1
        assert call_count == 3

    async def test_returns_empty_after_all_retries_fail(self):
        async def always_fails():
            raise ConnectionError("always fails")

        results = await resilient_scrape(
            "always_fail_src", always_fails, max_retries=2, base_delay=0.01
        )
        assert results == []

    async def test_circuit_opens_after_repeated_failures(self):
        # Use a fresh breaker to avoid test pollution
        from src.scrapers.resilience import CircuitBreaker, _breakers
        source = "circuit_test_src_unique"
        _breakers[source] = CircuitBreaker(source=source, failure_threshold=2, recovery_timeout=300)

        async def always_fails():
            raise RuntimeError("fail")

        for _ in range(2):
            await resilient_scrape(source, always_fails, max_retries=1, base_delay=0.01)

        from src.scrapers.resilience import get_circuit_breaker
        cb = get_circuit_breaker(source)
        assert cb.state == CircuitState.OPEN

    async def test_open_circuit_skips_scrape(self):
        from src.scrapers.resilience import _breakers, CircuitBreaker
        source = "open_circuit_test"
        cb = CircuitBreaker(source=source, failure_threshold=1, recovery_timeout=300)
        cb.record_failure("pre-opened")
        _breakers[source] = cb

        called = False

        async def should_not_run():
            nonlocal called
            called = True
            return []

        results = await resilient_scrape(source, should_not_run)
        assert results == []
        assert called is False

    async def test_auth_blocked_aborts_immediately(self):
        call_count = 0

        async def auth_blocked():
            nonlocal call_count
            call_count += 1
            raise PermissionError("403 Forbidden auth blocked")

        results = await resilient_scrape(
            "auth_src", auth_blocked, max_retries=3, base_delay=0.01
        )
        assert results == []
        assert call_count == 1  # Should not retry on auth failures


class TestScraperStats:
    def test_success_rate_zero_when_no_runs(self):
        stats = ScraperStats(source="test")
        assert stats.success_rate == 0.0

    def test_success_rate_after_runs(self):
        stats = ScraperStats(source="test")
        stats.record_success(10, 5, 1.5)
        stats.record_success(8, 3, 2.0)
        stats.record_failure("error", 0.5)
        assert abs(stats.success_rate - 2 / 3) < 0.01

    def test_avg_duration(self):
        stats = ScraperStats(source="test")
        stats.record_success(0, 0, 2.0)
        stats.record_success(0, 0, 4.0)
        assert stats.avg_duration == 3.0

    def test_consecutive_failures_resets_on_success(self):
        stats = ScraperStats(source="test")
        stats.record_failure("e1", 0.1)
        stats.record_failure("e2", 0.1)
        assert stats.consecutive_failures == 2
        stats.record_success(0, 0, 0.1)
        assert stats.consecutive_failures == 0
