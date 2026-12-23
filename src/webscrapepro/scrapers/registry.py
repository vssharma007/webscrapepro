"""Adapter registry mapping site identifiers and URLs to BaseScraper subclasses."""

from __future__ import annotations

from typing import Type

from webscrapepro.scrapers.adapters import (
    GadgetBazaarAdapter,
    ShopSphereAdapter,
    TechMartAdapter,
)
from webscrapepro.scrapers.base import BaseScraper
from webscrapepro.scrapers.rate_limiter import DomainTokenBucketRateLimiter
from webscrapepro.scrapers.user_agents import UserAgentPool

ADAPTER_REGISTRY: dict[str, Type[BaseScraper]] = {
    "techmart": TechMartAdapter,
    "shopsphere": ShopSphereAdapter,
    "gadgetbazaar": GadgetBazaarAdapter,
}


def get_adapter_class(adapter_name: str) -> Type[BaseScraper]:
    """Look up a scraper adapter class by normalized name."""
    key = adapter_name.strip().lower()
    if key not in ADAPTER_REGISTRY:
        available = ", ".join(sorted(ADAPTER_REGISTRY))
        raise ValueError(f"Unknown adapter {adapter_name!r}. Available: {available}")
    return ADAPTER_REGISTRY[key]


def create_adapter(
    adapter_name: str,
    rate_limiter: DomainTokenBucketRateLimiter | None = None,
    user_agent_pool: UserAgentPool | None = None,
    timeout: float = 10.0,
    max_retries: int = 3,
    client_type: str = "requests",
    min_delay_seconds: float | None = None,
) -> BaseScraper:
    """Instantiate a configured site adapter."""
    cls = get_adapter_class(adapter_name)
    return cls(
        rate_limiter=rate_limiter,
        user_agent_pool=user_agent_pool,
        timeout=timeout,
        max_retries=max_retries,
        client_type=client_type,  # type: ignore[arg-type]
        min_delay_seconds=min_delay_seconds,
    )


def infer_adapter_from_url(url: str) -> str | None:
    """Infer site adapter name from a product URL when unambiguous."""
    lower = url.lower()
    for name in ADAPTER_REGISTRY:
        if name in lower:
            return name
    return None
