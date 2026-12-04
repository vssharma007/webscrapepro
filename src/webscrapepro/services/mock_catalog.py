"""Deterministic 24-product catalog across 3 distinct mock HTML schemas."""

from __future__ import annotations

import html
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class MockProductSpec:
    """Definition of a mock e-commerce product."""

    slug: str
    site: str
    name: str
    sku: str
    category: str
    current_price: float
    original_price: float
    currency: str = "USD"
    in_stock: bool = True


MOCK_CATALOG: tuple[MockProductSpec, ...] = (
    # --- TechMart (8 products: microdata + CSS classes) ---
    MockProductSpec("tm-101", "techmart", "Sony WH-1000XM5 Wireless Headphones", "TM-SNY-XM5", "Audio", 298.00, 399.99),
    MockProductSpec("tm-102", "techmart", "Logitech MX Master 3S Mouse", "TM-LOG-MX3S", "Peripherals", 84.99, 99.99),
    MockProductSpec("tm-103", "techmart", "Dell UltraSharp 27 4K Monitor", "TM-DEL-U2723", "Monitors", 469.00, 579.99),
    MockProductSpec("tm-104", "techmart", "Samsung 990 PRO 2TB NVMe SSD", "TM-SAM-990P2", "Storage", 149.99, 189.99),
    MockProductSpec("tm-105", "techmart", "Keychron Q1 Pro Mechanical Keyboard", "TM-KEY-Q1PRO", "Peripherals", 174.00, 199.00),
    MockProductSpec("tm-106", "techmart", "Apple MacBook Air 13 M3 16GB", "TM-APL-MBA13", "Laptops", 1049.00, 1299.00),
    MockProductSpec("tm-107", "techmart", "Anker Prime 100W GaN Charger", "TM-ANK-100W", "Accessories", 59.99, 84.99),
    MockProductSpec("tm-108", "techmart", "ASUS ROG Swift 32 OLED Gaming Monitor", "TM-ASU-PG32", "Monitors", 1149.00, 1299.99),
    # --- ShopSphere (8 products: JSON-LD + data-* attributes) ---
    MockProductSpec("ss-201", "shopsphere", "Bose QuietComfort Ultra Earbuds", "SS-BOS-QCU", "Audio", 229.00, 299.00),
    MockProductSpec("ss-202", "shopsphere", "AMD Ryzen 7 7800X3D Desktop CPU", "SS-AMD-78X3D", "Components", 359.00, 449.00),
    MockProductSpec("ss-203", "shopsphere", "Corsair Vengeance 32GB DDR5-6000", "SS-COR-DDR5", "Components", 99.99, 124.99),
    MockProductSpec("ss-204", "shopsphere", "LG C4 48-Inch 4K Smart OLED TV", "SS-LGC-48C4", "Displays", 996.99, 1399.99),
    MockProductSpec("ss-205", "shopsphere", "Synology DS923+ 4-Bay NAS", "SS-SYN-923P", "Storage", 549.99, 599.99),
    MockProductSpec("ss-206", "shopsphere", "Elgato Stream Deck MK.2", "SS-ELG-SDMK2", "Streaming", 119.99, 149.99),
    MockProductSpec("ss-207", "shopsphere", "TP-Link Deco XE75 Wi-Fi 6E Mesh", "SS-TPL-XE75", "Networking", 239.99, 299.99),
    MockProductSpec("ss-208", "shopsphere", "Razer DeathAdder V3 Pro Wireless", "SS-RAZ-DAV3", "Peripherals", 114.99, 149.99, in_stock=False),
    # --- GadgetBazaar (8 products: dl/dt/dd specs + price-box) ---
    MockProductSpec("gb-301", "gadgetbazaar", "Nintendo Switch OLED Model", "GB-NIN-SWOL", "Gaming", 299.99, 349.99),
    MockProductSpec("gb-302", "gadgetbazaar", "Kindle Paperwhite Signature 32GB", "GB-AMZ-KPW32", "Tablets", 159.99, 189.99),
    MockProductSpec("gb-303", "gadgetbazaar", "DJI Mini 4 Pro Fly More Combo", "GB-DJI-M4PRO", "Drones", 959.00, 1099.00),
    MockProductSpec("gb-304", "gadgetbazaar", "GoPro HERO13 Black Action Camera", "GB-GPR-H13B", "Cameras", 349.99, 399.99),
    MockProductSpec("gb-305", "gadgetbazaar", "Garmin Forerunner 265 GPS Watch", "GB-GAR-FR265", "Wearables", 389.99, 449.99),
    MockProductSpec("gb-306", "gadgetbazaar", "Sonos Era 300 Spatial Speaker", "GB-SON-ERA3", "Audio", 379.00, 449.00),
    MockProductSpec("gb-307", "gadgetbazaar", "Shure MV7+ Podcast Microphone", "GB-SHU-MV7P", "Audio", 249.00, 279.00),
    MockProductSpec("gb-308", "gadgetbazaar", "Crucial X10 Pro 2TB Portable SSD", "GB-CRU-X10P2", "Storage", 164.99, 209.99),
)


