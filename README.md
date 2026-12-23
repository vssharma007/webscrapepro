# WebScrapePro — E-Commerce Price Tracker & Alert Engine

**WebScrapePro** is a Python-powered price intelligence system that scrapes product listings across multiple e-commerce site schemas, persists historical time-series pricing in SQLite via SQLAlchemy ORM, runs statistical trend analysis (7-day & 30-day moving averages, all-time lows/highs, weekly price velocity), delivers HTML-formatted email price drop alerts & daily digests over SMTP, schedules per-site recurring jobs with APScheduler, and provides both a Typer CLI and an interactive Streamlit dashboard.

---

## Key Features

- **Extensible Adapter Pattern (`BaseScraper`)**: 3 distinct site adapters inheriting from `BaseScraper`, each implementing `extract_product_data(url)`:
  - `TechMartAdapter`: Semantic HTML5 + `schema.org` microdata (`itemprop`) + CSS selectors
  - `ShopSphereAdapter`: Embedded `application/ld+json` JSON-LD + `data-*` attributes
  - `GadgetBazaarAdapter`: Definition-list (`<dl>/<dt>/<dd>`) specs + structured price box
- **Polite Scraping & Resilience**:
  - Per-domain `DomainTokenBucketRateLimiter` enforcing a minimum `>= 1.0s` politeness gap
  - Thread-safe rotating `UserAgentPool`
  - Exponential backoff retries on transient failures (`408`, `429`, `5xx`, timeouts)
  - Graceful handling of **HTTP 404** (`HTTPNotFoundError`), **network timeouts** (`NetworkTimeoutError`), and **HTML schema changes** (`HTMLStructureError`)
  - Supports both `requests` and `httpx` HTTP clients plus offline `mock_sites/` HTML demos
- **Data Layer & Migrations**:
  - SQLite + SQLAlchemy 2.0 ORM (`sites`, `products`, `price_history`, `alert_configs`, `alert_notification_logs`, `scrape_job_logs`)
  - Automatic price deduplication (timestamp + unchanged-price window)
  - Alembic schema migrations (`alembic upgrade head`)
- **Statistical Trend Analysis & Visualization**:
  - 7-day and 30-day moving averages
  - All-time low (ATL) and all-time high (ATH) tracking
  - Weekly price velocity (`% change / week`)
  - Matplotlib & Seaborn trend charts (`reports/overview_trends.png`, `reports/best_atl_deals.png`, `reports/product_1_trend.png`)
- **Alert & Notification Engine**:
  - Per-product target price, `% drop`, and All-Time Low triggers with cooldown suppression
  - HTML-formatted price drop alerts & Daily Digest mode via Python `smtplib` (Gmail App Password via environment variables; dry-run HTML preview supported)
- **APScheduler Automation**:
  - Per-site configurable scrape intervals
  - Startup missed-job recovery for overdue sites & execution audit logs

---

## Project Structure

```text
webscrapepro/
├── alembic/                  # Alembic migrations
├── mock_sites/               # 24 offline mock HTML product pages across 3 schemas
├── reports/                  # Generated PNG charts, CSV exports, HTML email previews
├── src/webscrapepro/
│   ├── alerts/               # AlertEngine + SMTP HTML EmailNotifier
│   ├── analysis/             # Moving averages, velocity, Matplotlib/Seaborn charts
│   ├── cli/                  # Typer CLI commands
│   ├── dashboard/            # Interactive Streamlit dashboard
│   ├── db/                   # SQLAlchemy ORM models, session, repository
│   ├── scheduler/            # APScheduler recurring jobs & missed-job recovery
│   ├── scrapers/             # BaseScraper, 3 adapters, rate limiter, UA pool, mock server
│   └── services/             # TrackingService, demo seeder, 24-product mock catalog
└── tests/                    # pytest + responses mocked HTTP test suite
```

---

## Setup Guide

### 1. Create Virtual Environment & Install

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -e ".[dev]"
```

### 2. Configure Environment Variables

Copy `.env.example` to `.env` and fill in SMTP credentials only if sending live emails (never hardcode credentials in source):

```bash
cp .env.example .env
```

Key environment variables:
- `WEBSCRAPEPRO_DB_URL`: SQLAlchemy URL (default `sqlite:///data/webscrapepro.db`)
- `WEBSCRAPEPRO_MIN_DELAY_SECONDS`: Minimum per-domain politeness delay (`>= 1.0`)
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USE_TLS`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`
- `ALERT_DEFAULT_RECIPIENT`
- `SMTP_DRY_RUN`: Set `true` to generate local HTML previews in `reports/` without sending live emails

### 3. Run Database Migrations & Seed 24-Product Demo

```bash
alembic upgrade head
webscrapepro seed-demo --days 35
```

---

## CLI Command Reference

All commands support global flags:
- `--verbose` / `-v`: Enable `DEBUG` logging
- `--quiet` / `-q`: Suppress `INFO` logs (`WARNING+` only)
- `--db-url`: Override SQLAlchemy database URL
- `--log-file`: Write structured logs to a file

| Command | Description | Example |
| :--- | :--- | :--- |
| `init-db` | Initialize SQLite ORM tables | `webscrapepro init-db` |
| `seed-demo` | Generate 24 mock HTML files & seed 35-day history | `webscrapepro seed-demo --days 35` |
| `add-product` | Register a product and site adapter | `webscrapepro add-product -n "Sony XM5" -u file:///.../tm-101.html -s techmart` |
| `run-scrape` | Scrape products, deduplicate, and evaluate alerts | `webscrapepro run-scrape --site techmart` |
| `show-history` | Show product price summary or product time series | `webscrapepro show-history --product-id 1 --days 30` |
| `set-alert` | Configure price threshold alert for a product | `webscrapepro set-alert -p 1 -t 305.00 -e you@example.com --atl` |
| `export-csv` | Export tracked price history to CSV | `webscrapepro export-csv -o reports/price_history.csv` |
| `analyze` | Generate Matplotlib/Seaborn PNG charts & `trend_analysis_report.md` | `webscrapepro analyze --product-id 1` |
| `send-digest` | Send or preview HTML daily price digest email | `webscrapepro send-digest --email you@example.com` |
| `set-schedule` | Configure per-site scrape interval and politeness delay | `webscrapepro set-schedule --site techmart --interval 30 --delay 1.5` |
| `run-scheduler` | Start APScheduler jobs with missed-job recovery | `webscrapepro run-scheduler --duration 10` |

---

## Streamlit Interactive Dashboard

Launch the dashboard with:

```bash
streamlit run src/webscrapepro/dashboard/app.py
```

The dashboard includes:
- Interactive Altair price history line charts with **7-day MA**, **30-day MA**, and **alert threshold** overlays
- Full tracked-product metrics table with velocity and All-Time Low badges
- One-click **Export Price History CSV** button
- **Alerts Panel** to create, toggle active/inactive, delete thresholds, and trigger HTML alert evaluation
- **Site Schedules & Politeness Delays** panel to configure per-site intervals and minimum request delays
- **Scheduler & Scrape Job Logs** table

---

## Running Tests & Coverage

```bash
pytest --cov=webscrapepro --cov-report=term-missing
```

---

## Sample Visualizations

![Overview Price Trends](reports/overview_trends.png)

![Best Deals Near All-Time Low](reports/best_atl_deals.png)

![Sample Product Trend](reports/product_1_trend.png)
