"""Tests for SQLAlchemy ORM models, repository CRUD, deduplication, and overdue site queries."""

from __future__ import annotations

from datetime import datetime, timedelta

from webscrapepro.db.repository import PriceTrackerRepository
from webscrapepro.db.session import session_scope


def test_site_and_product_crud(session_factory) -> None:
    with session_scope(session_factory) as session:
        repo = PriceTrackerRepository(session)
        site = repo.upsert_site(
            name="techmart",
            base_url="https://techmart.example",
            adapter_name="techmart",
            scrape_interval_minutes=45,
            min_delay_seconds=0.2,  # Clamped to >= 1.0
        )
        assert site.min_delay_seconds == 1.0
        assert site.scrape_interval_minutes == 45

        updated = repo.update_site_interval("techmart", 30)
        assert updated is not None and updated.scrape_interval_minutes == 30

        prod = repo.add_product(
            site_id=site.id,
            name="Test Headphones",
            url="https://techmart.example/p/1",
            sku="SKU-1",
            category="Audio",
        )
        assert prod.id is not None

        # Upsert by URL updates metadata without duplicating product
        prod2 = repo.add_product(
            site_id=site.id,
            name="Test Headphones v2",
            url="https://techmart.example/p/1",
        )
        assert prod2.id == prod.id
        assert prod2.name == "Test Headphones v2"
        assert len(repo.list_products(site_name="techmart")) == 1


def test_price_history_deduplication(session_factory) -> None:
    base_ts = datetime(2026, 12, 1, 10, 0, 0)
    with session_scope(session_factory) as session:
        repo = PriceTrackerRepository(session)
        site = repo.upsert_site("techmart", "https://techmart.example", "techmart")
        prod = repo.add_product(site.id, "SSD 2TB", "https://techmart.example/ssd")

        _, inserted1 = repo.record_price(prod.id, price=150.0, scraped_at=base_ts)
        # Exact timestamp duplicate -> skipped
        _, inserted2 = repo.record_price(prod.id, price=150.0, scraped_at=base_ts)
        # Same price within 60-minute dedup window -> skipped
        _, inserted3 = repo.record_price(
            prod.id, price=150.0, scraped_at=base_ts + timedelta(minutes=20)
        )
        # Different price within window -> inserted
        _, inserted4 = repo.record_price(
            prod.id, price=139.99, scraped_at=base_ts + timedelta(minutes=25)
        )
        # Same price outside dedup window -> inserted
        _, inserted5 = repo.record_price(
            prod.id, price=139.99, scraped_at=base_ts + timedelta(minutes=120)
        )

        assert inserted1 is True
        assert inserted2 is False
        assert inserted3 is False
        assert inserted4 is True
        assert inserted5 is True
        assert len(repo.get_price_history(prod.id)) == 3


def test_alert_crud_and_overdue_sites(session_factory) -> None:
    now = datetime(2026, 12, 4, 12, 0, 0)
    with session_scope(session_factory) as session:
        repo = PriceTrackerRepository(session)
        s1 = repo.upsert_site("techmart", "https://t.example", "techmart", scrape_interval_minutes=30)
        s2 = repo.upsert_site("shopsphere", "https://s.example", "shopsphere", scrape_interval_minutes=60)
        repo.mark_site_scraped(s1.id, scraped_at=now - timedelta(minutes=45))
        repo.mark_site_scraped(s2.id, scraped_at=now - timedelta(minutes=15))

        overdue = repo.get_overdue_sites(reference_time=now)
        assert [s.name for s in overdue] == ["techmart"]

        prod = repo.add_product(s1.id, "Monitor", "https://t.example/m")
        alert = repo.create_alert(prod.id, target_price=400.0, recipient_email="u@example.com")
        assert len(repo.list_alerts(active_only=True)) == 1

        repo.update_alert(alert.id, target_price=380.0, is_active=False)
        reloaded = repo.get_alert_by_id(alert.id)
        assert reloaded is not None
        assert reloaded.target_price == 380.0
        assert reloaded.is_active is False

        assert repo.delete_alert(alert.id) is True
        assert repo.get_alert_by_id(alert.id) is None
