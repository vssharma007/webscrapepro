"""Tests for statistical trend analysis (7d/30d MA, ATL/ATH, velocity) and charts."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from webscrapepro.analysis.metrics import (
    analyze_price_series,
    compute_moving_average_series,
    generate_trend_report_markdown,
)
from webscrapepro.analysis.visualization import (
    generate_category_discount_chart,
    generate_overview_dashboard_chart,
    generate_product_trend_chart,
)
from webscrapepro.db.models import PriceHistory


def _make_history(points: list[tuple[int, float]]) -> list[PriceHistory]:
    base = datetime(2026, 12, 1, 10, 0, 0)
    return [
        PriceHistory(
            id=idx + 1,
            product_id=1,
            price=price,
            currency="USD",
            in_stock=True,
            scraped_at=base + timedelta(days=day),
        )
        for idx, (day, price) in enumerate(points)
    ]


def test_analysis_empty_history() -> None:
    summary = analyze_price_series(1, "Empty Item", "techmart", "USD", [])
    assert summary.observations == 0
    assert summary.current_price is None
    assert summary.trend_direction == "no_data"
    df = compute_moving_average_series([])
    assert df.empty


def test_moving_averages_atl_and_velocity_math() -> None:
    # Day 0: 120, Day 10: 110, Day 23: 100 (7d before Day 30), Day 27: 95, Day 30: 90
    history = _make_history([(0, 120.0), (10, 110.0), (23, 100.0), (27, 95.0), (30, 90.0)])
    summary = analyze_price_series(1, "Headphones", "techmart", "USD", history)

    # 7-day window relative to Day 30 (>= Day 23): [100, 95, 90] -> mean 95.0
    assert summary.ma_7d == pytest.approx(95.0, rel=1e-4)
    # 30-day window relative to Day 30 (>= Day 0): [120, 110, 100, 95, 90] -> mean 103.0
    assert summary.ma_30d == pytest.approx(103.0, rel=1e-4)
    assert summary.all_time_low == 90.0
    assert summary.all_time_high == 120.0
    assert summary.is_at_all_time_low is True
    assert summary.pct_above_atl == 0.0
    # Velocity from Day 23 (100.0) to Day 30 (90.0) over 7 days = -10.0% / week
    assert summary.price_velocity_pct_per_week == pytest.approx(-10.0, rel=1e-4)
    assert summary.trend_direction == "falling"

    ma_df = compute_moving_average_series(history)
    assert list(ma_df.columns) == ["scraped_at", "price", "in_stock", "ma_7d", "ma_30d"]
    assert len(ma_df) == 5


def test_rising_velocity_and_charts(tmp_path: Path) -> None:
    history = _make_history([(0, 100.0), (7, 115.0)])
    summary = analyze_price_series(2, "SSD 2TB", "shopsphere", "USD", history)
    assert summary.price_velocity_pct_per_week == pytest.approx(15.0, rel=1e-4)
    assert summary.trend_direction == "rising"
    assert summary.is_at_all_time_low is False
    assert summary.pct_above_atl == pytest.approx(15.0, rel=1e-4)

    p_chart = generate_product_trend_chart(
        "SSD 2TB", "USD", history, tmp_path / "p.png", target_price=105.0
    )
    o_chart = generate_overview_dashboard_chart([summary], tmp_path / "overview.png")
    d_chart = generate_category_discount_chart([summary], tmp_path / "deals.png")

    for path in (p_chart, o_chart, d_chart):
        assert path.exists()
        assert path.stat().st_size > 1000

    report_md = generate_trend_report_markdown([summary], tmp_path / "report.md")
    text = report_md.read_text(encoding="utf-8")
    assert "WebScrapePro Price Trend Analysis Report" in text
    assert "SSD 2TB" in text
    assert "+15.00%" in text
