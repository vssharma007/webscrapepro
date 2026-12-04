"""Alert threshold evaluation engine supporting instant price drops and daily digests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from webscrapepro.alerts.emailer import (
    AlertEmailItem,
    DeliveryResult,
    EmailNotifier,
    render_daily_digest_html,
    render_price_drop_html,
)
from webscrapepro.analysis.metrics import ProductTrendSummary, analyze_price_series
from webscrapepro.db.models import AlertConfig, utc_now
from webscrapepro.db.repository import PriceTrackerRepository
from webscrapepro.logging_config import get_logger

logger = get_logger("alerts.engine")


@dataclass(frozen=True)
class TriggeredAlertEvent:
    """Represents a matched AlertConfig condition ready for notification."""

    alert_id: int
    product_id: int
    product_name: str
    site_name: str
    url: str
    currency: str
    current_price: float
    target_price: float
    recipient_email: str
    reason: str
    ma_7d: float | None
    all_time_low: float | None
    is_all_time_low: bool

    def to_email_item(self) -> AlertEmailItem:
        return AlertEmailItem(
            product_name=self.product_name,
            site_name=self.site_name,
            url=self.url,
            currency=self.currency,
            current_price=self.current_price,
            target_price=self.target_price,
            ma_7d=self.ma_7d,
            all_time_low=self.all_time_low,
            is_all_time_low=self.is_all_time_low,
            reason=self.reason,
        )


class AlertEngine:
    """Evaluates active AlertConfigs against latest product prices and delivers alerts."""

    def __init__(self, repo: PriceTrackerRepository, notifier: EmailNotifier) -> None:
        self.repo = repo
        self.notifier = notifier

    @staticmethod
    def _is_in_cooldown(alert: AlertConfig, now: datetime) -> bool:
        if alert.last_triggered_at is None or alert.cooldown_hours <= 0:
            return False
        return (now - alert.last_triggered_at) < timedelta(hours=alert.cooldown_hours)

    def evaluate_product_alerts(
        self,
        product_id: int,
        now: datetime | None = None,
        respect_cooldown: bool = True,
    ) -> list[TriggeredAlertEvent]:
        """Evaluate all active alerts for a single product against its latest price."""
        ref_now = now or utc_now()
        product = self.repo.get_product_by_id(product_id)
        if product is None or not product.is_active:
            return []

        history = self.repo.get_price_history(product_id)
        if not history:
            return []

        summary = analyze_price_series(
            product_id=product.id,
            product_name=product.name,
            site_name=product.site.name if product.site else "unknown",
            currency=product.currency,
            history=history,
        )
        if summary.current_price is None:
            return []

        current = summary.current_price
        alerts = self.repo.list_alerts(product_id=product_id, active_only=True)
        triggered: list[TriggeredAlertEvent] = []

        for alert in alerts:
            if respect_cooldown and self._is_in_cooldown(alert, ref_now):
                continue

            reasons: list[str] = []
            if current <= alert.target_price:
                reasons.append(f"Price <= target ({product.currency} {alert.target_price:.2f})")

            if (
                alert.min_drop_percent is not None
                and summary.previous_price is not None
                and summary.previous_price > 0
            ):
                drop_pct = ((summary.previous_price - current) / summary.previous_price) * 100.0
                if drop_pct >= alert.min_drop_percent:
                    reasons.append(f"Dropped {drop_pct:.1f}% (>= {alert.min_drop_percent:.1f}%)")

            if alert.notify_on_all_time_low and summary.is_at_all_time_low and len(history) >= 2:
                reasons.append("New All-Time Low")

            if reasons:
                triggered.append(
                    TriggeredAlertEvent(
                        alert_id=alert.id,
                        product_id=product.id,
                        product_name=product.name,
                        site_name=summary.site_name,
                        url=product.url,
                        currency=product.currency,
                        current_price=current,
                        target_price=alert.target_price,
                        recipient_email=alert.recipient_email,
                        reason="; ".join(reasons),
                        ma_7d=summary.ma_7d,
                        all_time_low=summary.all_time_low,
                        is_all_time_low=summary.is_at_all_time_low,
                    )
                )

        return triggered

    def evaluate_and_notify(
        self,
        product_ids: list[int] | None = None,
        now: datetime | None = None,
        respect_cooldown: bool = True,
    ) -> list[DeliveryResult]:
        """Evaluate alerts for specified products (or all active) and send grouped HTML emails."""
        ref_now = now or utc_now()
        if product_ids is None:
            targets = [p.id for p in self.repo.list_products(active_only=True)]
        else:
            targets = product_ids

        all_events: list[TriggeredAlertEvent] = []
        for pid in targets:
            all_events.extend(
                self.evaluate_product_alerts(pid, now=ref_now, respect_cooldown=respect_cooldown)
            )

        if not all_events:
            return []

        by_recipient: dict[str, list[TriggeredAlertEvent]] = {}
        for event in all_events:
            by_recipient.setdefault(event.recipient_email, []).append(event)

        results: list[DeliveryResult] = []
        for recipient, events in by_recipient.items():
            html_body = render_price_drop_html([e.to_email_item() for e in events])
            subject = (
                f"[WebScrapePro] Price Drop Alert: {events[0].product_name}"
                if len(events) == 1
                else f"[WebScrapePro] {len(events)} Price Drop Alerts Triggered"
            )
            delivery = self.notifier.send_html_email(
                recipient=recipient,
                subject=subject,
                html_body=html_body,
                preview_filename="latest_price_alert.html",
            )
            results.append(delivery)

            for ev in events:
                if delivery.status in {"sent", "dry_run"}:
                    self.repo.mark_alert_triggered(ev.alert_id, triggered_at=ref_now)
                self.repo.log_notification(
                    alert_config_id=ev.alert_id,
                    product_id=ev.product_id,
                    triggered_price=ev.current_price,
                    threshold_price=ev.target_price,
                    recipient_email=recipient,
                    subject=subject,
                    status=delivery.status,
                    mode="instant",
                )

        return results

    def send_daily_digest(self, recipient: str) -> DeliveryResult:
        """Generate and send a daily digest report across all active products."""
        products = self.repo.list_products(active_only=True)
        summaries: list[ProductTrendSummary] = []
        triggered_events: list[TriggeredAlertEvent] = []

        for prod in products:
            history = self.repo.get_price_history(prod.id)
            summaries.append(
                analyze_price_series(
                    product_id=prod.id,
                    product_name=prod.name,
                    site_name=prod.site.name if prod.site else "unknown",
                    currency=prod.currency,
                    history=history,
                )
            )
            triggered_events.extend(
                self.evaluate_product_alerts(prod.id, respect_cooldown=False)
            )

        html_body = render_daily_digest_html(
            summaries=summaries,
            triggered_items=[e.to_email_item() for e in triggered_events],
        )
        subject = f"[WebScrapePro] Daily Price Digest — {len(summaries)} Products Tracked"
        delivery = self.notifier.send_html_email(
            recipient=recipient,
            subject=subject,
            html_body=html_body,
            preview_filename="latest_daily_digest.html",
        )
        if products:
            self.repo.log_notification(
                alert_config_id=None,
                product_id=products[0].id,
                triggered_price=summaries[0].current_price or 0.0,
                threshold_price=0.0,
                recipient_email=recipient,
                subject=subject,
                status=delivery.status,
                mode="digest",
            )
        return delivery
