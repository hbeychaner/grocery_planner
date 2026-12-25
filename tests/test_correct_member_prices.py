"""Tests for replacing recorded Xtra prices with regular ones."""

import sqlite3
from pathlib import Path

import pytest

from app.services.price_history import PriceHistoryService
from scripts.correct_member_prices import correct, undo

INSERT = (
    "INSERT INTO price_snapshots (item_query, store, product_name, price, original_price, unit_price, original_unit_price, "
    "is_on_sale, discount_percentage, sale_type, is_bio, is_frozen, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,0,0,'2026-12-01')"
)


def test_only_member_prices_change_and_can_be_put_back(tmp_path: Path) -> None:
    path, record = tmp_path / "prices.db", tmp_path / "record.json"
    PriceHistoryService(path).close()
    db = sqlite3.connect(path)
    db.execute(INSERT, ("butter", "rohlik", "Xtra", 33.21, 36.9, 132.84, 147.6, 1, 10, "premium"))
    db.execute(INSERT, ("butter", "rohlik", "Sale", 59.9, 109.9, 299.5, 549.5, 1, 46, "sale"))
    db.commit()
    before = db.execute("SELECT * FROM price_snapshots ORDER BY id").fetchall()

    assert correct(db, record, apply=False) == 1
    assert db.execute("SELECT * FROM price_snapshots ORDER BY id").fetchall() == before and not record.exists()

    assert correct(db, record, apply=True) == 1
    columns = "price, unit_price, original_price, is_on_sale, sale_type"
    rows = db.execute(f"SELECT {columns} FROM price_snapshots ORDER BY id").fetchall()
    assert rows == [(36.9, 147.6, None, 0, None), (59.9, 299.5, 109.9, 1, "sale")]
    assert correct(db, record, apply=True) == 0

    assert undo(db, record) == 1
    assert db.execute("SELECT * FROM price_snapshots ORDER BY id").fetchall() == before
    with pytest.raises(FileExistsError):
        correct(db, record, apply=True)
    assert db.execute("SELECT * FROM price_snapshots ORDER BY id").fetchall() == before
