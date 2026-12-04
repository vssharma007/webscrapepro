"""Demo workspace seeder creating 3 site schemas, 24 mock products, and 35-day history."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from webscrapepro.db.models import utc_now
from webscrapepro.db.repository import PriceTrackerRepository
from webscrapepro.db.session import session_scope
from webscrapepro.services.mock_catalog import MOCK_CATALOG, generate_mock_html_files


@dataclass(frozen=True)
class DemoSeedSummary:
    """Summary returned after seeding the demo database and mock HTML sites."""

    sites_count: int
    products_count: int
    price_records_inserted: int
    alerts_count: int
    mock_files_written: int


def seed_demo_workspace(
    session_factory: sessionmaker[Session],
    mock_sites_dir: Path,
    default_recipient: str = "demo-alerts@webscrapepro.local",
    history_days: int = 35,
) -> DemoSeedSummary:
    """Generate mock HTML pages and populate 24 products with 35 days of realistic price history."""
    written_files = generate_mock_html_files(mock_sites_dir)
    now = utc_now().replace(microsecond=0)

    site_configs = {
        "techmart": ("TechMart Mock Store", 60, 1.0),
        "shopsphere": ("ShopSphere Mock Store", 90, 1.0),
        "gadgetbazaar": ("GadgetBazaar Mock Store", 120, 1.0),
    }

    records_inserted = 0
    products_count = 0
    alerts_count = 0

    with session_scope(session_factory) as session:
        repo = PriceTrackerRepository(session)
        sites_by_name = {}

        for site_name, (_desc, interval_min, min_delay) in site_configs.items():
            site_dir_uri = (mock_sites_dir / site_name).resolve().as_uri()
            sites_by_name[site_name] = repo.upsert_site(
                name=site_name,
                base_url=site_dir_uri,
                adapter_name=site_name,
                scrape_interval_minutes=interval_min,
                min_delay_seconds=min_delay,
            )

        for idx, spec in enumerate(MOCK_CATALOG):
            html_path = (mock_sites_dir / spec.site / f"{spec.slug}.html").resolve()
            product_url = html_path.as_uri()
            site = sites_by_name[spec.site]
            product = repo.add_product(
                site_id=site.id,
                name=spec.name,
                sku=spec.sku,
                category=spec.category,
                url=product_url,
                currency=spec.currency,
            )
            products_count += 1

            # Create deterministic 35-day price curve ending at current_price
            existing_history = repo.get_price_history(product.id)
            if not existing_history:
                for day_offset in range(history_days, 0, -1):
                    ts = now - timedelta(days=day_offset)
                    wave = math.sin((day_offset + idx) * 0.45) * 0.06
                    drift = (day_offset / history_days) * 0.11
                    if day_offset == 1 and idx % 4 == 0:
                        # Recent price drop before hitting current ATL/discount
                        simulated = spec.original_price * 0.96
                    else:
                        simulated = spec.current_price * (1.0 + drift + wave)
                    simulated = round(max(spec.current_price * 0.94, min(spec.original_price * 1.05, simulated)), 2)
                    _, inserted = repo.record_price(
                        product_id=product.id,
                        price=simulated,
                        original_price=spec.original_price,
                        currency=spec.currency,
                        in_stock=True if day_offset > 1 else spec.in_stock,
                        scraped_at=ts,
                        source_url=product_url,
                        deduplicate=False,
                    )
                    if inserted:
                        records_inserted += 1

                # Latest observation matching the mock HTML page
                _, inserted = repo.record_price(
                    product_id=product.id,
                    price=spec.current_price,
                    original_price=spec.original_price,
                    currency=spec.currency,
                    in_stock=spec.in_stock,
                    scraped_at=now,
                    source_url=product_url,
                    deduplicate=False,
                )
                if inserted:
                    records_inserted += 1

            # Configure alert thresholds on every 3rd product (some triggered, some watching)
            if idx % 3 == 0 and not repo.list_alerts(product_id=product.id):
                # Triggerable threshold on even-indexed alert items; aspirational on odd ones
                threshold = (
                    round(spec.current_price * 1.05, 2)
                    if idx % 2 == 0
                    else round(spec.current_price * 0.90, 2)
                )
                repo.create_alert(
                    product_id=product.id,
                    target_price=threshold,
                    min_drop_percent=5.0,
                    recipient_email=default_recipient,
                    notify_on_all_time_low=(idx % 2 == 0),
                    cooldown_hours=24,
                )
                alerts_count += 1

        for site in sites_by_name.values():
            repo.mark_site_scraped(site.id, scraped_at=now)

    return DemoSeedSummary(
        sites_count=len(site_configs),
        products_count=products_count,
        price_records_inserted=records_inserted,
        alerts_count=alerts_count,
        mock_files_written=len(written_files),
    )
