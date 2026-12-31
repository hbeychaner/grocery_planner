"""Unit tests for detergent per-wash unit normalization and unit string parsing."""

from decimal import Decimal

from app.clients.base import normalize_detergent_wash_unit, parse_unit_string
from app.models.enums import UnitType


def test_parse_unit_string_recognizes_wash_doses() -> None:
    assert parse_unit_string("dávka") == UnitType.WASH
    assert parse_unit_string("prací dávka") == UnitType.WASH
    assert parse_unit_string("wash") == UnitType.WASH
    assert parse_unit_string("kg") == UnitType.KILOGRAM
    assert parse_unit_string("ks") == UnitType.PIECE


def test_detergent_per_wash_price_relabeled_from_kg_and_l() -> None:
    assert (
        normalize_detergent_wash_unit(
            "Ariel +OXI Power Effect prací prášek (4,4 kg)",
            Decimal("439.90"),
            UnitType.KILOGRAM,
            Decimal("5.50"),
        )
        == UnitType.WASH
    )
    assert (
        normalize_detergent_wash_unit(
            "Coccolino Care Color prací gel (2,72 l)",
            Decimal("339.90"),
            UnitType.LITER,
            Decimal("5.00"),
        )
        == UnitType.WASH
    )
    assert (
        normalize_detergent_wash_unit(
            "Savo Prací gel (3,5 l)",
            Decimal("489.90"),
            UnitType.LITER,
            Decimal("7.00"),
        )
        == UnitType.WASH
    )


def test_normal_groceries_and_true_per_kg_detergents_unchanged() -> None:
    # Regular food product
    assert (
        normalize_detergent_wash_unit(
            "Madeta Jihočeské máslo 250 g",
            Decimal("59.90"),
            UnitType.KILOGRAM,
            Decimal("239.60"),
        )
        == UnitType.KILOGRAM
    )
    # Detergent where unit_price genuinely IS per kg (~100 Kč/kg)
    assert (
        normalize_detergent_wash_unit(
            "Ariel prací prášek 4,4 kg",
            Decimal("439.90"),
            UnitType.KILOGRAM,
            Decimal("99.98"),
        )
        == UnitType.KILOGRAM
    )
