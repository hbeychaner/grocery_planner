"""Replace recorded Rohlík Xtra prices with the regular price that was saved next to them.

    python3 scripts/correct_member_prices.py DATABASE RECORD.json            # preview
    python3 scripts/correct_member_prices.py DATABASE RECORD.json --apply
    python3 scripts/correct_member_prices.py DATABASE RECORD.json --undo

Until 2026-12-25 the app recorded the price for members of the paid Xtra programme. The old
values are written to RECORD.json before anything changes, and --undo puts them back.
"""

import argparse
import json
import sqlite3
from pathlib import Path

CHANGED = ("price", "original_price", "unit_price", "original_unit_price", "is_on_sale", "discount_percentage", "sale_type")
MEMBER = "store = 'rohlik' AND sale_type = 'premium' AND original_price > 0 AND original_unit_price > 0"


def correct(db: sqlite3.Connection, record: Path, apply: bool) -> int:
    """Return how many prices are, or would be, corrected."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute(f"SELECT id, {', '.join(CHANGED)} FROM price_snapshots WHERE {MEMBER}").fetchall()
        if apply and rows:
            # Never overwrite an earlier record: it holds the only copy of those values
            with record.open("x", encoding="utf-8") as file:
                json.dump(rows, file)
            db.execute(
                "UPDATE price_snapshots SET price = original_price, unit_price = original_unit_price, original_price = NULL, "
                f"original_unit_price = NULL, is_on_sale = 0, discount_percentage = NULL, sale_type = NULL WHERE {MEMBER}"
            )
    return len(rows)


def undo(db: sqlite3.Connection, record: Path) -> int:
    rows = json.loads(record.read_text(encoding="utf-8"))
    with db:
        db.executemany(
            f"UPDATE price_snapshots SET {', '.join(f'{c} = ?' for c in CHANGED)} WHERE id = ?",
            [(*values, row_id) for row_id, *values in rows],
        )
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("database", type=Path)
    parser.add_argument("record", type=Path)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--apply", action="store_true")
    action.add_argument("--undo", action="store_true")
    args = parser.parse_args()
    db = sqlite3.connect(f"file:{args.database}?mode=rw", uri=True, timeout=30)
    try:
        if args.undo:
            print(f"{undo(db, args.record)} prices put back")
        else:
            count = correct(db, args.record, args.apply)
            print(f"{count} prices {'corrected' if args.apply else 'would be corrected'}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
