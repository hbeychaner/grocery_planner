"""Search the catalog by what products are.

A query names a type and labels; the answer is every product of that type with those
labels, at its current price. Nothing here asks a store or a model.
"""

from collections import Counter
from typing import Dict, List, Optional, Sequence, Set, Tuple

from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.models.enums import StoreType, UnitType
from app.models.product import Facet, FoundProduct, StoreProduct
from app.services.catalog import CatalogService, ProductRecord
from app.services.classification_store import ClassificationRecord, LabelRecord
from app.services.names import label_name
from app.services.product_typing import Rules, default_rules, resolve_query
from app.services.store_prices import PriceRecord

# Links between types, not properties a person would filter by
_INTERNAL_LABELS = ("also:", "contains:")
_BASE_UNITS = {UnitType.GRAM: UnitType.KILOGRAM, UnitType.MILLILITER: UnitType.LITER}
# Attribute groups where picking one sibling replaces another (in addition to form labels)
_EXCLUSIVE_GROUPS: Tuple[Set[str], ...] = (
    {"whole", "semi_skimmed", "skimmed"},
    {"fine", "semi_coarse", "coarse"},
    {"free_range", "barn"},
    {"salted", "unsalted"},
)


class SearchResult(BaseModel):
    """Products of one type. ``type`` is None when the query names no known type."""

    query: str
    type: Optional[str] = None
    filters: List[str] = Field(default_factory=list)
    facets: List[Facet] = Field(default_factory=list)
    # Best value first
    products: List[FoundProduct] = Field(default_factory=list)
    # The same type in any form, for tracking frozen prices next to fresh ones
    any_form: List[FoundProduct] = Field(default_factory=list)

    @property
    def headline(self) -> List[FoundProduct]:
        """Products that may be called the best price: not mixes, and from one section only.

        That is the first section both stores have, so fresh milk is never set against long-life.
        """
        plain = [p for p in self.products if not p.secondary]
        stores_in: Dict[Optional[str], Set[StoreType]] = {}
        for product in plain:
            stores_in.setdefault(product.section, set()).add(product.store)
        shared = [section for section, stores in stores_in.items() if len(stores) > 1]
        section = shared[0] if shared else next(iter(stores_in), None)
        return [p for p in plain if p.section == section]

    def at(self, store: StoreType) -> List[FoundProduct]:
        return [p for p in self.products if p.store == store]


def base_unit(product: StoreProduct) -> UnitType:
    """The unit its unit price is per. Stores quote grams and millilitres per kilogram and litre."""
    return _BASE_UNITS.get(product.unit_type, product.unit_type)


