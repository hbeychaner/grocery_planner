"""Import the stores' new products now, instead of waiting for the app's weekly import.

    .venv/bin/python -m scripts.ingest_catalog
    .venv/bin/python -m scripts.ingest_catalog --all               # read every product's details again
    .venv/bin/python -m scripts.ingest_catalog --store kosik --db /tmp/catalog.db
"""

import argparse
import logging
import sys
from datetime import timedelta
from pathlib import Path

from app.core.config import settings
from app.services.catalog import CatalogService
from app.services.catalog_ingest import DETAIL_MAX_AGE, IMPORTERS
from app.services.catalog_update import CATEGORIES_PATH, MAX_DETAILS, STATUS_PATH, CatalogUpdater
from app.services.classification_store import ClassificationService


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--store", choices=sorted(IMPORTERS), help="import one store only")
    parser.add_argument("--db", type=Path, help="database file (default: the price history database)")
    parser.add_argument("--config", type=Path, default=CATEGORIES_PATH)
    parser.add_argument(
        "--limit", type=int, default=MAX_DETAILS, help="most products to read per store (default: %(default)s)"
    )
    parser.add_argument("--all", action="store_true", help="read every product's details again, without a limit")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")

    # Another database keeps its own status, so the app's schedule is not affected
    own_db = args.db is None or args.db.resolve() == settings.price_history_db_path.resolve()
    status_path = STATUS_PATH if own_db else args.db.with_suffix(".import.json")
    catalog = CatalogService(args.db)
    updater = CatalogUpdater(ClassificationService(catalog), status_path, args.config)
    stores = [args.store] if args.store else sorted(IMPORTERS)
    results = updater.update(
        stores,
        limit=None if args.all else args.limit,
        max_age=timedelta(0) if args.all else DETAIL_MAX_AGE,
    )
    status = updater.status()
    for store in stores:
        if store in results:
            result, saved = results[store], results[store].saved
            print(
                f"{store}: {result.listed} listed, {saved.added} added, {saved.changed} changed, "
                f"{saved.unchanged} unchanged, {result.skipped} skipped, {result.waiting} waiting for the next run"
            )
            for category, count in result.category_counts.items():
                print(f"  {count:5d}  {category}")
        if not status.stores[store].ok:
            print(f"{store}: FAILED. {status.stores[store].error}", file=sys.stderr)
    catalog.close()
    return 0 if all(status.stores[store].ok for store in stores) else 1


if __name__ == "__main__":
    sys.exit(main())
