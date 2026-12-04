"""SMTP email notification service with HTML-formatted price drop & daily digest reports."""

from __future__ import annotations

import html
import smtplib
from dataclasses import dataclass
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Callable, Sequence

from webscrapepro.analysis.metrics import ProductTrendSummary
from webscrapepro.config import SMTPConfig
from webscrapepro.logging_config import get_logger

logger = get_logger("alerts.emailer")


@dataclass(frozen=True)
class AlertEmailItem:
    """Data payload for a single price drop row in an HTML alert email."""

    product_name: str
    site_name: str
    url: str
    currency: str
    current_price: float
    target_price: float
    ma_7d: float | None
    all_time_low: float | None
    is_all_time_low: bool
    reason: str


@dataclass(frozen=True)
class DeliveryResult:
    """Outcome of sending or dry-running an email notification."""

    recipient: str
    subject: str
    status: str  # "sent" | "dry_run" | "failed"
    html_body: str
    preview_path: Path | None = None
    error: str | None = None


def render_price_drop_html(items: Sequence[AlertEmailItem]) -> str:
    """Build an HTML-formatted price drop alert report."""
    rows_html = []
    for item in items:
        savings = max(0.0, item.target_price - item.current_price)
        atl_badge = (
            '<span style="background:#16a34a;color:#fff;padding:2px 8px;border-radius:12px;'
            'font-size:11px;font-weight:bold;margin-left:6px;">ALL-TIME LOW</span>'
            if item.is_all_time_low
            else ""
        )
        ma_text = f"{item.currency} {item.ma_7d:,.2f}" if item.ma_7d is not None else "N/A"
        atl_text = f"{item.currency} {item.all_time_low:,.2f}" if item.all_time_low is not None else "N/A"
        rows_html.append(
            f"""
            <tr>
              <td style="padding:12px;border-bottom:1px solid #e2e8f0;">
                <a href="{html.escape(item.url)}" style="color:#1d4ed8;font-weight:600;text-decoration:none;">
                  {html.escape(item.product_name)}
                </a>{atl_badge}<br>
                <span style="color:#64748b;font-size:12px;">Site: {html.escape(item.site_name)} &bull; {html.escape(item.reason)}</span>
              </td>
              <td style="padding:12px;border-bottom:1px solid #e2e8f0;font-weight:700;color:#15803d;">
                {html.escape(item.currency)} {item.current_price:,.2f}
              </td>
              <td style="padding:12px;border-bottom:1px solid #e2e8f0;color:#334155;">
                {html.escape(item.currency)} {item.target_price:,.2f}<br>
                <span style="color:#16a34a;font-size:12px;">-${savings:,.2f} below target</span>
              </td>
              <td style="padding:12px;border-bottom:1px solid #e2e8f0;color:#475569;font-size:13px;">
                7d MA: {ma_text}<br>ATL: {atl_text}
              </td>
            </tr>
            """
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<body style="margin:0;padding:24px;background:#f8fafc;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#0f172a;">
  <div style="max-width:720px;margin:0 auto;background:#ffffff;border-radius:10px;overflow:hidden;border:1px solid #e2e8f0;">
    <div style="background:#0f172a;color:#ffffff;padding:20px 24px;">
      <h1 style="margin:0;font-size:20px;">WebScrapePro Price Drop Alert</h1>
      <p style="margin:6px 0 0;color:#cbd5e1;font-size:13px;">{len(items)} tracked product(s) met your alert threshold</p>
    </div>
    <div style="padding:20px 24px;">
      <table style="width:100%;border-collapse:collapse;font-size:14px;">
        <thead>
          <tr style="background:#f1f5f9;text-align:left;color:#334155;font-size:12px;text-transform:uppercase;">
            <th style="padding:10px 12px;">Product</th>
            <th style="padding:10px 12px;">Current</th>
            <th style="padding:10px 12px;">Threshold</th>
            <th style="padding:10px 12px;">Benchmarks</th>
          </tr>
        </thead>
        <tbody>
          {''.join(rows_html)}
        </tbody>
      </table>
    </div>
    <div style="padding:14px 24px;background:#f8fafc;color:#64748b;font-size:12px;border-top:1px solid #e2e8f0;">
      Generated automatically by WebScrapePro Price Intelligence Engine.
    </div>
  </div>
</body>
</html>
"""


def render_daily_digest_html(
    summaries: Sequence[ProductTrendSummary],
    triggered_items: Sequence[AlertEmailItem] = (),
) -> str:
    """Build an HTML daily digest report summarizing market movers and ATL deals."""
    valid = [s for s in summaries if s.current_price is not None]
    at_atl = [s for s in valid if s.is_at_all_time_low]
    top_drops = sorted(valid, key=lambda s: s.price_velocity_pct_per_week)[:8]

    mover_rows = []
    for s in top_drops:
        color = "#15803d" if s.price_velocity_pct_per_week < 0 else "#b91c1c"
        atl_tag = " (ATL)" if s.is_at_all_time_low else ""
        mover_rows.append(
            f"""
            <tr>
              <td style="padding:10px 12px;border-bottom:1px solid #e2e8f0;">
                <strong>{html.escape(s.product_name)}</strong>
                <span style="color:#64748b;font-size:12px;">({html.escape(s.site_name)})</span>
              </td>
              <td style="padding:10px 12px;border-bottom:1px solid #e2e8f0;">{s.currency} {s.current_price:,.2f}{atl_tag}</td>
              <td style="padding:10px 12px;border-bottom:1px solid #e2e8f0;">{s.currency} {s.ma_7d:,.2f}</td>
              <td style="padding:10px 12px;border-bottom:1px solid #e2e8f0;color:{color};font-weight:600;">
                {s.price_velocity_pct_per_week:+.2f}%/wk
              </td>
            </tr>
            """
        )

    alert_section = ""
    if triggered_items:
        bullets = "".join(
            f"<li><strong>{html.escape(i.product_name)}</strong>: {i.currency} {i.current_price:,.2f} (target {i.currency} {i.target_price:,.2f})</li>"
            for i in triggered_items
        )
        alert_section = f"""
        <div style="margin-bottom:20px;padding:14px 16px;background:#ecfdf5;border:1px solid #86efac;border-radius:8px;">
          <strong style="color:#166534;">Triggered Price Alerts ({len(triggered_items)}):</strong>
          <ul style="margin:8px 0 0;padding-left:20px;color:#14532d;font-size:13px;">{bullets}</ul>
        </div>
        """

    return f"""<!DOCTYPE html>
<html lang="en">
<body style="margin:0;padding:24px;background:#f8fafc;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#0f172a;">
  <div style="max-width:740px;margin:0 auto;background:#ffffff;border-radius:10px;overflow:hidden;border:1px solid #e2e8f0;">
    <div style="background:#1e293b;color:#ffffff;padding:20px 24px;">
      <h1 style="margin:0;font-size:20px;">WebScrapePro Daily Price Digest</h1>
      <p style="margin:6px 0 0;color:#cbd5e1;font-size:13px;">
        Tracking {len(valid)} active products &bull; {len(at_atl)} currently at All-Time Low
      </p>
    </div>
    <div style="padding:20px 24px;">
      {alert_section}
      <h2 style="margin:0 0 12px;font-size:16px;color:#1e293b;">Top Weekly Price Movers</h2>
      <table style="width:100%;border-collapse:collapse;font-size:14px;">
        <thead>
          <tr style="background:#f1f5f9;text-align:left;color:#334155;font-size:12px;text-transform:uppercase;">
            <th style="padding:10px 12px;">Product</th>
            <th style="padding:10px 12px;">Current</th>
            <th style="padding:10px 12px;">7-Day MA</th>
            <th style="padding:10px 12px;">Velocity</th>
          </tr>
        </thead>
        <tbody>
          {''.join(mover_rows)}
        </tbody>
      </table>
    </div>
  </div>
</body>
</html>
"""


class EmailNotifier:
    """Sends HTML emails via Python smtplib (with Gmail App Password & dry-run support)."""

    def __init__(
        self,
        smtp_config: SMTPConfig,
        smtp_factory: Callable[..., smtplib.SMTP] = smtplib.SMTP,
        preview_dir: Path | None = None,
    ) -> None:
        self.config = smtp_config
        self._smtp_factory = smtp_factory
        self.preview_dir = preview_dir

    def send_html_email(
        self,
        recipient: str,
        subject: str,
        html_body: str,
        text_fallback: str | None = None,
        preview_filename: str | None = None,
    ) -> DeliveryResult:
        """Send an HTML email over SMTP, or record a preview in dry-run mode."""
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = self.config.sender
        msg["To"] = recipient

        plain = text_fallback or "View this email in an HTML-capable client to see WebScrapePro alerts."
        msg.attach(MIMEText(plain, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        preview_path: Path | None = None
        if self.preview_dir is not None and preview_filename:
            self.preview_dir.mkdir(parents=True, exist_ok=True)
            preview_path = self.preview_dir / preview_filename
            preview_path.write_text(html_body, encoding="utf-8")

        if self.config.dry_run or not self.config.is_configured:
            logger.info("SMTP dry-run delivery to %s | Subject: %s", recipient, subject)
            return DeliveryResult(
                recipient=recipient,
                subject=subject,
                status="dry_run",
                html_body=html_body,
                preview_path=preview_path,
            )

        try:
            with self._smtp_factory(self.config.host, self.config.port, timeout=15) as server:
                server.ehlo()
                if self.config.use_tls:
                    server.starttls()
                    server.ehlo()
                server.login(self.config.user, self.config.password)
                server.send_message(msg)
            logger.info("Sent email to %s | Subject: %s", recipient, subject)
            return DeliveryResult(
                recipient=recipient,
                subject=subject,
                status="sent",
                html_body=html_body,
                preview_path=preview_path,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("Failed sending email to %s: %s", recipient, exc)
            return DeliveryResult(
                recipient=recipient,
                subject=subject,
                status="failed",
                html_body=html_body,
                preview_path=preview_path,
                error=str(exc),
            )
