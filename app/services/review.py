"""What the review page shows and the decisions it records."""

import random
from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.services.catalog import ProductRecord
from app.services.classification_store import ClassificationRecord, ClassificationService, HistoryRecord, LabelRecord
from app.services.names import full_label_name, type_name
from app.services.product_typing import MANUAL, NEEDS_REVIEW, NOT_TRACKED, Rules, default_rules, normalize

PREFIXED_LABELS = ("flavour:", "contains:", "also:")


class ReviewItem(BaseModel):
    """One catalog product with its current classification."""

    store: str
    product_id: str
    name: str
    brand: Optional[str] = None
    category: List[str] = Field(default_factory=list)
    ingredients: Optional[str] = None
    url: str
    images: List[str] = Field(default_factory=list)
    type: Optional[str] = None
    status: str
    reason: str = ""
    labels: Dict[str, str] = Field(default_factory=dict)
    needs_recheck: bool = False


class ReviewPage(BaseModel):
    total: int
    items: List[ReviewItem]


class ReviewSummary(BaseModel):
    queue: int
    manual: int
    not_tracked: int
    types: Dict[str, int]


class Name(BaseModel):
    """What a type or label is called. ``words`` are other names a search for it may use."""

    en: str
    cs: str
    words: List[str] = Field(default_factory=list)


class ReviewOptions(BaseModel):
    types: Dict[str, Name]
    labels: Dict[str, Name]
    labels_for_type: Dict[str, List[str]]


class HistoryEntry(BaseModel):
    changed_at: datetime
    old_type: Optional[str] = None
    new_type: Optional[str] = None
    old_status: Optional[str] = None
    new_status: str
    labels: List[str]
    reason: str


