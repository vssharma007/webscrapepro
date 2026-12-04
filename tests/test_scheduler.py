"""Tests for APScheduler site job registration and missed-job recovery."""

from __future__ import annotations

from datetime import timedelta

import responses

from webscrapepro.db.models import utc_now
from webscrapepro.db.repository import PriceTrackerRepository
from webscrapepro.db.session import session_scope
from webscrapepro.scheduler.runner import ScrapeScheduler
from webscrapepro.services.mock_catalog import MockProductSpec, render_techmart_html
from webscrapepro.services.tracker import TrackingService


@responses.activate
def test_scheduler_sync_and_missed_job_recovery(
    session_factory, test_settings, fast_rate_limiter
) -> None:
    spec = MockProductSpec("tm-1", "techmart", "Scheduled Keyboard", "SKU-K1", "Peripherals", 149.0, 179.0)
    url = "https://techmart.example/keyboard"
    responses.add(responses.GET, url, body=render_techmart_html(spec), status=200)

    with session_scope(session_factory) as session:
        repo = PriceTrackerRepository(session)
        site = repo.upsert_site(
            name="techmart",
            base_url="https://techmart.example",
            adapter_name="techmart",
            scrape_interval_minutes=30,
        )
        repo.add_product(site.id, "Scheduled Keyboard", url)
        # Mark last scraped 2 hours ago -> overdue for missed-job recovery
        repo.mark_site_scraped(site.id, scraped_at=utc_now() - timedelta(hours=2))

    service = TrackingService(
        settings=test_settings,
        session_factory=session_factory,
        rate_limiter=fast_rate_limiter,
    )
    scheduler = ScrapeScheduler(session_factory=session_factory, tracking_service=service)
    try:
        job_ids = scheduler.start(run_recovery=True)
        assert job_ids == ["scrape-site-techmart"]
        jobs = scheduler.list_jobs()
        assert len(jobs) == 1
        assert jobs[0]["id"] == "scrape-site-techmart"
    finally:
        scheduler.stop(wait=True)

    with session_scope(session_factory) as session:
        repo = PriceTrackerRepository(session)
        logs = repo.list_job_logs()
        assert any(log.job_id == "recovery-techmart" and log.status == "success" for log in logs)
