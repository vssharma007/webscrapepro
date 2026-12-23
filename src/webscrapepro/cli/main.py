"""Typer CLI commands for WebScrapePro."""

from __future__ import annotations

import csv
import time
from dataclasses import replace
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import typer
from rich.console import Console
from rich.table import Table

from webscrapepro.alerts.emailer import EmailNotifier
from webscrapepro.alerts.engine import AlertEngine
from webscrapepro.analysis.metrics import analyze_price_series, generate_trend_report_markdown
from webscrapepro.analysis.visualization import (
    generate_category_discount_chart,
    generate_overview_dashboard_chart,
    generate_product_trend_chart,
)
from webscrapepro.config import Settings, load_settings
from webscrapepro.db.repository import PriceTrackerRepository
from webscrapepro.db.session import create_session_factory, init_db, session_scope
from webscrapepro.logging_config import configure_logging
from webscrapepro.scheduler.runner import ScrapeScheduler
from webscrapepro.scrapers.registry import infer_adapter_from_url
from webscrapepro.services.demo import seed_demo_workspace
from webscrapepro.services.tracker import TrackingService

app = typer.Typer(
    name="webscrapepro",
    help="WebScrapePro — E-Commerce Price Tracker, Trend Analyzer & Alert Engine.",
    no_args_is_help=True,
)
console = Console()


class _CLIContext:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.engine = init_db(settings.db_url)
        self.session_factory = create_session_factory(self.engine)


def _get_ctx(ctx: typer.Context) -> _CLIContext:
    if ctx.obj is None:
        settings = load_settings()
        configure_logging(level=settings.log_level)
        ctx.obj = _CLIContext(settings)
    return ctx.obj


@app.callback()
def main_callback(
    ctx: typer.Context,
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable DEBUG logging."),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Only log WARNING and above."),
    db_url: Optional[str] = typer.Option(None, "--db-url", help="Override SQLAlchemy database URL."),
    log_file: Optional[Path] = typer.Option(None, "--log-file", help="Optional log output file path."),
) -> None:
    """Configure logging verbosity and database connection for all commands."""
    settings = load_settings()
    if db_url:
        settings = replace(settings, db_url=db_url)
    level = "DEBUG" if verbose else ("WARNING" if quiet else settings.log_level)
    settings = replace(settings, log_level=level)
    configure_logging(level=level, log_file=log_file)
    cli_ctx = _CLIContext(settings)
    ctx.obj = cli_ctx
    ctx.call_on_close(cli_ctx.engine.dispose)


@app.command("init-db")
def cmd_init_db(ctx: typer.Context) -> None:
    """Initialize SQLite tables."""
    cli_ctx = _get_ctx(ctx)
    console.print(f"[green]Database initialized at[/green] {cli_ctx.settings.db_url}")


@app.command("seed-demo")
def cmd_seed_demo(
    ctx: typer.Context,
    recipient: str = typer.Option(
        "demo-alerts@webscrapepro.local",
        "--recipient",
        help="Recipient email for sample AlertConfigs.",
    ),
    days: int = typer.Option(35, "--days", min=7, max=180, help="Days of historical price data to seed."),
) -> None:
    """Generate 24 mock HTML pages across 3 site schemas and seed 35-day price history."""
    cli_ctx = _get_ctx(ctx)
    summary = seed_demo_workspace(
        session_factory=cli_ctx.session_factory,
        mock_sites_dir=cli_ctx.settings.mock_sites_dir,
        default_recipient=recipient,
        history_days=days,
    )
    console.print(
        f"[bold green]Demo workspace ready:[/bold green] "
        f"{summary.sites_count} sites, {summary.products_count} products, "
        f"{summary.price_records_inserted} price records, {summary.alerts_count} alerts, "
        f"{summary.mock_files_written} mock HTML files."
    )


