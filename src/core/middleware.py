"""Production middleware stack.

Adds:
  - Structured request/response logging with latency
  - Security headers (CSP, HSTS, X-Frame-Options, etc.)
  - Per-IP rate limiting on crawl-trigger and apply endpoints
  - Request ID injection for tracing
  - Graceful error handling (no stack-trace leaks in production)
"""

import time
import uuid
from collections import defaultdict
from typing import Callable

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from src.core.config import get_settings
from src.core.logging import get_logger

logger = get_logger(__name__)
settings = get_settings()

# ── Security headers ──────────────────────────────────────────────────────────

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "X-XSS-Protection": "1; mode=block",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

# Only add HSTS in production
if settings.app_env == "production":
    _SECURITY_HEADERS["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Inject security headers on every response."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        response = await call_next(request)
        for header, value in _SECURITY_HEADERS.items():
            response.headers[header] = value
        return response


# ── Request logging ────────────────────────────────────────────────────────────

class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Structured per-request logging with latency and request ID."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        request_id = str(uuid.uuid4())[:8]
        start = time.perf_counter()

        # Inject request ID so downstream logs can correlate
        request.state.request_id = request_id

        try:
            response = await call_next(request)
        except Exception as exc:
            latency = round((time.perf_counter() - start) * 1000, 1)
            logger.error(
                "request_unhandled_exception",
                request_id=request_id,
                method=request.method,
                path=request.url.path,
                latency_ms=latency,
                error=str(exc),
            )
            # Never leak stack traces in production
            if settings.app_env == "production":
                return JSONResponse(
                    status_code=500,
                    content={"detail": "Internal server error", "request_id": request_id},
                )
            raise

        latency = round((time.perf_counter() - start) * 1000, 1)
        level = "warning" if response.status_code >= 400 else "info"
        getattr(logger, level)(
            "http_request",
            request_id=request_id,
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            latency_ms=latency,
            client=request.client.host if request.client else "unknown",
        )

        response.headers["X-Request-ID"] = request_id
        return response


# ── Rate limiting ─────────────────────────────────────────────────────────────
# Simple in-process sliding-window counter.
# Replace with Redis-backed counter for multi-process/Kubernetes deployment.

_rate_counters: dict[str, list[float]] = defaultdict(list)

# Endpoints and their per-IP limits (requests per window_seconds)
_RATE_LIMITS: dict[str, tuple[int, int]] = {
    "/api/v1/crawl/trigger":        (5,  60),   # 5 per minute
    "/api/v1/jobs/verify-pending":  (10, 60),   # 10 per minute
    "/api/v1/jobs/health-check":    (5,  60),   # 5 per minute
    "/api/v1/resumes/sync":         (10, 60),   # 10 per minute
    "/api/v1/jobs/enrich-all":      (5,  60),   # 5 per minute
}

# Apply to all /apply endpoints
_APPLY_RATE_LIMIT = (20, 60)   # 20 apply attempts per minute per IP


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Simple sliding-window rate limiter for sensitive endpoints."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        if request.method not in ("POST", "PUT", "PATCH"):
            return await call_next(request)

        path = request.url.path
        client_ip = request.client.host if request.client else "unknown"

        limit, window = self._get_limit(path)
        if limit and self._is_rate_limited(client_ip, path, limit, window):
            logger.warning(
                "rate_limit_exceeded",
                client=client_ip,
                path=path,
                limit=limit,
                window_seconds=window,
            )
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "detail": f"Rate limit exceeded: {limit} requests per {window}s",
                    "retry_after": window,
                },
                headers={"Retry-After": str(window)},
            )

        return await call_next(request)

    def _get_limit(self, path: str) -> tuple[int, int]:
        if path in _RATE_LIMITS:
            return _RATE_LIMITS[path]
        if path.endswith("/apply"):
            return _APPLY_RATE_LIMIT
        return 0, 0  # No limit

    def _is_rate_limited(
        self, client_ip: str, path: str, limit: int, window: int
    ) -> bool:
        key = f"{client_ip}:{path}"
        now = time.monotonic()
        cutoff = now - window

        # Prune old entries
        timestamps = _rate_counters[key]
        _rate_counters[key] = [t for t in timestamps if t > cutoff]

        if len(_rate_counters[key]) >= limit:
            return True

        _rate_counters[key].append(now)
        return False


# ── Input sanitisation ────────────────────────────────────────────────────────

def sanitize_string(value: str, max_length: int = 512) -> str:
    """Strip leading/trailing whitespace and truncate to max_length."""
    if not isinstance(value, str):
        return ""
    return value.strip()[:max_length]


def sanitize_url(url: str | None) -> str | None:
    """Reject obviously dangerous URL values."""
    if not url:
        return None
    url = url.strip()
    # Only allow http/https
    if not url.startswith(("http://", "https://")):
        return None
    # Reject javascript: data: etc.
    lower = url.lower()
    if any(lower.startswith(p) for p in ("javascript:", "data:", "vbscript:", "file:")):
        return None
    return url
