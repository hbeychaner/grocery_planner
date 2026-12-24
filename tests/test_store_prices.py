"""Tests for reading current prices in bulk."""

from decimal import Decimal
from typing import Any, Dict, List

import pytest

from app.models.enums import StoreType
from app.models.product import StoreProduct
from app.services.catalog_ingest import IngestError
from app.services.store_prices import _kosik_product, _parsed, _rohlik_product
from tests.conftest import Shop

ROW = {"product_id": "7", "name": "Máslo", "brand": "Miil", "unit": "kg", "amount": "250 g", "slug": "maslo", "image": None}


def _sale(kind: str, amount: float, sale_id: int = 1, trigger: int = 1) -> Dict[str, Any]:
    return {
        "id": sale_id,
        "type": kind,
        "triggerAmount": trigger,
        "price": {"amount": amount},
        "pricePerUnit": {"amount": amount * 4},
        "originalPrice": {"amount": 50.0},
        "validTill": None,
        "active": True,
        "silent": False,
        "welcomePrice": False,
    }


def _rohlik(sales: List[Dict[str, Any]], stock_sales: List[Dict[str, Any]] | None = None) -> StoreProduct:
    price = {"price": {"amount": 50.0}, "pricePerUnit": {"amount": 200.0}, "sales": sales}
    product = _rohlik_product(ROW, price, {"inStock": True, "sales": stock_sales or []})
    assert product is not None
    return product


def test_rohlik_sale_price_counts_but_near_expiry_and_multipack_do_not() -> None:
    product = _rohlik([_sale("expiration", 20.0), _sale("multipack", 30.0, trigger=3), _sale("sale", 40.0)])

    assert (product.price, product.unit_price, product.original_price) == (Decimal("40.0"), Decimal("160.0"), Decimal("50.0"))
    assert {s.sale_type for s in product.sales} == {"expiration", "multipack", "sale"}
    assert (product.in_stock, product.url) == (True, "https://www.rohlik.cz/7-maslo")


def test_rohlik_minus_one_means_no_limit() -> None:
    product = _rohlik([_sale("sale", 40.0)], [{"id": 1, "amount": -1, "unlimitedAmount": True}])

    assert (product.sales[0].remaining, product.sales[0].unlimited_amount) == (None, True)


def test_kosik_near_expiry_twin_is_a_sale_not_the_price() -> None:
    product = _kosik_product(
        {
            "id": 712666,
            "name": "Borůvky",
            "price": 60.0,
            "pricePerUnit": {"price": 480.0, "unit": "kg"},
            "relatedProduct": {"id": 1000712666, "isSale": True, "price": 42.0},
        }
    )

    assert product is not None
    assert (product.price, product.is_on_sale) == (Decimal("60.0"), False)
    sale = product.sales[0]
    assert (sale.sale_type, sale.price, sale.unit_price, sale.discount_percentage) == (
        "expiration", Decimal("42.0"), Decimal("336.00"), 30,
    )


@pytest.mark.parametrize(("listing", "in_stock"), [({"maxInCart": 0}, False), ({"maxInCart": 20}, True), ({}, True)])
def test_kosik_listing_can_be_sold_out(listing: Dict[str, Any], in_stock: bool) -> None:
    product = _kosik_product({"id": 1, "name": "Lučina", "price": 46.9, "pricePerUnit": {"price": 234.5, "unit": "kg"}, **listing})

    assert product is not None and product.in_stock is in_stock


def test_a_few_unreadable_prices_are_skipped_but_many_fail() -> None:
    def good() -> StoreProduct:
        return _rohlik([])

    def bad() -> StoreProduct:
        raise ValueError("odd")

    assert len(_parsed("rohlik", 40, [good] * 39 + [bad])) == 39
    with pytest.raises(IngestError):
        _parsed("rohlik", 10, [good] * 9 + [bad])


def test_refresh_keeps_old_prices_of_a_failed_store_and_drops_what_is_gone(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    shop.add("rohlik", "Máslo A", "butter")
    gone = shop.add("rohlik", "Máslo B", "butter")
    shop.add("kosik", "Máslo", "butter")
    monkeypatch.setattr(shop.prices, "_fetch_rohlik", lambda: [p for p in shop.stock["rohlik"] if p.product_id != gone])

    def fail() -> List[StoreProduct]:
        raise IngestError("changed")

    monkeypatch.setattr(shop.prices, "_fetch_kosik", fail)
    results = {r.store: r for r in shop.prices.refresh()}

    assert (results["rohlik"].priced, results["kosik"].error) == (1, "changed")
    assert sorted(p.name for p in shop.search.search("butter").products) == ["Máslo", "Máslo A"]


def test_store_with_no_prices_is_refused(shop: Shop) -> None:
    with pytest.raises(IngestError):
        shop.prices.save(StoreType.ROHLIK.value, [])