@app.command("add-product")
def cmd_add_product(
    ctx: typer.Context,
    name: str = typer.Option(..., "--name", "-n", help="Product display name."),
    url: str = typer.Option(..., "--url", "-u", help="Product page URL or file:// URI."),
    site: Optional[str] = typer.Option(None, "--site", "-s", help="Site/adapter name (techmart, shopsphere, gadgetbazaar)."),
    sku: Optional[str] = typer.Option(None, "--sku", help="Optional product SKU."),
    category: Optional[str] = typer.Option(None, "--category", "-c", help="Optional product category."),
    currency: str = typer.Option("USD", "--currency", help="3-letter currency code."),
    interval_minutes: int = typer.Option(60, "--interval", min=1, help="Site scrape interval in minutes."),
) -> None:
    """Register a new product and its site adapter in SQLite."""
    cli_ctx = _get_ctx(ctx)
    resolved_site = (site or infer_adapter_from_url(url) or "").strip().lower()
    if not resolved_site:
        console.print("[red]Error:[/red] Could not infer site adapter from URL. Pass --site explicitly.")
        raise typer.Exit(code=1)

    parsed = urlparse(url)
    base_url = f"{parsed.scheme}://{parsed.netloc}" if parsed.netloc else f"{parsed.scheme}://"

    with session_scope(cli_ctx.session_factory) as session:
        repo = PriceTrackerRepository(session)
        site_obj = repo.get_site_by_name(resolved_site)
        if site_obj is None:
            site_obj = repo.upsert_site(
                name=resolved_site,
                base_url=base_url,
                adapter_name=resolved_site,
                scrape_interval_minutes=interval_minutes,
                min_delay_seconds=cli_ctx.settings.min_delay_seconds,
            )
        product = repo.add_product(
            site_id=site_obj.id,
            name=name,
            url=url,
            sku=sku,
            category=category,
            currency=currency.upper(),
        )
        console.print(
            f"[green]Added product #{product.id}:[/green] {product.name} "
            f"(site={site_obj.name}, url={product.url})"
        )


@app.command("run-scrape")
def cmd_run_scrape(
    ctx: typer.Context,
    site: Optional[str] = typer.Option(None, "--site", "-s", help="Only scrape products for this site."),
    product_id: Optional[int] = typer.Option(None, "--product-id", "-p", help="Only scrape one product ID."),
    no_dedup: bool = typer.Option(False, "--no-dedup", help="Disable price deduplication."),
    no_alerts: bool = typer.Option(False, "--no-alerts", help="Skip alert evaluation after scraping."),
    client: str = typer.Option("requests", "--client", help="HTTP client: requests or httpx."),
) -> None:
    """Execute a scrape cycle across tracked products, persist history, and evaluate alerts."""
    cli_ctx = _get_ctx(ctx)
    service = TrackingService(
        settings=cli_ctx.settings,
        session_factory=cli_ctx.session_factory,
        client_type=client,
    )
    try:
        res = service.scrape_site(
            site_name=site,
            product_id=product_id,
            deduplicate=not no_dedup,
            evaluate_alerts=not no_alerts,
        )
    except ValueError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    console.print(
        f"[bold]Scrape Summary[/bold] | Attempted: {res.attempted}, "
        f"Succeeded: [green]{res.succeeded}[/green], Failed: [red]{res.failed}[/red], "
        f"Inserted: {res.inserted_records}, Deduplicated: {res.deduplicated_records}, "
        f"Alert Emails: {len(res.deliveries)}"
    )
    for err in res.errors:
        console.print(f"  [red]- {err}[/red]")


@app.command("show-history")
def cmd_show_history(
    ctx: typer.Context,
    product_id: Optional[int] = typer.Option(None, "--product-id", "-p", help="Show detailed history for a product ID."),
    days: int = typer.Option(30, "--days", "-d", min=1, help="Number of trailing days to display."),
) -> None:
    """Show product price summaries or detailed time-series history for one product."""
    cli_ctx = _get_ctx(ctx)
    with session_scope(cli_ctx.session_factory) as session:
        repo = PriceTrackerRepository(session)
        if product_id is not None:
            product = repo.get_product_by_id(product_id)
            if product is None:
                console.print(f"[red]Product ID {product_id} not found.[/red]")
                raise typer.Exit(code=1)

            full_history = repo.get_price_history(product.id)
            recent = repo.get_price_history(product.id, days=days)
            summary = analyze_price_series(
                product_id=product.id,
                product_name=product.name,
                site_name=product.site.name,
                currency=product.currency,
                history=full_history,
            )

            console.print(
                f"[bold]{product.name}[/bold] ({product.site.name}) | "
                f"Current: {summary.current_price} | 7d MA: {summary.ma_7d} | "
                f"30d MA: {summary.ma_30d} | ATL: {summary.all_time_low} | "
                f"Velocity: {summary.price_velocity_pct_per_week:+.2f}%/wk"
            )
            table = Table(title=f"Price History (last {days} days)")
            table.add_column("Timestamp")
            table.add_column("Price", justify="right")
            table.add_column("Original", justify="right")
            table.add_column("Stock")
            for row in recent[-30:]:
                table.add_row(
                    row.scraped_at.strftime("%Y-%m-%d %H:%M"),
                    f"{row.currency} {row.price:,.2f}",
                    f"{row.original_price:,.2f}" if row.original_price else "-",
                    "In Stock" if row.in_stock else "Out of Stock",
                )
            console.print(table)
            return

        products = repo.list_products()
        table = Table(title=f"Tracked Products ({len(products)})")
        table.add_column("ID", justify="right")
        table.add_column("Product")
        table.add_column("Site")
        table.add_column("Current", justify="right")
        table.add_column("7d MA", justify="right")
        table.add_column("30d MA", justify="right")
        table.add_column("ATL", justify="right")
        table.add_column("Velocity", justify="right")

        for prod in products:
            hist = repo.get_price_history(prod.id)
            s = analyze_price_series(prod.id, prod.name, prod.site.name, prod.currency, hist)
            table.add_row(
                str(prod.id),
                prod.name[:38],
                prod.site.name,
                f"{s.currency} {s.current_price:,.2f}" if s.current_price is not None else "-",
                f"{s.ma_7d:,.2f}" if s.ma_7d is not None else "-",
                f"{s.ma_30d:,.2f}" if s.ma_30d is not None else "-",
                f"{s.all_time_low:,.2f}" if s.all_time_low is not None else "-",
                f"{s.price_velocity_pct_per_week:+.2f}%/wk",
            )
        console.print(table)


