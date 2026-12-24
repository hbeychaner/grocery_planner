"""Acceptance examples for product typing (see PRODUCT_TYPING_PLAN.md).

The fixtures hold the reviewed answers.
"""

import json
from pathlib import Path

import pytest

from app.services.product_typing import classify, default_rules, resolve_query

# Diet labels the stores mark on far more products than the review listed
UNLISTED_STORE_LABELS = {"gluten_free", "vegan"}

FIXTURES = Path(__file__).parent / "fixtures" / "product_typing"
PRODUCTS = json.loads((FIXTURES / "products.json").read_text(encoding="utf-8"))
SEARCHES = json.loads((FIXTURES / "searches.json").read_text(encoding="utf-8"))


def _key(product: dict) -> str:
    return f"{product['store']}:{product['id']}"


def test_product_keys_are_unique() -> None:
    keys = [_key(p) for p in PRODUCTS]
    assert len(keys) == len(set(keys))


@pytest.mark.parametrize("search", SEARCHES, ids=lambda s: s["query"])
def test_search_results_agree_with_product_labels(search: dict) -> None:
    wanted = set(search["filters"] + search["default_filters"])
    matching = [p for p in PRODUCTS if wanted <= set(p["expected"]["labels"])]
    of_type = [p for p in matching if p["expected"]["type"] == search["type"]]
    plain = [_key(p) for p in of_type if "mix" not in p["expected"]["labels"]]
    mixes = [_key(p) for p in of_type if "mix" in p["expected"]["labels"]]
    # Listed after the type's own products: mixes containing it, and products that are also it
    secondary = {f"contains:{search['type']}", f"also:{search['type']}"}
    mixes += [_key(p) for p in matching if secondary & set(p["expected"]["labels"])]
    assert search["results"] == plain
    assert search["mixes"] == mixes
    for label, keys in search.get("groups", {}).items():
        assert keys == [_key(p) for p in of_type if label in p["expected"]["labels"]]


@pytest.mark.parametrize("product", PRODUCTS, ids=_key)
def test_classifier_matches_reviewed_example(product: dict) -> None:
    metadata = {k: v for k, v in product.items() if k != "expected"}
    result = classify(metadata)
    expected = set(product["expected"]["labels"])
    assert result.type == product["expected"]["type"], result.reason
    assert expected <= set(result.labels)
    assert set(result.labels) - expected <= UNLISTED_STORE_LABELS


@pytest.mark.parametrize("search", SEARCHES, ids=lambda s: s["query"])
def test_query_resolves_to_reviewed_type(search: dict) -> None:
    result = resolve_query(search["query"])
    assert result.type == search["type"]
    assert set(result.filters) == set(search["filters"])
    assert set(result.default_filters) == set(search["default_filters"])


def test_long_life_is_read_from_the_description_when_name_and_category_are_silent() -> None:
    milk = {"store": "kosik", "id": "x", "name": "Mléko 1,5%", "category": ["Mléko a mléčné nápoje"]}
    described = {**milk, "raw": {"detail": {"description": [{"value": "<p>Trvanlivé mléko, UHT</p>"}]}}}

    assert "long_life" not in classify(milk).labels
    assert classify(described).evidence["long_life"] == "description"
    assert "long_life" not in classify({**described, "name": "Čerstvé mléko"}).labels


def test_labels_read_from_a_package_photo_are_added() -> None:
    wash = {
        "store": "rohlik",
        "id": "1450603",
        "name": "Weleda sprchový gel pro muže 3v1",
        "category": ["Sprchové gely", "Pánské"],
    }

    result = classify(wash)

    assert result.type == "body_wash"
    assert result.evidence["also:shampoo"] == "package photo"
    assert "hair_and_body" in result.labels


@pytest.mark.parametrize(
    "shelf,primary,other", [("Šampony", "shampoo", "body_wash"), ("Sprchové gely", "body_wash", "shampoo")]
)
def test_hair_and_body_wash_is_both_types(shelf: str, primary: str, other: str) -> None:
    result = classify({"name": "Sprchový gel a šampon 2v1", "category": [shelf]})

    assert result.type == primary
    assert {"hair_and_body", f"also:{other}"} <= set(result.labels)


def _dried(name: str, ingredients: str) -> dict:
    return {"name": name, "category": ["Trvanlivé", "Sušené ovoce"], "ingredients": ingredients}


