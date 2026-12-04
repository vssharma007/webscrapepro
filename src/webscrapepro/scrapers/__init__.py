"""Scraper layer exports."""

from webscrapepro.scrapers.adapters import (
    GadgetBazaarAdapter,
    ShopSphereAdapter,
    TechMartAdapter,
)
from webscrapepro.scrapers.base import BaseScraper, ScrapedProductData
from webscrapepro.scrapers.exceptions import (
    HTMLStructureError,
    HTTPNotFoundError,
    HTTPRequestError,
    NetworkTimeoutError,
    ScraperError,
)
from webscrapepro.scrapers.rate_limiter import DomainTokenBucketRateLimiter
from webscrapepro.scrapers.registry import (
    ADAPTER_REGISTRY,
    create_adapter,
    get_adapter_class,
    infer_adapter_from_url,
)
from webscrapepro.scrapers.user_agents import UserAgentPool

__all__ = [
    "ADAPTER_REGISTRY",
    "BaseScraper",
    "DomainTokenBucketRateLimiter",
    "GadgetBazaarAdapter",
    "HTMLStructureError",
    "HTTPNotFoundError",
    "HTTPRequestError",
    "NetworkTimeoutError",
    "ScrapedProductData",
    "ScraperError",
    "ShopSphereAdapter",
    "TechMartAdapter",
    "UserAgentPool",
    "create_adapter",
    "get_adapter_class",
    "infer_adapter_from_url",
]
