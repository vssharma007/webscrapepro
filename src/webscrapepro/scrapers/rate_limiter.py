"""Per-domain token bucket rate limiter enforcing politeness delays."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlparse


@dataclass
class _DomainBucket:
    tokens: float
    last_refill: float
    last_request: float


class DomainTokenBucketRateLimiter:
    """Thread-safe per-domain token bucket enforcing a minimum politeness delay."""

    def __init__(
        self,
        min_delay_seconds: float = 1.0,
        burst_capacity: float = 1.0,
        clock_fn: Callable[[], float] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        if min_delay_seconds < 1.0:
            raise ValueError("Politeness constraint requires min_delay_seconds >= 1.0.")
        if burst_capacity < 1.0:
            raise ValueError("burst_capacity must be >= 1.0.")
        self.min_delay_seconds = float(min_delay_seconds)
        self.burst_capacity = float(burst_capacity)
        self.refill_rate = 1.0 / self.min_delay_seconds
        self._clock = clock_fn or time.monotonic
        self._sleep = sleep_fn or time.sleep
        self._lock = threading.Lock()
        self._buckets: dict[str, _DomainBucket] = {}

    @staticmethod
    def extract_domain(url_or_domain: str) -> str:
        """Extract normalized domain/netloc from a URL or domain string."""
        if "://" in url_or_domain:
            parsed = urlparse(url_or_domain)
            return (parsed.netloc or parsed.path or "local").lower()
        return url_or_domain.lower()

    def acquire(self, url_or_domain: str, override_delay: float | None = None) -> float:
        """Wait if needed and consume one token for the target domain.

        Returns the number of seconds slept.
        """
        domain = self.extract_domain(url_or_domain)
        effective_delay = max(self.min_delay_seconds, override_delay or self.min_delay_seconds)
        slept = 0.0

        with self._lock:
            now = self._clock()
            bucket = self._buckets.get(domain)
            if bucket is None:
                bucket = _DomainBucket(
                    tokens=self.burst_capacity - 1.0,
                    last_refill=now,
                    last_request=now,
                )
                self._buckets[domain] = bucket
                return 0.0

            elapsed_refill = max(0.0, now - bucket.last_refill)
            bucket.tokens = min(
                self.burst_capacity,
                bucket.tokens + elapsed_refill * (1.0 / effective_delay),
            )
            bucket.last_refill = now

            elapsed_since_last = max(0.0, now - bucket.last_request)
            gap_wait = max(0.0, effective_delay - elapsed_since_last)
            token_wait = 0.0
            if bucket.tokens < 1.0:
                token_wait = (1.0 - bucket.tokens) * effective_delay

            wait_seconds = max(gap_wait, token_wait)
            if wait_seconds > 0.0:
                self._sleep(wait_seconds)
                slept = wait_seconds
                now = self._clock()
                elapsed_refill = max(0.0, now - bucket.last_refill)
                bucket.tokens = min(
                    self.burst_capacity,
                    bucket.tokens + elapsed_refill * (1.0 / effective_delay),
                )
                bucket.last_refill = now

            bucket.tokens = max(0.0, bucket.tokens - 1.0)
            bucket.last_request = self._clock()
            return slept
