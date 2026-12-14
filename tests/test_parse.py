"""Pure parser tests; no network. Fixtures are trimmed real ikea.gr fragments."""

from __future__ import annotations

from pathlib import Path

import pytest

from ikeagr_cli import parse

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1.234,56 €", 1234.56),
        ("0,5", 0.5),
        ("12.50", 12.5),
        (3, 3.0),
        (2.75, 2.75),
        ("", None),
        (None, None),
        ("n/a", None),
    ],
)
def test_money(raw, expected):
    assert parse.money(raw) == expected


def test_clean_collapses_whitespace_and_entities():
    assert parse.clean("  a\n\t b  ") == "a b"
    assert parse.clean("   ") is None
    assert parse.clean(None) is None


def test_absolute_strips_default_port():
    assert parse.absolute("https://cdn.example/x") == "https://cdn.example/x"
    assert parse.absolute("/p/1") == "https://www.ikea.gr/p/1"
    assert parse.absolute("https://www.ikea.gr:443/proioda/x/1/") == "https://www.ikea.gr/proioda/x/1/"


def test_article_number_grouping_and_sku_extraction():
    assert parse.article_number("79561663") == "795.616.63"
    assert parse.article_number("09251777") == "092.517.77"
    assert parse.normalize_sku("795.616.63") == "79561663"
    assert parse.normalize_sku("https://www.ikea.gr/proioda/x/79561663/") == "79561663"
    assert parse.normalize_sku("not a product") is None


def test_search_tile_fixture():
    results = parse.parse_search_tiles(_fixture("search_tile.html"))
    assert len(results) == 1
    row = results[0]
    assert row["id"] == "79561663"
    assert row["article_number"] == "795.616.63"
    assert row["name"] == "KLIPPAN διθέσιος καναπές"
    assert row["brand"] == "KLIPPAN"
    assert row["price"] == 281.0
    assert row["original_price"] == 281.0
    assert row["currency"] == "EUR"
    assert row["category"] == "Διθέσιοι καναπέδες"
    assert row["url"] == "https://www.ikea.gr/proioda/klippan-dithesios-kanapes/79561663/"
    assert row["available"] is True


def test_product_fixture():
    product = parse.parse_product(_fixture("product.html"))
    assert product is not None
    assert product["id"] == "79561663"
    assert product["name"] == "KLIPPAN διθέσιος καναπές"
    assert product["brand"] == "KLIPPAN"
    assert product["price"] == 281.0
    assert product["in_stock"] is True
    assert product["category"].startswith("Όλα τα προϊόντα")
    assert product["breadcrumb"] == ["Καναπέδες & πολυθρόνες", "Διθέσιοι καναπέδες"]
    assert product["images"] and product["image"] == product["images"][0]
    assert parse.parse_product("<html><body>no product</body></html>") is None


def test_availability_fixture_skips_header_row():
    rows = parse.parse_availability(_fixture("availability.html"))
    assert [row["status"] for row in rows] == ["Διαθέσιμο", "Διαθέσιμο"]
    assert rows[0]["name"].startswith("IKEA Αθήνα Αεροδρόμιο")
    assert "Σπάτα" in (rows[0]["address"] or "")


def test_stores_fixture():
    rows = parse.parse_stores(_fixture("stores.html"))
    assert rows
    assert rows[0]["name"].startswith("IKEA")
    assert rows[0]["address"]


def test_cart_fixture():
    cart = parse.parse_cart_page(_fixture("cart.html"))
    assert cart["count"] == 1
    item = cart["items"][0]
    assert item["id"] == "70455695"
    assert item["article_number"] == "704.556.95"
    assert item["quantity"] == 1
    assert item["line_total"] == 0.49
    assert cart["subtotal_ex_vat"] == 0.40
    assert cart["vat_amount"] == 0.09
    assert cart["total_inc_vat"] == 0.49
    assert cart["shipping_calculated"] is False
    assert cart["urls"]["UpdateUrl"].endswith("Cart.Update")
    assert cart["raw_items"][0]["SKU"] == "70455695"
