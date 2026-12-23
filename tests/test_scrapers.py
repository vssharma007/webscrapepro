"""Tests for all 3 site adapters, HTTP mocking via responses, and 3 failure modes."""

from __future__ import annotations

from pathlib import Path

import pytest
import requests
import responses

from webscrapepro.scrapers.adapters import (
    GadgetBazaarAdapter,
    ShopSphereAdapter,
    TechMartAdapter,
)
from webscrapepro.scrapers.exceptions import (
    HTMLStructureError,
    HTTPNotFoundError,
    HTTPRequestError,
    NetworkTimeoutError,
)
from webscrapepro.scrapers.mock_server import serve_mock_sites
from webscrapepro.scrapers.registry import create_adapter, infer_adapter_from_url
from webscrapepro.services.mock_catalog import (
    MockProductSpec,
    generate_mock_html_files,
    render_gadgetbazaar_html,
    render_shopsphere_html,
    render_techmart_html,
)


@responses.activate
def test_techmart_adapter_parses_microdata(fast_rate_limiter) -> None:
    spec = MockProductSpec("tm-1", "techmart", "Sony Headphones", "SKU-TM1", "Audio", 298.0, 399.99)
    url = "https://techmart.example/tm-1"
    responses.add(responses.GET, url, body=render_techmart_html(spec), status=200)

    adapter = TechMartAdapter(rate_limiter=fast_rate_limiter, backoff_base_seconds=0.01, sleep_fn=lambda _: None)
    data = adapter.extract_product_data(url)

    assert data.name == "Sony Headphones"
    assert data.price == 298.00
    assert data.original_price == 399.99
    assert data.currency == "USD"
    assert data.sku == "SKU-TM1"
    assert data.category == "Audio"
    assert data.in_stock is True


@responses.activate
def test_shopsphere_adapter_parses_json_ld_and_out_of_stock(fast_rate_limiter) -> None:
    spec = MockProductSpec(
        "ss-1", "shopsphere", "Razer Mouse", "SKU-SS1", "Peripherals", 114.99, 149.99, in_stock=False
    )
    url = "https://shopsphere.example/ss-1"
    responses.add(responses.GET, url, body=render_shopsphere_html(spec), status=200)

    adapter = ShopSphereAdapter(rate_limiter=fast_rate_limiter, backoff_base_seconds=0.01, sleep_fn=lambda _: None)
    data = adapter.extract_product_data(url)

    assert data.name == "Razer Mouse"
    assert data.price == 114.99
    assert data.original_price == 149.99
    assert data.sku == "SKU-SS1"
    assert data.category == "Peripherals"
    assert data.in_stock is False


@responses.activate
def test_gadgetbazaar_adapter_parses_dl_specs(fast_rate_limiter) -> None:
    spec = MockProductSpec("gb-1", "gadgetbazaar", "Nintendo Switch OLED", "SKU-GB1", "Gaming", 299.99, 349.99)
    url = "https://gadgetbazaar.example/gb-1"
    responses.add(responses.GET, url, body=render_gadgetbazaar_html(spec), status=200)

    adapter = GadgetBazaarAdapter(rate_limiter=fast_rate_limiter, backoff_base_seconds=0.01, sleep_fn=lambda _: None)
    data = adapter.extract_product_data(url)

    assert data.name == "Nintendo Switch OLED"
    assert data.price == 299.99
    assert data.original_price == 349.99
    assert data.sku == "SKU-GB1"
    assert data.category == "Gaming"
    assert data.in_stock is True


@responses.activate
def test_failure_mode_http_404_fails_without_retry(fast_rate_limiter) -> None:
    url = "https://techmart.example/missing"
    responses.add(responses.GET, url, status=404)

    adapter = TechMartAdapter(
        rate_limiter=fast_rate_limiter,
        max_retries=3,
        backoff_base_seconds=0.01,
        sleep_fn=lambda _: None,
    )
    with pytest.raises(HTTPNotFoundError):
        adapter.extract_product_data(url)

    assert len(responses.calls) == 1


@responses.activate
def test_failure_mode_network_timeout_retries_with_backoff(fast_rate_limiter) -> None:
    url = "https://techmart.example/slow"
    for _ in range(3):
        responses.add(responses.GET, url, body=requests.Timeout("Read timed out"))

    sleeps: list[float] = []
    adapter = TechMartAdapter(
        rate_limiter=fast_rate_limiter,
        max_retries=3,
        backoff_base_seconds=0.5,
        sleep_fn=sleeps.append,
    )
    with pytest.raises(NetworkTimeoutError):
        adapter.extract_product_data(url)

    assert len(responses.calls) == 3
    assert sleeps == [0.5, 1.0]


@responses.activate
def test_retry_recovers_after_transient_503(fast_rate_limiter) -> None:
    spec = MockProductSpec("tm-1", "techmart", "Recovered Item", "SKU-R", "Audio", 99.0, 129.0)
    url = "https://techmart.example/flaky"
    responses.add(responses.GET, url, status=503)
    responses.add(responses.GET, url, body=render_techmart_html(spec), status=200)

    adapter = TechMartAdapter(
        rate_limiter=fast_rate_limiter,
        max_retries=3,
        backoff_base_seconds=0.01,
        sleep_fn=lambda _: None,
    )
    data = adapter.extract_product_data(url)
    assert data.name == "Recovered Item"
    assert data.price == 99.0


@responses.activate
def test_failure_mode_html_structure_change(fast_rate_limiter) -> None:
    url = "https://shopsphere.example/changed-layout"
    responses.add(
        responses.GET,
        url,
        body="<html><body><div class='new-redesign'>Broken schema</div></body></html>",
        status=200,
    )
    adapter = ShopSphereAdapter(rate_limiter=fast_rate_limiter, sleep_fn=lambda _: None)
    with pytest.raises(HTMLStructureError):
        adapter.extract_product_data(url)


@responses.activate
def test_http_500_exhausts_retries(fast_rate_limiter) -> None:
    url = "https://gadgetbazaar.example/error"
    for _ in range(2):
        responses.add(responses.GET, url, status=500)

    adapter = GadgetBazaarAdapter(
        rate_limiter=fast_rate_limiter,
        max_retries=2,
        backoff_base_seconds=0.01,
        sleep_fn=lambda _: None,
    )
    with pytest.raises(HTTPRequestError):
        adapter.extract_product_data(url)


def test_httpx_client_with_local_mock_server(tmp_path: Path, fast_rate_limiter) -> None:
    generate_mock_html_files(tmp_path)
    with serve_mock_sites(tmp_path) as base_url:
        adapter = create_adapter("techmart", rate_limiter=fast_rate_limiter, client_type="httpx")
        data = adapter.extract_product_data(f"{base_url}/techmart/tm-101.html")
        assert data.name == "Sony WH-1000XM5 Wireless Headphones"
        assert data.price == 298.00

        with pytest.raises(HTTPNotFoundError):
            adapter.extract_product_data(f"{base_url}/techmart/does-not-exist.html")


def test_registry_and_url_inference() -> None:
    assert infer_adapter_from_url("https://www.techmart.example/item") == "techmart"
    assert infer_adapter_from_url("https://shopsphere.local/item") == "shopsphere"
    assert infer_adapter_from_url("https://gadgetbazaar.local/item") == "gadgetbazaar"
    assert infer_adapter_from_url("https://unknown.example/item") is None
    with pytest.raises(ValueError):
        create_adapter("nonexistent")
