"""Add rows that one copy of the databases has and another lacks. Runs locally or on the VM.

    python3 scripts/merge_databases.py SOURCE_DIR TARGET_DIR            # preview
    python3 scripts/merge_databases.py SOURCE_DIR TARGET_DIR --apply

Rows are only ever inserted into the target: nothing there is changed or removed, and the
source is not written to. A row counts as present when its natural key is, whatever its
number. Accounts, sessions and chats (users.db) are never merged. Manual labels that
disagree are left alone here; scripts/push_labels.sh settles those by date.
Back up the target first (scripts/vm_backup_databases.py).
"""

import argparse
import sqlite3
import sys
from pathlib import Path
from typing import Dict, List, Tuple

# Table -> the columns that identify a row, and whether its "id" is only a local row number.
# Labels and history go before classifications: they are added only for products that the
# target has not classified yet, so that labels of two different decisions never mix.
TABLES: Dict[str, List[Tuple[str, Tuple[str, ...], bool]]] = {
    "price_history.db": [
        ("tracked_items", ("query",), True),
        ("grocers", ("slug",), True),
        ("price_snapshots", ("item_query", "recorded_at", "store", "product_id", "product_name"), True),
        ("discount_snapshots", ("scanned_at", "item_query", "store", "product_id"), True),
        ("products", ("store", "product_id"), False),
        ("product_labels", ("store", "product_id"), False),
        ("classification_history", ("store", "product_id"), True),
        ("product_classification", ("store", "product_id"), False),
    ],
    "translations.db": [("translations", ("normalized_term", "source_lang", "target_lang"), False)],
}
CLASSIFIED_WITH = {"product_labels", "classification_history"}


def _columns(db: sqlite3.Connection, schema: str, table: str) -> List[str]:
    return [row[1] for row in db.execute(f"PRAGMA {schema}.table_info({table})")]


def merge(source: Path, target: Path, apply: bool = False) -> Dict[str, int]:
    """Insert the source's missing rows into the target; return the number per table."""
    added: Dict[str, int] = {}
    db = sqlite3.connect(target, timeout=60, isolation_level=None)
    try:
        db.execute("ATTACH ? AS src", (str(source),))
        # A preview only reads, so it is safe on a database in use
        db.execute("BEGIN IMMEDIATE" if apply else "PRAGMA query_only = 1")
        for table, key, numbered in TABLES[target.name]:
            columns = _columns(db, "src", table)
            if not columns:
                continue
            exists = bool(_columns(db, "main", table))
            if apply and not exists:
                for (ddl,) in db.execute(
                    "SELECT sql FROM src.sqlite_master WHERE tbl_name = ? AND sql IS NOT NULL ORDER BY type DESC", (table,)
                ).fetchall():
                    db.execute(ddl)
            unknown = set(columns) - set(_columns(db, "main", table))
            if unknown and (exists or apply):
                raise RuntimeError(f"{table}: the target has no column {', '.join(sorted(unknown))}")
            names = ", ".join(c for c in columns if not (numbered and c == "id"))
            present_in = "product_classification" if table in CLASSIFIED_WITH else table
            same = " AND ".join(f"t.{c} IS s.{c}" for c in key)
            missing = f"NOT EXISTS (SELECT 1 FROM main.{present_in} t WHERE {same})"
            if not _columns(db, "main", present_in):
                missing = "1"
            if not apply:
                added[table] = db.execute(f"SELECT count(*) FROM src.{table} s WHERE {missing}").fetchone()[0]
                continue
            before = db.execute(f"SELECT count(*) FROM main.{table}").fetchone()[0]
            db.execute(f"INSERT INTO main.{table} ({names}) SELECT {names} FROM src.{table} s WHERE {missing} ORDER BY s.rowid")
            added[table] = db.execute(f"SELECT count(*) FROM main.{table}").fetchone()[0] - before
        if apply:
            db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    finally:
        db.close()
    return added


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--apply", action="store_true", help="write; without it only the counts are shown")
    args = parser.parse_args()
    for name in TABLES:
        if not (args.source / name).exists() or not (args.target / name).exists():
            print(f"{name}: missing on one side, skipped", file=sys.stderr)
            continue
        for table, count in merge(args.source / name, args.target / name, args.apply).items():
            print(f"{name:18} {table:24} {count:>7} row(s) {'added' if args.apply else 'would be added'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
