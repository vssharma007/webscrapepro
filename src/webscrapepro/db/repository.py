"""SQLAlchemy ORM repository for Sites, Products, PriceHistory, Alerts, and JobLogs."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from typing import Sequence

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, joinedload

from webscrapepro.db.models import (
    AlertConfig,
    AlertNotificationLog,
    PriceHistory,
    Product,
    ScrapeJobLog,
    Site,
    utc_now,
)


class PriceTrackerRepository:
    """High-level ORM data-access facade using SQLAlchemy 2.0 queries."""

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Site operations
    # ------------------------------------------------------------------
    def upsert_site(
        self,
        name: str,
        base_url: str,
        adapter_name: str,
        scrape_interval_minutes: int = 60,
        min_delay_seconds: float = 1.0,
        is_active: bool = True,
    ) -> Site:
        stmt = select(Site).where(Site.name == name)
        site = self.session.scalar(stmt)
        if site is None:
            site = Site(
                name=name,
                base_url=base_url,
                adapter_name=adapter_name,
                scrape_interval_minutes=scrape_interval_minutes,
                min_delay_seconds=max(1.0, min_delay_seconds),
                is_active=is_active,
            )
            self.session.add(site)
        else:
            site.base_url = base_url
            site.adapter_name = adapter_name
            site.scrape_interval_minutes = scrape_interval_minutes
            site.min_delay_seconds = max(1.0, min_delay_seconds)
            site.is_active = is_active
        self.session.flush()
        return site

    def get_site_by_name(self, name: str) -> Site | None:
        stmt = select(Site).where(Site.name == name)
        return self.session.scalar(stmt)

    def get_site_by_id(self, site_id: int) -> Site | None:
        return self.session.get(Site, site_id)

    def list_sites(self, active_only: bool = False) -> list[Site]:
        stmt = select(Site).order_by(Site.name.asc())
        if active_only:
            stmt = stmt.where(Site.is_active.is_(True))
        return list(self.session.scalars(stmt).all())

    def update_site_interval(self, site_name: str, interval_minutes: int) -> Site | None:
        return self.update_site_schedule(site_name=site_name, interval_minutes=interval_minutes)

    def update_site_schedule(
        self,
        site_name: str,
        interval_minutes: int | None = None,
        min_delay_seconds: float | None = None,
        is_active: bool | None = None,
    ) -> Site | None:
        site = self.get_site_by_name(site_name)
        if site is None:
            return None
        if interval_minutes is not None:
            site.scrape_interval_minutes = max(1, int(interval_minutes))
        if min_delay_seconds is not None:
            site.min_delay_seconds = max(1.0, float(min_delay_seconds))
        if is_active is not None:
            site.is_active = is_active
        self.session.flush()
        return site

    def mark_site_scraped(self, site_id: int, scraped_at: datetime | None = None) -> None:
        site = self.get_site_by_id(site_id)
        if site is not None:
            site.last_scraped_at = scraped_at or utc_now()
            self.session.flush()

    def get_overdue_sites(self, reference_time: datetime | None = None) -> list[Site]:
        """Return active sites whose last_scraped_at exceeds their configured interval."""
        now = reference_time or utc_now()
        sites = self.list_sites(active_only=True)
        overdue: list[Site] = []
        for site in sites:
            if site.last_scraped_at is None:
                overdue.append(site)
            elif now - site.last_scraped_at >= timedelta(minutes=site.scrape_interval_minutes):
                overdue.append(site)
        return overdue

    # ------------------------------------------------------------------
    # Product operations
    # ------------------------------------------------------------------
    def add_product(
        self,
        site_id: int,
        name: str,
        url: str,
        sku: str | None = None,
        category: str | None = None,
        currency: str = "USD",
        is_active: bool = True,
    ) -> Product:
        existing = self.get_product_by_url(url)
        if existing is not None:
            existing.name = name
            existing.site_id = site_id
            if sku is not None:
                existing.sku = sku
            if category is not None:
                existing.category = category
            existing.currency = currency
            existing.is_active = is_active
            existing.updated_at = utc_now()
            self.session.flush()
            return existing

        product = Product(
            site_id=site_id,
            name=name,
            url=url,
            sku=sku,
            category=category,
            currency=currency,
            is_active=is_active,
        )
        self.session.add(product)
        self.session.flush()
        return product

    def get_product_by_id(self, product_id: int) -> Product | None:
        stmt = (
            select(Product)
            .options(joinedload(Product.site))
            .where(Product.id == product_id)
        )
        return self.session.scalar(stmt)

    def get_product_by_url(self, url: str) -> Product | None:
        stmt = select(Product).options(joinedload(Product.site)).where(Product.url == url)
        return self.session.scalar(stmt)

    def list_products(
        self,
        site_name: str | None = None,
        active_only: bool = False,
        category: str | None = None,
    ) -> list[Product]:
        stmt = select(Product).options(joinedload(Product.site)).order_by(Product.id.asc())
        if active_only:
            stmt = stmt.where(Product.is_active.is_(True))
        if category:
            stmt = stmt.where(Product.category == category)
        if site_name:
            stmt = stmt.join(Site).where(Site.name == site_name)
        return list(self.session.scalars(stmt).all())

    # ------------------------------------------------------------------
    # PriceHistory operations (with deduplication)
    # ------------------------------------------------------------------
    @staticmethod
    def compute_record_hash(
        product_id: int,
        price: float,
        currency: str,
        in_stock: bool,
        bucket_iso: str,
    ) -> str:
        payload = f"{product_id}|{price:.4f}|{currency}|{int(in_stock)}|{bucket_iso}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def get_latest_price(self, product_id: int) -> PriceHistory | None:
        stmt = (
            select(PriceHistory)
            .where(PriceHistory.product_id == product_id)
            .order_by(desc(PriceHistory.scraped_at), desc(PriceHistory.id))
            .limit(1)
        )
        return self.session.scalar(stmt)

    def record_price(
        self,
        product_id: int,
        price: float,
        currency: str = "USD",
        original_price: float | None = None,
        in_stock: bool = True,
        scraped_at: datetime | None = None,
        source_url: str | None = None,
        deduplicate: bool = True,
        dedup_window_minutes: int = 60,
    ) -> tuple[PriceHistory, bool]:
        """Insert a price observation unless deduplicated.

        Returns `(record, inserted)` where `inserted` is False if skipped as duplicate.
        """
        ts = (scraped_at or utc_now()).replace(microsecond=0)
        rounded_price = round(float(price), 2)
        rounded_original = round(float(original_price), 2) if original_price is not None else None
        bucket_iso = ts.strftime("%Y-%m-%dT%H:%M:%S")
        rec_hash = self.compute_record_hash(product_id, rounded_price, currency, in_stock, bucket_iso)

        if deduplicate:
            # 1. Exact timestamp match
            exact_stmt = select(PriceHistory).where(
                PriceHistory.product_id == product_id,
                PriceHistory.scraped_at == ts,
            )
            existing_exact = self.session.scalar(exact_stmt)
            if existing_exact is not None:
                return existing_exact, False

            # 2. Same hash or unchanged price within deduplication window
            latest = self.get_latest_price(product_id)
            if latest is not None:
                within_window = abs((ts - latest.scraped_at).total_seconds()) <= dedup_window_minutes * 60
                unchanged = (
                    round(latest.price, 2) == rounded_price
                    and latest.currency == currency
                    and latest.in_stock == in_stock
                )
                if within_window and unchanged:
                    return latest, False

        entry = PriceHistory(
            product_id=product_id,
            price=rounded_price,
            original_price=rounded_original,
            currency=currency,
            in_stock=in_stock,
            scraped_at=ts,
            source_url=source_url,
            record_hash=rec_hash,
        )
        self.session.add(entry)
        self.session.flush()
        return entry, True

    def get_price_history(
        self,
        product_id: int,
        days: int | None = None,
        reference_time: datetime | None = None,
    ) -> list[PriceHistory]:
        stmt = select(PriceHistory).where(PriceHistory.product_id == product_id)
        if days is not None:
            ref = reference_time or utc_now()
            cutoff = ref - timedelta(days=days)
            stmt = stmt.where(PriceHistory.scraped_at >= cutoff)
        stmt = stmt.order_by(PriceHistory.scraped_at.asc(), PriceHistory.id.asc())
        return list(self.session.scalars(stmt).all())

    def export_history_rows(
        self,
        product_id: int | None = None,
        site_name: str | None = None,
        days: int | None = None,
    ) -> list[dict]:
        """Return flat dictionaries suitable for CSV export or DataFrame creation."""
        stmt = (
            select(PriceHistory, Product, Site)
            .join(Product, PriceHistory.product_id == Product.id)
            .join(Site, Product.site_id == Site.id)
            .order_by(Product.id.asc(), PriceHistory.scraped_at.asc())
        )
        if product_id is not None:
            stmt = stmt.where(Product.id == product_id)
        if site_name is not None:
            stmt = stmt.where(Site.name == site_name)
        if days is not None:
            cutoff = utc_now() - timedelta(days=days)
            stmt = stmt.where(PriceHistory.scraped_at >= cutoff)

        rows: list[dict] = []
        for hist, prod, site in self.session.execute(stmt).all():
            rows.append(
                {
                    "product_id": prod.id,
                    "product_name": prod.name,
                    "sku": prod.sku or "",
                    "category": prod.category or "",
                    "site": site.name,
                    "url": prod.url,
                    "price": hist.price,
                    "original_price": hist.original_price,
                    "currency": hist.currency,
                    "in_stock": hist.in_stock,
                    "scraped_at": hist.scraped_at.isoformat(),
                }
            )
        return rows

    # ------------------------------------------------------------------
    # AlertConfig & NotificationLog operations
    # ------------------------------------------------------------------
    def create_alert(
        self,
        product_id: int,
        target_price: float,
        recipient_email: str,
        min_drop_percent: float | None = None,
        notify_on_all_time_low: bool = False,
        cooldown_hours: int = 24,
        is_active: bool = True,
    ) -> AlertConfig:
        alert = AlertConfig(
            product_id=product_id,
            target_price=round(float(target_price), 2),
            min_drop_percent=min_drop_percent,
            recipient_email=recipient_email,
            notify_on_all_time_low=notify_on_all_time_low,
            cooldown_hours=max(0, cooldown_hours),
            is_active=is_active,
        )
        self.session.add(alert)
        self.session.flush()
        return alert

    def get_alert_by_id(self, alert_id: int) -> AlertConfig | None:
        stmt = (
            select(AlertConfig)
            .options(joinedload(AlertConfig.product).joinedload(Product.site))
            .where(AlertConfig.id == alert_id)
        )
        return self.session.scalar(stmt)

    def list_alerts(
        self,
        product_id: int | None = None,
        active_only: bool = False,
    ) -> list[AlertConfig]:
        stmt = (
            select(AlertConfig)
            .options(joinedload(AlertConfig.product).joinedload(Product.site))
            .order_by(AlertConfig.id.asc())
        )
        if product_id is not None:
            stmt = stmt.where(AlertConfig.product_id == product_id)
        if active_only:
            stmt = stmt.where(AlertConfig.is_active.is_(True))
        return list(self.session.scalars(stmt).all())

    def update_alert(
        self,
        alert_id: int,
        target_price: float | None = None,
        min_drop_percent: float | None = None,
        recipient_email: str | None = None,
        is_active: bool | None = None,
        cooldown_hours: int | None = None,
        notify_on_all_time_low: bool | None = None,
    ) -> AlertConfig | None:
        alert = self.get_alert_by_id(alert_id)
        if alert is None:
            return None
        if target_price is not None:
            alert.target_price = round(float(target_price), 2)
        if min_drop_percent is not None:
            alert.min_drop_percent = min_drop_percent
        if recipient_email is not None:
            alert.recipient_email = recipient_email
        if is_active is not None:
            alert.is_active = is_active
        if cooldown_hours is not None:
            alert.cooldown_hours = max(0, cooldown_hours)
        if notify_on_all_time_low is not None:
            alert.notify_on_all_time_low = notify_on_all_time_low
        self.session.flush()
        return alert

    def delete_alert(self, alert_id: int) -> bool:
        alert = self.session.get(AlertConfig, alert_id)
        if alert is None:
            return False
        self.session.delete(alert)
        self.session.flush()
        return True

    def mark_alert_triggered(
        self,
        alert_id: int,
        triggered_at: datetime | None = None,
    ) -> None:
        alert = self.session.get(AlertConfig, alert_id)
        if alert is not None:
            alert.last_triggered_at = triggered_at or utc_now()
            self.session.flush()

    def log_notification(
        self,
        product_id: int,
        triggered_price: float,
        threshold_price: float,
        recipient_email: str,
        subject: str,
        status: str = "sent",
        mode: str = "instant",
        alert_config_id: int | None = None,
    ) -> AlertNotificationLog:
        entry = AlertNotificationLog(
            alert_config_id=alert_config_id,
            product_id=product_id,
            triggered_price=round(float(triggered_price), 2),
            threshold_price=round(float(threshold_price), 2),
            recipient_email=recipient_email,
            mode=mode,
            status=status,
            subject=subject,
        )
        self.session.add(entry)
        self.session.flush()
        return entry

    def list_notifications(self, limit: int = 50) -> list[AlertNotificationLog]:
        stmt = (
            select(AlertNotificationLog)
            .order_by(desc(AlertNotificationLog.sent_at), desc(AlertNotificationLog.id))
            .limit(limit)
        )
        return list(self.session.scalars(stmt).all())

    # ------------------------------------------------------------------
    # ScrapeJobLog operations
    # ------------------------------------------------------------------
    def create_job_log(self, job_id: str, site_id: int | None = None, status: str = "running") -> ScrapeJobLog:
        log = ScrapeJobLog(job_id=job_id, site_id=site_id, status=status, started_at=utc_now())
        self.session.add(log)
        self.session.flush()
        return log

    def finish_job_log(
        self,
        job_log_id: int,
        status: str,
        attempted: int,
        succeeded: int,
        failed: int,
        error_summary: str | None = None,
    ) -> ScrapeJobLog | None:
        log = self.session.get(ScrapeJobLog, job_log_id)
        if log is None:
            return None
        log.status = status
        log.products_attempted = attempted
        log.products_succeeded = succeeded
        log.products_failed = failed
        log.error_summary = error_summary
        log.finished_at = utc_now()
        self.session.flush()
        return log

    def list_job_logs(self, limit: int = 50) -> Sequence[ScrapeJobLog]:
        stmt = (
            select(ScrapeJobLog)
            .options(joinedload(ScrapeJobLog.site))
            .order_by(desc(ScrapeJobLog.started_at), desc(ScrapeJobLog.id))
            .limit(limit)
        )
        return list(self.session.scalars(stmt).all())