@app.command("set-alert")
def cmd_set_alert(
    ctx: typer.Context,
    product_id: int = typer.Option(..., "--product-id", "-p", help="Target product ID."),
    target_price: float = typer.Option(..., "--target-price", "-t", help="Alert threshold price."),
    email: Optional[str] = typer.Option(None, "--email", "-e", help="Recipient email address."),
    min_drop_pct: Optional[float] = typer.Option(None, "--min-drop-pct", help="Optional % drop trigger."),
    atl_alert: bool = typer.Option(False, "--atl", help="Also alert on new All-Time Low."),
    cooldown_hours: int = typer.Option(24, "--cooldown", min=0, help="Hours between repeat alerts."),
) -> None:
    """Create a price drop alert threshold for a tracked product."""
    cli_ctx = _get_ctx(ctx)
    recipient = email or cli_ctx.settings.smtp.default_recipient
    if not recipient:
        console.print("[red]Error:[/red] Provide --email or set ALERT_DEFAULT_RECIPIENT.")
        raise typer.Exit(code=1)

    with session_scope(cli_ctx.session_factory) as session:
        repo = PriceTrackerRepository(session)
        product = repo.get_product_by_id(product_id)
        if product is None:
            console.print(f"[red]Product ID {product_id} not found.[/red]")
            raise typer.Exit(code=1)

        alert = repo.create_alert(
            product_id=product.id,
            target_price=target_price,
            recipient_email=recipient,
            min_drop_percent=min_drop_pct,
            notify_on_all_time_low=atl_alert,
            cooldown_hours=cooldown_hours,
        )
        console.print(
            f"[green]Created alert #{alert.id}[/green] for {product.name}: "
            f"target <= {product.currency} {alert.target_price:.2f} -> {alert.recipient_email}"
        )


@app.command("export-csv")
def cmd_export_csv(
    ctx: typer.Context,
    output: Path = typer.Option(Path("reports/price_history.csv"), "--output", "-o", help="Destination CSV path."),
    product_id: Optional[int] = typer.Option(None, "--product-id", "-p", help="Filter by product ID."),
    site: Optional[str] = typer.Option(None, "--site", "-s", help="Filter by site name."),
    days: Optional[int] = typer.Option(None, "--days", "-d", help="Limit to trailing N days."),
) -> None:
    """Export tracked price history to CSV."""
    cli_ctx = _get_ctx(ctx)
    with session_scope(cli_ctx.session_factory) as session:
        repo = PriceTrackerRepository(session)
        rows = repo.export_history_rows(product_id=product_id, site_name=site, days=days)

    output.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "product_id",
        "product_name",
        "sku",
        "category",
        "site",
        "url",
        "price",
        "original_price",
        "currency",
        "in_stock",
        "scraped_at",
    ]
    with output.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    console.print(f"[green]Exported {len(rows)} price rows to[/green] {output}")


