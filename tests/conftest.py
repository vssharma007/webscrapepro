"""Shared pytest fixtures for WebScrapePro."""

from __future__ import annotations

from pathlib import Path

import pytest

from webscrapepro.config import SMTPConfig, Settings
from webscrapepro.db.session import create_session_factory, init_db
from webscrapepro.scrapers.rate_limiter import DomainTokenBucketRateLimiter


@pytest.fixture()
def tmp_db_url(tmp_path: Path) -> str:
    return f"sqlite:///{(tmp_path / 'test_webscrapepro.db').as_posix()}"


@pytest.fixture()
def session_factory(tmp_db_url: str):
    engine = init_db(tmp_db_url)
    sf = create_session_factory(engine)
    yield sf
    engine.dispose()


@pytest.fixture()
def test_settings(tmp_path: Path, tmp_db_url: str) -> Settings:
    return Settings(
        db_url=tmp_db_url,
        min_delay_seconds=1.0,
        request_timeout=5.0,
        max_retries=3,
        log_level="DEBUG",
        mock_sites_dir=tmp_path / "mock_sites",
        reports_dir=tmp_path / "reports",
        smtp=SMTPConfig(
            host="smtp.example.com",
            port=587,
            use_tls=True,
            user="bot@example.com",
            password="app-password",
            sender="bot@example.com",
            default_recipient="alerts@example.com",
            dry_run=True,
        ),
    )


class FakeClock:
    """Deterministic monotonic clock + sleep pair for fast rate-limiter tests."""

    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture()
def fake_clock() -> FakeClock:
    return FakeClock()


@pytest.fixture()
def fast_rate_limiter(fake_clock: FakeClock) -> DomainTokenBucketRateLimiter:
    return DomainTokenBucketRateLimiter(
        min_delay_seconds=1.0,
        burst_capacity=1.0,
        clock_fn=fake_clock.clock,
        sleep_fn=fake_clock.sleep,
    )
