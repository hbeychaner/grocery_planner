"""Tests for comparing prices of a known type between stores."""

from decimal import Decimal

import pytest

from app.models.comparison import BasketComparisonItem
from app.models.enums import PriceAdvantage, StoreType, UnitType
from app.models.product import StoreProduct
from tests.conftest import Shop


async def test_compares_the_best_value_at_each_store(shop: Shop) -> None:
    shop.add("rohlik", "Máslo", "butter", unit_price="211.60", price="52.90")
    shop.add("kosik", "Máslo", "butter", unit_price="239.60", price="59.90")

    res = await shop.comparator().compare_single_item("butter")

    assert res.verified
    assert res.query_translated == "máslo"
    assert (res.advantage, res.cheapest_store) == (PriceAdvantage.ROHLIK_CHEAPER, StoreType.ROHLIK)
    assert res.price_difference == Decimal("28.00")
    assert "Rohlik offers the best value for butter" in res.voice_summary_en
    assert res.prices_updated_at is not None


async def test_basket_adds_up_pack_prices(shop: Shop) -> None:
    shop.add("rohlik", "Máslo", "butter", unit_price="211.60", price="52.90")
    shop.add("kosik", "Máslo", "butter", unit_price="239.60", price="59.90")

    res = await shop.comparator().compare_basket([BasketComparisonItem(query="butter", quantity=2)])

    assert (res.total_rohlik, res.total_kosik, res.savings) == (Decimal("105.80"), Decimal("119.80"), Decimal("14.00"))


async def test_fresh_milk_is_not_set_against_long_life(shop: Shop) -> None:
    shop.add("rohlik", "Trvanlivé mléko", "milk", ["long_life"], unit_price="15", unit=UnitType.LITER)
    shop.add("rohlik", "Čerstvé mléko", "milk", ["fresh"], unit_price="25", unit=UnitType.LITER)
    shop.add("kosik", "Čerstvé mléko", "milk", ["fresh"], unit_price="22", unit=UnitType.LITER)

    res = await shop.comparator().compare_single_item("milk")

    assert [p.section for p in res.rohlik_ranked] == ["fresh", "long_life"]
    assert res.primary_pair is not None and res.primary_pair.rohlik_product is not None
    assert res.primary_pair.rohlik_product.name == "Čerstvé mléko"
    assert res.advantage == PriceAdvantage.KOSIK_CHEAPER


async def test_unknown_query_shows_text_matches_without_a_best_price(shop: Shop) -> None:
    match = StoreProduct(store=StoreType.ROHLIK, product_id="1", name="Něco", price=Decimal("10"))

    res = await shop.comparator([match]).compare_single_item("zzz unknown thing")

    assert not res.verified
    assert [p.name for p in res.rohlik_ranked] == ["Něco"]
    assert (res.primary_pair, res.advantage) == (None, PriceAdvantage.UNAVAILABLE)
    assert "don't know" in res.voice_summary_en


async def test_a_failing_store_search_leaves_the_other_one(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    match = StoreProduct(store=StoreType.ROHLIK, product_id="1", name="Něco", price=Decimal("10"))
    comparator = shop.comparator([match])

    async def fail(query: str, limit: int = 5) -> list[StoreProduct]:
        raise RuntimeError("down")

    monkeypatch.setattr(comparator.kosik, "search", fail)
    res = await comparator.compare_single_item("zzz unknown thing")

    assert (len(res.rohlik_ranked), len(res.kosik_ranked)) == (1, 0)
