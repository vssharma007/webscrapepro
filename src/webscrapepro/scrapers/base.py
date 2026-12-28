"""BaseScraper abstract base class with HTTP retry, backoff, rate limiting, and BeautifulSoup."""

from __future__ import annotations

import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Literal
from urllib.parse import unquote, urlparse

import httpx
import requests
from bs4 import BeautifulSoup

from webscrapepro.db.models import utc_now
from webscrapepro.logging_config import get_logger
from webscrapepro.scrapers.exceptions import (
    HTMLStructureError,
    HTTPNotFoundError,
    HTTPRequestError,
    NetworkTimeoutError,
)
from webscrapepro.scrapers.rate_limiter import DomainTokenBucketRateLimiter
from webscrapepro.scrapers.user_agents import UserAgentPool

logger = get_logger("scrapers.base")

RETRYABLE_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})

CURRENCY_SYMBOLS: dict[str, str] = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
    "¥": "JPY",
}


@dataclass(frozen=True)
class ScrapedProductData:
    """Normalized product payload returned by every site adapter."""

    name: str
    price: float
    currency: str = "USD"
    original_price: float | None = None
    in_stock: bool = True
    sku: str | None = None
    category: str | None = None
    url: str = ""
    scraped_at: datetime = field(default_factory=utc_now)


class BaseScraper(ABC):
    """Abstract base scraper implementing adapter pattern, rate limiting, and retry/backoff."""

    site_name: str = "base"

    def __init__(
        self,
        rate_limiter: DomainTokenBucketRateLimiter | None = None,
        user_agent_pool: UserAgentPool | None = None,
        timeout: float = 10.0,
        max_retries: int = 3,
        backoff_base_seconds: float = 0.5,
        client_type: Literal["requests", "httpx"] = "requests",
        sleep_fn: Callable[[float], None] | None = None,
        min_delay_seconds: float | None = None,
    ) -> None:
        self.rate_limiter = rate_limiter or DomainTokenBucketRateLimiter(min_delay_seconds=1.0)
        self.user_agent_pool = user_agent_pool or UserAgentPool()
        self.timeout = float(timeout)
        self.max_retries = max(1, int(max_retries))
        self.backoff_base_seconds = float(backoff_base_seconds)
        self.client_type = client_type
        self._sleep = sleep_fn or time.sleep
        self.min_delay_seconds = max(1.0, float(min_delay_seconds)) if min_delay_seconds is not None else None
        self._requests_session = requests.Session()

    @abstractmethod
    def extract_product_data(self, url: str) -> ScrapedProductData:
        """Fetch and extract normalized product data from the given URL."""

    @abstractmethod
    def parse_html(self, html: str, url: str) -> ScrapedProductData:
        """Parse an HTML string into normalized ScrapedProductData."""

    def fetch_soup(self, url: str) -> BeautifulSoup:
        """Fetch HTML from URL (or local file:// URI) and parse with lxml/BeautifulSoup."""
        html = self.fetch_html(url)
        return BeautifulSoup(html, "lxml")

    def fetch_html(self, url: str) -> str:
        """Fetch raw HTML with per-domain rate limiting, rotating UA, and exponential backoff."""
        parsed = urlparse(url)
        if parsed.scheme == "file":
            return self._read_local_file(parsed)

        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            self.rate_limiter.acquire(url, override_delay=self.min_delay_seconds)
            headers = self.user_agent_pool.build_headers()
            logger.debug(
                "Fetching %s [attempt %d/%d, client=%s, ua=%s]",
                url,
                attempt + 1,
                self.max_retries,
                self.client_type,
                headers["User-Agent"][:40],
            )
            try:
                status_code, text = self._perform_http_get(url, headers)
                if status_code == 404:
                    raise HTTPNotFoundError(f"HTTP 404 Not Found for URL: {url}")
                if status_code in RETRYABLE_STATUS_CODES:
                    raise HTTPRequestError(f"Retryable HTTP {status_code} for URL: {url}")
                if status_code >= 400:
                    raise HTTPRequestError(f"HTTP {status_code} error for URL: {url}")
                return text
            except HTTPNotFoundError:
                raise
            except (requests.Timeout, httpx.TimeoutException) as exc:
                last_exc = NetworkTimeoutError(f"Timeout fetching {url}: {exc}")
                logger.warning("Timeout on attempt %d/%d for %s", attempt + 1, self.max_retries, url)
            except (requests.RequestException, httpx.HTTPError, HTTPRequestError) as exc:
                last_exc = exc if isinstance(exc, HTTPRequestError) else HTTPRequestError(str(exc))
                logger.warning(
                    "Request error on attempt %d/%d for %s: %s",
                    attempt + 1,
                    self.max_retries,
                    url,
                    exc,
                )

            if attempt < self.max_retries - 1:
                delay = self.backoff_base_seconds * (2**attempt)
                logger.debug("Backing off %.2fs before retry for %s", delay, url)
                self._sleep(delay)

        if isinstance(last_exc, NetworkTimeoutError):
            raise last_exc
        raise HTTPRequestError(f"Failed to fetch {url} after {self.max_retries} attempts: {last_exc}")

    def _perform_http_get(self, url: str, headers: dict[str, str]) -> tuple[int, str]:
        is_loopback = (urlparse(url).hostname or "").lower() in {"127.0.0.1", "localhost", "::1"}
        if self.client_type == "httpx":
            with httpx.Client(
                timeout=self.timeout,
                follow_redirects=True,
                trust_env=not is_loopback,
            ) as client:
                response = client.get(url, headers=headers)
                return response.status_code, response.text

        kwargs = {"proxies": {"http": "", "https": ""}} if is_loopback else {}
        response = self._requests_session.get(url, headers=headers, timeout=self.timeout, **kwargs)
        return response.status_code, response.text

    @staticmethod
    def _read_local_file(parsed) -> str:
        raw_path = unquote(parsed.path)
        if re.match(r"^/[A-Za-z]:", raw_path):
            raw_path = raw_path[1:]
        file_path = Path(raw_path)
        if not file_path.exists():
            raise HTTPNotFoundError(f"Local mock HTML file not found: {file_path}")
        return file_path.read_text(encoding="utf-8")

    @staticmethod
    def parse_price(raw_text: str | float | int) -> tuple[float, str | None]:
        """Parse price string like '$1,299.99' or 'EUR 49.50' into (float, currency_code)."""
        if isinstance(raw_text, (int, float)):
            return round(float(raw_text), 2), None

        cleaned = raw_text.strip()
        detected_currency: str | None = None
        for symbol, code in CURRENCY_SYMBOLS.items():
            if symbol in cleaned:
                detected_currency = code
                break

        if detected_currency is None:
            code_match = re.search(r"\b(USD|EUR|GBP|INR|JPY)\b", cleaned.upper())
            if code_match:
                detected_currency = code_match.group(1)

        match = re.search(r"(\d[\d,]*\.?\d*)", cleaned)
        if not match:
            raise HTMLStructureError(f"Could not extract numeric price from: {raw_text!r}")
        numeric = float(match.group(1).replace(",", ""))
        return round(numeric, 2), detected_currency
