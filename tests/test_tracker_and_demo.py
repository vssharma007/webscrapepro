"""Integration tests for TrackingService, failure isolation, and 24-product demo seed."""

from __future__ import annotations

import responses

from webscrapepro.db.repository import PriceTrackerRepository
from webscrapepro.db.session import session_scope
from webscrapepro.services.demo import seed_demo_workspace
from webscrapepro.services.mock_catalog import MockProductSpec, render_techmart_html
from webscrapepro.services.tracker import TrackingService


@responses.activate
def test_tracking_service_isolates_failures_and_triggers_alerts(
    session_factory, test_settings, fast_rate_limiter
) -> None:
    ok_spec = MockProductSpec("tm-ok", "techmart", "Valid SSD", "SKU-OK", "Storage", 120.0, 180.0)
    ok_url = "https://techmart.example/ok"
    bad_url = "https://techmart.example/missing"
    responses.add(responses.GET, ok_url, body=render_techmart_html(ok_spec), status=200)
    responses.add(responses.GET, bad_url, status=404)

    with session_scope(session_factory) as session:
        repo = PriceTrackerRepository(session)
        site = repo.upsert_site("techmart", "https://techmart.example", "techmart")
        p_ok = repo.add_product(site.id, "Valid SSD", ok_url)
        repo.add_product(site.id, "Missing Item", bad_url)
        repo.create_alert(p_ok.id, target_price=130.0, recipient_email="user@example.com")

    service = TrackingService(
        settings=test_settings,
        session_factory=session_factory,
        rate_limiter=fast_rate_limiter,
    )
    res = service.scrape_site(site_name="techmart")

    assert res.attempted == 2
    assert res.succeeded == 1
    assert res.failed == 1
    assert res.inserted_records == 1
    assert len(res.deliveries) == 1

    with session_scope(session_factory) as session:
        repo = PriceTrackerRepository(session)
        logs = repo.list_job_logs()
        assert logs[0].status == "partial"


def test_seed_demo_workspace_and_scrape_all_24_mock_files(
    session_factory, test_settings, fast_rate_limiter
) -> None:
    summary = seed_demo_workspace(
        session_factory=session_factory,
        mock_sites_dir=test_settings.mock_sites_dir,
        history_days=14,
    )
    assert summary.sites_count == 3
    assert summary.products_count == 24
    assert summary.mock_files_written == 24

    # Scraping all 24 file:// mock HTML pages immediately after seed should deduplicate unchanged prices
    service = TrackingService(
        settings=test_settings,
        session_factory=session_factory,
        rate_limiter=fast_rate_limiter,
    )
    res = service.scrape_site(evaluate_alerts=True)
    assert res.attempted == 24
    assert res.succeeded == 24
    assert res.failed == 0
    assert res.deduplicated_records == 24
