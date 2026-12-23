"""End-to-end scraping, SQLite persistence, and post-scrape alert orchestration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session, sessionmaker

from webscrapepro.alerts.emailer import DeliveryResult, EmailNotifier
from webscrapepro.alerts.engine import AlertEngine
from webscrapepro.config import Settings
from webscrapepro.db.models import Product, Site, utc_now
from webscrapepro.db.repository import PriceTrackerRepository
from webscrapepro.db.session import session_scope
from webscrapepro.logging_config import get_logger
from webscrapepro.scrapers.exceptions import ScraperError
from webscrapepro.scrapers.rate_limiter import DomainTokenBucketRateLimiter
from webscrapepro.scrapers.registry import create_adapter
from webscrapepro.scrapers.user_agents import UserAgentPool

logger = get_logger("services.tracker")


@dataclass
class ScrapeCycleResult:
    """Summary of a completed scrape cycle."""

    job_id: str
    attempted: int = 0
    succeeded: int = 0
    failed: int = 0
    inserted_records: int = 0
    deduplicated_records: int = 0
    errors: list[str] = field(default_factory=list)
    deliveries: list[DeliveryResult] = field(default_factory=list)


class TrackingService:
    """Coordinates site scrapers, ORM persistence, job logs, and alert evaluation."""

    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        rate_limiter: DomainTokenBucketRateLimiter | None = None,
        user_agent_pool: UserAgentPool | None = None,
        notifier: EmailNotifier | None = None,
        client_type: str = "requests",
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.rate_limiter = rate_limiter or DomainTokenBucketRateLimiter(
            min_delay_seconds=settings.min_delay_seconds
        )
        self.user_agent_pool = user_agent_pool or UserAgentPool()
        self.notifier = notifier or EmailNotifier(
            smtp_config=settings.smtp,
            preview_dir=settings.reports_dir,
        )
        self.client_type = client_type

    def scrape_site(
        self,
        site_name: str | None = None,
        product_id: int | None = None,
        job_id: str = "manual-scrape",
        deduplicate: bool = True,
        evaluate_alerts: bool = True,
        scraped_at: datetime | None = None,
    ) -> ScrapeCycleResult:
        """Scrape active products for a site, product_id, or all active sites."""
        result = ScrapeCycleResult(job_id=job_id)
        scraped_product_ids: list[int] = []

        with session_scope(self.session_factory) as session:
            repo = PriceTrackerRepository(session)
            site_obj: Site | None = repo.get_site_by_name(site_name) if site_name else None
            if site_name and site_obj is None:
                raise ValueError(f"Site {site_name!r} is not registered in the database.")

            job_log = repo.create_job_log(
                job_id=job_id,
                site_id=site_obj.id if site_obj else None,
                status="running",
            )

            if product_id is not None:
                prod = repo.get_product_by_id(product_id)
                products: list[Product] = [prod] if prod is not None else []
            else:
                products = repo.list_products(site_name=site_name, active_only=True)

            adapters_cache = {}
            touched_sites: set[int] = set()

            for product in products:
                result.attempted += 1
                adapter_key = (product.site.adapter_name, product.site_id)
                if adapter_key not in adapters_cache:
                    adapters_cache[adapter_key] = create_adapter(
                        adapter_name=product.site.adapter_name,
                        rate_limiter=self.rate_limiter,
                        user_agent_pool=self.user_agent_pool,
                        timeout=self.settings.request_timeout,
                        max_retries=self.settings.max_retries,
                        client_type=self.client_type,
                        min_delay_seconds=max(
                            self.settings.min_delay_seconds,
                            product.site.min_delay_seconds,
                        ),
                    )
                adapter = adapters_cache[adapter_key]

                try:
                    data = adapter.extract_product_data(product.url)
                    ts = scraped_at or utc_now()
                    _, inserted = repo.record_price(
                        product_id=product.id,
                        price=data.price,
                        currency=data.currency,
                        original_price=data.original_price,
                        in_stock=data.in_stock,
                        scraped_at=ts,
                        source_url=product.url,
                        deduplicate=deduplicate,
                    )
                    if inserted:
                        result.inserted_records += 1
                    else:
                        result.deduplicated_records += 1

                    if data.name and product.name != data.name:
                        product.name = data.name
                    if data.sku and not product.sku:
                        product.sku = data.sku
                    if data.category and not product.category:
                        product.category = data.category

                    result.succeeded += 1
                    scraped_product_ids.append(product.id)
                    touched_sites.add(product.site_id)
                except (ScraperError, Exception) as exc:  # noqa: BLE001
                    result.failed += 1
                    err_msg = f"Product {product.id} ({product.url}): {exc}"
                    result.errors.append(err_msg)
                    logger.error("Scrape failed: %s", err_msg)

            now_ts = scraped_at or utc_now()
            for sid in touched_sites:
                repo.mark_site_scraped(sid, scraped_at=now_ts)

            if result.attempted == 0 or result.failed == 0:
                status = "success"
            elif result.succeeded > 0:
                status = "partial"
            else:
                status = "failed"

            repo.finish_job_log(
                job_log_id=job_log.id,
                status=status,
                attempted=result.attempted,
                succeeded=result.succeeded,
                failed=result.failed,
                error_summary="\n".join(result.errors) if result.errors else None,
            )

            if evaluate_alerts and scraped_product_ids:
                engine = AlertEngine(repo=repo, notifier=self.notifier)
                result.deliveries = engine.evaluate_and_notify(product_ids=scraped_product_ids)

        return result
