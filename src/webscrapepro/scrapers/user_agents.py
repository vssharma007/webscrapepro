"""Rotating User-Agent header pool for polite web scraping."""

from __future__ import annotations

import itertools
import threading
from typing import Iterable


DEFAULT_USER_AGENTS: tuple[str, ...] = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:127.0) Gecko/20100101 Firefox/127.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_4) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Ubuntu; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
)


class UserAgentPool:
    """Thread-safe rotating User-Agent pool."""

    def __init__(self, user_agents: Iterable[str] | None = None) -> None:
        agents = tuple(user_agents or DEFAULT_USER_AGENTS)
        if not agents:
            raise ValueError("UserAgentPool requires at least one User-Agent string.")
        self._agents = agents
        self._cycle = itertools.cycle(self._agents)
        self._lock = threading.Lock()

    def next(self) -> str:
        """Return the next User-Agent string in rotation."""
        with self._lock:
            return next(self._cycle)

    def build_headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        """Build realistic HTTP request headers with a rotated User-Agent."""
        headers = {
            "User-Agent": self.next(),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Connection": "keep-alive",
        }
        if extra:
            headers.update(extra)
        return headers

    def __len__(self) -> int:
        return len(self._agents)