class ReviewService:
    """Reads the queue and audit views, and records decisions."""

    def __init__(self, classifications: ClassificationService, rules: Optional[Rules] = None) -> None:
        self.classifications = classifications
        self.engine = classifications.engine
        self.rules = rules or default_rules()

    def options(self) -> ReviewOptions:
        rules = self.rules
        ruled = [r.get("type") for section in rules.sections for r in section["rules"]]
        ruled += [r.get("type") for r in rules.fallback]
        types = {t for t in ruled if t and not t.startswith("$")} | set(rules.types) | {"fruit_mix"}
        types |= set(rules.berry_types)
        labels_for_type = {}
        for product_type in types:
            offered = [r["label"] for r in rules.label_rules if product_type in r.get("types", [product_type])]
            if product_type in rules.flavoured_types:
                offered += [f"flavour:{fruit}" for fruit in rules.fruits]
            if product_type in rules.mixable_types or product_type == "fruit_mix":
                offered.append("mix")
            if product_type == "fruit_mix":
                offered += [f"contains:{rules.fruits[f]['plural']}" for f in rules.fruits]
            if product_type in ("shampoo", "body_wash"):
                other = "body_wash" if product_type == "shampoo" else "shampoo"
                offered += ["hair_and_body", f"also:{other}"]
            labels_for_type[product_type] = list(dict.fromkeys(offered))
        labels = {label for names in labels_for_type.values() for label in names}
        with Session(self.engine) as session:
            # A product can carry a label that its type no longer offers
            labels |= set(session.scalars(select(LabelRecord.label).distinct()))
        return ReviewOptions(
            types={
                t: Name(en=type_name(t, "en"), cs=type_name(t, "cs"), words=rules.types.get(t, {}).get("aliases", []))
                for t in sorted(types)
            },
            labels={i: Name(en=full_label_name(i, "en"), cs=full_label_name(i, "cs")) for i in sorted(labels)},
            labels_for_type=labels_for_type,
        )

    def summary(self) -> ReviewSummary:
        summary = ReviewSummary(queue=0, manual=0, not_tracked=0, types={})
        stmt = select(ClassificationRecord.type, ClassificationRecord.status, ClassificationRecord.needs_recheck)
        with Session(self.engine) as session:
            for product_type, status, needs_recheck in session.execute(stmt):
                summary.queue += status == NEEDS_REVIEW or needs_recheck
                summary.manual += status == MANUAL
                summary.not_tracked += status == NOT_TRACKED
                if product_type:
                    summary.types[product_type] = summary.types.get(product_type, 0) + 1
        return summary

    def items(
        self,
        queue: bool = False,
        product_type: Optional[str] = None,
        status: Optional[str] = None,
        query: str = "",
        limit: int = 20,
        offset: int = 0,
        sample: bool = False,
    ) -> ReviewPage:
        """List products. ``queue`` is what waits for a person; ``sample`` picks at random."""
        record = ClassificationRecord
        stmt = (
            select(record.store, record.product_id, ProductRecord.name)
            .join(
                ProductRecord,
                (ProductRecord.store == record.store) & (ProductRecord.product_id == record.product_id),
            )
            .order_by(ProductRecord.name, record.store, record.product_id)
        )
        if queue:
            stmt = stmt.where(or_(record.status == NEEDS_REVIEW, record.needs_recheck.is_(True)))
        if product_type:
            stmt = stmt.where(record.type == product_type)
        if status:
            stmt = stmt.where(record.status == status)
        wanted = normalize(query)
        with Session(self.engine) as session:
            keys = [(s, p) for s, p, name in session.execute(stmt) if wanted in normalize(name)]
            chosen = random.sample(keys, min(limit, len(keys))) if sample else keys[offset : offset + limit]
            return ReviewPage(total=len(keys), items=[self._item(session, key) for key in chosen])

    def item(self, store: str, product_id: str) -> ReviewItem:
        with Session(self.engine) as session:
            return self._item(session, (store, product_id))

    def _item(self, session: Session, key: tuple[str, str]) -> ReviewItem:
        record = session.get(ClassificationRecord, key)
        row = session.get(ProductRecord, key)
        if record is None or row is None:
            raise LookupError(f"{key[0]}:{key[1]} is not in the catalog")
        product = row.to_product()
        labels = session.scalars(select(LabelRecord).where(LabelRecord.store == key[0], LabelRecord.product_id == key[1]))
        return ReviewItem(
            store=product.store,
            product_id=product.id,
            name=product.name,
            brand=product.brand,
            category=product.category,
            ingredients=product.ingredients,
            url=product.url,
            images=product.image_urls,
            type=record.type,
            status=record.status,
            reason=record.reason,
            labels={label.label: label.evidence for label in labels},
            needs_recheck=record.needs_recheck,
        )

    def history(self, store: str, product_id: str) -> List[HistoryEntry]:
        stmt = (
            select(HistoryRecord)
            .where(HistoryRecord.store == store, HistoryRecord.product_id == product_id)
            .order_by(HistoryRecord.id.desc())
        )
        with Session(self.engine) as session:
            return [HistoryEntry.model_validate(r, from_attributes=True) for r in session.scalars(stmt)]

    def decide(self, store: str, product_id: str, product_type: Optional[str], labels: List[str]) -> ReviewItem:
        """Record a person's decision. ``product_type`` None means "not tracked"."""
        types = set(self.options().types)
        if product_type is not None and product_type not in types:
            raise ValueError(f"unknown type: {product_type}")
        known = {r["label"] for r in self.rules.label_rules} | {"mix", "hair_and_body"}
        for label in labels:
            if label not in known and not label.startswith(PREFIXED_LABELS):
                raise ValueError(f"unknown label: {label}")
        self.classifications.set_manual(store, product_id, product_type, labels)
        return self.item(store, product_id)

    def revert(self, store: str, product_id: str) -> ReviewItem:
        """Drop a manual decision and classify the product by the rules again."""
        self.classifications.clear_manual(store, product_id, self.rules)
        return self.item(store, product_id)
