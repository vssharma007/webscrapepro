"""Statistical price trend analysis: moving averages, all-time low/high, and velocity."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from statistics import mean
from typing import Sequence

import pandas as pd

from webscrapepro.db.models import PriceHistory


@dataclass(frozen=True)
class ProductTrendSummary:
    """Computed price intelligence metrics for a single product."""

    product_id: int
    product_name: str
    site_name: str
    currency: str
    observations: int
    current_price: float | None
    previous_price: float | None
    ma_7d: float | None
    ma_30d: float | None
    all_time_low: float | None
    all_time_low_at: datetime | None
    all_time_high: float | None
    all_time_high_at: datetime | None
    price_velocity_pct_per_week: float
    pct_above_atl: float | None
    is_at_all_time_low: bool
    trend_direction: str
    last_scraped_at: datetime | None


def _extract_points(history: Sequence[PriceHistory]) -> list[PriceHistory]:
    return sorted(history, key=lambda item: (item.scraped_at, item.id or 0))


def compute_moving_average_series(history: Sequence[PriceHistory]) -> pd.DataFrame:
    """Return a DataFrame with price, 7-day rolling MA, and 30-day rolling MA."""
    points = _extract_points(history)
    if not points:
        return pd.DataFrame(columns=["scraped_at", "price", "ma_7d", "ma_30d", "in_stock"])

    df = pd.DataFrame(
        [
            {
                "scraped_at": pd.Timestamp(p.scraped_at),
                "price": float(p.price),
                "in_stock": bool(p.in_stock),
            }
            for p in points
        ]
    )
    indexed = df.set_index("scraped_at").sort_index()
    indexed["ma_7d"] = indexed["price"].rolling("7D", min_periods=1).mean().round(2)
    indexed["ma_30d"] = indexed["price"].rolling("30D", min_periods=1).mean().round(2)
    return indexed.reset_index()


def _select_velocity_baseline(points: list[PriceHistory], ref_time: datetime) -> PriceHistory:
    """Select the observation closest to 7 days prior to ref_time (or earliest available)."""
    target_time = ref_time - timedelta(days=7)
    before_or_at = [p for p in points[:-1] if p.scraped_at <= target_time]
    if before_or_at:
        return before_or_at[-1]
    return points[0]


def analyze_price_series(
    product_id: int,
    product_name: str,
    site_name: str,
    currency: str,
    history: Sequence[PriceHistory],
) -> ProductTrendSummary:
    """Compute moving averages, all-time low/high, and weekly price velocity."""
    points = _extract_points(history)
    if not points:
        return ProductTrendSummary(
            product_id=product_id,
            product_name=product_name,
            site_name=site_name,
            currency=currency,
            observations=0,
            current_price=None,
            previous_price=None,
            ma_7d=None,
            ma_30d=None,
            all_time_low=None,
            all_time_low_at=None,
            all_time_high=None,
            all_time_high_at=None,
            price_velocity_pct_per_week=0.0,
            pct_above_atl=None,
            is_at_all_time_low=False,
            trend_direction="no_data",
            last_scraped_at=None,
        )

    latest = points[-1]
    previous = points[-2] if len(points) >= 2 else None
    ref_time = latest.scraped_at

    window_7d = [p.price for p in points if p.scraped_at >= ref_time - timedelta(days=7)]
    window_30d = [p.price for p in points if p.scraped_at >= ref_time - timedelta(days=30)]

    ma_7d = round(mean(window_7d), 2) if window_7d else round(latest.price, 2)
    ma_30d = round(mean(window_30d), 2) if window_30d else round(latest.price, 2)

    atl_point = min(points, key=lambda p: (p.price, p.scraped_at))
    ath_point = max(points, key=lambda p: (p.price, -p.scraped_at.timestamp()))

    velocity = 0.0
    if len(points) >= 2:
        baseline = _select_velocity_baseline(points, ref_time)
        elapsed_days = (latest.scraped_at - baseline.scraped_at).total_seconds() / 86400.0
        if elapsed_days > 0.0 and baseline.price > 0.0:
            pct_change = ((latest.price - baseline.price) / baseline.price) * 100.0
            weeks = elapsed_days / 7.0
            velocity = round(pct_change / weeks, 2)

    pct_above_atl = (
        round(((latest.price - atl_point.price) / atl_point.price) * 100.0, 2)
        if atl_point.price > 0
        else 0.0
    )
    is_atl = round(latest.price, 2) <= round(atl_point.price, 2)

    if velocity <= -1.0:
        direction = "falling"
    elif velocity >= 1.0:
        direction = "rising"
    else:
        direction = "stable"

    return ProductTrendSummary(
        product_id=product_id,
        product_name=product_name,
        site_name=site_name,
        currency=currency,
        observations=len(points),
        current_price=round(latest.price, 2),
        previous_price=round(previous.price, 2) if previous else None,
        ma_7d=ma_7d,
        ma_30d=ma_30d,
        all_time_low=round(atl_point.price, 2),
        all_time_low_at=atl_point.scraped_at,
        all_time_high=round(ath_point.price, 2),
        all_time_high_at=ath_point.scraped_at,
        price_velocity_pct_per_week=velocity,
        pct_above_atl=pct_above_atl,
        is_at_all_time_low=is_atl,
        trend_direction=direction,
        last_scraped_at=latest.scraped_at,
    )


def generate_trend_report_markdown(
    summaries: Sequence[ProductTrendSummary],
    output_path: Path,
) -> Path:
    """Write a structured Markdown price trend report with moving averages, ATL/ATH, and velocity."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    valid = [s for s in summaries if s.current_price is not None]
    atl_count = sum(1 for s in valid if s.is_at_all_time_low)
    falling_count = sum(1 for s in valid if s.trend_direction == "falling")
    rising_count = sum(1 for s in valid if s.trend_direction == "rising")
    stable_count = sum(1 for s in valid if s.trend_direction == "stable")

    lines = [
        "# WebScrapePro Price Trend Analysis Report",
        "",
        f"- **Tracked Products with Price Data**: {len(valid)} / {len(summaries)}",
        f"- **Currently at All-Time Low**: {atl_count}",
        f"- **Trend Breakdown**: {falling_count} falling, {rising_count} rising, {stable_count} stable",
        "",
        "## Product Metrics Summary",
        "",
        "| ID | Product | Site | Current | 7d MA | 30d MA | All-Time Low | All-Time High | Velocity (%/wk) | Trend |",
        "| ---: | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |",
    ]
    for s in sorted(valid, key=lambda item: item.price_velocity_pct_per_week):
        atl_mark = " (ATL)" if s.is_at_all_time_low else ""
        lines.append(
            f"| {s.product_id} | {s.product_name} | {s.site_name} | "
            f"{s.currency} {s.current_price:,.2f}{atl_mark} | "
            f"{s.ma_7d:,.2f} | {s.ma_30d:,.2f} | "
            f"{s.all_time_low:,.2f} | {s.all_time_high:,.2f} | "
            f"{s.price_velocity_pct_per_week:+.2f}% | {s.trend_direction} |"
        )

    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output_path
