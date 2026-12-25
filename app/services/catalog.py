"""Product catalog: one row per store product with the store's own metadata."""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, NamedTuple, Optional

from pydantic import BaseModel, Field
from sqlalchemy import JSON, DateTime, String, Text, create_engine, select, update
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.pool import StaticPool

from app.core.config import settings


class CatalogProduct(BaseModel):
    """Store metadata for one product. Prices are not part of the catalog."""

    store: str
    id: str
    name: str
    brand: Optional[str] = None
    category_id: Optional[str] = None
    category: List[str] = Field(default_factory=list)
    listed_in: List[str] = Field(default_factory=list)
    ingredients: Optional[str] = None
    ean: Optional[str] = None
    flags: List[str] = Field(default_factory=list)
    amount: Optional[str] = None
    raw: Dict[str, Any] = Field(default_factory=dict)

    @property
    def url(self) -> str:
        """The product's page on the store's site."""
        item = self.raw.get("product") or {}
        if self.store == "kosik":
            return f"https://www.kosik.cz{item.get('url') or ''}"
        return f"https://www.rohlik.cz/{self.id}-{item.get('slug') or ''}"

    @property
    def image_urls(self) -> List[str]:
        """Package photos, at a size fit for reading the label."""
        item = self.raw.get("product") or {}
        detail = self.raw.get("detail") or item.get("detail") or {}
        found = item.get("images") or detail.get("photos") or [item.get("image")]
        return [u.replace("WIDTHxHEIGHT", "600x600") for u in found if isinstance(u, str) and u.startswith("https://")]

    def content_hash(self) -> str:
        """Fingerprint of the fields that can change how a product is classified."""
        relevant = [self.name, self.brand, self.category, self.ingredients, sorted(self.flags)]
        return hashlib.sha256(json.dumps(relevant, ensure_ascii=False).encode("utf-8")).hexdigest()


class CatalogBase(DeclarativeBase):
    """SQLAlchemy declarative base for catalog tables."""


class ProductRecord(CatalogBase):
    """ORM model for a store product."""

    __tablename__ = "products"

    store: Mapped[str] = mapped_column(String, primary_key=True)
    product_id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    brand: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    category_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    category_path: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)
    listed_in: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)
    ingredients: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ean: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    flags: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)
    amount: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    raw: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    content_hash: Mapped[str] = mapped_column(String, nullable=False)
    first_seen: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_seen: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    content_changed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    details_fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    def to_product(self) -> CatalogProduct:
        return CatalogProduct(
            store=self.store,
            id=self.product_id,
            name=self.name,
            brand=self.brand,
            category_id=self.category_id,
            category=self.category_path,
            listed_in=self.listed_in,
            ingredients=self.ingredients,
            ean=self.ean,
            flags=self.flags,
            amount=self.amount,
            raw=self.raw,
        )


class KnownProduct(NamedTuple):
    """What the catalog knows about a product before it is read again."""

    name: str
    details_fetched_at: datetime


class SaveResult(BaseModel):
    """What one store import changed."""

    added: int = 0
    changed: int = 0
    unchanged: int = 0


class CatalogService:
    """Reads and writes the product catalog in the price history database."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        path = db_path if db_path is not None else settings.price_history_db_path
        if str(path) == ":memory:":
            self.engine = create_engine(
                "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
            )
        else:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self.engine = create_engine(f"sqlite:///{Path(path).resolve()}", connect_args={"timeout": 30.0})
        CatalogBase.metadata.create_all(self.engine)

    def get(self, store: str, product_id: str) -> Optional[CatalogProduct]:
        with Session(self.engine) as session:
            record = session.get(ProductRecord, (store, product_id))
            return record.to_product() if record else None

    def iter_products(self, store: Optional[str] = None) -> Iterator[CatalogProduct]:
        """Yield products one by one. The whole catalog at once takes about 600 MB."""
        stmt = select(ProductRecord).order_by(ProductRecord.store, ProductRecord.name)
        if store:
            stmt = stmt.where(ProductRecord.store == store)
        with Session(self.engine) as session:
            for record in session.scalars(stmt.execution_options(yield_per=200)):
                yield record.to_product()

    def list_products(self, store: Optional[str] = None) -> List[CatalogProduct]:
        return list(self.iter_products(store))

    def known(self, store: str) -> Dict[str, KnownProduct]:
        """Every product ID of a store with the little an import needs to know about it."""
        row = ProductRecord
        stmt = select(row.product_id, row.name, row.details_fetched_at).where(row.store == store)
        with Session(self.engine) as session:
            return {i: KnownProduct(name, fetched.replace(tzinfo=timezone.utc)) for i, name, fetched in session.execute(stmt)}

    def category_paths(self, store: str) -> Dict[str, List[str]]:
        """Return {category_id: names, top level first} as last seen on a product."""
        row = ProductRecord
        stmt = select(row.category_id, row.category_path).where(row.store == store).order_by(row.details_fetched_at)
        with Session(self.engine) as session:
            return {category: path for category, path in session.execute(stmt) if category and path}

    def save(
        self,
        store: str,
        products: Iterable[CatalogProduct],
        still_listed: Optional[Dict[str, List[str]]] = None,
        now: Optional[datetime] = None,
    ) -> SaveResult:
        """Upsert one store's import in a single transaction. Nothing is ever deleted.

        ``still_listed`` maps IDs that were listed but not re-fetched to their categories.
        """
        stamp = (now or datetime.now(timezone.utc)).replace(tzinfo=None)
        result = SaveResult()
        with Session(self.engine) as session, session.begin():
            for product in products:
                digest = product.content_hash()
                record = session.get(ProductRecord, (store, product.id))
                if record is None:
                    record = ProductRecord(store=store, product_id=product.id, first_seen=stamp, content_changed_at=stamp)
                    session.add(record)
                    result.added += 1
                elif record.content_hash != digest:
                    record.content_changed_at = stamp
                    result.changed += 1
                else:
                    result.unchanged += 1
                record.name = product.name
                record.brand = product.brand
                record.category_id = product.category_id
                record.category_path = product.category
                record.listed_in = product.listed_in
                record.ingredients = product.ingredients
                record.ean = product.ean
                record.flags = product.flags
                record.amount = product.amount
                record.raw = product.raw
                record.content_hash = digest
                record.last_seen = record.details_fetched_at = stamp
            if still_listed:
                # Written without loading the products, which would take hundreds of MB
                stored = set(session.scalars(select(ProductRecord.product_id).where(ProductRecord.store == store)))
                seen = [
                    {"store": store, "product_id": product_id, "last_seen": stamp, "listed_in": listed_in}
                    for product_id, listed_in in still_listed.items()
                    if product_id in stored
                ]
                if seen:
                    session.execute(update(ProductRecord), seen)
                result.unchanged += len(seen)
        return result

    def close(self) -> None:
        self.engine.dispose()
