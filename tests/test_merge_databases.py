import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.merge_databases import merge

SCHEMA = """
CREATE TABLE price_snapshots (id INTEGER PRIMARY KEY AUTOINCREMENT, item_query TEXT, store TEXT, product_id TEXT,
    product_name TEXT, price REAL, recorded_at TEXT);
"""
CATALOG = """
CREATE TABLE products (store TEXT, product_id TEXT, name TEXT, PRIMARY KEY (store, product_id));
CREATE TABLE product_classification (store TEXT, product_id TEXT, type TEXT, status TEXT, PRIMARY KEY (store, product_id));
CREATE TABLE product_labels (store TEXT, product_id TEXT, label TEXT, PRIMARY KEY (store, product_id, label));
CREATE INDEX ix_label ON product_labels (label);
"""


def _database(folder: Path, script: str) -> Path:
    folder.mkdir()
    path = folder / "price_history.db"
    db = sqlite3.connect(path)
    db.executescript(script)
    db.close()
    return path


def _rows(path: Path, query: str) -> list:
    db = sqlite3.connect(path)
    try:
        return db.execute(query).fetchall()
    finally:
        db.close()


@pytest.fixture
def copies(tmp_path: Path) -> tuple[Path, Path]:
    insert = "INSERT INTO price_snapshots (item_query, store, product_id, product_name, price, recorded_at) VALUES "
    source = _database(
        tmp_path / "source",
        SCHEMA + insert + "('milk','csu',NULL,'Milk',20,'d1'), ('milk','kosik','7','Milk',99,'d2'), ('milk','kosik','7','Milk',22,'d3');"
        + CATALOG
        + "INSERT INTO products VALUES ('kosik','7','Milk'); INSERT INTO product_classification VALUES ('kosik','7','milk','automatic');"
        "INSERT INTO product_labels VALUES ('kosik','7','whole');",
    )
    target = _database(
        tmp_path / "target",
        SCHEMA + insert + "('milk','kosik','7','Milk',21,'d2'), ('milk','csu',NULL,'Milk',20,'d1');",
    )
    return source, target


def test_only_missing_rows_are_added_and_existing_ones_keep_their_values(copies: tuple[Path, Path]) -> None:
    source, target = copies

    assert merge(source, target, apply=True)["price_snapshots"] == 1

    rows = _rows(target, "SELECT id, price, recorded_at FROM price_snapshots ORDER BY id")
    assert rows == [(1, 21, "d2"), (2, 20, "d1"), (3, 22, "d3")]
    assert not any(merge(source, target, apply=True).values())


def test_preview_writes_nothing(copies: tuple[Path, Path]) -> None:
    source, target = copies
    before = target.read_bytes()

    preview = merge(source, target)

    assert target.read_bytes() == before
    assert preview == merge(source, target, apply=True)


def test_labels_of_a_product_classified_on_both_sides_are_not_mixed(copies: tuple[Path, Path]) -> None:
    source, target = copies
    db = sqlite3.connect(target)
    db.executescript(
        CATALOG + "INSERT INTO product_classification VALUES ('kosik','7','goat_milk','manual');"
        "INSERT INTO product_labels VALUES ('kosik','7','goat');"
    )
    db.close()

    merge(source, target, apply=True)

    assert _rows(target, "SELECT type, status FROM product_classification") == [("goat_milk", "manual")]
    assert _rows(target, "SELECT label FROM product_labels") == [("goat",)]


def test_tables_the_target_lacks_are_created_with_their_indexes(copies: tuple[Path, Path]) -> None:
    source, target = copies

    merge(source, target, apply=True)

    assert _rows(target, "SELECT label FROM product_labels") == [("whole",)]
    assert _rows(target, "SELECT name FROM sqlite_master WHERE name = 'ix_label'") == [("ix_label",)]


def test_backup_skips_macos_metadata_files(tmp_path: Path) -> None:
    source = _database(tmp_path / "data", SCHEMA)
    source.with_name("._price_history.db").write_bytes(b"not a database")

    command = [sys.executable, "scripts/vm_backup_databases.py", str(source.parent), str(tmp_path / "backups")]
    subprocess.run(command, check=True, cwd=Path(__file__).parent.parent)

    assert [p.name for p in (tmp_path / "backups").glob("*/*")] == ["price_history.db"]
