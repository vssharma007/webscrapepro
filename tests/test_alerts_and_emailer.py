"""Tests for AlertEngine threshold evaluation, cooldowns, and SMTP EmailNotifier."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from webscrapepro.alerts.emailer import EmailNotifier
from webscrapepro.alerts.engine import AlertEngine
from webscrapepro.config import SMTPConfig
from webscrapepro.db.repository import PriceTrackerRepository
from webscrapepro.db.session import session_scope


class FakeSMTP:
    """In-memory SMTP stub capturing TLS, login, and sent MIME messages."""

    sent_messages: list[dict] = []

    def __init__(self, host: str, port: int, timeout: int = 15) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.tls_started = False
        self.logged_in_user: str | None = None

    def __enter__(self) -> FakeSMTP:
        return self

    def __exit__(self, *_args) -> None:
        return None

    def ehlo(self) -> None:
        return None

    def starttls(self) -> None:
        self.tls_started = True

    def login(self, user: str, password: str) -> None:
        self.logged_in_user = user

    def send_message(self, msg) -> None:
        FakeSMTP.sent_messages.append(
            {
                "subject": msg["Subject"],
                "to": msg["To"],
                "from": msg["From"],
                "tls": self.tls_started,
                "user": self.logged_in_user,
                "payload": msg.as_string(),
            }
        )


def test_alert_evaluation_triggers_and_respects_cooldown(session_factory, test_settings, tmp_path: Path) -> None:
    now = datetime(2026, 12, 4, 12, 0, 0)
    with session_scope(session_factory) as session:
        repo = PriceTrackerRepository(session)
        site = repo.upsert_site("techmart", "https://t.example", "techmart")
        prod = repo.add_product(site.id, "4K Monitor", "https://t.example/mon")
        repo.record_price(prod.id, price=500.0, scraped_at=now - timedelta(days=2))
        repo.record_price(prod.id, price=399.0, scraped_at=now)
        repo.create_alert(
            product_id=prod.id,
            target_price=420.0,
            min_drop_percent=10.0,
            recipient_email="buyer@example.com",
            notify_on_all_time_low=True,
            cooldown_hours=24,
        )

        notifier = EmailNotifier(test_settings.smtp, preview_dir=tmp_path)
        engine = AlertEngine(repo=repo, notifier=notifier)

        deliveries = engine.evaluate_and_notify(now=now)
        assert len(deliveries) == 1
        assert deliveries[0].status == "dry_run"
        assert "4K Monitor" in deliveries[0].html_body
        assert (tmp_path / "latest_price_alert.html").exists()

        # Re-evaluating within cooldown should suppress duplicate alert
        deliveries_again = engine.evaluate_and_notify(now=now + timedelta(hours=2))
        assert deliveries_again == []

        # Daily digest should still render and log
        digest = engine.send_daily_digest(recipient="buyer@example.com")
        assert digest.status == "dry_run"
        assert "Daily Price Digest" in digest.html_body


def test_live_smtp_delivery_via_fake_server(session_factory, tmp_path: Path) -> None:
    FakeSMTP.sent_messages.clear()
    live_cfg = SMTPConfig(
        host="smtp.gmail.com",
        port=587,
        use_tls=True,
        user="sender@gmail.com",
        password="secret-app-password",
        sender="sender@gmail.com",
        default_recipient="dest@example.com",
        dry_run=False,
    )
    notifier = EmailNotifier(live_cfg, smtp_factory=FakeSMTP, preview_dir=tmp_path)
    result = notifier.send_html_email(
        recipient="dest@example.com",
        subject="Test Price Drop",
        html_body="<h1>Price Dropped!</h1>",
    )

    assert result.status == "sent"
    assert len(FakeSMTP.sent_messages) == 1
    assert FakeSMTP.sent_messages[0]["tls"] is True
    assert FakeSMTP.sent_messages[0]["user"] == "sender@gmail.com"
    assert FakeSMTP.sent_messages[0]["subject"] == "Test Price Drop"
