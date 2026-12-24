"""Tests for applying the type rules to recorded prices."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services.catalog import CatalogProduct, CatalogService
from app.services.classification_store import ClassificationService
from app.services.history_cleanup import HistoryCleanupService
from app.services.price_history import PriceHistoryService, PriceSnapshotRecord

NOW = datetime.now(timezone.utc).replace(tzinfo=None)


class Recorded:
    """A database with typed products and recorded prices."""

    def __init__(self, folder: Path) -> None:
        self.catalog = CatalogService(folder / "prices.db")
        self.types = ClassificationService(self.catalog)
        self.history = PriceHistoryService(folder / "prices.db")
        self.runs = folder / "runs.yaml"
        self.runs.write_text("[]", encoding="utf-8")
        self.cleanup = HistoryCleanupService(self.history, self.runs)

    def price(
        self, item: str, name: str, product_type: Optional[str], labels: List[str], store: str = "rohlik",
        at: datetime = NOW, unit_price: float = 100.0, unit: str = "kg",
    ) -> None:
        if store in ("rohlik", "kosik"):
            self.catalog.save(store, [CatalogProduct(store=store, id=name, name=name)])
            self.types.set_manual(store, name, product_type, labels)
        with Session(self.history.engine) as session:
            session.add(
                PriceSnapshotRecord(
                    item_query=item, store=store, product_id=name, product_name=name, price=50.0,
                    unit_price=unit_price, unit_type=unit, recorded_at=at,
                )
            )
            session.commit()

    def reasons(self) -> dict[str, Optional[str]]:
        with Session(self.history.engine) as session:
            return {r.product_name: r.excluded for r in session.scalars(select(PriceSnapshotRecord))}


@pytest.fixture
def recorded(tmp_path: Path) -> Recorded:
    return Recorded(tmp_path)


def test_only_the_item_itself_counts(recorded: Recorded) -> None:
    recorded.price("blueberries", "Borůvky", "blueberries", ["fresh"], unit_price=480)
    recorded.price("blueberries", "Jogurt borůvka", "yoghurt", ["flavour:blueberry"], unit_price=90)
    recorded.price("blueberries", "Sušené borůvky", "blueberries", ["dried"])
    recorded.price("conference pears", "Hruška", "pears", ["fresh"])
    recorded.price("blueberries", "ČSÚ borůvky", None, [], store="csu")

    result = recorded.cleanup.apply()

    assert recorded.reasons() == {
        "Borůvky": None,
        "Jogurt borůvka": "other product",
        "Sušené borůvky": "other form",
        "Hruška": "other variety",
        "ČSÚ borůvky": None,
    }
    assert (result.checked, result.counted) == (4, 1)
    assert [p.unit_price for p in recorded.history.get_item_history("blueberries").rohlik_series] == [480]


def test_frozen_and_bio_prices_become_variants(recorded: Recorded) -> None:
    recorded.price("blueberries", "Mražené", "blueberries", ["frozen"])
    recorded.price("butter", "BIO máslo", "butter", ["bio"])
    recorded.price("ice cream", "Zmrzlina", "ice_cream", ["frozen"])

    recorded.cleanup.apply()

    history = recorded.history
    assert history.get_item_history("blueberries").rohlik_series == []
    assert history.get_item_history("butter").rohlik_series == []
    assert len(history.get_item_history("butter").rohlik_bio_series) == 1
    assert len(history.get_item_history("ice cream").rohlik_series) == 1


def test_milk_history_keeps_the_section_both_stores_have(recorded: Recorded) -> None:
    recorded.price("milk", "Čerstvé R", "milk", ["fresh"])
    recorded.price("milk", "Trvanlivé R", "milk", ["long_life"])
    recorded.price("milk", "Čerstvé K", "milk", ["fresh"], store="kosik")
    recorded.price("skimmed milk", "Odtučněné R", "milk", ["long_life", "skimmed"])

    recorded.cleanup.apply()

    assert recorded.reasons() == {
        "Čerstvé R": None, "Trvanlivé R": "other form", "Čerstvé K": None, "Odtučněné R": None,
    }


def test_a_changed_label_brings_a_price_back(recorded: Recorded) -> None:
    recorded.price("butter", "Máslo", "margarine", [])
    recorded.cleanup.apply()
    assert recorded.reasons() == {"Máslo": "other product"}

    recorded.types.set_manual("rohlik", "Máslo", "butter", [])

    assert recorded.cleanup.apply(dry_run=True).changed == 1
    assert recorded.reasons() == {"Máslo": "other product"}
    assert recorded.cleanup.apply().changed == 1
    assert recorded.reasons() == {"Máslo": None}
    assert recorded.cleanup.apply().changed == 0


def test_a_listed_run_does_not_count(recorded: Recorded) -> None:
    other = NOW - timedelta(days=1)
    recorded.price("butter", "Máslo", "butter", [], at=NOW)
    recorded.price("butter", "Máslo z jiného skladu", "butter", [], at=other)
    recorded.runs.write_text(f'- {{store: rohlik, recorded_at: "{other}", reason: "other warehouse"}}', encoding="utf-8")

    recorded.cleanup.apply()

    assert recorded.reasons() == {"Máslo": None, "Máslo z jiného skladu": "other warehouse"}


def test_a_line_keeps_one_unit(recorded: Recorded) -> None:
    for day, unit in enumerate(["pcs", "g", "kg", "pcs", "kg"]):
        recorded.price("limes", f"Limetka {day}", "limes", ["fresh"], at=NOW - timedelta(days=9 - day), unit=unit)

    recorded.cleanup.apply()

    assert [r for r in recorded.reasons().values()] == ["other unit", None, None, "other unit", None]
