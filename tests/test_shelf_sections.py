"""Products from the wider catalogue: the shelf decides, not a flavour in the name."""

import pytest

from app.services.product_typing import classify, default_rules, normalize, resolve_query

NUTS = ["Trvanlivé", "Slané, snacky a ořechy", "Ořechy, semínka a sušené ovoce", "Ořechy", "Jednodruhové"]
CRISPS = ["Trvanlivé", "Slané, snacky a ořechy", "Chipsy, brambůrky", "Bramborové"]
FACE = ["Kosmetika", "Pleťová péče a dekorativní kosmetika", "Pleťové krémy, oleje a séra"]
MEALS = ["Uzeniny a lahůdky", "Hotová jídla a přílohy", "Hlavní jídla a omáčky", "Tradiční"]


@pytest.mark.parametrize(
    "name,category,expected",
    [
        ("Emma Go Nuts kešu Natural 70g", NUTS, "cashews"),
        ("Emma Go Nuts směs kešu a klikva 70g", NUTS, "trail_mix"),
        ("Seeberger Výběrová směs ořechů 150g", NUTS, "nut_mix"),
        ("Yutto Lískové ořechy v mléčné čokoládě", NUTS, "coated_nuts"),
        ("Bonitas BIO Pekanové ořechy", NUTS, "pecans"),
        ("Bonitas BIO Kokosové chipsy opékané", NUTS, "coconut_flakes"),
        ("Yutto Dýňová semínka", [*NUTS[:3], "Semínka"], "pumpkin_seeds"),
        ("Lay's Chipsy s jogurtem a bylinkami", CRISPS, "crisps"),
        ("Bohemia Chipsy čočkové s příchutí papriky", CRISPS, "legume_crisps"),
        ("Moravské brambůrky Hořčicové", CRISPS, "crisps"),
        ("Felix kapsičky pro kočky s tuňákem", ["Zvíře", "Kočka", "Kapsičky, konzervy a vaničky"], "cat_food_wet"),
        ("Akinu Bezlepkové piškoty", ["Zvíře", "Pes", "Pamlsky", "Sušenky a piškoty"], "dog_treats"),
        ("Ziaja Okurka Pleťový krém", FACE, "face_cream"),
        ("Segedínský guláš s vepřovým masem a knedlíkem", MEALS, "ready_meal"),
        ("Lef Knedlík karlovarský", [*MEALS[:2], "Přílohy a těsta"], "dumplings"),
        ("Dacello Uherský salám", ["Uzeniny a lahůdky", "Salámy", "Tvrdé"], "salami"),
        ("Ponnath Vídeňské párky", ["Uzeniny a lahůdky", "Párky, klobásy a špekáčky", "Párky"], "frankfurters"),
        ("Lenor Aviváž Spring", ["Drogerie a kosmetika", "Prací prostředky", "Aviváže a vůně"], "fabric_softener"),
        ("Fino Odpadkové pytle 60 l", ["Domácnost a zahrada", "Úklidové pomůcky", "Pytle na odpad"], "trash_bags"),
    ],
)
def test_shelf_decides_the_type(name: str, category: list[str], expected: str) -> None:
    assert classify({"name": name, "category": category}).type == expected


def test_shelf_section_outranks_a_deeper_general_section() -> None:
    result = classify({"name": "Hermelínová pomazánka", "category": ["Mazlíčci", "Psi", "Sýry"]})
    assert result.type == "dog_food_wet"


@pytest.mark.parametrize(
    "name,labels",
    [
        ("K&K Arašídy pražené solené", {"roasted", "salted"}),
        ("Yutto Pražené arašídy nesolené", {"roasted", "unsalted"}),
        ("Yutto Kešu ořechy natural", {"raw", "unsalted"}),
        ("GRIZLY Mandle natural, neloupané", {"raw", "unsalted"}),
    ],
)
def test_nut_labels(name: str, labels: set[str]) -> None:
    assert labels == {"roasted", "salted", "unsalted", "raw"} & set(classify({"name": name, "category": NUTS}).labels)


@pytest.mark.parametrize(
    "query,types",
    [("nuts", {"almonds", "cashews", "nut_mix"}), ("kešu", {"cashews"}), ("snacks", {"crisps", "popcorn"})],
)
def test_new_searches(query: str, types: set[str]) -> None:
    assert types <= set(resolve_query(query).types)


def test_search_words_name_one_type() -> None:
    rules = default_rules()
    owners: dict[str, str] = {}
    for key, spec in [*rules.types.items(), *rules.groups.items()]:
        for alias in map(normalize, spec["aliases"]):
            assert owners.setdefault(alias, key) == key, alias


def test_groups_and_rules_only_use_known_types() -> None:
    rules = default_rules()
    produced = {rule["type"] for section in rules.sections for rule in section["rules"]}
    for group in rules.groups.values():
        assert set(group["types"]) <= produced | set(rules.types)