class ProductSearchService:
    """Finds catalog products by type and labels."""

    def __init__(self, catalog: CatalogService, rules: Optional[Rules] = None) -> None:
        self.engine = catalog.engine
        self._rules = rules

    @property
    def rules(self) -> Rules:
        return self._rules or default_rules()

    def search(self, query: str, filters: Optional[Sequence[str]] = None) -> SearchResult:
        """Find products. ``filters`` replaces the labels the query and its type imply."""
        rules = self.rules
        resolved = resolve_query(query, rules)
        if resolved.type is None:
            return SearchResult(query=query)
        asked = list(dict.fromkeys(resolved.filters if filters is None else filters))
        active = asked + [f for f in resolved.default_filters if f not in asked] if filters is None else asked

        found = self._of_types(resolved.types)
        wants_flavour = any(f.startswith("flavour:") for f in active)
        sections: List[str] = rules.types.get(resolved.type, {}).get("split", [])
        for product in found:
            product.secondary = product.type not in resolved.types or (wants_flavour and "mix" in product.labels)
            product.section = next((s for s in sections if s in product.labels), None)

        forms = set(rules.form_labels)
        # A form named in the query stays; only the assumed default is lifted
        lifted = set(resolved.default_filters) if filters is None else set()
        shown = self._ranked([p for p in found if set(active) <= set(p.labels)], sections)
        return SearchResult(
            query=query,
            type=resolved.type,
            filters=active,
            facets=self._facets(found, set(active), forms),
            products=shown,
            any_form=self._ranked([p for p in found if set(active) - lifted <= set(p.labels)], sections),
        )

    def on_sale(self, items: Sequence[str]) -> List[Tuple[str, FoundProduct]]:
        """Discounted products matching any of ``items``, each once, under the most specific item."""
        rules = self.rules
        wanted: List[Tuple[int, str, Set[str], Set[str]]] = []
        for item in items:
            resolved = resolve_query(item, rules)
            labels = set(resolved.filters + resolved.default_filters)
            if resolved.type:
                # Fewer types and more labels is more specific: "gouda" before "cheese"
                wanted.append((len(resolved.types) * 100 - len(labels), item, set(resolved.types), labels))
        wanted.sort()
        types = set().union(*(w[2] for w in wanted)) if wanted else set()

        price, record = PriceRecord, ClassificationRecord
        discounted = and_(price.in_stock.is_(True), func.json_array_length(price.product, "$.sales") > 0)
        with Session(self.engine) as session:
            labels_of: Dict[Tuple[str, str], List[str]] = {}
            for store, product_id, label in session.execute(
                select(LabelRecord.store, LabelRecord.product_id, LabelRecord.label)
                .join(price, and_(price.store == LabelRecord.store, price.product_id == LabelRecord.product_id))
                .where(discounted)
            ):
                labels_of.setdefault((store, product_id), []).append(label)
            rows = session.execute(
                select(price.store, price.product_id, price.product, record.type)
                .join(record, and_(record.store == price.store, record.product_id == price.product_id))
                .where(discounted, record.type.in_(types))
            )
            found: List[Tuple[str, FoundProduct]] = []
            for store, product_id, data, product_type in rows:
                own = set(labels_of.get((store, product_id), []))
                match = next((name for _, name, of, needs in wanted if product_type in of and needs <= own), None)
                if match is not None:
                    found.append((match, FoundProduct(**data, type=product_type, labels=sorted(own))))
            return found

    def _of_types(self, types: Sequence[str]) -> List[FoundProduct]:
        """Every available product that is, or contains, one of the types."""
        links = [f"{prefix}{t}" for t in types for prefix in _INTERNAL_LABELS]
        linked = select(LabelRecord.store, LabelRecord.product_id).where(LabelRecord.label.in_(links)).subquery()
        record = ClassificationRecord
        chosen = (
            select(record.store, record.product_id, record.type)
            .outerjoin(linked, and_(linked.c.store == record.store, linked.c.product_id == record.product_id))
            .where(or_(record.type.in_(types), linked.c.product_id.is_not(None)))
            .distinct()
            .subquery()
        )
        price = PriceRecord
        with Session(self.engine) as session:
            labels: Dict[Tuple[str, str], List[str]] = {}
            for store, product_id, label in session.execute(
                select(LabelRecord.store, LabelRecord.product_id, LabelRecord.label).join(
                    chosen, and_(chosen.c.store == LabelRecord.store, chosen.c.product_id == LabelRecord.product_id)
                )
            ):
                labels.setdefault((store, product_id), []).append(label)
            rows = session.execute(
                select(
                    price.store,
                    price.product_id,
                    price.product,
                    chosen.c.type,
                    ProductRecord.ean,
                    ProductRecord.brand,
                )
                .join(chosen, and_(chosen.c.store == price.store, chosen.c.product_id == price.product_id))
                .outerjoin(
                    ProductRecord,
                    and_(ProductRecord.store == price.store, ProductRecord.product_id == price.product_id),
                )
                .where(price.in_stock.is_(True))
            )
            results: List[FoundProduct] = []
            for store, product_id, data, product_type, ean, catalog_brand in rows:
                payload = dict(data)
                if not payload.get("brand") and catalog_brand:
                    payload["brand"] = catalog_brand
                results.append(
                    FoundProduct(
                        **payload,
                        ean=ean,
                        type=product_type,
                        labels=sorted(labels.get((store, product_id), [])),
                    )
                )
            return results

    @staticmethod
    def _ranked(products: List[FoundProduct], sections: Sequence[str]) -> List[FoundProduct]:
        """Best value first. Unit prices compare only within one unit, so the most common unit leads."""
        units = Counter(base_unit(p) for p in products if not p.secondary and p.unit_price)
        by_frequency = [unit for unit, _ in units.most_common()]

        def key(p: FoundProduct) -> Tuple[bool, int, int, bool, float]:
            unit = base_unit(p)
            return (
                p.secondary,
                sections.index(p.section) if p.section else len(sections),
                by_frequency.index(unit) if unit in by_frequency else len(by_frequency),
                not p.unit_price,
                float(p.unit_price or p.price),
            )

        return sorted(products, key=key)

    @staticmethod
    def _facets(found: List[FoundProduct], active: Set[str], forms: Set[str]) -> List[Facet]:
        def matching(filters: Set[str]) -> int:
            return sum(filters <= set(p.labels) for p in found)

        present = {label for p in found for label in p.labels if not label.startswith(_INTERNAL_LABELS)}
        facets = []
        for label in present | active:
            is_form = label in forms
            group = forms if is_form else next((g for g in _EXCLUSIVE_GROUPS if label in g), None)
            base = active - group if group else active
            count = matching(base | {label})
            en, cs = label_name(label, "en"), label_name(label, "cs")
            facets.append(
                Facet(label=label, name_en=en, name_cs=cs, count=count, active=label in active, is_form=is_form)
            )
        return sorted(facets, key=lambda f: (not f.is_form, f.count == 0, -f.count, f.label))
