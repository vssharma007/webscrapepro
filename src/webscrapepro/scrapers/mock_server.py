"""Local HTTP server for serving mock e-commerce HTML pages safely offline."""

from __future__ import annotations

import functools
import threading
from contextlib import contextmanager
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


@contextmanager
def serve_mock_sites(root_dir: Path, host: str = "127.0.0.1", port: int = 0) -> Iterator[str]:
    """Start a temporary local HTTP server for mock_sites and yield its base URL."""
    handler = functools.partial(_QuietHandler, directory=str(root_dir.resolve()))
    server = ThreadingHTTPServer((host, port), handler)
    actual_port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://{host}:{actual_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)
