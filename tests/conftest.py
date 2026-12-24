from decimal import Decimal
from pathlib import Path
from typing import List, Optional, Sequence
import httpx
import pytest

from app.api import deps
from app.clients.base import BaseStoreClient
from app.clients.rohlik import RohlikStoreClient
from app.core.config import settings
from app.models.enums import StoreType, UnitType
from app.models.product import ProductSale, StoreProduct
from app.services.catalog import CatalogProduct, CatalogService
from app.services.classification_store import ClassificationService
from app.services.comparator import PriceComparisonService
from app.services.product_search import ProductSearchService
from app.services.store_prices import StorePriceService
from app.services.translation_cache import TranslationCacheService


def rohlik_address_response(request: httpx.Request) -> Optional[httpx.Response]:
    """What Rohlík answers when a delivery address is set, or None for any other request."""
    path = request.url.path
    if path.endswith("/address/autocomplete"):
        suggestion = {"suggestText": "náměstí Míru 820/9", "city": "Praha", "postalNumber": "120 00"}
        return httpx.Response(200, json={"suggestions": [suggestion], "sessionId": "s1"})
    if path.endswith("/autocomplete/confirm"):
        place = {"id": 7, "displayAddress": "Náměstí Míru 820/9, Praha", "isValid": True, "warehouseId": 8791}
        return httpx.Response(200, json=place)
    if path.endswith("/set-and-delete"):
        return httpx.Response(200, json={"status": 200})
    return None


@pytest.fixture(autouse=True)
def _isolate_test_telemetry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Prevent unit tests from writing test items to live Langfuse."""
    monkeypatch.setattr(settings, "langfuse_enabled", False)
    monkeypatch.setattr(settings, "require_auth", False)
    monkeypatch.setattr(deps._monitoring_service, "enabled", False)
    monkeypatch.setattr(deps._monitoring_service, "_client", None)
    monkeypatch.setattr(RohlikStoreClient, "_location_cookies", lambda self: httpx.Cookies())


class MockStoreClient(BaseStoreClient):
    """Mock store client for testing."""

    def __init__(self, store_type: StoreType, products: Optional[List[StoreProduct]] = None) -> None:
        self._store_type = store_type
        self.products = products or []

    @property
    def store_type(self) -> StoreType:
        return self._store_type

    async def search(self, query: str, limit: int = 5) -> List[StoreProduct]:
        return self.products[:limit]

    async def get_by_id(self, product_id: str) -> Optional[StoreProduct]:
        for p in self.products:
            if p.product_id == product_id:
                return p
        return None

    async def health_check(self) -> bool:
        return True

    async def close(self) -> None:
        pass


@pytest.fixture
def sample_rohlik_butter() -> StoreProduct:
    return StoreProduct(
        store=StoreType.ROHLIK,
        product_id="r_butter_1",
        name="Jihočeské máslo 250g",
        brand="Madeta",
        price=Decimal("52.90"),
        original_price=Decimal("62.90"),
        is_on_sale=True,
        unit_type=UnitType.GRAM,
        unit_price=Decimal("211.60"),
        package_amount=Decimal("250"),
        in_stock=True,
        url="https://www.rohlik.cz/test-butter",
    )


@pytest.fixture
def sample_kosik_butter() -> StoreProduct:
    return StoreProduct(
        store=StoreType.KOSIK,
        product_id="k_butter_1",
        name="Madeta Jihočeské máslo 250g",
        brand="Madeta",
        price=Decimal("59.90"),
        original_price=None,
        is_on_sale=False,
        unit_type=UnitType.GRAM,
        unit_price=Decimal("239.60"),
        package_amount=Decimal("250"),
        in_stock=True,
        url="https://www.kosik.cz/test-butter",
    )


class Shop:
    """An in-memory catalog with known types and prices."""

    def __init__(self) -> None:
        self.catalog = CatalogService(":memory:")  # type: ignore[arg-type]
        self.classifications = ClassificationService(self.catalog)
        self.prices = StorePriceService(self.catalog)
        self.search = ProductSearchService(self.catalog)
        self.stock: dict[str, List[StoreProduct]] = {"rohlik": [], "kosik": []}

    def add(
        self,
        store: str,
        name: str,
        product_type: Optional[str],
        labels: Sequence[str] = (),
        unit_price: str = "100",
        price: str = "50",
        unit: UnitType = UnitType.KILOGRAM,
        in_stock: bool = True,
        sales: Sequence[ProductSale] = (),
    ) -> str:
        """Stock a product and return its ID."""
        product_id = f"{store}{len(self.stock[store])}"
        self.catalog.save(store, [CatalogProduct(store=store, id=product_id, name=name)])
        self.classifications.set_manual(store, product_id, product_type, list(labels))
        self.stock[store].append(
            StoreProduct(
                store=StoreType(store),
                product_id=product_id,
                name=name,
                price=Decimal(price),
                unit_type=unit,
                unit_price=Decimal(unit_price),
                in_stock=in_stock,
                sales=list(sales),
            )
        )
        self.prices.save(store, self.stock[store])
        return product_id

    def comparator(self, text_matches: Sequence[StoreProduct] = ()) -> PriceComparisonService:
        """A comparison service whose store text search returns ``text_matches`` at Rohlík."""
        translations = TranslationCacheService(db_path=Path(":memory:"))
        translations.seed_from_dictionary({"butter": ["máslo"]})
        return PriceComparisonService(
            search=self.search,
            prices=self.prices,
            translations=translations,
            rohlik_client=MockStoreClient(StoreType.ROHLIK, list(text_matches)),
            kosik_client=MockStoreClient(StoreType.KOSIK),
        )


@pytest.fixture
def shop() -> Shop:
    return Shop()
