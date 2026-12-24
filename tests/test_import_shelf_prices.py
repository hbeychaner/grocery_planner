"""Tests for saving prices read from shelf photos."""

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services.price_history import PriceHistoryService, PriceSnapshotRecord
from scripts.import_shelf_prices import main

HEADER = "grocer,date,item,product,brand,price,regular_price,sale,size,unit,track\n"
MILK = "Albert,2026-12-20,milk,Polotučné mléko,Tatra,19.90,24.90,loyalty,1,l,\n"


@pytest.fixture
def history() -> PriceHistoryService:
    service = PriceHistoryService(db_path=Path(":memory:"))
    service.add_tracked_item("milk", category="dairy")
    return service


def run(tmp_path: Path, history: PriceHistoryService, rows: str, *options: str) -> int:
    file = tmp_path / "visit.csv"
    file.write_text(HEADER + rows, encoding="utf-8")
    return main([str(file), *options], history)


def test_preview_writes_nothing(tmp_path: Path, history: PriceHistoryService) -> None:
    assert run(tmp_path, history, MILK) == 0
    assert history.list_manual_prices() == [] and history.list_grocers() == []


def test_sale_keeps_the_regular_price_and_a_second_run_adds_nothing(tmp_path: Path, history: PriceHistoryService) -> None:
    for _ in range(2):
        assert run(tmp_path, history, MILK, "--apply") == 0
    with Session(history.engine) as session:
        (saved,) = session.scalars(select(PriceSnapshotRecord)).all()
        assert (saved.price, saved.original_price, saved.original_unit_price) == (19.9, 24.9, 24.9)
        assert (saved.is_on_sale, saved.sale_type, saved.discount_percentage) == (True, "loyalty", 20)
        assert saved.product_name == "Polotučné mléko 1 l"


def test_regular_price_is_not_marked_as_a_sale(tmp_path: Path, history: PriceHistoryService) -> None:
    assert run(tmp_path, history, "Lidl,2026-12-20,milk,Mléko,,20,,,500,ml,\n", "--apply") == 0
    with Session(history.engine) as session:
        (saved,) = session.scalars(select(PriceSnapshotRecord)).all()
        assert (saved.is_on_sale, saved.sale_type, saved.original_price, saved.unit_price) == (False, None, None, 40.0)


@pytest.mark.parametrize(
    "row",
    [
        "Albert,2026-12-20,almonds,Mandle,,50,,,100,g,\n",  # not tracked, no category given
        "Albert,2026-12-20,xyzzy,Neznámé,,50,,,100,g,pantry\n",  # not a type the rules know
        "Albert,2999-01-01,milk,Mléko,,20,,,1,l,\n",
        "Albert,2026-12-20,milk,Mléko,,20,15,sale,1,l,\n",
        "Albert,2026-12-20,milk,Mléko,,20,,,1,oz,\n",
        "Albert,2026-12-20,milk,Mléko,,,,,1,l,\n",
    ],
)
def test_one_bad_row_stops_the_whole_file(tmp_path: Path, history: PriceHistoryService, row: str) -> None:
    assert run(tmp_path, history, MILK + row, "--apply") == 1
    assert history.list_manual_prices() == []


def test_new_item_is_tracked_when_a_category_is_given(tmp_path: Path, history: PriceHistoryService) -> None:
    assert run(tmp_path, history, "Billa,2026-12-20,almonds,Mandle,,50,,,100,g,pantry\n", "--apply") == 0
    assert history.list_manual_prices()[0].unit_price == 500
