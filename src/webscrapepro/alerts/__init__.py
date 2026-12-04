"""Alert evaluation engine and HTML SMTP email notification service."""

from webscrapepro.alerts.emailer import (
    DeliveryResult,
    EmailNotifier,
    render_daily_digest_html,
    render_price_drop_html,
)
from webscrapepro.alerts.engine import AlertEngine, TriggeredAlertEvent

__all__ = [
    "AlertEngine",
    "DeliveryResult",
    "EmailNotifier",
    "TriggeredAlertEvent",
    "render_daily_digest_html",
    "render_price_drop_html",
]
