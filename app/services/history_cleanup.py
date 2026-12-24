"""Applies the type rules to recorded prices.

A past Rohlík or Košík price counts for an item only if the price tracker would accept that
product for it today. Prices that do not count are marked with a reason and left out of every
chart and average; no price is ever deleted, and a later rule change can bring one back.
"""

from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple

import yaml
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.classification_store import ClassificationRecord, LabelRecord
from app.services.price_history import PriceHistoryService, PriceSnapshotRecord, line_unit, to_base_unit
from app.services.product_typing import ResolvedQuery, Rules, default_rules, resolve_query

EXCLUDED_RUNS_PATH = settings.base_dir / "config" / "excluded_price_runs.yaml"
STORES = ("rohlik", "kosik")

OTHER_PRODUCT = "other product"
OTHER_VARIETY = "other variety"
OTHER_FORM = "other form"
OTHER_UNIT = "other unit"
UNKNOWN_PRODUCT = "unknown product"

Key = Tuple[str, str]


class CleanupResult(BaseModel):
    """What a cleanup decided. ``changed`` counts rows whose mark or variant differs from before."""

    checked: int = 0
    counted: int = 0
    excluded: Dict[str, int] = {}
    changed: int = 0


def reason_to_exclude(wanted: ResolvedQuery, product_type: Optional[str], labels: FrozenSet[str]) -> Optional[str]:
    """Why a product's price does not count for an item, or None if it does."""
    if product_type not in wanted.types:
        return OTHER_PRODUCT
    if not set(wanted.filters) <= labels:
        return OTHER_VARIETY
    if "mix" in labels and any(f.startswith("flavour:") for f in wanted.filters):
        return OTHER_VARIETY
    # Frozen prices are kept next to the default form, as a variant of their own
    if not set(wanted.default_filters) <= labels and ("frozen" not in labels or "bio" in labels):
        return OTHER_FORM
    return None


class HistoryCleanupService:
    """Marks recorded prices that belong to the wrong product."""

    def __init__(self, history: PriceHistoryService, runs_path: Path = EXCLUDED_RUNS_PATH) -> None:
        self.engine = history.engine
        self.runs_path = runs_path

    def _excluded_runs(self) -> Dict[Tuple[str, datetime], str]:
        runs: List[Dict[str, Any]] = yaml.safe_load(self.runs_path.read_text(encoding="utf-8")) or []
        return {(run["store"], datetime.fromisoformat(run["recorded_at"])): run["reason"] for run in runs}

    @staticmethod
    def _products(session: Session, rules: Rules) -> Dict[Key, Tuple[Optional[str], FrozenSet[str]]]:
        """Type and labels of every recorded product."""
        labels: Dict[Key, Set[str]] = defaultdict(set)
        for store, product_id, label in session.execute(select(LabelRecord.store, LabelRecord.product_id, LabelRecord.label)):
            labels[store, product_id].add(label)
        record = ClassificationRecord
        products = {
            (store, product_id): (product_type, frozenset(labels.get((store, product_id), ())))
            for store, product_id, product_type in session.execute(select(record.store, record.product_id, record.type))
        }
        # Products the store withdrew before they reached the catalog
        for key, override in rules.overrides.items():
            store, _, product_id = key.partition(":")
            if "type" in override:
                products.setdefault((store, product_id), (override["type"], frozenset(override.get("labels", []))))
        return products

    def apply(self, rules: Optional[Rules] = None, dry_run: bool = False) -> CleanupResult:
        """Decide every store price again and write the ones that changed."""
        rules = rules or default_rules()
        runs = self._excluded_runs()
        row = PriceSnapshotRecord
        with Session(self.engine) as session:
            products = self._products(session, rules)
            prices = session.execute(
                select(row.id, row.item_query, row.store, row.product_id, row.recorded_at, row.is_bio, row.is_frozen, row.excluded, row.unit_type)
                .where(row.store.in_(STORES))
                .order_by(row.recorded_at, row.id)
            ).all()

            wanted = {item: resolve_query(item, rules) for item in {p.item_query for p in prices}}
            decided: Dict[int, Tuple[Optional[str], bool, bool]] = {}
            sections: Dict[str, Dict[str, Set[str]]] = defaultdict(lambda: defaultdict(set))
            section_of: Dict[int, Tuple[str, Optional[str]]] = {}
            for price in prices:
                want = wanted[price.item_query]
                if want.type is None:  # an item without a type: nothing to judge its prices by
                    decided[price.id] = (None, price.is_bio, price.is_frozen)
                    continue
                known = products.get((price.store, price.product_id))
                reason = runs.get((price.store, price.recorded_at))
                if reason is None:
                    reason = reason_to_exclude(want, *known) if known else UNKNOWN_PRODUCT
                labels = known[1] if known else frozenset()
                frozen = rules.is_frozen_variant(known[0] if known else None, labels)
                variant = (price.is_bio, price.is_frozen) if reason else ("bio" in labels, frozen)
                decided[price.id] = (reason, *variant)
                split = rules.types.get(want.type, {}).get("split", [])
                if split and reason is None:
                    section = next((s for s in split if s in labels), None)
                    section_of[price.id] = (price.item_query, section)
                    if section:
                        sections[price.item_query][section].add(price.store)

            # One line shows one section: the first that both stores have, as in a search
            for price_id, (item, section) in section_of.items():
                split = rules.types[str(wanted[item].type)]["split"]
                present = sorted(sections[item], key=split.index)
                shared = [s for s in present if len(sections[item][s]) > 1]
                if section != next(iter(shared or present), None):
                    decided[price_id] = (OTHER_FORM, *decided[price_id][1:])

            # One line keeps one unit: a price per piece cannot be averaged with prices per kilogram
            lines: Dict[Tuple[str, str, bool, bool], List[Any]] = defaultdict(list)
            for price in prices:
                reason, is_bio, is_frozen = decided[price.id]
                if reason is None:
                    lines[price.item_query, price.store, is_bio, is_frozen].append(price)
            for line in lines.values():
                unit = line_unit(p.unit_type for p in line)
                for price in line:
                    if unit and to_base_unit(price.unit_type) != unit:
                        decided[price.id] = (OTHER_UNIT, *decided[price.id][1:])

            changes = [
                {"id": p.id, "excluded": decided[p.id][0], "is_bio": decided[p.id][1], "is_frozen": decided[p.id][2]}
                for p in prices
                if decided[p.id] != (p.excluded, p.is_bio, p.is_frozen)
            ]
            if changes and not dry_run:
                session.execute(update(row), changes)
                session.commit()
        reasons = Counter(reason for reason, _, _ in decided.values() if reason)
        return CleanupResult(
            checked=len(prices),
            counted=len(prices) - sum(reasons.values()),
            excluded=dict(reasons.most_common()),
            changed=len(changes),
        )
