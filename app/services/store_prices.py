"""Current prices of every catalog product, refreshed in bulk once a day.

Searches read this table, so they need no request to a store. A failed refresh keeps
the last good prices and is reported; it never empties the table.
"""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

import yaml
from pydantic import BaseModel
from sqlalchemy import JSON, Boolean, DateTime, String, func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.clients.kosik import KosikStoreClient
from app.clients.rohlik import RohlikStoreClient
from app.core.config import settings
from app.models.product import ProductSale, StoreProduct
from app.services.catalog import CatalogBase, CatalogService, ProductRecord
from app.services.catalog_ingest import (
    MAX_DETAIL_FAILURE_RATE,
    ROHLIK_URL,
    IngestError,
    KosikImporter,
    RohlikImporter,
    make_client,
)

logger = logging.getLogger(__name__)

CATEGORIES_PATH = settings.base_dir / "config" / "catalog_categories.yaml"
STORES = ("rohlik", "kosik")
ROHLIK_PRICE_BATCH = 200
# Košík sells near-expiry stock as a second product whose ID is the original's plus this
KOSIK_CLEARANCE_OFFSET = 1_000_000_000


class PriceRecord(CatalogBase):
    """What one store product costs now."""

    __tablename__ = "current_prices"

    store: Mapped[str] = mapped_column(String, primary_key=True)
    product_id: Mapped[str] = mapped_column(String, primary_key=True)
    # A dumped StoreProduct
    product: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False)
    in_stock: Mapped[bool] = mapped_column(Boolean, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class RefreshResult(BaseModel):
    """Outcome of refreshing one store."""

    store: str
    priced: int = 0
    in_stock: int = 0
    error: Optional[str] = None


def _amount(value: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    return {"full": (value or {}).get("amount")}


def _limit(sale_stock: Dict[str, Any]) -> Optional[int]:
    amount = sale_stock.get("amount")
    return amount if amount is not None and amount >= 0 else None  # -1 means no limit


def _parsed(store: str, count: int, attempts: Iterable[Callable[[], Optional[StoreProduct]]]) -> List[StoreProduct]:
    """Run the parsers. A few odd products are skipped; many mean the store changed its format."""
    products: List[StoreProduct] = []
    errors: List[str] = []
    for attempt in attempts:
        try:
            product = attempt()
        except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
            errors.append(str(exc))
            continue
        if product is not None and product.price > 0:
            products.append(product)
    if len(errors) > count * MAX_DETAIL_FAILURE_RATE:
        raise IngestError(f"{store}: {len(errors)} of {count} prices could not be read, e.g. {errors[0]}")
    if errors:
        logger.warning("%s: %d prices could not be read, e.g. %s", store, len(errors), errors[0])
    return products


def _rohlik_product(
    row: Dict[str, Any], price: Dict[str, Any], stock: Dict[str, Any]
) -> Optional[StoreProduct]:
    """Put Rohlík's bulk price and stock into the shape its search returns, and parse that."""
    remaining = {s["id"]: s for s in stock.get("sales") or []}
    sales = [
        {
            "type": sale.get("type"),
            "active": sale.get("active"),
            "silent": sale.get("silent"),
            "price": _amount(sale.get("price")),
            "priceForUnit": _amount(sale.get("pricePerUnit")),
            "originalPrice": _amount(sale.get("originalPrice")),
            "endsAt": sale.get("validTill"),
            "remaining": _limit(remaining.get(sale.get("id")) or {}),
            "unlimitedAmount": (remaining.get(sale.get("id")) or {}).get("unlimitedAmount"),
            "welcomePrice": sale.get("welcomePrice"),
            "multipackNeedAmount": sale.get("triggerAmount"),
        }
        for sale in price.get("sales") or []
    ]
    return RohlikStoreClient()._parse_product(
        {
            "productId": row["product_id"],
            "productName": row["name"],
            "brand": row["brand"],
            "price": _amount(price.get("price")),
            "pricePerUnit": _amount(price.get("pricePerUnit")),
            "unit": row["unit"],
            "textualAmount": row["amount"],
            "sales": sales,
            "inStock": bool(stock.get("inStock")),
            "link": f"/{row['product_id']}-{row['slug'] or ''}",
            "imgPath": row["image"],
        }
    )


def _kosik_product(item: Dict[str, Any]) -> Optional[StoreProduct]:
    """Parse a Košík listing. Its near-expiry twin becomes a sale on the product itself."""
    product = KosikStoreClient()._parse_product(item)
    if product is None:
        return None
    # Sold-out products stay in the listing; Košík only refuses to put them in the cart
    if item.get("maxInCart") == 0:
        product.in_stock = False
    twin = item.get("relatedProduct") or {}
    if not (twin.get("isSale") and twin.get("price")):
        return product
    price = Decimal(str(twin["price"]))
    if not 0 < price < product.price:
        return product
    share = price / product.price
    product.sales.append(
        ProductSale(
            sale_type="expiration",
            price=price,
            original_price=product.price,
            unit_price=round(product.unit_price * share, 2) if product.unit_price else None,
            discount_percentage=round((1 - share) * 100),
        )
    )
    return product


class StorePriceService:
    """Refreshes and stores current prices."""

    def __init__(self, catalog: CatalogService, categories_path: Path = CATEGORIES_PATH) -> None:
        self.catalog = catalog
        self.engine = catalog.engine
        self.categories_path = categories_path
        self._lock = threading.Lock()
        CatalogBase.metadata.create_all(self.engine)

    @property
    def refreshing(self) -> bool:
        return self._lock.locked()

    def fetched_at(self) -> Dict[str, datetime]:
        """When each store's prices were last refreshed."""
        with Session(self.engine) as session:
            rows = session.execute(select(PriceRecord.store, func.max(PriceRecord.fetched_at)).group_by(PriceRecord.store))
            return {store: stamp.replace(tzinfo=timezone.utc) for store, stamp in rows}

    def is_older_than(self, age: timedelta) -> bool:
        """Whether any store's prices are missing or older than ``age``."""
        stamps = self.fetched_at()
        cutoff = datetime.now(timezone.utc) - age
        return any(store not in stamps or stamps[store] < cutoff for store in STORES)

    def refresh(self, max_age: timedelta = timedelta(0)) -> List[RefreshResult]:
        """Fetch every catalog product's price. Stores are independent: one can fail alone.

        Waits for a refresh that is already running. Does nothing if prices are newer than ``max_age`` by then.
        """
        with self._lock:
            if not self.is_older_than(max_age):
                return []
            fetchers: Dict[str, Callable[[], List[StoreProduct]]] = {"rohlik": self._fetch_rohlik, "kosik": self._fetch_kosik}
            with ThreadPoolExecutor(max_workers=len(fetchers)) as pool:
                pending = {store: pool.submit(fetch) for store, fetch in fetchers.items()}
                results = []
                for store, future in pending.items():
                    try:
                        results.append(self.save(store, future.result()))
                    except Exception as exc:
                        logger.error("%s: prices not refreshed, keeping the last ones: %s", store, exc)
                        results.append(RefreshResult(store=store, error=str(exc)))
            return results

    def save(self, store: str, products: Sequence[StoreProduct], now: Optional[datetime] = None) -> RefreshResult:
        """Replace one store's prices. Products missing from ``products`` become out of stock."""
        if not products:
            raise IngestError(f"{store}: no prices returned")
        stamp = (now or datetime.now(timezone.utc)).replace(tzinfo=None)
        with Session(self.engine) as session, session.begin():
            session.execute(update(PriceRecord).where(PriceRecord.store == store).values(in_stock=False))
            upsert = insert(PriceRecord)
            changed = {name: upsert.excluded[name] for name in ("product", "in_stock", "fetched_at")}
            session.execute(
                upsert.on_conflict_do_update(index_elements=["store", "product_id"], set_=changed),
                [
                    {
                        "store": store,
                        "product_id": product.product_id,
                        "product": product.model_dump(mode="json"),
                        "in_stock": product.in_stock,
                        "fetched_at": stamp,
                    }
                    for product in products
                ],
            )
        return RefreshResult(store=store, priced=len(products), in_stock=sum(p.in_stock for p in products))

    def _known(self, store: str) -> Dict[str, Dict[str, Any]]:
        """The catalog fields a price row needs, without loading the raw metadata."""
        raw = ProductRecord.raw
        stmt = select(
            ProductRecord.product_id,
            ProductRecord.name,
            ProductRecord.brand,
            ProductRecord.amount,
            func.json_extract(raw, "$.product.unit").label("unit"),
            func.json_extract(raw, "$.product.slug").label("slug"),
            func.json_extract(raw, "$.product.images[0]").label("image"),
        ).where(ProductRecord.store == store)
        with Session(self.engine) as session:
            return {row.product_id: dict(row._mapping) for row in session.execute(stmt)}

    def _fetch_rohlik(self) -> List[StoreProduct]:
        known = self._known("rohlik")
        ids = list(known)
        attempts: List[Callable[[], Optional[StoreProduct]]] = []
        with make_client() as client:
            store = RohlikImporter(client)
            warehouse = store.set_location()
            for start in range(0, len(ids), ROHLIK_PRICE_BATCH):
                params = [("products", i) for i in ids[start : start + ROHLIK_PRICE_BATCH]]
                prices = store._json("GET", f"{ROHLIK_URL}/api/v1/products/prices", params=params)
                stocks = store._json("GET", f"{ROHLIK_URL}/api/v1/products/stock", params=params)
                others = {s.get("warehouseId") for s in stocks} - {warehouse}
                if others:
                    raise IngestError(f"rohlik: prices came from warehouse {others}, expected {warehouse}")
                stock = {str(s["productId"]): s for s in stocks}
                for price in prices:
                    product_id = str(price["productId"])
                    if product_id in known:
                        attempts.append(
                            partial(_rohlik_product, known[product_id], price, stock.get(product_id, {}))
                        )
        return _parsed("rohlik", len(attempts), attempts)

    def _fetch_kosik(self) -> List[StoreProduct]:
        slugs = yaml.safe_load(self.categories_path.read_text(encoding="utf-8"))["kosik"]
        known = self._known("kosik")
        listings: Dict[str, Dict[str, Any]] = {}
        failures: List[str] = []
        new = set()
        with make_client() as client:
            store = KosikImporter(client)
            for slug in slugs:
                try:
                    items = store.category_items(slug)
                except IngestError as exc:
                    failures.append(str(exc))
                    continue
                for product_id, item in items.items():
                    if int(product_id) > KOSIK_CLEARANCE_OFFSET:
                        continue
                    if product_id in known:
                        listings[product_id] = item
                    else:
                        new.add(product_id)
        if len(failures) > len(slugs) * MAX_DETAIL_FAILURE_RATE:
            raise IngestError(f"kosik: {len(failures)} of {len(slugs)} categories failed, e.g. {failures[0]}")
        for failure in failures:
            logger.warning("%s; its products show as unavailable until the next refresh", failure)
        if new:
            logger.info("kosik: %d listings are not in the catalog yet; run scripts/ingest_catalog.py", len(new))
        return _parsed("kosik", len(listings), [partial(_kosik_product, item) for item in listings.values()])
