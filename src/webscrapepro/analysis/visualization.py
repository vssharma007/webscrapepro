"""Matplotlib and Seaborn chart generation for WebScrapePro price trend reports."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns

from webscrapepro.analysis.metrics import ProductTrendSummary, compute_moving_average_series
from webscrapepro.db.models import PriceHistory

sns.set_theme(style="whitegrid", palette="deep")


def generate_product_trend_chart(
    product_name: str,
    currency: str,
    history: Sequence[PriceHistory],
    output_path: Path,
    target_price: float | None = None,
) -> Path:
    """Render a Matplotlib/Seaborn price history chart with 7d/30d MAs and optional threshold."""
    df = compute_moving_average_series(history)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(10, 5.2), dpi=130)
    if df.empty:
        ax.text(0.5, 0.5, "No price history available", ha="center", va="center", fontsize=12)
        ax.set_title(product_name)
        fig.savefig(output_path, bbox_inches="tight")
        plt.close(fig)
        return output_path

    sns.lineplot(data=df, x="scraped_at", y="price", ax=ax, label="Observed Price", linewidth=2.2, marker="o", markersize=4)
    sns.lineplot(data=df, x="scraped_at", y="ma_7d", ax=ax, label="7-Day MA", linewidth=1.8, linestyle="--")
    sns.lineplot(data=df, x="scraped_at", y="ma_30d", ax=ax, label="30-Day MA", linewidth=1.8, linestyle=":")

    atl_idx = df["price"].idxmin()
    atl_row = df.loc[atl_idx]
    ax.scatter(
        [atl_row["scraped_at"]],
        [atl_row["price"]],
        color="#16a34a",
        s=90,
        zorder=5,
        label=f"All-Time Low ({currency} {atl_row['price']:.2f})",
    )

    if target_price is not None:
        ax.axhline(
            y=target_price,
            color="#dc2626",
            linestyle="-.",
            linewidth=1.5,
            label=f"Alert Threshold ({currency} {target_price:.2f})",
        )

    ax.set_title(f"Price Trend Analysis — {product_name}", fontsize=13, fontweight="bold", pad=12)
    ax.set_xlabel("Date")
    ax.set_ylabel(f"Price ({currency})")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
    fig.autofmt_xdate(rotation=25)
    ax.legend(loc="best", frameon=True)
    fig.tight_layout()
    fig.savefig(output_path, bbox_inches="tight")
    plt.close(fig)
    return output_path


def generate_overview_dashboard_chart(
    summaries: Sequence[ProductTrendSummary],
    output_path: Path,
) -> Path:
    """Generate a summary visualization comparing price velocity and ATL proximity across products."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    valid = [s for s in summaries if s.current_price is not None]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 6.2), dpi=130)
    if not valid:
        ax1.text(0.5, 0.5, "No tracked price data", ha="center", va="center")
        ax2.text(0.5, 0.5, "No tracked price data", ha="center", va="center")
        fig.savefig(output_path, bbox_inches="tight")
        plt.close(fig)
        return output_path

    df = pd.DataFrame(
        [
            {
                "product": s.product_name[:26] + ("..." if len(s.product_name) > 26 else ""),
                "site": s.site_name,
                "velocity": s.price_velocity_pct_per_week,
                "pct_above_atl": s.pct_above_atl or 0.0,
            }
            for s in valid
        ]
    ).sort_values("velocity")

    top_movers = pd.concat([df.head(6), df.tail(6)]).drop_duplicates(subset=["product"])
    colors = ["#16a34a" if v < 0 else "#dc2626" for v in top_movers["velocity"]]
    sns.barplot(data=top_movers, y="product", x="velocity", hue="product", palette=colors, legend=False, ax=ax1)
    ax1.axvline(0.0, color="#334155", linewidth=1)
    ax1.set_title("Weekly Price Velocity (% / week)", fontweight="bold")
    ax1.set_xlabel("% Change per Week")
    ax1.set_ylabel("")

    sns.boxplot(data=df, x="site", y="pct_above_atl", hue="site", legend=False, ax=ax2)
    sns.stripplot(data=df, x="site", y="pct_above_atl", color="#1e293b", size=5, alpha=0.7, ax=ax2)
    ax2.set_title("% Above All-Time Low by Site", fontweight="bold")
    ax2.set_xlabel("E-Commerce Site Adapter")
    ax2.set_ylabel("% Above All-Time Low")

    fig.suptitle("WebScrapePro — Multi-Site Price Intelligence Overview", fontsize=14, fontweight="bold")
    fig.tight_layout()
    fig.savefig(output_path, bbox_inches="tight")
    plt.close(fig)
    return output_path


def generate_category_discount_chart(
    summaries: Sequence[ProductTrendSummary],
    output_path: Path,
) -> Path:
    """Generate a bar chart of products currently at or near their All-Time Low."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    valid = sorted(
        [s for s in summaries if s.pct_above_atl is not None],
        key=lambda s: s.pct_above_atl or 0.0,
    )[:12]

    fig, ax = plt.subplots(figsize=(10, 5.5), dpi=130)
    if not valid:
        ax.text(0.5, 0.5, "No data", ha="center", va="center")
        fig.savefig(output_path, bbox_inches="tight")
        plt.close(fig)
        return output_path

    df = pd.DataFrame(
        [
            {
                "product": s.product_name[:30],
                "pct_above_atl": s.pct_above_atl,
                "site": s.site_name,
            }
            for s in valid
        ]
    )
    sns.barplot(data=df, y="product", x="pct_above_atl", hue="site", ax=ax)
    ax.set_title("Best Current Deals (Closest to All-Time Low)", fontsize=13, fontweight="bold")
    ax.set_xlabel("% Above All-Time Low (0% = At All-Time Low)")
    ax.set_ylabel("")
    ax.legend(title="Site", loc="lower right")
    fig.tight_layout()
    fig.savefig(output_path, bbox_inches="tight")
    plt.close(fig)
    return output_path
