"""Import store categories into the product catalog.

Both stores are read through undocumented endpoints, so an import fails loudly and
writes nothing for that store when a listing looks wrong. Every category is listed each
time, but details are read only for products that are new, renamed or read long ago.
"""

import html
import logging
import re
import time
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Type, TypeVar

import httpx
from pydantic import BaseModel

from app.clients.rohlik_location import RohlikLocationError, set_delivery_location
from app.core.config import settings
from app.services.catalog import CatalogProduct, CatalogService, SaveResult

logger = logging.getLogger(__name__)
T = TypeVar("T")

ROHLIK_URL = "https://www.rohlik.cz"
KOSIK_URL = "https://www.kosik.cz"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
ROHLIK_PAGE_SIZE = 200
ROHLIK_BATCH_SIZE = 50
KOSIK_PAGE_SIZE = 30
# Košík sells near-expiry stock as a second product whose ID is the original's plus this
KOSIK_CLEARANCE_OFFSET = 1_000_000_000
MAX_DETAIL_FAILURE_RATE = 0.05
# Below this many, failed details do not mean the store changed its format
MIN_DETAIL_FAILURES = 10
DETAIL_MAX_AGE = timedelta(days=30)
_PRICE_KEYS = re.compile(r"price|discount|sale|cumulative", re.IGNORECASE)


class IngestError(RuntimeError):
    """A store returned something that must not be written to the catalog."""


class StoreImport(BaseModel):
    """Result of importing one store."""

    store: str
    category_counts: Dict[str, int]
    listed: int
    skipped: int
    # New products left for the next run because this one read as many as it may
    waiting: int = 0
    # Catalog products the store lists in none of the categories now
    not_listed: int = 0
    failed_categories: List[str] = []
    saved: SaveResult


def _plain_text(value: Optional[str]) -> Optional[str]:
    text = re.sub(r"<[^>]+>", " ", html.unescape(value or ""))
    return " ".join(text.split()) or None


