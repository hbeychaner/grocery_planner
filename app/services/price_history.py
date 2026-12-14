import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, DateTime, Float, Index, Integer, String, Text, create_engine, delete, func, inspect, select, text, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.models.comparison import ComparisonResponse
from app.models.product import StoreProduct

logger = logging.getLogger(__name__)

# Official ČSÚ quarterly gross median monthly wage in Czechia (CZK/month).
# 2026 carries forward Q4 2025 (45,523 CZK) while ČSÚ transitions to JMHZ reporting.
CZ_MEDIAN_MONTHLY_INCOME_CZK: Dict[str, float] = {
    "2024-Q1": 36651.0,
    "2024-Q2": 38529.0,
    "2024-Q3": 40482.0,
    "2024-Q4": 41739.0,
    "2025-Q1": 38385.0,
    "2025-Q2": 41115.0,
    "2025-Q3": 42901.0,
    "2025-Q4": 45523.0,
}
CZ_LATEST_MEDIAN_INCOME_CZK = 45523.0

# Midwest USA individual gross median monthly earnings (USD/month),
# derived from BLS national median usual weekly earnings * 52/12 * 0.94 Midwest regional factor.
MIDWEST_US_MEDIAN_MONTHLY_INCOME_USD: Dict[int, float] = {
    2024: 4680.0,
    2025: 4945.0,
    2026: 5019.0,
}


def _czech_median_income_for_month(ym: str) -> float:
    """Return Czechia gross median monthly income (CZK) for YYYY-MM."""
    try:
        year = int(ym[:4])
        month = int(ym[5:7])
        quarter = (month - 1) // 3 + 1
        key = f"{year}-Q{quarter}"
        if key in CZ_MEDIAN_MONTHLY_INCOME_CZK:
            return CZ_MEDIAN_MONTHLY_INCOME_CZK[key]
        if year < 2024:
            return CZ_MEDIAN_MONTHLY_INCOME_CZK["2024-Q1"]
    except Exception:
        pass
    return CZ_LATEST_MEDIAN_INCOME_CZK


def _midwest_us_median_income_czk_for_month(ym: str, fx_by_month: Dict[str, float]) -> float:
    """Return Midwest USA gross median monthly income converted to CZK at month FX."""
    try:
        year = int(ym[:4])
    except Exception:
        year = 2026
    usd_monthly = MIDWEST_US_MEDIAN_MONTHLY_INCOME_USD.get(
        year,
        MIDWEST_US_MEDIAN_MONTHLY_INCOME_USD[2024] if year < 2024 else MIDWEST_US_MEDIAN_MONTHLY_INCOME_USD[2026],
    )
    fallback_fx = fx_by_month[max(fx_by_month.keys())] if fx_by_month else 23.0
    fx = fx_by_month.get(ym, fallback_fx)
    return usd_monthly * fx


def _extract_bls_fx_by_month(session: Session) -> Dict[str, float]:
    """Extract historical monthly USD->CZK rates stored in BLS snapshot product names."""
    rows = session.execute(
        select(PriceSnapshotRecord.recorded_at, PriceSnapshotRecord.product_name).where(
            PriceSnapshotRecord.store == "bls"
        )
    ).all()
    fx_map: Dict[str, float] = {}
    for rec_at, prod_name in rows:
        if not prod_name:
            continue
        m = re.search(r"@\s*(\d+(?:\.\d+)?)\s*CZK/USD", prod_name)
        if not m:
            continue
        ym = rec_at.strftime("%Y-%m") if isinstance(rec_at, datetime) else str(rec_at)[:7]
        fx_map[ym] = float(m.group(1))
    return fx_map


MANUAL_STORE_PREFIX = "manual:"
# Factor to the base unit (kg, l or pcs) and the base unit itself
_UNIT_TO_BASE: Dict[str, Tuple[float, str]] = {
    "kg": (1.0, "kg"),
    "g": (0.001, "kg"),
    "l": (1.0, "l"),
    "ml": (0.001, "l"),
    "pcs": (1.0, "pcs"),
}


def infer_unit_price(price: float, package_size: float, package_unit: str) -> Tuple[float, str]:
    """Convert a shelf price and package size to a price per base unit (kg, l or pcs)."""
    unit = package_unit.strip().lower()
    if unit not in _UNIT_TO_BASE:
        raise ValueError(f"Unsupported unit '{package_unit}'. Use one of: {', '.join(_UNIT_TO_BASE)}")
    if package_size <= 0:
        raise ValueError("Package size must be positive")
    factor, base = _UNIT_TO_BASE[unit]
    return round(price / (package_size * factor), 4), base


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-") or "grocer"


class PriceHistoryBase(DeclarativeBase):
    """SQLAlchemy declarative base for price tracking models."""


