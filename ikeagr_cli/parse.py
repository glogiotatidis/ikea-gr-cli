"""Pure normalization of www.ikea.gr payloads.

Functions here take HTML text or decoded JSON and return plain Python values.
They do not perform I/O, read the clock, or raise on a missing field.
Selectors for ikea.gr live here; if the markup changes, only this file changes.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

BASE_URL = "https://www.ikea.gr"

_ARTICLE_IN_URL = re.compile(r"/(\d{8})(?:[/?#]|$)")
_AMOUNT = re.compile(r"€\s*(\d[\d\s.]*?,\s*\d{2}|\d[\d\s.]*\.\d{2}|\d+)")


def clean(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text or None


def money(value: Any) -> Optional[float]:
    """Parse a number or a locale money string ('1.234,56 €') into a float."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = (clean(value) or "").replace("€", "").replace("\xa0", "")
    text = re.sub(r"[^\d,.\-]", "", text)
    if not text:
        return None
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def absolute(url: Any) -> Optional[str]:
    text = clean(url)
    if not text:
        return None
    if not text.startswith(("http://", "https://")):
        text = urljoin(BASE_URL + "/", text)
    parts = urlsplit(text)
    host = parts.hostname or ""
    port = parts.port
    if (parts.scheme, port) in {("https", 443), ("http", 80)}:
        port = None
    netloc = host if port is None else f"{host}:{port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def normalize_sku(value: Any) -> Optional[str]:
    """Article number from '795.616.63', '79561663', or a product URL."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    match = _ARTICLE_IN_URL.search(text)
    if match:
        return match.group(1)
    digits = re.sub(r"\D", "", text)
    if digits and digits == text.replace(".", "").replace(" ", ""):
        return digits
    return None


def article_number(sku: Any) -> Optional[str]:
    """'79561663' -> '795.616.63' (IKEA's 3-3-2 display grouping)."""
    digits = normalize_sku(sku)
    if not digits:
        return None
    if len(digits) == 8:
        return f"{digits[:3]}.{digits[3:6]}.{digits[6:]}"
    return digits


def _soup(html_text: Any) -> BeautifulSoup:
    return BeautifulSoup(html_text or "", "html.parser")


def _json_attr(element: Any) -> Any:
    """JSON in a data-* attribute (BeautifulSoup already unescapes entities)."""
    if element is None:
        return None
    raw = element if isinstance(element, str) else None
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _loads_hash(raw: Any) -> Any:
    if not isinstance(raw, str):
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def parse_search_tiles(html_text: str) -> list[dict[str, Any]]:
    """Product tiles from a search/category page (or the endless-scroll fragment)."""
    soup = _soup(html_text)
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for container in soup.select(".at-product-tile-container"):
        tile = container.select_one("[data-product-data]")
        rows = _loads_hash(tile.get("data-product-data")) if tile else None
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            continue
        row = rows[0]
        sku = clean(row.get("productRetailerPartNo"))
        title = clean(row.get("productTitle"))
        if not sku or not title or sku in seen:
            continue
        seen.add(sku)

        url = None
        anchor = container.select_one("a.at-product-tile__url")
        if anchor is not None:
            url = absolute(anchor.get("href"))
        if url is None:
            for link in container.find_all("a", href=True):
                if _ARTICLE_IN_URL.search(link.get("href") or ""):
                    url = absolute(link.get("href"))
                    break

        brand = clean(anchor.get_text(" ", strip=True)) if anchor is not None else None
        if brand == title:
            brand = None
        name = f"{brand} {title}" if brand else title

        image = None
        for img in container.find_all("img"):
            src = img.get("src") or img.get("data-src")
            if src and sku in src:
                image = absolute(src)
                break
            if src and image is None:
                image = absolute(src)

        available: Optional[bool] = None
        for plugin in container.find_all(attrs={"data-plugin-addtocart": True}):
            opts = _loads_hash(plugin.get("data-plugin-addtocart"))
            if isinstance(opts, dict) and clean(opts.get("SKU")) == sku:
                remaining = opts.get("RemainingStock")
                available = remaining is None or (isinstance(remaining, (int, float)) and remaining > 0)
                break
        if available is None:
            for plugin in container.find_all(attrs={"data-plugin-stocksubscription": True}):
                opts = _loads_hash(plugin.get("data-plugin-stocksubscription"))
                if isinstance(opts, dict) and clean(opts.get("SKU")) == sku:
                    available = False
                    break

        results.append(
            {
                "id": sku,
                "article_number": article_number(sku),
                "name": name,
                "brand": brand,
                "price": money(row.get("productPriceAmount")),
                "original_price": money(row.get("productOriginalPriceAmount")),
                "currency": clean(row.get("productPriceCurrency")) or "EUR",
                "category": clean(row.get("productCategory")),
                "url": url,
                "image": image,
                "available": available,
            }
        )
    return results


def _json_ld_product(soup: BeautifulSoup) -> Optional[dict[str, Any]]:
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        data = _loads_hash(script.get_text())
        candidates = data if isinstance(data, list) else [data]
        for candidate in candidates:
            if isinstance(candidate, dict) and candidate.get("@type") == "Product":
                return candidate
    return None


def parse_product(html_text: str) -> Optional[dict[str, Any]]:
    """One product detail page -> public product dict, or None if not a product page."""
    soup = _soup(html_text)
    ld = _json_ld_product(soup)
    if ld is None:
        return None
    sku = clean(ld.get("sku")) or normalize_sku(ld.get("@id") or ld.get("url"))
    if not sku:
        return None

    offers = ld.get("offers") if isinstance(ld.get("offers"), dict) else {}
    availability = clean(offers.get("availability")) or ""
    in_stock: Optional[bool] = None
    if availability.endswith("InStock"):
        in_stock = True
    elif "OutOfStock" in availability:
        in_stock = False

    brand_raw = ld.get("brand")
    brand = clean(brand_raw.get("name")) if isinstance(brand_raw, dict) else clean(brand_raw)

    category = None
    breadcrumb: list[str] = []
    meta_category = soup.find("meta", attrs={"property": "product:category"})
    if meta_category is not None:
        category = clean(meta_category.get("content"))
        if category:
            breadcrumb = [clean(part) or "" for part in category.split(">")]
            breadcrumb = [part for part in breadcrumb if part]
            if breadcrumb and breadcrumb[0] in {"Όλα τα προϊόντα", "All products"}:
                breadcrumb = breadcrumb[1:]

    original_price = None
    for element in soup.find_all(attrs={"data-product-data": True}):
        rows = _loads_hash(element.get("data-product-data"))
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            if clean(rows[0].get("productRetailerPartNo")) == sku:
                original_price = money(rows[0].get("productOriginalPriceAmount"))
                break

    images_raw = ld.get("image") if isinstance(ld.get("image"), list) else []
    images = [absolute(value) for value in images_raw]
    images = [value for value in images if value]

    return {
        "id": sku,
        "article_number": article_number(sku),
        "name": clean(ld.get("name")),
        "brand": brand,
        "price": money(offers.get("price")),
        "original_price": original_price,
        "currency": clean(offers.get("priceCurrency")) or "EUR",
        "category": category,
        "breadcrumb": breadcrumb,
        "url": absolute(ld.get("url")),
        "image": images[0] if images else None,
        "images": images,
        "in_stock": in_stock,
        "description": clean(ld.get("description")),
    }


def parse_availability(html_text: str) -> list[dict[str, Any]]:
    """StoresAvailability fragment -> one row per store."""
    soup = _soup(html_text)
    rows: list[dict[str, Any]] = []
    for item in soup.select(".list-view-item"):
        title_el = item.select_one(".list-view-item__title")
        label_el = item.select_one(".status__label") or item.select_one(
            ".list-view-item__quantity-label"
        )
        status = clean(item.get("data-message")) or (
            clean(label_el.get_text(" ", strip=True)) if label_el else None
        )
        name = clean(item.get("data-text")) or (
            clean(title_el.get_text(" ", strip=True)) if title_el else None
        )
        if not name or not status:
            continue  # the modal header row has no status/data-message
        desc_el = item.select_one(".list-view-item__description")
        address = clean(desc_el.get_text(" ", strip=True)) if desc_el else None
        if address and status and address.endswith(status):
            address = clean(address[: -len(status)]) or None
        rows.append({"name": name, "address": address, "status": status})
    return rows


def parse_stores(html_text: str) -> list[dict[str, Any]]:
    """Stores page -> [{name, address}] from the at-border-box store cards."""
    soup = _soup(html_text)
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for box in soup.select(".tabs__panel .at-border-box, .at-border-box-wrap .at-border-box"):
        heading = box.find(["h4", "h3"])
        name = clean(heading.get_text(" ", strip=True)) if heading else None
        if not name or name in seen:
            continue
        seen.add(name)
        text = clean(box.get_text(" ", strip=True)) or ""
        address = clean(text[len(name):].strip()) if text.startswith(name) else None
        rows.append({"name": name, "address": address or None})
    if not rows:  # markup moved: fall back to any store-title headings
        for heading in soup.find_all("h4"):
            name = clean(heading.get_text(" ", strip=True))
            if name and name.startswith("IKEA") and name not in seen:
                seen.add(name)
                rows.append({"name": name, "address": None})
    return rows


def _totals(soup: BeautifulSoup) -> dict[str, Any]:
    totals: dict[str, Any] = {
        "subtotal_ex_vat": None,
        "vat_amount": None,
        "total_inc_vat": None,
        "shipping_calculated": None,
    }
    marker = None
    for element in soup.find_all(string=lambda s: s and ("Σύνολο παραγγελίας" in s or "Order total" in s)):
        marker = element
        break
    if marker is None:
        return totals
    container = marker
    for _ in range(4):
        if container.parent is None:
            break
        container = container.parent
    text = clean(container.get_text(" ", strip=True)) or ""
    # Anchor after the ex-VAT label: ancestors above the totals block also
    # contain per-item prices, which would shift the amount order.
    label = re.search(r"(?:χωρίς Φ\.Π\.Α|excl\. VAT|without VAT)", text)
    if label:
        text = text[label.start():]
    amounts: list[float] = []
    for match in _AMOUNT.finditer(text):
        value = money(match.group(1))
        if value is not None and (not amounts or amounts[-1] != value):
            amounts.append(value)
    if len(amounts) >= 3:
        totals["subtotal_ex_vat"], totals["vat_amount"], totals["total_inc_vat"] = amounts[:3]
    if "Δεν έχουν υπολογιστεί" in text or "Not calculated" in text or "not calculated" in text:
        totals["shipping_calculated"] = False
    return totals


def parse_cart_page(html_text: str) -> dict[str, Any]:
    """Full cart page -> public items/totals plus raw rows and plugin URLs (internal)."""
    soup = _soup(html_text)
    items: list[dict[str, Any]] = []
    raw_items: list[dict[str, Any]] = []
    for element in soup.find_all(attrs={"data-item": True}):
        raw = _loads_hash(element.get("data-item"))
        if not isinstance(raw, dict):
            continue
        raw_items.append(raw)
        sku = clean(raw.get("SKU"))
        if not sku:
            continue
        quantity = raw.get("OriginalQuantity", raw.get("Quantity"))
        quantity = int(quantity) if isinstance(quantity, (int, float)) else None
        price = money(raw.get("Price"))
        items.append(
            {
                "id": sku,
                "article_number": article_number(sku),
                "name": clean(raw.get("Name")),
                "brand": clean(raw.get("Brand")),
                "category": clean(raw.get("Category")),
                "price": price,
                "quantity": quantity,
                "line_total": round(price * quantity, 2) if price is not None and quantity is not None else None,
                "url": absolute(raw.get("Url")),
                "image": absolute(raw.get("Image")),
            }
        )

    urls: dict[str, Any] = {}
    for element in soup.find_all(attrs={"data-plugin-cart": True}):
        opts = _loads_hash(element.get("data-plugin-cart"))
        if isinstance(opts, dict):
            urls = {
                key: absolute(opts.get(key))
                for key in ("RefreshUrl", "RemoveUrl", "UpdateUrl", "ClearUrl")
                if opts.get(key)
            }
            break

    totals = _totals(soup)
    return {
        "items": items,
        "raw_items": raw_items,
        "urls": urls,
        "count": len(items),
        "item_count": sum(item["quantity"] or 0 for item in items),
        "subtotal_ex_vat": totals["subtotal_ex_vat"],
        "vat_amount": totals["vat_amount"],
        "total_inc_vat": totals["total_inc_vat"],
        "currency": "EUR",
        "shipping_calculated": totals["shipping_calculated"],
    }


def normalize_search(payload: Any) -> list[dict[str, Any]]:
    """Legacy scaffold helper: normalize a decoded JSON envelope (kept for compatibility)."""
    if isinstance(payload, dict):
        rows = payload.get("results") or payload.get("items") or payload.get("data") or []
    elif isinstance(payload, list):
        rows = payload
    else:
        rows = []
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        identifier = row.get("id") or row.get("sku") or row.get("product_id")
        name = clean(row.get("name") or row.get("title"))
        if identifier is None or not name or str(identifier) in seen:
            continue
        seen.add(str(identifier))
        results.append(
            {
                "id": str(identifier),
                "name": name,
                "price": money(row.get("price")),
                "url": absolute(row.get("url")),
            }
        )
    return results
