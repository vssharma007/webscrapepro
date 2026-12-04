"""Three site-specific scraper adapters with distinct HTML parsing strategies."""

from __future__ import annotations

import json
import re
from bs4 import BeautifulSoup

from webscrapepro.scrapers.base import BaseScraper, ScrapedProductData
from webscrapepro.scrapers.exceptions import HTMLStructureError


class TechMartAdapter(BaseScraper):
    """Schema 1: Semantic HTML5 + schema.org microdata (itemprop) + CSS classes."""

    site_name = "techmart"

    def extract_product_data(self, url: str) -> ScrapedProductData:
        html = self.fetch_html(url)
        return self.parse_html(html, url)

    def parse_html(self, html: str, url: str) -> ScrapedProductData:
        soup = BeautifulSoup(html, "lxml")
        root = soup.select_one('[itemscope][itemtype*="Product"]')
        if root is None:
            raise HTMLStructureError(f"TechMart schema root [itemscope][Product] missing at {url}")

        name_el = root.select_one('[itemprop="name"]')
        price_el = root.select_one('[itemprop="price"]')
        if name_el is None or price_el is None:
            raise HTMLStructureError(f"TechMart required microdata fields missing at {url}")

        name = name_el.get_text(strip=True)
        if not name:
            raise HTMLStructureError(f"TechMart product name empty at {url}")

        raw_price = price_el.get("content") or price_el.get_text(strip=True)
        price, detected_currency = self.parse_price(str(raw_price))

        currency_el = root.select_one('[itemprop="priceCurrency"]')
        currency = (
            (currency_el.get("content") or currency_el.get_text(strip=True))
            if currency_el
            else (detected_currency or "USD")
        ).upper()

        was_el = root.select_one(".tm-was-price")
        original_price: float | None = None
        if was_el and was_el.get_text(strip=True):
            original_price, _ = self.parse_price(was_el.get_text(strip=True))

        sku_el = root.select_one('[itemprop="sku"]')
        sku = (sku_el.get("content") or sku_el.get_text(strip=True)) if sku_el else None

        cat_el = soup.select_one("nav.tm-breadcrumb .tm-category")
        category = cat_el.get_text(strip=True) if cat_el else None

        avail_el = root.select_one('[itemprop="availability"]')
        in_stock = True
        if avail_el is not None:
            avail_text = (
                (avail_el.get("href") or "")
                + " "
                + (avail_el.get("content") or "")
                + " "
                + avail_el.get_text(strip=True)
            ).lower()
            in_stock = "outofstock" not in avail_text and "out of stock" not in avail_text

        return ScrapedProductData(
            name=name,
            price=price,
            currency=currency,
            original_price=original_price,
            in_stock=in_stock,
            sku=sku,
            category=category,
            url=url,
        )


class ShopSphereAdapter(BaseScraper):
    """Schema 2: Embedded JSON-LD script block paired with data-* attributes."""

    site_name = "shopsphere"

    def extract_product_data(self, url: str) -> ScrapedProductData:
        html = self.fetch_html(url)
        return self.parse_html(html, url)

    def parse_html(self, html: str, url: str) -> ScrapedProductData:
        soup = BeautifulSoup(html, "lxml")
        card = soup.select_one(".ss-product-card")
        ld_script = soup.select_one('script[type="application/ld+json"]')

        if card is None or ld_script is None or not ld_script.string:
            raise HTMLStructureError(f"ShopSphere JSON-LD or .ss-product-card missing at {url}")

        try:
            payload = json.loads(ld_script.string)
        except json.JSONDecodeError as exc:
            raise HTMLStructureError(f"ShopSphere invalid JSON-LD at {url}: {exc}") from exc

        if isinstance(payload, list):
            payload = next((item for item in payload if item.get("@type") == "Product"), {})

        name = str(payload.get("name", "")).strip() or str(card.get("data-name", "")).strip()
        offers = payload.get("offers") if isinstance(payload.get("offers"), dict) else {}
        raw_price = offers.get("price") or card.get("data-price")
        if not name or raw_price is None:
            raise HTMLStructureError(f"ShopSphere product name or price missing at {url}")

        price, detected_currency = self.parse_price(str(raw_price))
        currency = str(offers.get("priceCurrency") or detected_currency or "USD").upper()

        list_price_el = card.select_one(".ss-list-price")
        original_price: float | None = None
        if list_price_el and list_price_el.get_text(strip=True):
            original_price, _ = self.parse_price(list_price_el.get_text(strip=True))

        sku = str(payload.get("sku") or card.get("data-sku") or "").strip() or None
        category = str(payload.get("category") or card.get("data-category") or "").strip() or None

        avail = str(offers.get("availability", "")).lower()
        stock_badge = card.select_one(".ss-stock-badge")
        badge_attr = str(stock_badge.get("data-in-stock", "")).lower() if stock_badge else ""
        in_stock = True
        if "outofstock" in avail or badge_attr == "false":
            in_stock = False

        return ScrapedProductData(
            name=name,
            price=price,
            currency=currency,
            original_price=original_price,
            in_stock=in_stock,
            sku=sku,
            category=category,
            url=url,
        )


class GadgetBazaarAdapter(BaseScraper):
    """Schema 3: Definition-list (<dl>/<dt>/<dd>) specs + structured price box."""

    site_name = "gadgetbazaar"

    def extract_product_data(self, url: str) -> ScrapedProductData:
        html = self.fetch_html(url)
        return self.parse_html(html, url)

    def parse_html(self, html: str, url: str) -> ScrapedProductData:
        soup = BeautifulSoup(html, "lxml")
        panel = soup.select_one("section#gb-product-detail")
        if panel is None:
            raise HTMLStructureError(f"GadgetBazaar #gb-product-detail container missing at {url}")

        title_el = panel.select_one("h1.gb-title")
        price_el = panel.select_one(".gb-price-box .gb-current-price")
        if title_el is None or price_el is None:
            raise HTMLStructureError(f"GadgetBazaar title or price element missing at {url}")

        name = title_el.get_text(strip=True)
        if not name:
            raise HTMLStructureError(f"GadgetBazaar product title empty at {url}")

        price, detected_currency = self.parse_price(price_el.get_text(strip=True))
        currency = (detected_currency or panel.get("data-currency") or "USD").upper()

        mrp_el = panel.select_one(".gb-price-box .gb-mrp")
        original_price: float | None = None
        if mrp_el and mrp_el.get_text(strip=True):
            original_price, _ = self.parse_price(mrp_el.get_text(strip=True))

        specs: dict[str, str] = {}
        dl = panel.select_one("dl.gb-specs")
        if dl is not None:
            for dt, dd in zip(dl.select("dt"), dl.select("dd")):
                key = re.sub(r"[^a-z0-9]+", "_", dt.get_text(strip=True).lower()).strip("_")
                specs[key] = dd.get_text(strip=True)

        sku = specs.get("sku") or specs.get("model_code")
        category = specs.get("category") or specs.get("department")

        avail_el = panel.select_one(".gb-availability-text")
        in_stock = True
        if avail_el is not None:
            text_lower = avail_el.get_text(strip=True).lower()
            if "out of stock" in text_lower or "unavailable" in text_lower:
                in_stock = False

        return ScrapedProductData(
            name=name,
            price=price,
            currency=currency,
            original_price=original_price,
            in_stock=in_stock,
            sku=sku,
            category=category,
            url=url,
        )
