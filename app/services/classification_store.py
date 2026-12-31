"""Stored classifications, their labels and the history of every change."""

from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel
from sqlalchemy import JSON, Boolean, DateTime, Integer, String, delete, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.services.catalog import CatalogBase, CatalogProduct, CatalogService
from app.services.product_typing import MANUAL, Classification, Rules, classify, default_rules

Key = Tuple[str, str]


class ClassificationRecord(CatalogBase):
    """What one store product is."""

    __tablename__ = "product_classification"

    store: Mapped[str] = mapped_column(String, primary_key=True)
    product_id: Mapped[str] = mapped_column(String, primary_key=True)
    type: Mapped[Optional[str]] = mapped_column(String, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String, nullable=False, index=True)
    reason: Mapped[str] = mapped_column(String, nullable=False, default="")
    rules_version: Mapped[str] = mapped_column(String, nullable=False, default="")
    content_hash: Mapped[str] = mapped_column(String, nullable=False, default="")
    # Set when a manually labelled product's store metadata changes
    needs_recheck: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    classified_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class LabelRecord(CatalogBase):
    """One label on a product, with where it came from."""

    __tablename__ = "product_labels"

    store: Mapped[str] = mapped_column(String, primary_key=True)
    product_id: Mapped[str] = mapped_column(String, primary_key=True)
    label: Mapped[str] = mapped_column(String, primary_key=True, index=True)
    evidence: Mapped[str] = mapped_column(String, nullable=False)


class HistoryRecord(CatalogBase):
    """One change to a product's type, status or labels."""

    __tablename__ = "classification_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store: Mapped[str] = mapped_column(String, nullable=False)
    product_id: Mapped[str] = mapped_column(String, nullable=False)
    old_type: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    new_type: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    old_status: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    new_status: Mapped[str] = mapped_column(String, nullable=False)
    labels: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)
    reason: Mapped[str] = mapped_column(String, nullable=False, default="")
    changed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class Change(BaseModel):
    """A difference between what is stored and what the rules now say."""

    store: str
    product_id: str
    name: str
    old_type: Optional[str] = None
    new_type: Optional[str] = None
    old_status: Optional[str] = None
    new_status: str
    labels: List[str]