def render_techmart_html(spec: MockProductSpec) -> str:
    """Render Schema 1 (microdata + CSS classes) HTML for a product."""
    avail_url = "https://schema.org/InStock" if spec.in_stock else "https://schema.org/OutOfStock"
    avail_label = "In Stock" if spec.in_stock else "Out of Stock"
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>{html.escape(spec.name)} | TechMart</title></head>
<body>
  <nav class="tm-breadcrumb">
    <a href="/techmart/index.html">TechMart</a> &gt;
    <span class="tm-category">{html.escape(spec.category)}</span>
  </nav>
  <article itemscope itemtype="https://schema.org/Product" class="tm-product">
    <h1 itemprop="name">{html.escape(spec.name)}</h1>
    <div class="tm-sku">SKU: <span itemprop="sku" content="{html.escape(spec.sku)}">{html.escape(spec.sku)}</span></div>
    <div itemprop="offers" itemscope itemtype="https://schema.org/Offer" class="tm-pricing">
      <meta itemprop="priceCurrency" content="{html.escape(spec.currency)}" />
      <span class="tm-price" itemprop="price" content="{spec.current_price:.2f}">${spec.current_price:,.2f}</span>
      <span class="tm-was-price">${spec.original_price:,.2f}</span>
      <link itemprop="availability" href="{avail_url}" />
      <span class="tm-stock-label">{avail_label}</span>
    </div>
  </article>
</body>
</html>
"""


def render_shopsphere_html(spec: MockProductSpec) -> str:
    """Render Schema 2 (JSON-LD + data-* attributes) HTML for a product."""
    ld_data = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": spec.name,
        "sku": spec.sku,
        "category": spec.category,
        "offers": {
            "@type": "Offer",
            "price": f"{spec.current_price:.2f}",
            "priceCurrency": spec.currency,
            "availability": (
                "https://schema.org/InStock" if spec.in_stock else "https://schema.org/OutOfStock"
            ),
        },
    }
    stock_flag = "true" if spec.in_stock else "false"
    stock_text = "Available Today" if spec.in_stock else "Currently Out of Stock"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{html.escape(spec.name)} — ShopSphere</title>
  <script type="application/ld+json">{json.dumps(ld_data, indent=2)}</script>
</head>
<body>
  <main class="ss-product-card"
        data-sku="{html.escape(spec.sku)}"
        data-category="{html.escape(spec.category)}"
        data-name="{html.escape(spec.name)}"
        data-price="{spec.current_price:.2f}">
    <header class="ss-header"><h2>{html.escape(spec.name)}</h2></header>
    <div class="ss-price-row">
      <strong class="ss-sale-price">{spec.currency} {spec.current_price:,.2f}</strong>
      <del class="ss-list-price">${spec.original_price:,.2f}</del>
    </div>
    <span class="ss-stock-badge" data-in-stock="{stock_flag}">{stock_text}</span>
  </main>
</body>
</html>
"""


def render_gadgetbazaar_html(spec: MockProductSpec) -> str:
    """Render Schema 3 (dl/dt/dd specs + price-box) HTML for a product."""
    avail_text = "In Stock — Ready to ship" if spec.in_stock else "Out of stock"
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>{html.escape(spec.name)} | GadgetBazaar</title></head>
<body>
  <section id="gb-product-detail" data-currency="{html.escape(spec.currency)}">
    <h1 class="gb-title">{html.escape(spec.name)}</h1>
    <div class="gb-price-box">
      <span class="gb-current-price">${spec.current_price:,.2f}</span>
      <span class="gb-mrp">${spec.original_price:,.2f}</span>
    </div>
    <p class="gb-availability-text">{avail_text}</p>
    <dl class="gb-specs">
      <dt>SKU</dt><dd>{html.escape(spec.sku)}</dd>
      <dt>Category</dt><dd>{html.escape(spec.category)}</dd>
      <dt>Seller</dt><dd>GadgetBazaar Official</dd>
    </dl>
  </section>
</body>
</html>
"""


RENDERERS = {
    "techmart": render_techmart_html,
    "shopsphere": render_shopsphere_html,
    "gadgetbazaar": render_gadgetbazaar_html,
}


def generate_mock_html_files(mock_sites_dir: Path) -> list[Path]:
    """Write all 24 mock product HTML pages into mock_sites/<site>/<slug>.html."""
    created: list[Path] = []
    for spec in MOCK_CATALOG:
        site_dir = mock_sites_dir / spec.site
        site_dir.mkdir(parents=True, exist_ok=True)
        out_path = site_dir / f"{spec.slug}.html"
        out_path.write_text(RENDERERS[spec.site](spec), encoding="utf-8")
        created.append(out_path)
    return created