@app.command("analyze")
def cmd_analyze(
    ctx: typer.Context,
    output_dir: Optional[Path] = typer.Option(None, "--output-dir", "-o", help="Directory for charts and report."),
    product_id: Optional[int] = typer.Option(None, "--product-id", "-p", help="Also generate individual chart for product ID."),
) -> None:
    """Run statistical trend analysis and generate Matplotlib/Seaborn charts."""
    cli_ctx = _get_ctx(ctx)
    reports_dir = output_dir or cli_ctx.settings.reports_dir
    reports_dir.mkdir(parents=True, exist_ok=True)

    summaries = []
    with session_scope(cli_ctx.session_factory) as session:
        repo = PriceTrackerRepository(session)
        products = repo.list_products()
        for prod in products:
            hist = repo.get_price_history(prod.id)
            summary = analyze_price_series(prod.id, prod.name, prod.site.name, prod.currency, hist)
            summaries.append(summary)
            if product_id is not None and prod.id == product_id:
                alerts = repo.list_alerts(product_id=prod.id, active_only=True)
                target = alerts[0].target_price if alerts else None
                chart_path = reports_dir / f"product_{prod.id}_trend.png"
                generate_product_trend_chart(prod.name, prod.currency, hist, chart_path, target_price=target)
                console.print(f"[green]Saved product chart:[/green] {chart_path}")

    overview_path = reports_dir / "overview_trends.png"
    deals_path = reports_dir / "best_atl_deals.png"
    report_path = reports_dir / "trend_analysis_report.md"
    generate_overview_dashboard_chart(summaries, overview_path)
    generate_category_discount_chart(summaries, deals_path)
    generate_trend_report_markdown(summaries, report_path)
    console.print(f"[green]Saved overview chart:[/green] {overview_path}")
    console.print(f"[green]Saved deals chart:[/green] {deals_path}")
    console.print(f"[green]Saved trend report:[/green] {report_path}")


@app.command("send-digest")
def cmd_send_digest(
    ctx: typer.Context,
    email: Optional[str] = typer.Option(None, "--email", "-e", help="Recipient email for daily digest."),
) -> None:
    """Generate and deliver (or dry-run) the HTML daily price digest email."""
    cli_ctx = _get_ctx(ctx)
    recipient = email or cli_ctx.settings.smtp.default_recipient or "demo-alerts@webscrapepro.local"
    notifier = EmailNotifier(cli_ctx.settings.smtp, preview_dir=cli_ctx.settings.reports_dir)

    with session_scope(cli_ctx.session_factory) as session:
        repo = PriceTrackerRepository(session)
        engine = AlertEngine(repo=repo, notifier=notifier)
        result = engine.send_daily_digest(recipient=recipient)

    console.print(
        f"[bold]Daily Digest[/bold] -> {result.recipient} | Status: {result.status} | "
        f"Preview: {result.preview_path}"
    )


@app.command("set-schedule")
def cmd_set_schedule(
    ctx: typer.Context,
    site: str = typer.Option(..., "--site", "-s", help="Registered site name."),
    interval_minutes: Optional[int] = typer.Option(
        None, "--interval", "-i", min=1, help="Scrape interval in minutes."
    ),
    min_delay_seconds: Optional[float] = typer.Option(
        None, "--delay", "-d", min=1.0, help="Minimum politeness delay in seconds (>= 1.0)."
    ),
    active: Optional[bool] = typer.Option(
        None, "--active/--inactive", help="Enable or disable scheduled scraping for this site."
    ),
) -> None:
    """Configure per-site APScheduler interval and politeness delay."""
    cli_ctx = _get_ctx(ctx)
    with session_scope(cli_ctx.session_factory) as session:
        repo = PriceTrackerRepository(session)
        updated = repo.update_site_schedule(
            site_name=site.strip().lower(),
            interval_minutes=interval_minutes,
            min_delay_seconds=min_delay_seconds,
            is_active=active,
        )
        if updated is None:
            console.print(f"[red]Error:[/red] Site {site!r} not found.")
            raise typer.Exit(code=1)
        console.print(
            f"[green]Updated schedule for {updated.name}:[/green] "
            f"interval={updated.scrape_interval_minutes}m, "
            f"min_delay={updated.min_delay_seconds:.1f}s, "
            f"active={updated.is_active}"
        )


@app.command("run-scheduler")
def cmd_run_scheduler(
    ctx: typer.Context,
    duration_seconds: Optional[int] = typer.Option(
        None,
        "--duration",
        help="Optional runtime duration in seconds before stopping (runs until Ctrl+C if omitted).",
    ),
    skip_recovery: bool = typer.Option(False, "--skip-recovery", help="Skip startup missed-job recovery."),
) -> None:
    """Start APScheduler recurring scrape jobs with missed-job recovery."""
    cli_ctx = _get_ctx(ctx)
    service = TrackingService(settings=cli_ctx.settings, session_factory=cli_ctx.session_factory)
    scheduler = ScrapeScheduler(session_factory=cli_ctx.session_factory, tracking_service=service)
    job_ids = scheduler.start(run_recovery=not skip_recovery)
    console.print(f"[green]Scheduler started[/green] with {len(job_ids)} jobs: {', '.join(job_ids)}")

    try:
        if duration_seconds is not None:
            time.sleep(max(1, duration_seconds))
        else:
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        console.print("[yellow]Stopping scheduler...[/yellow]")
    finally:
        scheduler.stop()
        console.print("[green]Scheduler stopped.[/green]")
