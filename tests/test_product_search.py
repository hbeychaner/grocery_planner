"""Tests for searching the catalog by type and labels."""

import socket
from datetime import datetime, timezone
from pathlib import Path
from typing import List

import pytest

from app.models.enums import StoreType, UnitType
from app.models.product import ProductSale
from app.services.llm import BaseLLMService, GeminiLLMService, OllamaLLMService
from app.services.price_history import PriceHistoryService
from app.services.names import label_name
from app.services.product_search import SearchResult
from app.services.product_typing import default_rules
from app.services.tracker_runner import PriceTrackerRunner
from tests.conftest import Shop


# Varieties, brands and loan words that are the same in both languages
SAME_IN_CZECH = set(
    "a2 abate_fetel ale arborio bag_in_box barista basmati bio brand:coca_cola brand:flora brand:nutella brand:pilsner_urquell brand:rama"
    " cherry conference flavour:kiwi flavour:mango flavour:physalis fusilli gala gel"
    " golden_delicious granny_smith greenskin hass idared ipa jonagold parboiled penne pink_lady shot sushi".split()
)


def _names(found: SearchResult) -> List[str]:
    return [p.name for p in found.products]


@pytest.fixture
def berries(shop: Shop) -> Shop:
    shop.add("rohlik", "Jogurt borůvka", "yoghurt", ["flavour:blueberry"], unit_price="10")
    shop.add("rohlik", "Borůvky mražené", "blueberries", ["frozen"], unit_price="150")
    shop.add("rohlik", "Borůvky", "blueberries", ["fresh"], unit_price="480")
    shop.add("rohlik", "BIO borůvky", "blueberries", ["fresh", "bio"], unit_price="600")
    shop.add("kosik", "Mix borůvky a maliny", "fruit_mix", ["fresh", "mix", "contains:blueberries"], unit_price="90")
    shop.add("kosik", "Borůvky vyprodané", "blueberries", ["fresh"], in_stock=False)
    return shop


def test_plain_search_returns_the_plain_product_in_its_default_form(berries: Shop) -> None:
    found = berries.search.search("blueberries")

    # The mix is cheapest but is listed last, and never the headline
    assert _names(found) == ["Borůvky", "BIO borůvky", "Mix borůvky a maliny"]
    assert [p.name for p in found.headline] == ["Borůvky", "BIO borůvky"]
    assert found.filters == ["fresh"]


def test_labels_in_the_query_or_chosen_by_hand_filter(berries: Shop) -> None:
    assert _names(berries.search.search("frozen blueberries")) == ["Borůvky mražené"]
    assert _names(berries.search.search("borůvky", filters=["bio"])) == ["BIO borůvky"]
    assert len(berries.search.search("blueberries", filters=[]).products) == 4


def test_facets_count_what_switching_them_on_would_show(berries: Shop) -> None:
    facets = {f.label: (f.count, f.active, f.is_form) for f in berries.search.search("blueberries").facets}

    assert facets["fresh"] == (3, True, True)
    assert facets["frozen"] == (1, False, True)
    assert facets["bio"] == (1, False, False)
    assert not any(label.startswith("contains:") for label in facets)


def test_products_priced_per_another_unit_do_not_lead(shop: Shop) -> None:
    shop.add("rohlik", "Tablety", "ketchup", unit_price="1", unit=UnitType.PIECE)
    shop.add("rohlik", "Kečup", "ketchup", unit_price="60", unit=UnitType.KILOGRAM)
    shop.add("kosik", "Kečup", "ketchup", unit_price="70", unit=UnitType.GRAM)

    assert [p.unit_type for p in shop.search.search("ketchup").products] == ["kg", "g", "pcs"]


def test_a_product_with_two_types_is_found_under_both(shop: Shop) -> None:
    shop.add("rohlik", "Gel na tělo i vlasy", "body_wash", ["also:shampoo"], unit_price="10")
    shop.add("rohlik", "Šampon", "shampoo", unit_price="90")

    assert _names(shop.search.search("shampoo")) == ["Šampon", "Gel na tělo i vlasy"]


def test_unknown_query_finds_nothing(berries: Shop) -> None:
    assert berries.search.search("blueberry spaceship") == SearchResult(query="blueberry spaceship")


