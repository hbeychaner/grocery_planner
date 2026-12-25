"""Tests for reading current prices in bulk."""

from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Iterator, List

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.services.store_prices as store_prices
from app.models.enums import StoreType
from app.models.product import StoreProduct
from app.services.catalog import CatalogProduct
from app.services.catalog_ingest import IngestError
from app.services.store_prices import KOSIK_CLEARANCE_OFFSET, SAVE_BATCH, PriceBuffer, PriceRecord, _kosik_product, _rohlik_product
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

    few, many = PriceBuffer("rohlik"), PriceBuffer("rohlik")
    for parse in [good] * 39 + [bad]:
        few.add(parse)
    few.check()
    assert [p.product_id for p in few] == ["7"]

    for parse in [good] * 9 + [bad]:
        many.add(parse)
    with pytest.raises(IngestError):
        many.check()


def test_buffer_returns_products_unchanged_and_keeps_the_later_price() -> None:
    buffer = PriceBuffer("rohlik")
    latest = _rohlik([_sale("expiration", 20.0), _sale("sale", 40.0)])
    buffer.add(lambda: _rohlik([]))
    buffer.add(lambda: latest)

    assert list(buffer) == [latest]


def test_a_save_that_fails_midway_changes_nothing(shop: Shop) -> None:
    shop.add("rohlik", "Máslo", "butter", price="50")
    cheaper = shop.stock["rohlik"][0].model_copy(update={"price": Decimal("1")})

    def broken() -> Iterator[StoreProduct]:
        for i in range(SAVE_BATCH + 1):
            yield cheaper.model_copy(update={"product_id": cheaper.product_id if i == 0 else f"x{i}"})
        raise IngestError("broken")

    with pytest.raises(IngestError):
        shop.prices.save("rohlik", broken())

    with Session(shop.catalog.engine) as session:
        rows = session.scalars(select(PriceRecord)).all()
        assert [(r.product["price"], r.in_stock) for r in rows] == [("50", True)]


def test_save_writes_every_batch(shop: Shop) -> None:
    shop.add("rohlik", "Máslo", "butter")
    product = shop.stock["rohlik"][0]
    count = SAVE_BATCH * 2 + 1
    result = shop.prices.save("rohlik", (product.model_copy(update={"product_id": f"p{i}"}) for i in range(count)))

    with Session(shop.catalog.engine) as session:
        available = session.scalar(select(func.count()).where(PriceRecord.in_stock.is_(True)))
    assert (result.priced, result.in_stock, available) == (count, count, count)


def test_kosik_prices_are_read_page_by_page(shop: Shop, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for product_id in ("1", "2"):
        shop.catalog.save("kosik", [CatalogProduct(store="kosik", id=product_id, name="Máslo")])
    categories = tmp_path / "categories.yaml"
    categories.write_text("kosik: [maslo]")
    shop.prices.categories_path = categories

    def item(product_id: int) -> Dict[str, Any]:
        return {"id": product_id, "name": "Máslo", "price": 50.0 + product_id, "pricePerUnit": {"price": 200.0, "unit": "kg"}}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            page = {"items": [item(1), item(KOSIK_CLEARANCE_OFFSET + 1)], "totalCount": 4, "cursor": "next"}
            return httpx.Response(200, json={"products": page})
        return httpx.Response(200, json={"products": [item(2), item(3)], "cursor": None})

    monkeypatch.setattr(
        store_prices, "make_client", lambda: httpx.Client(transport=httpx.MockTransport(handler))
    )
    # 3 is not in the catalog, and the clearance twin is not a product of its own
    assert {p.product_id: p.price for p in shop.prices._fetch_kosik()} == {"1": Decimal("51.0"), "2": Decimal("52.0")}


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
