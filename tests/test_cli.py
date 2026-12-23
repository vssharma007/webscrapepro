"""End-to-end tests for Typer CLI commands."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from webscrapepro.cli.main import app

runner = CliRunner()


def test_cli_workflow_commands(tmp_path: Path, monkeypatch) -> None:
    db_url = f"sqlite:///{(tmp_path / 'cli.db').as_posix()}"
    mock_dir = tmp_path / "mock_sites"
    reports_dir = tmp_path / "reports"
    monkeypatch.setenv("WEBSCRAPEPRO_MOCK_SITES_DIR", str(mock_dir))
    monkeypatch.setenv("WEBSCRAPEPRO_REPORTS_DIR", str(reports_dir))
    monkeypatch.setenv("SMTP_DRY_RUN", "true")

    r1 = runner.invoke(app, ["--db-url", db_url, "init-db"])
    assert r1.exit_code == 0

    r2 = runner.invoke(app, ["--db-url", db_url, "seed-demo", "--days", "10"])
    assert r2.exit_code == 0
    assert "24 products" in r2.stdout

    r3 = runner.invoke(app, ["--db-url", db_url, "show-history"], env={"COLUMNS": "180"})
    assert r3.exit_code == 0
    assert "Tracked Products (24)" in r3.stdout
    assert "Sony" in r3.stdout

    r4 = runner.invoke(app, ["--db-url", db_url, "show-history", "--product-id", "1", "--days", "10"])
    assert r4.exit_code == 0

    r5 = runner.invoke(
        app,
        [
            "--db-url",
            db_url,
            "set-alert",
            "--product-id",
            "1",
            "--target-price",
            "310.0",
            "--email",
            "cli@example.com",
        ],
    )
    assert r5.exit_code == 0
    assert "Created alert" in r5.stdout

    csv_out = tmp_path / "export.csv"
    r6 = runner.invoke(app, ["--db-url", db_url, "export-csv", "--output", str(csv_out)])
    assert r6.exit_code == 0
    assert csv_out.exists()
    assert "product_name" in csv_out.read_text(encoding="utf-8")

    r7 = runner.invoke(app, ["--db-url", db_url, "analyze", "--product-id", "1"])
    assert r7.exit_code == 0
    assert (reports_dir / "overview_trends.png").exists()
    assert (reports_dir / "product_1_trend.png").exists()
    assert (reports_dir / "trend_analysis_report.md").exists()

    r8 = runner.invoke(app, ["--db-url", db_url, "send-digest", "--email", "digest@example.com"])
    assert r8.exit_code == 0
    assert (reports_dir / "latest_daily_digest.html").exists()

    # Add a custom product pointing to existing mock file and run-scrape
    sample_uri = (mock_dir / "techmart" / "tm-101.html").resolve().as_uri()
    r9 = runner.invoke(
        app,
        [
            "--db-url",
            db_url,
            "add-product",
            "--name",
            "CLI Added Sony",
            "--url",
            sample_uri,
            "--site",
            "techmart",
        ],
    )
    assert r9.exit_code == 0

    r10 = runner.invoke(app, ["--db-url", db_url, "run-scrape", "--product-id", "1"])
    assert r10.exit_code == 0
    assert "Succeeded: 1" in r10.stdout

    r11 = runner.invoke(
        app,
        [
            "--db-url",
            db_url,
            "set-schedule",
            "--site",
            "techmart",
            "--interval",
            "30",
            "--delay",
            "1.5",
        ],
    )
    assert r11.exit_code == 0
    assert "interval=30m" in r11.stdout
    assert "min_delay=1.5s" in r11.stdout

    r12 = runner.invoke(app, ["--db-url", db_url, "set-schedule", "--site", "missing-site", "--interval", "15"])
    assert r12.exit_code == 1
