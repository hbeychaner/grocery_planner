"""Import the configured store categories into the product catalog.

    .venv/bin/python -m scripts.ingest_catalog
    .venv/bin/python -m scripts.ingest_catalog --store kosik --db /tmp/catalog.db
"""

import argparse
import logging
import sys
from pathlib import Path

import yaml

from app.core.config import settings
from app.services.catalog import CatalogService
from app.services.catalog_ingest import IMPORTERS, IngestError, make_client
from app.services.classification_store import ClassificationService


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--store", choices=sorted(IMPORTERS), help="import one store only")
    parser.add_argument("--db", type=Path, help="database file (default: the price history database)")
    parser.add_argument("--config", type=Path, default=settings.base_dir / "config" / "catalog_categories.yaml")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")

    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    catalog = CatalogService(args.db)
    failed = False
    with make_client() as client:
        for store in [args.store] if args.store else sorted(IMPORTERS):
            try:
                result = IMPORTERS[store](client).run(config[store], catalog)
            except IngestError as exc:
                print(f"{store}: FAILED, nothing written. {exc}", file=sys.stderr)
                failed = True
                continue
            saved = result.saved
            print(
                f"{store}: {result.listed} listed, {saved.added} added, {saved.changed} changed, "
                f"{saved.unchanged} unchanged, {result.skipped} skipped"
            )
            for category, count in result.category_counts.items():
                print(f"  {count:5d}  {category}")
    changes = ClassificationService(catalog).apply_rules()
    print(f"classification: {len(changes)} product(s) new or changed")
    catalog.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