class ClassificationService:
    """Applies the rules to the catalog. Manual decisions are never overwritten."""

    def __init__(self, catalog: CatalogService) -> None:
        self.catalog = catalog
        self.engine = catalog.engine
        CatalogBase.metadata.create_all(self.engine)

    def get_all(self) -> Dict[Key, Classification]:
        with Session(self.engine) as session:
            labels: Dict[Key, Dict[str, str]] = {}
            for row in session.scalars(select(LabelRecord)):
                labels.setdefault((row.store, row.product_id), {})[row.label] = row.evidence
            return {
                (r.store, r.product_id): Classification(
                    type=r.type, status=r.status, reason=r.reason, evidence=labels.get((r.store, r.product_id), {})
                )
                for r in session.scalars(select(ClassificationRecord))
            }

    def needs_recheck(self) -> List[Key]:
        with Session(self.engine) as session:
            stmt = select(ClassificationRecord).where(ClassificationRecord.needs_recheck.is_(True))
            return [(r.store, r.product_id) for r in session.scalars(stmt)]

    def flag_incorrect(self, store: str, product_id: str, note: str = "") -> bool:
        """Mark a product classification as needing admin review after a user report."""
        now = datetime.now(timezone.utc)
        reason = f"user report: {note.strip()}" if note.strip() else "user report: incorrect classification"
        with Session(self.engine) as session:
            rec = session.get(ClassificationRecord, (store, product_id))
            if rec is None:
                return False
            old_type, old_status = rec.type, rec.status
            rec.needs_recheck = True
            rec.reason = reason[:200]
            labels = list(
                session.scalars(
                    select(LabelRecord.label).where(
                        LabelRecord.store == store, LabelRecord.product_id == product_id
                    )
                )
            )
            session.add(
                HistoryRecord(
                    store=store,
                    product_id=product_id,
                    old_type=old_type,
                    new_type=old_type,
                    old_status=old_status,
                    new_status=old_status,
                    labels=sorted(labels),
                    reason=reason[:200],
                    changed_at=now,
                )
            )
            session.commit()
            return True

    def apply_rules(self, rules: Optional[Rules] = None, dry_run: bool = False) -> List[Change]:
        """Classify every catalog product and return what changed.

        With ``dry_run`` nothing is written, so a rule edit can be previewed.
        """
        rules = rules or default_rules()
        stored = self.get_all()
        changes: List[Change] = []
        # Decide first, then write, so the database is locked only briefly
        pending: List[Tuple[Key, str, Classification, bool]] = []
        recheck: List[Key] = []
        with Session(self.engine) as session:
            current = {
                (r.store, r.product_id): (r.rules_version, r.content_hash)
                for r in session.scalars(select(ClassificationRecord))
            }
        for product in self.catalog.iter_products():
            key = (product.store, product.id)
            previous = stored.get(key)
            digest = product.content_hash()
            if previous is not None and previous.status == MANUAL:
                if current[key][1] != digest:
                    recheck.append(key)
                continue
            result = classify(product.model_dump(), rules)
            unchanged = previous is not None and (previous.type, previous.status, previous.labels) == (
                result.type,
                result.status,
                result.labels,
            )
            if not unchanged:
                changes.append(self._change(product, previous, result))
            if not unchanged or current[key] != (rules.version, digest):
                pending.append((key, digest, result, not unchanged))
        if dry_run:
            return changes

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        with Session(self.engine) as session, session.begin():
            for key in recheck:
                session.get_one(ClassificationRecord, key).needs_recheck = True
            for key, digest, result, changed in pending:
                record = session.get(ClassificationRecord, key)
                if record is not None and record.status == MANUAL:
                    continue  # labelled by a person while the rules were running
                self._write(session, key, digest, stored.get(key), result, rules.version, now, record_history=changed)
        return changes

    def rules_changed(self, rules: Optional[Rules] = None) -> bool:
        """Whether any product was last classified by a different version of the rules."""
        version = (rules or default_rules()).version
        stmt = select(ClassificationRecord.product_id).where(
            ClassificationRecord.status != MANUAL, ClassificationRecord.rules_version != version
        )
        with Session(self.engine) as session:
            return session.execute(stmt.limit(1)).first() is not None

    def set_manual(self, store: str, product_id: str, product_type: Optional[str], labels: List[str]) -> None:
        """Record a person's decision for one product."""
        product = self.catalog.get(store, product_id)
        if product is None:
            raise LookupError(f"{store}:{product_id} is not in the catalog")
        previous = self.get_all().get((store, product_id))
        result = Classification(
            type=product_type, status=MANUAL, reason="set by hand", evidence={label: "manual" for label in labels}
        )
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        with Session(self.engine) as session, session.begin():
            self._write(session, (store, product_id), product.content_hash(), previous, result, "", now, record_history=True)

    def clear_manual(self, store: str, product_id: str, rules: Optional[Rules] = None) -> None:
        """Forget a person's decision and let the rules classify the product again."""
        rules = rules or default_rules()
        product = self.catalog.get(store, product_id)
        if product is None:
            raise LookupError(f"{store}:{product_id} is not in the catalog")
        previous = self.get_all().get((store, product_id))
        result = classify(product.model_dump(), rules)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        with Session(self.engine) as session, session.begin():
            self._write(session, (store, product_id), product.content_hash(), previous, result, rules.version, now, record_history=True)

    @staticmethod
    def _change(product: CatalogProduct, previous: Optional[Classification], result: Classification) -> Change:
        return Change(
            store=product.store,
            product_id=product.id,
            name=product.name,
            old_type=previous.type if previous else None,
            new_type=result.type,
            old_status=previous.status if previous else None,
            new_status=result.status,
            labels=result.labels,
        )

    @staticmethod
    def _write(
        session: Session,
        key: Key,
        content_hash: str,
        previous: Optional[Classification],
        result: Classification,
        rules_version: str,
        now: datetime,
        record_history: bool,
    ) -> None:
        record = session.get(ClassificationRecord, key)
        if record is None:
            record = ClassificationRecord(store=key[0], product_id=key[1], classified_at=now)
            session.add(record)
        record.type = result.type
        record.status = result.status
        record.reason = result.reason
        record.rules_version = rules_version
        record.content_hash = content_hash
        record.needs_recheck = False
        if not record_history:
            return
        record.classified_at = now
        session.execute(delete(LabelRecord).where(LabelRecord.store == key[0], LabelRecord.product_id == key[1]))
        session.add_all(
            LabelRecord(store=key[0], product_id=key[1], label=label, evidence=evidence)
            for label, evidence in result.evidence.items()
        )
        session.add(
            HistoryRecord(
                store=key[0],
                product_id=key[1],
                old_type=previous.type if previous else None,
                new_type=result.type,
                old_status=previous.status if previous else None,
                new_status=result.status,
                labels=result.labels,
                reason=result.reason,
                changed_at=now,
            )
        )