class _StoreImporter(ABC):
    store = ""

    def __init__(self, client: httpx.Client, delay: float = 0.15, retries: int = 2) -> None:
        self.client = client
        self.delay = delay
        self.retries = retries

    def run(
        self,
        categories: Sequence[Any],
        catalog: CatalogService,
        limit: Optional[int] = None,
        max_age: timedelta = DETAIL_MAX_AGE,
    ) -> StoreImport:
        """Import the given categories into the catalog, in one transaction.

        Reads the details of at most ``limit`` products: new and renamed ones first, then
        those read longest ago, if that is more than ``max_age``.
        """
        self.prepare()
        listed_in: Dict[str, List[str]] = {}
        names: Dict[str, Optional[str]] = {}
        counts: Dict[str, int] = {}

        def read(category: str) -> None:
            items = self._list_category(category)
            counts[category] = len(items)
            for product_id, name in items.items():
                if self.is_copy(product_id):
                    continue
                listed_in.setdefault(product_id, []).append(category)
                names[product_id] = name

        failed = self.each_category(categories, read)

        known = catalog.known(self.store)
        new = [i for i, name in names.items() if i not in known or (name is not None and name.strip() != known[i].name)]
        cutoff = datetime.now(timezone.utc) - max_age
        first = set(new)
        old = [i for i in names if i not in first and known[i].details_fetched_at < cutoff]
        old.sort(key=lambda i: known[i].details_fetched_at)
        wanted = (new + old)[:limit]

        products = self._read_details(wanted, listed_in, catalog.category_paths(self.store))
        read_now = {p.id for p in products}
        still_listed = {i: c for i, c in listed_in.items() if i in known and i not in read_now}
        saved = catalog.save(self.store, products, still_listed=still_listed)
        return StoreImport(
            store=self.store,
            category_counts=counts,
            listed=len(names),
            skipped=len(wanted) - len(products),
            waiting=max(0, len(new) - len(wanted)),
            not_listed=sum(i not in names and not self.is_copy(i) for i in known),
            failed_categories=failed,
            saved=saved,
        )

    def each_category(self, categories: Sequence[Any], read: Callable[[str], object]) -> List[str]:
        """Read every category and return the errors. Stops once too many have failed."""
        failures: List[str] = []
        for category in map(str, categories):
            try:
                read(category)
            except IngestError as exc:
                failures.append(str(exc))
                if len(failures) > len(categories) * MAX_DETAIL_FAILURE_RATE:
                    raise IngestError(
                        f"{self.store}: {len(failures)} of {len(categories)} categories failed, e.g. {failures[0]}"
                    ) from exc
        return failures

    def is_copy(self, product_id: str) -> bool:
        """Whether this is only a temporary offer of another product."""
        return False

    def prepare(self) -> None:
        """Anything the store needs before its first listing."""

    @abstractmethod
    def _list_category(self, category: str) -> Dict[str, Optional[str]]:
        """Return {product_id: name} of a category. The name is None where the store lists only IDs."""

    @abstractmethod
    def _read_details(
        self, ids: List[str], listed_in: Dict[str, List[str]], paths: Dict[str, List[str]]
    ) -> List[CatalogProduct]:
        """Read products, leaving out withdrawn ones. ``paths`` are the category names known so far."""

    def _too_many(self, failed: int, wanted: int) -> bool:
        return failed > max(MIN_DETAIL_FAILURES, wanted * MAX_DETAIL_FAILURE_RATE)

    @abstractmethod
    def fetch(self, ids: Sequence[str]) -> List[CatalogProduct]:
        """Read products by ID, for ones no longer listed anywhere. Unknown IDs are left out."""

    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """Send a throttled request, retrying network errors and server errors."""
        for attempt in range(self.retries + 1):
            time.sleep(self.delay * (attempt + 1))
            try:
                response = self.client.request(method, url, **kwargs)
                if response.status_code < 500 and response.status_code != 429:
                    return response
                error = f"HTTP {response.status_code}"
                if response.status_code == 429 and attempt < self.retries:
                    time.sleep(self.delay * 100 * (attempt + 1))  # asked to slow down: 15 s, then 30 s
            except httpx.RequestError as exc:
                error = str(exc) or type(exc).__name__
        raise IngestError(f"{self.store}: {url} failed: {error}")

    def _json(self, method: str, url: str, **kwargs: Any) -> Any:
        response = self._request(method, url, **kwargs)
        if response.status_code != 200:
            raise IngestError(f"{self.store}: {url} returned HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise IngestError(f"{self.store}: {url} did not return JSON") from exc


class RohlikImporter(_StoreImporter):
    """Lists categories, then reads products and ingredients in batches."""

    store = "rohlik"

    def set_location(self) -> int:
        """Use the warehouse that serves the configured address, and return its ID."""
        try:
            return set_delivery_location(self.client, settings.rohlik_delivery_address)
        except RohlikLocationError as exc:
            raise IngestError(f"rohlik: {exc}") from exc

    def prepare(self) -> None:
        self.set_location()

    def fetch(self, ids: Sequence[str]) -> List[CatalogProduct]:
        return self._read(list(ids), {}, {})

    def _read_details(
        self, ids: List[str], listed_in: Dict[str, List[str]], paths: Dict[str, List[str]]
    ) -> List[CatalogProduct]:
        products = self._read(ids, listed_in, paths) if ids else []
        missing = len(ids) - len(products)
        if self._too_many(missing, len(ids)):
            raise IngestError(f"rohlik: details missing for {missing} of {len(ids)} products")
        return products

    def _read(
        self, ids: List[str], listed_in: Dict[str, List[str]], known_paths: Dict[str, List[str]]
    ) -> List[CatalogProduct]:
        details: Dict[str, Dict[str, Any]] = {}
        compositions: Dict[str, Dict[str, Any]] = {}
        for start in range(0, len(ids), ROHLIK_BATCH_SIZE):
            params = [("products", i) for i in ids[start : start + ROHLIK_BATCH_SIZE]]
            for item in self._json("GET", f"{ROHLIK_URL}/api/v1/products", params=params):
                details[str(item["id"])] = item
            for item in self._json("GET", f"{ROHLIK_URL}/api/v1/products/composition", params=params):
                compositions[str(item["productId"])] = item

        paths = self._category_paths(list(details.values()), known_paths)
        return [
            self._to_product(item, compositions.get(pid, {}), paths, listed_in.get(pid, []))
            for pid, item in details.items()
        ]

    def _list_category(self, category: str) -> Dict[str, Optional[str]]:
        ids: List[str] = []
        page = 0
        while True:
            data = self._json(
                "GET",
                f"{ROHLIK_URL}/api/v1/categories/normal/{category}/products",
                params={"page": page, "size": ROHLIK_PAGE_SIZE},
            )
            batch = data.get("productIds")
            if batch is None:
                raise IngestError(f"rohlik: category {category} has no productIds field")
            ids.extend(str(i) for i in batch)
            if len(batch) < ROHLIK_PAGE_SIZE:
                break
            page += 1
        if not ids:
            raise IngestError(f"rohlik: category {category} is empty; has its ID changed?")
        return dict.fromkeys(ids)

    def _category_paths(
        self, items: List[Dict[str, Any]], known_paths: Dict[str, List[str]]
    ) -> Dict[str, List[str]]:
        """Return the category names, top level first, for each product's main category."""
        tree = self._json("GET", f"{ROHLIK_URL}/services/frontend-service/renderer/navigation/flat.json")["navigation"]
        paths: Dict[str, List[str]] = {}
        samples: Dict[str, List[Dict[str, Any]]] = {}
        for item in items:
            samples.setdefault(str(item.get("mainCategoryId")), []).append(item)

        for category, members in samples.items():
            names: List[str] = []
            node_id: Optional[str] = category
            while node_id and node_id in tree:
                names.insert(0, tree[node_id]["name"])
                parent = tree[node_id].get("parentId")
                node_id = str(parent) if parent else None
            # The navigation tree omits the deepest categories; search results carry the full chain.
            # Rohlík allows few searches, so a path that is already known is not looked up again.
            paths[category] = names or known_paths.get(category) or self._path_from_search(category, members[:3])
        return paths

    def _path_from_search(self, category: str, members: List[Dict[str, Any]]) -> List[str]:
        for member in members:
            data = self._json(
                "GET",
                f"{ROHLIK_URL}/services/frontend-service/search-metadata",
                params={"search": member["name"], "offset": 0, "limit": 10, "companyId": 1},
            )
            for hit in (data.get("data") or {}).get("productList", []):
                if str(hit.get("mainCategoryId")) == category and hit.get("categories"):
                    return [c["name"] for c in sorted(hit["categories"], key=lambda c: c["level"])]
        logger.warning("rohlik: no category path found for %s", category)
        return []

    def _to_product(
        self,
        item: Dict[str, Any],
        composition: Dict[str, Any],
        paths: Dict[str, List[str]],
        listed_in: List[str],
    ) -> CatalogProduct:
        parts = composition.get("ingredients") or []
        ingredients = composition.get("plainIngredients") or ", ".join((p.get("title") or "").strip() for p in parts)
        category = str(item.get("mainCategoryId"))
        return CatalogProduct(
            store=self.store,
            id=str(item["id"]),
            name=item["name"].strip(),
            brand=item.get("brand"),
            category_id=category,
            category=paths.get(category, []),
            listed_in=listed_in,
            ingredients=_plain_text(ingredients),
            ean=composition.get("ean"),
            flags=[b["type"] for b in item.get("badges") or [] if b.get("type")],
            amount=item.get("textualAmount"),
            raw={"product": item, "composition": composition},
        )


class KosikImporter(_StoreImporter):
    """Lists categories with a cursor, then reads each new or stale product."""

    store = "kosik"

    def is_copy(self, product_id: str) -> bool:
        return int(product_id) > KOSIK_CLEARANCE_OFFSET

    def _read_details(
        self, ids: List[str], listed_in: Dict[str, List[str]], paths: Dict[str, List[str]]
    ) -> List[CatalogProduct]:
        products: List[CatalogProduct] = []
        failures: List[str] = []
        for product_id in ids:
            try:
                product = self._read(product_id, listed_in[product_id])
                if product is not None:  # None: listed but withdrawn
                    products.append(product)
            except (IngestError, ValueError, KeyError) as exc:
                failures.append(f"{product_id}: {exc}")
                if self._too_many(len(failures), len(ids)):
                    raise IngestError(f"kosik: {len(failures)} of {len(ids)} details failed, e.g. {failures[0]}") from exc
        for failure in failures:
            logger.warning("kosik: skipped product %s", failure)
        return products

    def fetch(self, ids: Sequence[str]) -> List[CatalogProduct]:
        return [product for product in (self._read(i, []) for i in ids) if product is not None]

    def _read(self, product_id: str, listed_in: List[str]) -> Optional[CatalogProduct]:
        """One product's details, or None if the store no longer has it."""
        response = self._request("GET", f"{KOSIK_URL}/api/front/product/{product_id}")
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise IngestError(f"HTTP {response.status_code}")
        return self._to_product(response.json(), listed_in)

    def _list_category(self, category: str) -> Dict[str, Optional[str]]:
        return self.category_items(category, lambda item: item.get("name") or "")

    def category_items(self, slug: str, read: Callable[[Dict[str, Any]], T]) -> Dict[str, T]:
        """Return {product_id: read(listing)} for every product in a category.

        Listings carry current prices. They are large, so only what ``read`` returns is kept.
        """
        first = self._json(
            "GET", f"{KOSIK_URL}/api/front/page/products", params={"slug": slug, "limit": KOSIK_PAGE_SIZE}
        ).get("products") or {}
        page: List[Dict[str, Any]] = first.get("items") or []
        total = first.get("totalCount") or 0
        cursor = first.get("cursor")
        items = {str(i["id"]): read(i) for i in page}
        while cursor:
            data = self._json(
                "POST", f"{KOSIK_URL}/api/front/products/more", json={"cursor": cursor, "limit": KOSIK_PAGE_SIZE}
            )
            page = data.get("products") or []
            added = {str(i["id"]): read(i) for i in page}
            if not set(added) - set(items):
                break
            items.update(added)
            cursor = data.get("cursor")
        # Totals can include a few products the listing leaves out
        if not items or total - len(items) > max(3, total * 0.1):
            raise IngestError(f"kosik: category {slug} returned {len(items)} of {total} products")
        return items

    def _to_product(self, data: Dict[str, Any], listed_in: List[str]) -> CatalogProduct:
        item = data["product"]
        detail = item.get("detail") or {}
        breadcrumbs = data.get("breadcrumbs") or []
        brand = item.get("brand")
        quantity = item.get("productQuantity") or {}
        ingredients = " ".join(str(i.get("value") or "") for i in detail.get("ingredients") or [])
        return CatalogProduct(
            store=self.store,
            id=str(item["id"]),
            name=item["name"].strip(),
            brand=brand.get("name") if isinstance(brand, dict) else brand,
            category_id=str(breadcrumbs[-1]["id"]) if breadcrumbs else None,
            category=[b["name"] for b in breadcrumbs],
            listed_in=listed_in,
            ingredients=_plain_text(ingredients),
            flags=[
                str(p.get("type") or p.get("name")) if isinstance(p, dict) else str(p)
                for p in item.get("pictographs") or []
            ],
            amount=str(quantity["value"]) if quantity.get("value") is not None else None,
            raw={"product": {k: v for k, v in item.items() if not _PRICE_KEYS.search(k)}},
        )


IMPORTERS: Dict[str, Type[_StoreImporter]] = {"rohlik": RohlikImporter, "kosik": KosikImporter}


def make_client() -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": USER_AGENT, "Accept": "application/json", "Accept-Language": "cs-CZ,cs;q=0.9"},
        timeout=30.0,
        follow_redirects=True,
    )