class TrackedItemRecord(PriceHistoryBase):
    """ORM model for a grocery item enrolled in weekly price tracking."""

    __tablename__ = "tracked_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    query: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    query_cs: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    category: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class PriceSnapshotRecord(PriceHistoryBase):
    """ORM model for a recorded store product price-per-unit snapshot."""

    __tablename__ = "price_snapshots"
    __table_args__ = (
        Index("idx_snapshots_item_time", "item_query", "recorded_at"),
        Index("idx_snapshots_recorded_at", "recorded_at"),
        Index("idx_snapshots_group_time", "item_query", "store", "is_bio", "is_frozen", "recorded_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_query: Mapped[str] = mapped_column(String, nullable=False)
    store: Mapped[str] = mapped_column(String, nullable=False)
    product_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    product_name: Mapped[str] = mapped_column(String, nullable=False)
    brand: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    original_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    unit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    original_unit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    unit_type: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    is_on_sale: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    discount_percentage: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    sale_type: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    is_bio: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_frozen: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class GrocerRecord(PriceHistoryBase):
    """ORM model for a physical grocer whose prices are entered manually."""

    __tablename__ = "grocers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    slug: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class DiscountSnapshotRecord(PriceHistoryBase):
    """ORM model for persisted daily discount snapshots across Rohlík and Košík."""

    __tablename__ = "discount_snapshots"
    __table_args__ = (
        Index("idx_discounts_scanned_at", "scanned_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_query: Mapped[str] = mapped_column(String, nullable=False)
    category: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    store: Mapped[str] = mapped_column(String, nullable=False)
    product_id: Mapped[str] = mapped_column(String, nullable=False)
    product_name: Mapped[str] = mapped_column(String, nullable=False)
    brand: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    original_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    unit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    unit_type: Mapped[str] = mapped_column(String, nullable=False, default="unknown")
    discount_percentage: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    sale_type: Mapped[str] = mapped_column(String, nullable=False, default="sale")
    sale_ends_at: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    remaining: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    url: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    image_url: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    sales_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    scanned_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class TrackedItem(BaseModel):
    """A grocery item enrolled in weekly price tracking."""

    query: str
    query_cs: Optional[str] = None
    category: Optional[str] = None
    active: bool = True
    latest_rohlik_unit_price: Optional[float] = None
    latest_kosik_unit_price: Optional[float] = None
    latest_unit_type: Optional[str] = None
    last_checked_at: Optional[str] = None


class PriceSnapshotPoint(BaseModel):
    """Single historical price-per-unit data point for plotting."""

    store: str
    product_name: str
    brand: Optional[str] = None
    price: float
    unit_price: Optional[float] = None
    unit_type: Optional[str] = None
    is_on_sale: bool = False
    is_bio: bool = False
    is_frozen: bool = False
    recorded_at: str


class ItemPriceHistory(BaseModel):
    """Time-series price history for a grocery item across both stores (Regular vs. BIO) + ČSÚ benchmark."""

    query: str
    unit_type: str = "kg"
    rohlik_series: List[PriceSnapshotPoint] = Field(default_factory=list)
    kosik_series: List[PriceSnapshotPoint] = Field(default_factory=list)
    rohlik_bio_series: List[PriceSnapshotPoint] = Field(default_factory=list)
    kosik_bio_series: List[PriceSnapshotPoint] = Field(default_factory=list)
    csu_series: List[PriceSnapshotPoint] = Field(default_factory=list)
    bls_series: List[PriceSnapshotPoint] = Field(default_factory=list)


class Grocer(BaseModel):
    """A grocer whose prices are entered manually."""

    id: int
    name: str
    slug: str


class ManualPriceEntry(BaseModel):
    """A manually entered price observation."""

    id: int
    grocer: str
    item_query: str
    product_name: str
    brand: Optional[str] = None
    price: Optional[float] = None
    unit_price: float
    unit_type: str
    recorded_on: str


class PriceHistoryStats(BaseModel):
    """Summary metrics for the price tracking database."""

    tracked_items_count: int
    total_snapshots: int
    last_recorded_at: Optional[str] = None


class CategoryAnalyticsRow(BaseModel):
    """Aggregated unit-price & weekly inflation metrics for a category or overall."""

    category: str
    display_name: str
    item_count: int
    avg_rohlik_unit_price: Optional[float] = None
    avg_kosik_unit_price: Optional[float] = None
    blended_avg_unit_price: Optional[float] = None
    avg_bio_unit_price: Optional[float] = None
    avg_csu_unit_price: Optional[float] = None
    avg_bls_unit_price: Optional[float] = None
    manual_unit_prices: Dict[str, float] = Field(default_factory=dict)
    wow_change_pct: Optional[float] = None


class CategoryAnalyticsResponse(BaseModel):
    """Overall and per-category inflation analytics table."""

    overall: CategoryAnalyticsRow
    categories: List[CategoryAnalyticsRow] = Field(default_factory=list)


class CategorySeriesPoint(BaseModel):
    """Single timestamp point for overall/category average price trend."""

    recorded_at: str
    avg_rohlik: Optional[float] = None
    avg_kosik: Optional[float] = None
    blended_avg: Optional[float] = None
    avg_bio: Optional[float] = None
    avg_csu: Optional[float] = None
    avg_bls: Optional[float] = None
    manual: Dict[str, float] = Field(default_factory=dict)


class CategoryHistorySeries(BaseModel):
    """Time-series average unit prices for a category or overall."""

    category: str
    display_name: str
    points: List[CategorySeriesPoint] = Field(default_factory=list)


class PriceHistoryService:
    """SQLAlchemy-backed storage for tracked grocery items and historical unit-price snapshots."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = db_path if db_path is not None else settings.price_history_db_path

        if str(self.db_path) == ":memory:":
            self.engine = create_engine(
                "sqlite:///:memory:",
                connect_args={"check_same_thread": False},
                poolclass=StaticPool,
            )
        else:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
            self.engine = create_engine(
                f"sqlite:///{Path(self.db_path).resolve()}",
                connect_args={"check_same_thread": False, "timeout": 30.0},
            )
            with self.engine.begin() as conn:
                conn.execute(text("PRAGMA journal_mode=WAL"))
                conn.execute(text("PRAGMA busy_timeout=30000"))

        PriceHistoryBase.metadata.create_all(self.engine)
        self._ensure_columns()

    def _ensure_columns(self) -> None:
        """Safely add new columns to existing SQLite databases."""
        insp = inspect(self.engine)
        cols = {c["name"] for c in insp.get_columns("price_snapshots")}
        if "is_bio" not in cols:
            with self.engine.begin() as conn:
                conn.execute(text("ALTER TABLE price_snapshots ADD COLUMN is_bio BOOLEAN NOT NULL DEFAULT 0"))
        if "is_frozen" not in cols:
            with self.engine.begin() as conn:
                conn.execute(text("ALTER TABLE price_snapshots ADD COLUMN is_frozen BOOLEAN NOT NULL DEFAULT 0"))
        if "original_price" not in cols:
            with self.engine.begin() as conn:
                conn.execute(text("ALTER TABLE price_snapshots ADD COLUMN original_price FLOAT"))
        if "original_unit_price" not in cols:
            with self.engine.begin() as conn:
                conn.execute(text("ALTER TABLE price_snapshots ADD COLUMN original_unit_price FLOAT"))
        if "discount_percentage" not in cols:
            with self.engine.begin() as conn:
                conn.execute(text("ALTER TABLE price_snapshots ADD COLUMN discount_percentage INTEGER"))
        if "sale_type" not in cols:
            with self.engine.begin() as conn:
                conn.execute(text("ALTER TABLE price_snapshots ADD COLUMN sale_type VARCHAR"))
        # create_all() does not add indexes to pre-existing tables
        with self.engine.begin() as conn:
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_snapshots_recorded_at ON price_snapshots (recorded_at)"))
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_snapshots_group_time ON price_snapshots "
                    "(item_query, store, is_bio, is_frozen, recorded_at)"
                )
            )

    @staticmethod
    def _normalize_query(query: str) -> str:
        return " ".join(query.strip().lower().split())

    def seed_from_yaml(self, yaml_path: Path) -> int:
        """Idempotently seed tracked groceries from config/tracked_groceries.yaml."""
        if not yaml_path.exists():
            return 0

        import yaml

        with open(yaml_path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}

        entries = raw.get("groceries", [])
        if not entries:
            return 0

        now = datetime.now(timezone.utc)
        values = [
            {
                "query": self._normalize_query(entry["query"]),
                "query_cs": entry.get("query_cs"),
                "category": entry.get("category"),
                "active": True,
                "created_at": now,
            }
            for entry in entries
            if entry.get("query")
        ]
        if not values:
            return 0

        with Session(self.engine) as session:
            stmt = sqlite_insert(TrackedItemRecord).values(values)
            stmt = stmt.on_conflict_do_update(
                index_elements=["query"],
                set_={
                    "query_cs": func.coalesce(stmt.excluded.query_cs, TrackedItemRecord.query_cs),
                    "category": func.coalesce(stmt.excluded.category, TrackedItemRecord.category),
                },
            )
            res = session.execute(stmt)
            session.commit()
            return res.rowcount or 0

    def seed_default_items(self, items: Dict[str, List[str]]) -> None:
        """Seed initial watchlist from bilingual dictionary if tracked_items is empty."""
        with Session(self.engine) as session:
            existing_count = session.scalar(select(func.count()).select_from(TrackedItemRecord))
            if existing_count and int(existing_count) > 0:
                return

            now = datetime.now(timezone.utc)
            values = [
                {
                    "query": self._normalize_query(en),
                    "query_cs": cs_list[0] if cs_list else None,
                    "category": None,
                    "active": True,
                    "created_at": now,
                }
                for en, cs_list in items.items()
                if en.strip()
            ]
            if values:
                stmt = sqlite_insert(TrackedItemRecord).values(values).on_conflict_do_nothing(
                    index_elements=["query"]
                )
                session.execute(stmt)
                session.commit()

    def rank_tracked_items(
        self, query: str, category: Optional[str] = None
    ) -> List[TrackedItem]:
        """Rank tracked items by accent-insensitive lexical match + multilingual semantic similarity."""
        from app.services.matcher import ProductMatchingService

        items = self.list_tracked_items(active_only=True)
        if category and category != "overall":
            items = [it for it in items if (it.category or "other") == category]
        q_clean = " ".join((query or "").strip().lower().split())
        if not q_clean or not items:
            return items

        q_ascii = ProductMatchingService._strip_accents(q_clean)
        q_tokens = set(q_ascii.split())

        # Compute multilingual semantic similarity via configured embedding provider (Gemini or local)
        sem_scores: List[float] = [0.0] * len(items)
        try:
            from app.services.embeddings import batch_cosine_similarities

            texts = [f"{it.query} {it.query_cs or ''}".strip() for it in items]
            sims = batch_cosine_similarities(q_clean, texts)
            if sims is not None:
                sem_scores = [max(0.0, float(s)) for s in sims]
        except Exception:
            pass

        scored: List[tuple[float, TrackedItem]] = []
        for idx, it in enumerate(items):
            en_norm = ProductMatchingService._strip_accents(it.query.lower())
            cs_norm = ProductMatchingService._strip_accents((it.query_cs or "").lower())
            combined = f"{en_norm} {cs_norm}".strip()
            c_tokens = set(combined.split())

            lex = 0.0
            if q_ascii == en_norm or q_ascii == cs_norm:
                lex = 1.0
            elif en_norm.startswith(q_ascii) or cs_norm.startswith(q_ascii):
                lex = 0.9
            elif q_ascii in en_norm or q_ascii in cs_norm:
                lex = 0.75
            elif q_tokens and q_tokens <= c_tokens:
                lex = 0.65
            elif q_tokens & c_tokens:
                lex = 0.45 * (len(q_tokens & c_tokens) / len(q_tokens))

            total_score = (0.55 * sem_scores[idx]) + (0.45 * lex)
            scored.append((total_score, it))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [it for _, it in scored]

    def add_tracked_item(
        self, query: str, query_cs: Optional[str] = None, category: Optional[str] = None
    ) -> TrackedItem:
        """Add or re-activate a grocery item in the weekly watchlist."""
        norm = self._normalize_query(query)
        with Session(self.engine) as session:
            stmt = sqlite_insert(TrackedItemRecord).values(
                query=norm,
                query_cs=query_cs,
                category=category,
                active=True,
                created_at=datetime.now(timezone.utc),
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["query"],
                set_={
                    "active": True,
                    "query_cs": func.coalesce(stmt.excluded.query_cs, TrackedItemRecord.query_cs),
                    "category": func.coalesce(stmt.excluded.category, TrackedItemRecord.category),
                },
            )
            session.execute(stmt)
            session.commit()
            return TrackedItem(query=norm, query_cs=query_cs, category=category, active=True)

    def remove_tracked_item(self, query: str) -> bool:
        """Deactivate a grocery item from the weekly watchlist."""
        norm = self._normalize_query(query)
        with Session(self.engine) as session:
            result = session.execute(
                update(TrackedItemRecord)
                .where(TrackedItemRecord.query == norm)
                .values(active=False)
            )
            session.commit()
            return (result.rowcount or 0) > 0

    def list_tracked_items(self, active_only: bool = True) -> List[TrackedItem]:
        """Return tracked items enriched with their most recent recorded unit price per store."""
        with Session(self.engine) as session:
            r_unit_subq = (
                select(PriceSnapshotRecord.unit_price)
                .where(
                    PriceSnapshotRecord.item_query == TrackedItemRecord.query,
                    PriceSnapshotRecord.store == "rohlik",
                    PriceSnapshotRecord.is_bio.is_(False),
                    PriceSnapshotRecord.is_frozen.is_(False),
                )
                .order_by(PriceSnapshotRecord.recorded_at.desc(), PriceSnapshotRecord.id.desc())
                .limit(1)
                .scalar_subquery()
            )
            k_unit_subq = (
                select(PriceSnapshotRecord.unit_price)
                .where(
                    PriceSnapshotRecord.item_query == TrackedItemRecord.query,
                    PriceSnapshotRecord.store == "kosik",
                    PriceSnapshotRecord.is_bio.is_(False),
                    PriceSnapshotRecord.is_frozen.is_(False),
                )
                .order_by(PriceSnapshotRecord.recorded_at.desc(), PriceSnapshotRecord.id.desc())
                .limit(1)
                .scalar_subquery()
            )
            unit_type_subq = (
                select(PriceSnapshotRecord.unit_type)
                .where(
                    PriceSnapshotRecord.item_query == TrackedItemRecord.query,
                    PriceSnapshotRecord.unit_type.is_not(None),
                )
                .order_by(PriceSnapshotRecord.recorded_at.desc(), PriceSnapshotRecord.id.desc())
                .limit(1)
                .scalar_subquery()
            )
            last_checked_subq = (
                select(func.max(PriceSnapshotRecord.recorded_at))
                .where(PriceSnapshotRecord.item_query == TrackedItemRecord.query)
                .scalar_subquery()
            )

            stmt = select(
                TrackedItemRecord.query,
                TrackedItemRecord.query_cs,
                TrackedItemRecord.category,
                TrackedItemRecord.active,
                r_unit_subq,
                k_unit_subq,
                unit_type_subq,
                last_checked_subq,
            )
            if active_only:
                stmt = stmt.where(TrackedItemRecord.active.is_(True))
            stmt = stmt.order_by(TrackedItemRecord.query.asc())

            rows = session.execute(stmt).all()
            return [
                TrackedItem(
                    query=r[0],
                    query_cs=r[1],
                    category=r[2],
                    active=bool(r[3]),
                    latest_rohlik_unit_price=float(r[4]) if r[4] is not None else None,
                    latest_kosik_unit_price=float(r[5]) if r[5] is not None else None,
                    latest_unit_type=r[6],
                    last_checked_at=r[7].strftime("%Y-%m-%d %H:%M:%S")
                    if isinstance(r[7], datetime)
                    else (str(r[7]) if r[7] is not None else None),
                )
                for r in rows
            ]

    def record_comparison(
        self, comparison: ComparisonResponse, recorded_at: Optional[datetime] = None
    ) -> int:
        """Persist best-value regular AND BIO/organic unit prices for both stores."""
        from app.services.matcher import ProductMatchingService

        norm = self._normalize_query(comparison.query)
        ts = recorded_at or datetime.now(timezone.utc)

        def _pick_regular_and_bio(
            ranked: List[StoreProduct],
            candidates: List[StoreProduct],
            pair_fallback: Optional[StoreProduct],
        ) -> List[tuple[StoreProduct, bool, bool]]:
            picked: List[tuple[StoreProduct, bool, bool]] = []
            # Best regular (non-BIO, non-frozen) product from ranked list
            reg = next(
                (
                    p
                    for p in ranked
                    if not ProductMatchingService.is_organic(p.name)
                    and not ProductMatchingService.is_frozen(p.name)
                ),
                None,
            )
            if (
                reg is None
                and pair_fallback
                and not ProductMatchingService.is_organic(pair_fallback.name)
                and not ProductMatchingService.is_frozen(pair_fallback.name)
            ):
                reg = pair_fallback
            if reg is not None:
                picked.append((reg, False, False))

            # Best BIO/organic product from relevant candidates (matching query + unit_type if regular exists)
            bio_candidates = [
                p for p in candidates if ProductMatchingService.is_organic(p.name)
            ]
            if bio_candidates:
                if reg is not None and reg.unit_type:
                    same_unit_bio = [p for p in bio_candidates if p.unit_type == reg.unit_type]
                    if same_unit_bio:
                        bio_candidates = same_unit_bio
                relevant_bio = ProductMatchingService()._filter_relevant_products(
                    comparison.query_translated,
                    bio_candidates,
                    comparison.query,
                )
                pool = relevant_bio if relevant_bio else []
                if pool:
                    best_bio = min(
                        pool,
                        key=lambda p: p.unit_price if (p.unit_price and p.unit_price > 0) else p.price,
                    )
                    picked.append((best_bio, True, ProductMatchingService.is_frozen(best_bio.name)))

            # Best frozen (non-BIO) product if any frozen candidate exists
            frozen_candidates = [
                p
                for p in candidates
                if ProductMatchingService.is_frozen(p.name)
                and not ProductMatchingService.is_organic(p.name)
            ]
            if frozen_candidates:
                if reg is not None and reg.unit_type:
                    same_unit_frozen = [p for p in frozen_candidates if p.unit_type == reg.unit_type]
                    if same_unit_frozen:
                        frozen_candidates = same_unit_frozen
                best_frozen = min(
                    frozen_candidates,
                    key=lambda p: p.unit_price if (p.unit_price and p.unit_price > 0) else p.price,
                )
                picked.append((best_frozen, False, True))

            # If no regular product existed at all, record pair_fallback
            if reg is None and not picked and pair_fallback is not None:
                picked.append(
                    (
                        pair_fallback,
                        ProductMatchingService.is_organic(pair_fallback.name),
                        ProductMatchingService.is_frozen(pair_fallback.name),
                    )
                )

            return picked

        r_picks = _pick_regular_and_bio(
            comparison.rohlik_ranked,
            comparison.rohlik_candidates,
            comparison.primary_pair.rohlik_product if comparison.primary_pair else None,
        )
        k_picks = _pick_regular_and_bio(
            comparison.kosik_ranked,
            comparison.kosik_candidates,
            comparison.primary_pair.kosik_product if comparison.primary_pair else None,
        )

        snapshots: List[PriceSnapshotRecord] = []
        for store_name, picks in (("rohlik", r_picks), ("kosik", k_picks)):
            for prod, is_bio_flag, is_frozen_flag in picks:
                orig_price_val = (
                    float(prod.original_price) if prod.original_price is not None else None
                )
                orig_unit_val: Optional[float] = None
                if (
                    orig_price_val is not None
                    and prod.unit_price is not None
                    and float(prod.price) > 0
                    and orig_price_val > float(prod.price)
                ):
                    orig_unit_val = round(
                        float(prod.unit_price) * (orig_price_val / float(prod.price)), 2
                    )
                snapshots.append(
                    PriceSnapshotRecord(
                        item_query=norm,
                        store=store_name,
                        product_id=prod.product_id,
                        product_name=prod.name,
                        brand=prod.brand,
                        price=float(prod.price),
                        original_price=orig_price_val,
                        unit_price=float(prod.unit_price) if prod.unit_price is not None else None,
                        original_unit_price=orig_unit_val,
                        unit_type=prod.unit_type.value if prod.unit_type else None,
                        is_on_sale=bool(prod.is_on_sale),
                        discount_percentage=prod.discount_percentage,
                        sale_type=prod.sale_type,
                        is_bio=is_bio_flag,
                        is_frozen=is_frozen_flag,
                        recorded_at=ts,
                    )
                )

        if not snapshots:
            return 0

        with Session(self.engine) as session:
            session.execute(
                update(TrackedItemRecord)
                .where(TrackedItemRecord.query == norm)
                .values(
                    query_cs=func.coalesce(comparison.query_translated, TrackedItemRecord.query_cs),
                    category=func.coalesce(comparison.category, TrackedItemRecord.category),
                )
            )
            session.add_all(snapshots)
            session.commit()
            return len(snapshots)

    def get_item_history(self, query: str, days: int = 730) -> ItemPriceHistory:
        """Retrieve monthly-bucketed time-series unit-price snapshots for plotting across stores."""
        norm = self._normalize_query(query)
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)

        with Session(self.engine) as session:
            rows = session.scalars(
                select(PriceSnapshotRecord)
                .where(
                    PriceSnapshotRecord.item_query == norm,
                    PriceSnapshotRecord.recorded_at >= cutoff,
                )
                .order_by(PriceSnapshotRecord.recorded_at.asc(), PriceSnapshotRecord.id.asc())
            ).all()

            # Keep latest snapshot per (store, is_bio, YYYY-MM) so x-points align cleanly by month
            monthly_latest: Dict[tuple[str, bool, bool, str], PriceSnapshotPoint] = {}
            detected_unit = "kg"

            for row in rows:
                ym_str = (
                    row.recorded_at.strftime("%Y-%m")
                    if isinstance(row.recorded_at, datetime)
                    else str(row.recorded_at)[:7]
                )
                is_frozen_flag = bool(getattr(row, "is_frozen", False))
                point = PriceSnapshotPoint(
                    store=row.store,
                    product_name=row.product_name,
                    brand=row.brand,
                    price=float(row.price),
                    unit_price=float(row.unit_price) if row.unit_price is not None else None,
                    unit_type=row.unit_type,
                    is_on_sale=bool(row.is_on_sale),
                    is_bio=bool(row.is_bio),
                    is_frozen=is_frozen_flag,
                    recorded_at=ym_str,
                )
                if row.unit_type and not row.is_bio and not is_frozen_flag and row.store not in ("csu", "bls"):
                    detected_unit = row.unit_type
                elif row.unit_type and detected_unit == "kg":
                    detected_unit = row.unit_type

                monthly_latest[(row.store, bool(row.is_bio), is_frozen_flag, ym_str)] = point

            rohlik_series: List[PriceSnapshotPoint] = []
            kosik_series: List[PriceSnapshotPoint] = []
            rohlik_bio_series: List[PriceSnapshotPoint] = []
            kosik_bio_series: List[PriceSnapshotPoint] = []
            csu_series: List[PriceSnapshotPoint] = []
            bls_series: List[PriceSnapshotPoint] = []

            for (store_name, is_bio_flag, is_frozen_flag, _), pt in sorted(monthly_latest.items(), key=lambda x: x[0][3]):
                if is_frozen_flag and not is_bio_flag:
                    continue
                if store_name == "rohlik":
                    (rohlik_bio_series if is_bio_flag else rohlik_series).append(pt)
                elif store_name == "kosik":
                    (kosik_bio_series if is_bio_flag else kosik_series).append(pt)
                elif store_name == "csu":
                    csu_series.append(pt)
                elif store_name == "bls":
                    bls_series.append(pt)

            return ItemPriceHistory(
                query=norm,
                unit_type=detected_unit,
                rohlik_series=rohlik_series,
                kosik_series=kosik_series,
                rohlik_bio_series=rohlik_bio_series,
                kosik_bio_series=kosik_bio_series,
                csu_series=csu_series,
                bls_series=bls_series,
            )

    def get_stats(self) -> PriceHistoryStats:
        """Return aggregate counts and latest snapshot timestamp."""
        with Session(self.engine) as session:
            items_count = session.scalar(
                select(func.count())
                .select_from(TrackedItemRecord)
                .where(TrackedItemRecord.active.is_(True))
            )
            snaps_count = session.scalar(
                select(func.count()).select_from(PriceSnapshotRecord)
            )
            last_ts = session.scalar(select(func.max(PriceSnapshotRecord.recorded_at)))
            return PriceHistoryStats(
                tracked_items_count=int(items_count or 0),
                total_snapshots=int(snaps_count or 0),
                last_recorded_at=last_ts.strftime("%Y-%m-%d %H:%M:%S")
                if isinstance(last_ts, datetime)
                else (str(last_ts) if last_ts is not None else None),
            )

    def get_category_analytics(
        self, mode: str = "generic", normalize_by_income: bool = False
    ) -> CategoryAnalyticsResponse:
        """Compute overall and per-category average unit prices and weekly inflation %.

        Args:
            mode: ``"generic"`` averages each source over all available items in the
                category; ``"comparison"`` restricts all sources to the matched baskets.
            normalize_by_income: When True, express values as percentage of each
                country's monthly median income (Czechia vs. Midwest USA).
        """
        mode_norm = "comparison" if mode == "comparison" else "generic"
        CATEGORY_LABELS = {
            "overall": "Overall (All Categories)",
            "fruits": "Fruits",
            "vegetables": "Vegetables",
            "goods": "Household & Personal Goods",
            "dairy": "Dairy",
            "milk_alternatives": "Milk Alternatives",
            "dairy_eggs": "Eggs",
            "bakery": "Bakery",
            "meat": "Meat",
            "seafood": "Seafood",
            "pantry": "Grains, Rice & Pantry",
            "baking": "Baking Goods",
            "spices": "Spices & Seasonings",
            "desserts": "Desserts & Sweets",
            "beverages": "Beverages",
            "alcohol": "Alcoholic Beverages",
            "other": "Other",
        }
        PREFERRED_ORDER = [
            "fruits",
            "vegetables",
            "goods",
            "dairy",
            "milk_alternatives",
            "dairy_eggs",
            "bakery",
            "meat",
            "seafood",
            "pantry",
            "baking",
            "spices",
            "desserts",
            "beverages",
            "alcohol",
        ]

        with Session(self.engine) as session:
            item_rows = session.execute(
                select(TrackedItemRecord.query, TrackedItemRecord.category).where(
                    TrackedItemRecord.active.is_(True)
                )
            ).all()
            item_cats: Dict[str, str] = {
                r[0]: (r[1] or "other") for r in item_rows
            }

            # Only the two newest prices per (item, store, bio, frozen) group are needed
            # (latest value + previous value for WoW), so rank in SQL instead of loading every row.
            rank_col = (
                func.row_number()
                .over(
                    partition_by=(
                        PriceSnapshotRecord.item_query,
                        PriceSnapshotRecord.store,
                        PriceSnapshotRecord.is_bio,
                        PriceSnapshotRecord.is_frozen,
                    ),
                    order_by=(PriceSnapshotRecord.recorded_at.desc(), PriceSnapshotRecord.id.desc()),
                )
                .label("rn")
            )
            ranked = (
                select(
                    PriceSnapshotRecord.item_query.label("item_query"),
                    PriceSnapshotRecord.store.label("store"),
                    PriceSnapshotRecord.is_bio.label("is_bio"),
                    PriceSnapshotRecord.is_frozen.label("is_frozen"),
                    PriceSnapshotRecord.unit_price.label("unit_price"),
                    PriceSnapshotRecord.recorded_at.label("recorded_at"),
                    PriceSnapshotRecord.id.label("id"),
                    rank_col,
                )
                .where(
                    PriceSnapshotRecord.unit_price.is_not(None),
                    PriceSnapshotRecord.item_query.in_(select(TrackedItemRecord.query).where(TrackedItemRecord.active.is_(True))),
                )
                .subquery()
            )
            snap_rows = session.execute(
                select(
                    ranked.c.item_query,
                    ranked.c.store,
                    ranked.c.is_bio,
                    ranked.c.is_frozen,
                    ranked.c.unit_price,
                )
                .where(ranked.c.rn <= 2)
                .order_by(ranked.c.recorded_at.desc(), ranked.c.id.desc())
            ).all()
            fx_by_month = _extract_bls_fx_by_month(session) if normalize_by_income else {}
            grocer_names = {g.slug: g.name for g in session.scalars(select(GrocerRecord)).all()}

        latest_cz_ym = "2026-11"
        latest_bls_ym = max(fx_by_month.keys()) if fx_by_month else "2026-10"
        cz_income = _czech_median_income_for_month(latest_cz_ym) if normalize_by_income else 1.0
        us_income_czk = _midwest_us_median_income_czk_for_month(latest_bls_ym, fx_by_month) if normalize_by_income else 1.0

        # Group snapshots by (item_query, store, is_bio, is_frozen) ordered newest -> oldest
        grouped: Dict[tuple[str, str, bool, bool], List[float]] = {}
        for s in snap_rows:
            if s.item_query not in item_cats or s.unit_price is None:
                continue
            key = (s.item_query, s.store, bool(s.is_bio), bool(s.is_frozen))
            grouped.setdefault(key, []).append(float(s.unit_price))

        def _build_row(cat_key: str, queries_in_cat: List[str]) -> CategoryAnalyticsRow:
            q_set = set(queries_in_cat)
            item_sources: Dict[str, set[str]] = {}
            for (q, store, is_bio, is_frozen) in grouped:
                if q in q_set and not is_bio and not is_frozen:
                    item_sources.setdefault(q, set()).add(store)

            common_rk: Optional[set[str]] = None
            common_cb: Optional[set[str]] = None
            if mode_norm == "comparison":
                # Bundle 1: Online providers (Rohlík ∩ Košík)
                common_rk = {
                    q for q, srcs in item_sources.items() if {"rohlik", "kosik"}.issubset(srcs)
                }
                # Bundle 2: National averages (ČSÚ ∩ US BLS)
                common_cb = {
                    q for q, srcs in item_sources.items() if {"csu", "bls"}.issubset(srcs)
                }

            r_latest: List[float] = []
            k_latest: List[float] = []
            bio_latest: List[float] = []
            csu_latest: List[float] = []
            bls_latest: List[float] = []
            curr_all: List[float] = []
            prev_all: List[float] = []
            manual_latest: Dict[str, List[float]] = {}

            items_with_data = set()
            for (q, store, is_bio, is_frozen), prices in grouped.items():
                if q not in q_set:
                    continue
                items_with_data.add(q)
                latest_p = prices[0]
                if store == "csu":
                    if common_cb is None or q in common_cb:
                        csu_latest.append(latest_p)
                elif store == "bls":
                    if common_cb is None or q in common_cb:
                        bls_latest.append(latest_p)
                elif is_bio:
                    if common_rk is None or q in common_rk:
                        bio_latest.append(latest_p)
                elif is_frozen:
                    continue
                elif store.startswith(MANUAL_STORE_PREFIX):
                    manual_latest.setdefault(store[len(MANUAL_STORE_PREFIX):], []).append(latest_p)
                else:
                    if common_rk is not None and q not in common_rk:
                        continue
                    if store == "rohlik":
                        r_latest.append(latest_p)
                    elif store == "kosik":
                        k_latest.append(latest_p)
                    if len(prices) >= 2:
                        curr_all.append(latest_p)
                        prev_all.append(prices[1])

            blended_pool = r_latest + k_latest
            wow_pct: Optional[float] = None
            if prev_all and sum(prev_all) > 0:
                avg_prev = sum(prev_all) / len(prev_all)
                avg_curr = sum(curr_all) / len(curr_all)
                wow_pct = round(((avg_curr - avg_prev) / avg_prev) * 100, 2)

            if common_rk is not None and common_cb is not None:
                item_count = len(common_rk | common_cb)
            else:
                item_count = len(items_with_data) if items_with_data else len(queries_in_cat)

            def _fmt_avg(vals: List[float], is_us: bool = False) -> Optional[float]:
                if not vals:
                    return None
                raw_avg = sum(vals) / len(vals)
                if normalize_by_income:
                    denom = us_income_czk if is_us else cz_income
                    return round((raw_avg / denom) * 100.0, 4) if denom > 0 else None
                return round(raw_avg, 2)

            return CategoryAnalyticsRow(
                category=cat_key,
                display_name=CATEGORY_LABELS.get(cat_key, cat_key.replace("_", " ").title()),
                item_count=item_count,
                avg_rohlik_unit_price=_fmt_avg(r_latest),
                avg_kosik_unit_price=_fmt_avg(k_latest),
                blended_avg_unit_price=_fmt_avg(blended_pool),
                avg_bio_unit_price=_fmt_avg(bio_latest),
                avg_csu_unit_price=_fmt_avg(csu_latest),
                avg_bls_unit_price=_fmt_avg(bls_latest, is_us=True),
                manual_unit_prices={
                    grocer_names.get(slug, slug): v
                    for slug, vals in sorted(manual_latest.items())
                    if (v := _fmt_avg(vals)) is not None
                },
                wow_change_pct=wow_pct,
            )

        all_queries = list(item_cats.keys())
        overall_row = _build_row("overall", all_queries)

        by_cat: Dict[str, List[str]] = {}
        for q, c in item_cats.items():
            by_cat.setdefault(c, []).append(q)

        ordered_cats = [c for c in PREFERRED_ORDER if c in by_cat] + sorted(
            c for c in by_cat if c not in PREFERRED_ORDER
        )
        category_rows = [_build_row(c, by_cat[c]) for c in ordered_cats]
        return CategoryAnalyticsResponse(overall=overall_row, categories=category_rows)

    def get_category_series(
        self,
        category: str = "overall",
        days: int = 90,
        mode: str = "generic",
        normalize_by_income: bool = False,
        rebase_index: bool = False,
        granularity: str = "daily",
    ) -> CategoryHistorySeries:
        """Compute time-series average unit prices for a category (or overall) across sweeps.

        Args:
            category: Category slug or ``"overall"``.
            days: Lookback window in days.
            mode: ``"generic"`` averages each source independently over all items in the
                category; ``"comparison"`` restricts to items shared across Rohlík, Košík,
                ČSÚ, and US BLS (and pairs ČSÚ/BLS per month).
        """
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        cat_norm = (category or "overall").strip().lower()
        mode_norm = "comparison" if mode == "comparison" else "generic"

        with Session(self.engine) as session:
            item_rows = session.execute(
                select(TrackedItemRecord.query, TrackedItemRecord.category).where(
                    TrackedItemRecord.active.is_(True)
                )
            ).all()
            allowed_queries = {
                r[0]
                for r in item_rows
                if cat_norm == "overall" or (r[1] or "other") == cat_norm
            }

            common_rk_series: Optional[set[str]] = None
            common_cb_series: Optional[set[str]] = None
            if mode_norm == "comparison" and allowed_queries:
                src_rows = session.execute(
                    select(PriceSnapshotRecord.item_query, PriceSnapshotRecord.store)
                    .where(
                        PriceSnapshotRecord.item_query.in_(allowed_queries),
                        PriceSnapshotRecord.unit_price.is_not(None),
                        PriceSnapshotRecord.is_bio.is_(False),
                        PriceSnapshotRecord.store.in_(("rohlik", "kosik", "csu", "bls")),
                    )
                    .distinct()
                ).all()
                by_item: Dict[str, set[str]] = {}
                for q, st in src_rows:
                    by_item.setdefault(q, set()).add(st)
                common_rk_series = {
                    q for q, sts in by_item.items() if {"rohlik", "kosik"}.issubset(sts)
                }
                common_cb_series = {
                    q for q, sts in by_item.items() if {"csu", "bls"}.issubset(sts)
                }
                allowed_queries = common_rk_series | common_cb_series

            if not allowed_queries:
                return CategoryHistorySeries(
                    category=cat_norm,
                    display_name=cat_norm.replace("_", " ").title(),
                    points=[],
                )

            # Aggregate per bucket in SQL; sum/count per item keep the averages exact.
            use_daily = (granularity or "daily").strip().lower() == "daily"
            bucket_col = func.strftime("%Y-%m-%d" if use_daily else "%Y-%m", PriceSnapshotRecord.recorded_at).label("bucket")
            agg_rows = session.execute(
                select(
                    bucket_col,
                    PriceSnapshotRecord.item_query,
                    PriceSnapshotRecord.store,
                    PriceSnapshotRecord.is_bio,
                    PriceSnapshotRecord.is_frozen,
                    func.sum(PriceSnapshotRecord.unit_price),
                    func.count(PriceSnapshotRecord.unit_price),
                )
                .where(
                    PriceSnapshotRecord.item_query.in_(allowed_queries),
                    PriceSnapshotRecord.unit_price.is_not(None),
                    PriceSnapshotRecord.recorded_at >= cutoff,
                )
                .group_by(
                    bucket_col,
                    PriceSnapshotRecord.item_query,
                    PriceSnapshotRecord.store,
                    PriceSnapshotRecord.is_bio,
                    PriceSnapshotRecord.is_frozen,
                )
            ).all()
            fx_by_month = _extract_bls_fx_by_month(session) if normalize_by_income else {}
            grocer_names = {g.slug: g.name for g in session.scalars(select(GrocerRecord)).all()}

        buckets: Dict[str, Dict[str, List[Tuple[float, int]]]] = {}
        csu_month_items: Dict[str, Dict[str, List[Tuple[float, int]]]] = {}
        bls_month_items: Dict[str, Dict[str, List[Tuple[float, int]]]] = {}
        manual_buckets: Dict[str, Dict[str, List[Tuple[float, int]]]] = {}
        for ts_bucket, item_query, store, is_bio, is_frozen, total, cnt in agg_rows:
            if ts_bucket is None or not cnt:
                continue
            b = buckets.setdefault(ts_bucket, {"rohlik": [], "kosik": [], "bio": [], "csu": [], "bls": []})
            if store == "csu":
                if common_cb_series is None or item_query in common_cb_series:
                    b["csu"].append((total, cnt))
                    csu_month_items.setdefault(ts_bucket, {}).setdefault(item_query, []).append((total, cnt))
            elif store == "bls":
                if common_cb_series is None or item_query in common_cb_series:
                    b["bls"].append((total, cnt))
                    bls_month_items.setdefault(ts_bucket, {}).setdefault(item_query, []).append((total, cnt))
            elif is_bio:
                if common_rk_series is None or item_query in common_rk_series:
                    b["bio"].append((total, cnt))
            elif is_frozen:
                continue
            elif store.startswith(MANUAL_STORE_PREFIX):
                manual_buckets.setdefault(ts_bucket, {}).setdefault(store[len(MANUAL_STORE_PREFIX):], []).append((total, cnt))
            elif store in ("rohlik", "kosik"):
                if common_rk_series is None or item_query in common_rk_series:
                    b[store].append((total, cnt))

        def _item_mean(pairs: List[Tuple[float, int]]) -> Tuple[float, int]:
            return (sum(t for t, _ in pairs) / sum(c for _, c in pairs), 1)

        points: List[CategorySeriesPoint] = []
        for ts_key in sorted(buckets.keys()):
            b = buckets[ts_key]
            r_vals = b["rohlik"]
            k_vals = b["kosik"]
            bio_vals = b["bio"]
            if mode_norm == "comparison":
                csu_items = csu_month_items.get(ts_key, {})
                bls_items = bls_month_items.get(ts_key, {})
                common_items = set(csu_items.keys()) & set(bls_items.keys())
                csu_vals: List[Tuple[float, int]] = [_item_mean(csu_items[q]) for q in common_items]
                bls_vals: List[Tuple[float, int]] = [_item_mean(bls_items[q]) for q in common_items]
            else:
                csu_vals = b["csu"]
                bls_vals = b["bls"]
            blended_vals = r_vals + k_vals
            ym_key = ts_key[:7]
            cz_inc = _czech_median_income_for_month(ym_key) if normalize_by_income else 1.0
            us_inc_czk = _midwest_us_median_income_czk_for_month(ym_key, fx_by_month) if normalize_by_income else 1.0

            def _pt_avg(vals: List[Tuple[float, int]], is_us: bool = False) -> Optional[float]:
                n = sum(c for _, c in vals)
                if not n:
                    return None
                raw = sum(t for t, _ in vals) / n
                if normalize_by_income:
                    denom = us_inc_czk if is_us else cz_inc
                    return round((raw / denom) * 100.0, 4) if denom > 0 else None
                return round(raw, 2)

            points.append(
                CategorySeriesPoint(
                    recorded_at=ts_key,
                    avg_rohlik=_pt_avg(r_vals),
                    avg_kosik=_pt_avg(k_vals),
                    blended_avg=_pt_avg(blended_vals),
                    avg_bio=_pt_avg(bio_vals),
                    avg_csu=_pt_avg(csu_vals),
                    avg_bls=_pt_avg(bls_vals, is_us=True),
                    manual={
                        grocer_names.get(slug, slug): v
                        for slug, vals in sorted(manual_buckets.get(ts_key, {}).items())
                        if (v := _pt_avg(vals)) is not None
                    },
                )
            )

        # Trim leading/trailing empty months so x-axis starts at the earliest month with real data
        def _has_any_val(pt: CategorySeriesPoint) -> bool:
            return any(
                v is not None
                for v in (pt.avg_rohlik, pt.avg_kosik, pt.blended_avg, pt.avg_bio, pt.avg_csu, pt.avg_bls)
            ) or bool(pt.manual)

        points = [pt for pt in points if _has_any_val(pt)]

        if rebase_index and points:
            for field in ("avg_rohlik", "avg_kosik", "blended_avg", "avg_bio", "avg_csu", "avg_bls"):
                base_val = next(
                    (getattr(pt, field) for pt in points if getattr(pt, field) is not None and getattr(pt, field) > 0),
                    None,
                )
                if base_val:
                    for pt in points:
                        cur = getattr(pt, field)
                        if cur is not None:
                            setattr(pt, field, round((cur / base_val) * 100.0, 2))
            for name in sorted({n for pt in points for n in pt.manual}):
                base_val = next((pt.manual[name] for pt in points if pt.manual.get(name, 0) > 0), None)
                if base_val:
                    for pt in points:
                        if name in pt.manual:
                            pt.manual[name] = round((pt.manual[name] / base_val) * 100.0, 2)

        display = "Overall (All Categories)" if cat_norm == "overall" else cat_norm.replace("_", " ").title()
        return CategoryHistorySeries(category=cat_norm, display_name=display, points=points)

    def list_grocers(self) -> List[Grocer]:
        """Return all manually tracked grocers ordered by name."""
        with Session(self.engine) as session:
            rows = session.scalars(select(GrocerRecord).order_by(GrocerRecord.name.asc())).all()
            return [Grocer(id=r.id, name=r.name, slug=r.slug) for r in rows]

    def add_grocer(self, name: str) -> Grocer:
        """Create a grocer (idempotent on name or slug)."""
        clean = " ".join(name.split())
        if not clean:
            raise ValueError("Grocer name is required")
        slug = _slugify(clean)
        with Session(self.engine) as session:
            rec = session.scalar(
                select(GrocerRecord).where((func.lower(GrocerRecord.name) == clean.lower()) | (GrocerRecord.slug == slug))
            )
            if rec is None:
                rec = GrocerRecord(name=clean, slug=slug)
                session.add(rec)
                session.commit()
                session.refresh(rec)
            return Grocer(id=rec.id, name=rec.name, slug=rec.slug)

    def record_manual_price(
        self,
        grocer_id: int,
        item_query: str,
        recorded_on: date,
        unit_price: Optional[float] = None,
        unit_type: Optional[str] = None,
        price: Optional[float] = None,
        package_size: Optional[float] = None,
        package_unit: Optional[str] = None,
        product_name: Optional[str] = None,
        brand: Optional[str] = None,
    ) -> ManualPriceEntry:
        """Store a manual price. An explicit unit price wins; otherwise it is inferred from price and package size."""
        if unit_price is not None:
            if unit_price <= 0:
                raise ValueError("Unit price must be positive")
            utype = (unit_type or "").strip().lower()
            if utype not in {"kg", "l", "pcs"}:
                raise ValueError("Unit type must be one of: kg, l, pcs")
            final_unit_price = round(float(unit_price), 4)
        elif price is not None and package_size is not None and package_unit:
            if price <= 0:
                raise ValueError("Price must be positive")
            final_unit_price, utype = infer_unit_price(price, package_size, package_unit)
        else:
            raise ValueError("Provide a unit price, or both a price and a package size with its unit")

        norm_q = self._normalize_query(item_query)
        with Session(self.engine) as session:
            grocer = session.get(GrocerRecord, grocer_id)
            if grocer is None:
                raise LookupError("Grocer not found")
            tracked = session.scalar(select(TrackedItemRecord).where(TrackedItemRecord.query == norm_q))
            if tracked is None:
                raise LookupError(f"'{norm_q}' is not a tracked item; add it first")
            rec = PriceSnapshotRecord(
                item_query=norm_q,
                store=f"{MANUAL_STORE_PREFIX}{grocer.slug}",
                product_id="manual",
                product_name=(product_name or norm_q).strip(),
                brand=brand,
                price=float(price) if price is not None else final_unit_price,
                unit_price=final_unit_price,
                unit_type=utype,
                is_on_sale=False,
                is_bio=False,
                is_frozen=False,
                recorded_at=datetime.combine(recorded_on, datetime.min.time()).replace(hour=12),
            )
            session.add(rec)
            session.commit()
            session.refresh(rec)
            return self._to_manual_entry(rec, grocer.name)

    @staticmethod
    def _to_manual_entry(rec: PriceSnapshotRecord, grocer_name: str) -> ManualPriceEntry:
        return ManualPriceEntry(
            id=rec.id,
            grocer=grocer_name,
            item_query=rec.item_query,
            product_name=rec.product_name,
            brand=rec.brand,
            price=rec.price,
            unit_price=float(rec.unit_price or 0),
            unit_type=rec.unit_type or "",
            recorded_on=rec.recorded_at.strftime("%Y-%m-%d"),
        )

    def list_manual_prices(
        self, grocer_id: Optional[int] = None, item_query: Optional[str] = None, limit: int = 100
    ) -> List[ManualPriceEntry]:
        """Return recent manual entries, newest first."""
        with Session(self.engine) as session:
            grocers = {g.slug: g.name for g in session.scalars(select(GrocerRecord)).all()}
            stmt = select(PriceSnapshotRecord).where(PriceSnapshotRecord.store.like(f"{MANUAL_STORE_PREFIX}%"))
            if grocer_id is not None:
                g = session.get(GrocerRecord, grocer_id)
                if g is None:
                    return []
                stmt = stmt.where(PriceSnapshotRecord.store == f"{MANUAL_STORE_PREFIX}{g.slug}")
            if item_query:
                stmt = stmt.where(PriceSnapshotRecord.item_query == self._normalize_query(item_query))
            stmt = stmt.order_by(PriceSnapshotRecord.recorded_at.desc(), PriceSnapshotRecord.id.desc()).limit(limit)
            return [
                self._to_manual_entry(r, grocers.get(r.store[len(MANUAL_STORE_PREFIX):], r.store))
                for r in session.scalars(stmt).all()
            ]

    def delete_manual_price(self, entry_id: int) -> bool:
        """Delete a manual entry; never touches scraped snapshots."""
        with Session(self.engine) as session:
            res = session.execute(
                delete(PriceSnapshotRecord).where(
                    PriceSnapshotRecord.id == entry_id,
                    PriceSnapshotRecord.store.like(f"{MANUAL_STORE_PREFIX}%"),
                )
            )
            session.commit()
            return (res.rowcount or 0) > 0

    def get_latest_store_snapshot_at(self) -> Optional[datetime]:
        """Return the timestamp of the most recent live store (Rohlík/Košík) snapshot."""
        with Session(self.engine) as session:
            ts = session.scalar(
                select(func.max(PriceSnapshotRecord.recorded_at)).where(
                    PriceSnapshotRecord.store.in_(("rohlik", "kosik"))
                )
            )
            if ts is not None and ts.tzinfo is None:
                return ts.replace(tzinfo=timezone.utc)
            return ts

    def save_discount_snapshots(
        self,
        products: List[Tuple[str, Optional[str], StoreProduct]],
        scanned_at: Optional[datetime] = None,
    ) -> int:
        """Persist a batch of discounted products for instant Discount Tracker loading."""
        ts = scanned_at or datetime.now(timezone.utc)
        cutoff = ts - timedelta(days=7)
        seen: set[tuple[str, str]] = set()
        records: List[DiscountSnapshotRecord] = []

        for item_query, category, prod in products:
            if not prod.sales and not prod.is_on_sale:
                continue
            key = (prod.store.value, prod.product_id)
            if key in seen:
                continue
            seen.add(key)
            sales_payload = [s.model_dump(mode="json") for s in prod.sales]
            if not sales_payload and prod.is_on_sale:
                sales_payload = [
                    {
                        "sale_type": prod.sale_type or "sale",
                        "price": str(prod.price),
                        "original_price": str(prod.original_price) if prod.original_price is not None else None,
                        "unit_price": str(prod.unit_price) if prod.unit_price is not None else None,
                        "discount_percentage": prod.discount_percentage,
                        "started_at": None,
                        "ends_at": prod.sale_ends_at,
                        "remaining": None,
                        "welcome_price": False,
                        "unlimited_amount": False,
                    }
                ]
            best_pct = max((s.get("discount_percentage") or 0 for s in sales_payload), default=0) or prod.discount_percentage
            best_sale = max(sales_payload, key=lambda s: (s.get("discount_percentage") or 0, -float(s.get("price") or 0)))
            records.append(
                DiscountSnapshotRecord(
                    item_query=item_query,
                    category=category,
                    store=prod.store.value,
                    product_id=prod.product_id,
                    product_name=prod.name,
                    brand=prod.brand,
                    price=float(prod.price),
                    original_price=float(prod.original_price) if prod.original_price is not None else None,
                    unit_price=float(prod.unit_price) if prod.unit_price is not None else None,
                    unit_type=prod.unit_type.value,
                    discount_percentage=best_pct,
                    sale_type=str(best_sale.get("sale_type") or prod.sale_type or "sale"),
                    sale_ends_at=best_sale.get("ends_at") or prod.sale_ends_at,
                    remaining=best_sale.get("remaining"),
                    url=prod.url,
                    image_url=prod.image_url,
                    sales_json=json.dumps(sales_payload),
                    scanned_at=ts,
                )
            )

        with Session(self.engine) as session:
            session.execute(delete(DiscountSnapshotRecord).where(DiscountSnapshotRecord.scanned_at < cutoff))
            if records:
                session.add_all(records)
            session.commit()
        return len(records)

    def get_latest_discount_snapshots(
        self,
        store: Optional[str] = None,
    ) -> Tuple[Optional[datetime], List[Dict[str, Any]]]:
        """Return (scanned_at, raw_rows) from the most recent persisted discount scan."""
        with Session(self.engine) as session:
            latest_ts = session.scalar(select(func.max(DiscountSnapshotRecord.scanned_at)))
            if latest_ts is None:
                return None, []
            stmt = select(DiscountSnapshotRecord).where(DiscountSnapshotRecord.scanned_at == latest_ts)
            if store:
                stmt = stmt.where(DiscountSnapshotRecord.store == store)
            rows = session.scalars(stmt).all()
            out: List[Dict[str, Any]] = []
            for r in rows:
                try:
                    sales = json.loads(r.sales_json) if r.sales_json else []
                except Exception:
                    sales = []
                out.append(
                    {
                        "item_query": r.item_query,
                        "category": r.category,
                        "store": r.store,
                        "product_id": r.product_id,
                        "product_name": r.product_name,
                        "brand": r.brand,
                        "price": r.price,
                        "original_price": r.original_price,
                        "unit_price": r.unit_price,
                        "unit_type": r.unit_type,
                        "discount_percentage": r.discount_percentage,
                        "sale_type": r.sale_type,
                        "sale_ends_at": r.sale_ends_at,
                        "remaining": r.remaining,
                        "url": r.url,
                        "image_url": r.image_url,
                        "sales": sales,
                    }
                )
            if latest_ts.tzinfo is None:
                latest_ts = latest_ts.replace(tzinfo=timezone.utc)
            return latest_ts, out

    def close(self) -> None:
        """Dispose SQLAlchemy engine connection pool."""
        self.engine.dispose()