def test_dried_fruit_keeps_sugar_and_oil_as_dried_fruit() -> None:
    candied = classify(_dried("Brusinky sušené", "klikva 60%, třtinový cukr 39 %, slunečnicový olej 1 %"))
    raisins = classify(_dried("Rozinky", "rozinky 99,5 %, slunečnicový olej"))
    natural = classify(_dried("Maliny lyofilizované", "maliny 100 % (bez přidaného cukru)"))

    assert (candied.type, {"dried", "added_sugar"} <= set(candied.labels)) == ("cranberries", True)
    assert (raisins.type, "added_sugar" in raisins.labels) == ("raisins", False)
    assert (natural.type, natural.labels) == ("raspberries", ["freeze_dried"])


def test_pomegranate_is_not_an_apple() -> None:
    result = classify({"name": "Granátové jablko", "category": ["Mražené", "Jednodruhové"],
                       "ingredients": "semínka granátového jablka"})

    assert result.type != "apples"


@pytest.mark.parametrize(
    "name,category,expected",
    [
        ("Granola lískové oříšky", "Müsli a Granola", "granola"),
        ("Ovesná kaše malina", "Kaše", "porridge"),
        ("Pohankové vločky", "Vločky", "flakes"),
        ("Jemné ovesné vločky", "Vločky", "oats"),
        ("Meal to go nápoj", "Alternativní strava", "meal_drink"),
    ],
)
def test_cereals_and_meal_drinks(name: str, category: str, expected: str) -> None:
    assert classify({"name": name, "category": ["Trvanlivé", category]}).type == expected


def test_an_override_can_set_the_type_or_stop_tracking() -> None:
    gel = classify({"store": "rohlik", "id": "1377889", "name": "Men gel na vousy, tvář a vlasy", "category": ["Šampony"]})
    colostrum = classify({"store": "rohlik", "id": "1476800", "name": "Kozí mléko", "category": ["Mléko"]})

    assert (gel.type, gel.labels) == ("face_wash", ["also:shampoo", "for_men"])
    assert (colostrum.type, colostrum.status) == (None, "not_tracked")


@pytest.mark.parametrize(
    ("name", "category", "expected", "labels", "absent"),
    [
        ("Birell Světlý 6x500ml", "Nápoje > Piva > Nealko", "beer", {"alcohol_free"}, {"alcoholic"}),
        ("Ležák 11° 0,5 l", "Nápoje > Piva > Ležáky", "beer", {"alcoholic", "lager"}, {"alcohol_free"}),
        ("Rum 40% obj.", "Nápoje > Lihoviny > Rum", "rum", {"alcoholic"}, {"alcohol_free", "flavoured"}),
        ("Tuzemák 37,5%", "Nápoje > Lihoviny > Rum", "tuzemak", set(), {"alcohol_free"}),
        ("Gin 40% obj.", "Nápoje > Lihoviny > Gin a ginové likéry a nealko", "gin", {"alcoholic"}, {"alcohol_free"}),
        ("Tramín červený", "Nápoje > Vína > Bílá", "wine", {"white"}, {"red"}),
        ("Veltlínské červené rané", "Nápoje > Vína > Bílá", "wine", {"white"}, {"red"}),
        ("Cabernet Sauvignon rosé", "Nápoje > Vína > Růžová", "wine", {"rose"}, {"red", "white"}),
        ("Pilsner 6×0,33 l sklo", "Nápoje > Piva > Plechovky", "beer", {"glass_bottle"}, {"can"}),
        ("Whey Protein jahoda", "Fitness výživa > Proteiny", "protein_powder", {"flavour:strawberry"}, set()),
        ("High Protein Pudding", "Mléčné > Dezerty", "protein_dessert", set(), set()),
        ("Hořčík 90 kapslí", "Doplňky stravy > Minerály", "magnesium", {"capsules"}, set()),
    ],
)
def test_alcohol_and_supplements(name: str, category: str, expected: str, labels: set, absent: set) -> None:
    result = classify({"store": "x", "id": "1", "name": name, "category": category.split(" > ")})
    assert result.type == expected, result.reason
    assert labels <= set(result.labels)
    assert not absent & set(result.labels)


