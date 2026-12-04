"""Tests for per-domain token bucket rate limiter and rotating User-Agent pool."""

from __future__ import annotations

import pytest

from webscrapepro.scrapers.rate_limiter import DomainTokenBucketRateLimiter
from webscrapepro.scrapers.user_agents import UserAgentPool


def test_rate_limiter_rejects_below_one_second() -> None:
    with pytest.raises(ValueError):
        DomainTokenBucketRateLimiter(min_delay_seconds=0.5)


def test_rate_limiter_enforces_politeness_per_domain(fake_clock) -> None:
    limiter = DomainTokenBucketRateLimiter(
        min_delay_seconds=1.2,
        burst_capacity=1.0,
        clock_fn=fake_clock.clock,
        sleep_fn=fake_clock.sleep,
    )

    wait1 = limiter.acquire("https://techmart.example/p1")
    assert wait1 == 0.0

    # Immediate second request to same domain must wait >= 1.2s
    wait2 = limiter.acquire("https://techmart.example/p2")
    assert wait2 == pytest.approx(1.2, rel=1e-3)

    # Request to a different domain does not block on techmart's bucket
    wait3 = limiter.acquire("https://shopsphere.example/p1")
    assert wait3 == 0.0


def test_user_agent_pool_rotates() -> None:
    pool = UserAgentPool(["UA-One", "UA-Two", "UA-Three"])
    seen = [pool.next() for _ in range(4)]
    assert seen == ["UA-One", "UA-Two", "UA-Three", "UA-One"]
    headers = pool.build_headers({"X-Custom": "1"})
    assert headers["User-Agent"] == "UA-Two"
    assert headers["X-Custom"] == "1"
