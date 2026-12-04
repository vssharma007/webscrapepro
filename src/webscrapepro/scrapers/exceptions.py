"""Custom exception hierarchy for WebScrapePro scrapers."""

from __future__ import annotations


class ScraperError(Exception):
    """Base exception for all scraping failures."""


class HTTPNotFoundError(ScraperError):
    """Raised when a target product URL returns HTTP 404."""


class NetworkTimeoutError(ScraperError):
    """Raised when HTTP requests time out after all retry attempts."""


class HTTPRequestError(ScraperError):
    """Raised on non-404 HTTP errors or connection failures after retries."""


class HTMLStructureError(ScraperError):
    """Raised when expected HTML selectors or schema fields are missing/changed."""