@pytest.mark.parametrize(
    ("query", "expected", "filters", "defaults"),
    [
        ("pivo", "beer", [], ["alcoholic"]),
        ("alcohol free beer", "beer", ["alcohol_free"], []),
        ("red wine", "wine", ["red"], ["alcoholic"]),
        ("magnesium capsules", "magnesium", ["capsules"], []),
        # A wine colour on something that has none must not be dropped or matched
        ("rose yoghurt", None, [], []),
        ("white yoghurt", "yoghurt", ["plain"], []),
    ],
)
def test_alcohol_and_supplement_searches(query: str, expected: str, filters: list, defaults: list) -> None:
    result = resolve_query(query)
    assert (result.type, result.filters, result.default_filters) == (expected, filters, defaults)


@pytest.mark.parametrize(
    ("name", "category", "expected", "labels"),
    [
        # The deepest matching shelf decides, not the first section
        ("Med květový", "Džemy, medy a sladké pomazánky > Medy", "honey", set()),
        ("Violife zakysaný krém", "Veggie > Sýry, krémy a tuky > Krémy", "plant_cream", set()),
        ("Nekton Losos uzený plátky", "Uzeniny a lahůdky > Rybí speciality > Uzené ryby > Losos", "salmon", {"smoked"}),
        # Brand names that contain a food word
        ("Vodňanské Kuře Kuřecí roláda plněná", "Maso a ryby > Rychlé vaření", "chicken_other", set()),
        ("Kostelecké Uzeniny Vepřové mělněné maso", "Maso a ryby > Mleté a burgery > Vepřové", "minced_pork", set()),
        ("FISH&FRESH Losos filet", "Maso a ryby > Rybí filety a porce > Losos", "salmon", {"fresh"}),
        # Plain products are kept apart from what is made of them
        ("Rohlík tukový", "Pekárna a cukrárna > Slané pečivo > Rohlíky", "roll", set()),
        ("Rohlíčky vanilkové", "Pekárna a cukrárna > Cukrárna > Cukroví", "sweet_pastry", set()),
        ("Párek v rohlíku", "Pekárna a cukrárna > Slané pečivo > Plněné slané pečivo a quiche", "savoury_pastry", set()),
        ("Máslo 82%", "Mléčné a chlazené > Máslo, margaríny, tuky > Máslo", "butter", set()),
        ("Bylinkové máslo", "Mléčné a chlazené > Máslo, margaríny, tuky > Máslo", "flavoured_butter", set()),
        ("Tvaroh polotučný", "Mléčné a chlazené > Tvarohy > Měkké", "quark", set()),
        ("Ředkvička Daikon, vanička", "Ovoce a zelenina > Zelenina > Microgreens, klíčky", "microgreens", set()),
        ("Pomeranče džusové, síť", "Ovoce a zelenina > Ovoce > Citrusy", "oranges", {"for_juicing", "fresh"}),
    ],
)
def test_everyday_groceries(name: str, category: str, expected: str, labels: set) -> None:
    result = classify({"store": "x", "id": "1", "name": name, "category": category.split(" > ")})
    assert result.type == expected, result.reason
    assert labels <= set(result.labels)


@pytest.mark.parametrize(
    ("query", "types", "filters"),
    [
        ("cheddar", ["cheddar"], []),
        ("chicken breast", ["chicken_breast"], []),
        ("greek yogurt", ["yoghurt"], ["greek"]),
        ("gala apples", ["apples"], ["gala"]),
        ("ground coffee", ["coffee"], ["ground"]),
    ],
)
def test_everyday_searches(query: str, types: list, filters: list) -> None:
    result = resolve_query(query)
    assert (result.types, result.filters) == (types, filters)


def test_a_group_search_covers_all_its_types() -> None:
    result = resolve_query("chicken")
    assert {"chicken_breast", "chicken_thighs", "whole_chicken"} <= set(result.types)
    assert "turkey_breast" not in result.types


def test_every_type_a_search_can_name_is_reachable_by_a_rule() -> None:
    rules = default_rules()
    produced = {r["type"] for s in rules.sections for r in s["rules"]} | {r["type"] for r in rules.fallback}
    produced |= {fruit["plural"] for fruit in rules.fruits.values()}
    produced |= {o.get("type") for o in rules.overrides.values()}
    searchable = set(rules.types) | {t for g in rules.groups.values() for t in g["types"]}
    assert searchable - produced == set()
