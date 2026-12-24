"""Save prices read from shelf photos, from a CSV file the user has approved.

    .venv/bin/python -m scripts.import_shelf_prices visit.csv            # preview, writes nothing
    .venv/bin/python -m scripts.import_shelf_prices visit.csv --apply

Columns: grocer, date (YYYY-MM-DD), item (a tracked item), product, brand, price, regular_price,
sale (empty, sale or loyalty), size, unit (kg, g, l, ml, pcs), track (a category: start tracking the item).
``price`` is what the package costs now. Nothing is saved if any row has a problem. Rows already saved are skipped.
"""

import argparse
import csv
import sys
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError, field_validator

from app.services.price_history import PriceHistoryService, infer_unit_price
from app.services.product_typing import resolve_query

SALE_TYPES = ("sale", "loyalty")


class ShelfPrice(BaseModel):
    """One approved row."""

    grocer: str = Field(min_length=1)
    date: date
    item: str = Field(min_length=1)
    product: str = Field(min_length=1)
    brand: Optional[str] = None
    price: float = Field(gt=0)
    regular_price: Optional[float] = Field(default=None, gt=0)
    sale: Optional[str] = None
    size: float = Field(gt=0)
    unit: str
    track: Optional[str] = None

    @field_validator("*", mode="before")
    @classmethod
    def _blank_is_missing(cls, value: object) -> object:
        return (value.strip() or None) if isinstance(value, str) else value

    @property
    def name(self) -> str:
        """The product with its package size, which tells two sizes of one product apart."""
        return f"{self.product} {self.size:g} {self.unit}"


def _problems(row: ShelfPrice, tracked: List[str]) -> List[str]:
    found = []
    if row.date > date.today():
        found.append("the date is in the future")
    if row.sale is not None and row.sale not in SALE_TYPES:
        found.append(f"sale must be empty, {' or '.join(SALE_TYPES)}")
    if row.regular_price is not None and row.regular_price <= row.price:
        found.append("the regular price is not higher than the price")
    if row.regular_price is not None and row.sale is None:
        found.append("a regular price needs sale or loyalty in the sale column")
    if row.item.lower() not in tracked:
        if row.track is None:
            found.append(f"'{row.item}' is not tracked: fill in track or remove the row")
        elif not resolve_query(row.item).types:
            found.append(f"'{row.item}' is not a known product type")
    try:
        infer_unit_price(row.price, row.size, row.unit)
    except ValueError as exc:
        found.append(str(exc))
    return found


def read(path: Path, history: PriceHistoryService) -> Tuple[List[ShelfPrice], List[str]]:
    """The rows of the file and every problem in them."""
    tracked = [item.query for item in history.list_tracked_items(active_only=True)]
    rows: List[ShelfPrice] = []
    problems: List[str] = []
    with path.open(encoding="utf-8-sig", newline="") as file:
        for number, record in enumerate(csv.DictReader(file), start=2):
            try:
                row = ShelfPrice.model_validate(record)
            except ValidationError as exc:
                problems += [f"line {number}: {error['loc'][0]}: {error['msg']}" for error in exc.errors()]
                continue
            problems += [f"line {number}: {problem}" for problem in _problems(row, tracked)]
            rows.append(row)
    return rows, problems


def save(rows: List[ShelfPrice], history: PriceHistoryService) -> Tuple[int, int]:
    """Store the rows; return how many were saved and how many were there already."""
    grocers: Dict[str, int] = {}
    saved = skipped = 0
    for row in rows:
        if row.grocer not in grocers:
            grocers[row.grocer] = history.add_grocer(row.grocer).id
        if row.track:
            history.add_tracked_item(row.item, category=row.track)
        present = history.list_manual_prices(grocer_id=grocers[row.grocer], item_query=row.item, limit=10_000)
        if any((entry.recorded_on, entry.product_name) == (row.date.isoformat(), row.name) for entry in present):
            skipped += 1
            continue
        history.record_manual_price(
            grocers[row.grocer],
            row.item,
            row.date,
            price=row.price,
            package_size=row.size,
            package_unit=row.unit,
            product_name=row.name,
            brand=row.brand,
            original_price=row.regular_price,
            sale_type=row.sale,
        )
        saved += 1
    return saved, skipped


def main(argv: Optional[List[str]] = None, history: Optional[PriceHistoryService] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=Path)
    parser.add_argument("--apply", action="store_true", help="save the prices; without it they are only shown")
    args = parser.parse_args(argv)
    history = history or PriceHistoryService()

    rows, problems = read(args.file, history)
    for row in rows:
        if row.unit.lower() in ("kg", "g", "l", "ml", "pcs"):
            unit_price, base = infer_unit_price(row.price, row.size, row.unit)
            regular = f" (regular {row.regular_price:g}, {row.sale})" if row.regular_price else f" ({row.sale})" if row.sale else ""
            print(f"{row.grocer} {row.date}  {row.item}: {row.name}  {row.price:g} Kč{regular} = {unit_price:.2f} Kč/{base}")
    if problems:
        print("\nNothing saved. Fix these first:", *problems, sep="\n  ", file=sys.stderr)
        return 1
    if not args.apply:
        print(f"\n{len(rows)} row(s) ready. Run again with --apply to save them.")
        return 0
    saved, skipped = save(rows, history)
    print(f"\n{saved} saved, {skipped} already there.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
