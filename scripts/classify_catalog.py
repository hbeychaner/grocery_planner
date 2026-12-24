"""Apply the type rules to the product catalog and write a review sheet.

    .venv/bin/python -m scripts.classify_catalog --dry-run   # preview a rule change
    .venv/bin/python -m scripts.classify_catalog
"""

import argparse
import collections
import sys
from pathlib import Path
from typing import List

from app.core.config import settings
from app.services.catalog import CatalogProduct, CatalogService
from app.services.classification_store import ClassificationService
from app.services.product_typing import AUTOMATIC, MANUAL, NEEDS_REVIEW, default_rules


def review_sheet(catalog: CatalogService, service: ClassificationService) -> str:
    """Markdown listing what each pilot product was assigned, and the review queue."""
    stored = service.get_all()
    pilot = list(default_rules().types)
    by_type = collections.defaultdict(list)
    queue: List[str] = []
    for product in catalog.iter_products():
        result = stored.get((product.store, product.id))
        if result is None:
            continue
        link = f"[{product.name.replace('|', '/')}]({product.url})"
        if result.status == NEEDS_REVIEW:
            path = " > ".join(product.category[-2:])
            queue.append(f"| {link} | {product.store} | {path} | {result.reason} |")
        elif result.status in (AUTOMATIC, MANUAL) and result.type in pilot:
            labels = ", ".join(result.labels) or "none"
            also = [label[5:] for label in result.labels if label.startswith("also:")]
            for listed_type in [result.type, *also]:
                by_type[listed_type].append(f"| {link} | {product.store} | {labels} |")

    lines = ["# Classification review", "", "| Type | Products |", "|---|---|"]
    lines += [f"| {t} | {len(by_type[t])} |" for t in pilot if by_type[t]]
    lines += [f"| needs review | {len(queue)} |", ""]
    for product_type in pilot:
        if by_type[product_type]:
            lines += [f"## {product_type}", "", "| Product | Store | Labels |", "|---|---|---|"]
            lines += sorted(by_type[product_type], key=str.lower) + [""]
    lines += ["## Needs review", "", "| Product | Store | Store category | Why |", "|---|---|---|---|"]
    lines += sorted(queue, key=str.lower) + [""]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, help="database file (default: the price history database)")
    parser.add_argument("--dry-run", action="store_true", help="show what would change without writing")
    parser.add_argument("--report", type=Path, default=settings.base_dir / "data" / "classification_review.md")
    args = parser.parse_args()

    catalog = CatalogService(args.db)
    service = ClassificationService(catalog)
    changes = service.apply_rules(dry_run=args.dry_run)

    print(f"{len(changes)} product(s) {'would change' if args.dry_run else 'changed'}")
    moves = collections.Counter((c.old_type or c.old_status or "new", c.new_type or c.new_status) for c in changes)
    for (old, new), count in moves.most_common(20):
        print(f"  {count:5d}  {old} -> {new}")
    if args.dry_run:
        for change in changes[:40]:
            print(f"  {change.store}:{change.product_id} {change.name}: {change.old_type} -> {change.new_type}")
    else:
        args.report.write_text(review_sheet(catalog, service), encoding="utf-8")
        statuses = collections.Counter(c.status for c in service.get_all().values())
        print("Totals:", dict(statuses))
        print(f"Review sheet: {args.report}")
    if service.needs_recheck():
        print(f"{len(service.needs_recheck())} manually labelled product(s) changed in the store; check them again")
    catalog.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
