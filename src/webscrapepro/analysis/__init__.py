"""Statistical price trend analysis and visualization exports."""

from webscrapepro.analysis.metrics import (
    ProductTrendSummary,
    analyze_price_series,
    compute_moving_average_series,
    generate_trend_report_markdown,
)
from webscrapepro.analysis.visualization import (
    generate_category_discount_chart,
    generate_overview_dashboard_chart,
    generate_product_trend_chart,
)

__all__ = [
    "ProductTrendSummary",
    "analyze_price_series",
    "compute_moving_average_series",
    "generate_category_discount_chart",
    "generate_overview_dashboard_chart",
    "generate_product_trend_chart",
    "generate_trend_report_markdown",
]