def test_discounts_are_listed_once_under_the_most_specific_item(shop: Shop) -> None:
    sale = ProductSale(sale_type="sale", price=1, discount_percentage=50)  # type: ignore[arg-type]
    shop.add("rohlik", "Gouda", "gouda", sales=[sale])
    shop.add("rohlik", "Brie", "brie", sales=[sale])
    shop.add("rohlik", "Eidam", "eidam")
    shop.add("rohlik", "Granule", None, sales=[sale])

    found = shop.search.on_sale(["cheese", "gouda", "not a product"])

    assert sorted((item, p.name) for item, p in found) == [("cheese", "Brie"), ("gouda", "Gouda")]


def test_every_label_has_a_czech_name() -> None:
    labels = {rule["label"] for rule in default_rules().label_rules} | {f"flavour:{f}" for f in default_rules().fruits}
    unnamed = sorted(label for label in labels if label_name(label, "cs") == label_name(label, "en"))

    # These are the same word in both languages
    assert set(unnamed) <= SAME_IN_CZECH, set(unnamed) - SAME_IN_CZECH


async def test_search_compare_discounts_and_tracking_use_no_model_and_no_network(
    berries: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("must not be called")

    comparator = berries.comparator()
    history = PriceHistoryService(db_path=Path(":memory:"))
    history.add_tracked_item("blueberries")
    history.add_tracked_item("mystery item")
    for service in (BaseLLMService, GeminiLLMService, OllamaLLMService):
        monkeypatch.setattr(service, "generate", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)

    assert (await comparator.compare_single_item("blueberries")).verified
    assert history.rank_tracked_items("borůvky")[0].query == "blueberries"
    assert berries.search.on_sale(["blueberries"]) == []
    result = await PriceTrackerRunner(berries.search, berries.prices, history).run()

    assert (result.succeeded, result.failed, result.unknown_items) == (2, 0, ["mystery item"])
    series = history.get_item_history("blueberries")
    assert [p.unit_price for p in series.rohlik_series] == [480.0]
    assert [p.unit_price for p in series.rohlik_bio_series] == [600.0]
    # Košík only has a mix and a sold-out pack
    assert series.kosik_series == []
    history.close()


async def test_a_store_with_old_prices_is_left_out_of_the_history(
    berries: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    berries.add("kosik", "Borůvky", "blueberries", ["fresh"])
    berries.prices.save("kosik", berries.stock["kosik"], now=datetime(2026, 1, 1, tzinfo=timezone.utc))
    monkeypatch.setattr(berries.prices, "refresh", lambda max_age: [])
    history = PriceHistoryService(db_path=Path(":memory:"))
    history.add_tracked_item("blueberries")

    result = await PriceTrackerRunner(berries.search, berries.prices, history).run()

    assert result.stale_stores == [StoreType.KOSIK.value]
    assert history.get_item_history("blueberries").kosik_series == []
    history.close()


def test_facets_keep_exclusive_fat_siblings_and_zero_count_options(shop: Shop) -> None:
    shop.add("rohlik", "Mléko plnotučné", "milk", ["fresh", "whole"])
    shop.add("rohlik", "Mléko polotučné", "milk", ["fresh", "semi_skimmed"])
    shop.add("kosik", "Mléko odstředěné", "milk", ["fresh", "skimmed"])
    shop.add("kosik", "BIO mléko plnotučné", "milk", ["fresh", "whole", "bio"])

    found = shop.search.search("milk", filters=["fresh", "whole"])
    facets = {f.label: (f.count, f.active) for f in found.facets}
    assert facets["whole"] == (2, True)
    assert facets["semi_skimmed"] == (1, False)
    assert facets["skimmed"] == (1, False)
    assert facets["bio"] == (1, False)

    bio_only = shop.search.search("milk", filters=["fresh", "bio"])
    bio_facets = {f.label: (f.count, f.active) for f in bio_only.facets}
    # Zero-intersection sibling facets stay present so the UI can offer 1-click switching
    assert bio_facets["skimmed"] == (0, False)


def test_salted_butter_matches_slane_and_poloslane() -> None:
    from app.services.product_typing import classify, default_rules

    rules = default_rules()
    c1 = classify({"name": "Antica Cremeria máslo slané 200g", "category": ["Mléčné", "Máslo"]}, rules)
    c2 = classify({"name": "Président Máslo Plaquette poloslané 250g", "category": ["Mléčné", "Máslo"]}, rules)
    assert c1.type == "butter" and "salted" in c1.labels
    assert c2.type == "butter" and "salted" in c2.labels
