"""Tests for the weekly import of new products."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api import deps
from app.main import app
from app.services import catalog_update
from app.services.catalog import CatalogProduct, CatalogService
from app.services.catalog_ingest import KOSIK_CLEARANCE_OFFSET, IngestError, KosikImporter, RohlikImporter
from app.services.catalog_update import IMPORT_INTERVAL, CatalogUpdater
from app.services.classification_store import ClassificationService
from app.services.product_typing import MANUAL
from tests.conftest import rohlik_address_response


class FakeStores:
    """Both stores' import endpoints, holding named products in one category each."""

    def __init__(self) -> None:
        self.kosik: Dict[int, str] = {1: "Mléko"}
        self.rohlik: List[int] = [1]
        self.broken: set[str] = set()
        self.details: List[str] = []
        self.searches = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, store = request.url.path, "kosik" if "kosik" in request.url.host else "rohlik"
        if store in self.broken:
            return httpx.Response(404)
        if path == "/api/front/page/products":
            items = [{"id": i, "name": n} for i, n in self.kosik.items()]
            return httpx.Response(200, json={"products": {"items": items, "totalCount": len(items)}})
        if path.startswith("/api/front/product/"):
            product_id = int(path.rsplit("/", 1)[1])
            self.details.append(f"kosik:{product_id}")
            product = {"id": product_id, "name": self.kosik[product_id]}
            return httpx.Response(200, json={"product": product, "breadcrumbs": [{"id": 5, "name": "Mléčné"}]})
        if "/categories/normal/" in path:
            return httpx.Response(200, json={"productIds": self.rohlik})
        if path.endswith("/api/v1/products"):
            ids = request.url.params.get_list("products")
            self.details += [f"rohlik:{i}" for i in ids]
            return httpx.Response(200, json=[{"id": int(i), "name": f"Mléko {i}", "mainCategoryId": 9} for i in ids])
        if path.endswith("/composition"):
            return httpx.Response(200, json=[])
        if path.endswith("flat.json"):
            return httpx.Response(200, json={"navigation": {}})
        if path.endswith("/search-metadata"):
            self.searches += 1
            hit = {"mainCategoryId": 9, "categories": [{"level": 1, "name": "Mléko"}]}
            return httpx.Response(200, json={"data": {"productList": [hit]}})
        return rohlik_address_response(request) or httpx.Response(404)


@pytest.fixture
def stores(monkeypatch: pytest.MonkeyPatch) -> FakeStores:
    fake = FakeStores()
    monkeypatch.setattr(catalog_update, "make_client", lambda: httpx.Client(transport=httpx.MockTransport(fake)))
    monkeypatch.setattr("app.services.catalog_ingest.time.sleep", lambda seconds: None)
    return fake


@pytest.fixture
def updater(tmp_path: Path) -> CatalogUpdater:
    categories = tmp_path / "categories.yaml"
    categories.write_text("rohlik: [1]\nkosik: [mleko]\n")
    catalog = CatalogService(":memory:")  # type: ignore[arg-type]
    return CatalogUpdater(ClassificationService(catalog), tmp_path / "status.json", categories)


def test_new_products_are_added_classified_and_reported(stores: FakeStores, updater: CatalogUpdater) -> None:
    updater.update()
    stores.kosik[2] = "Kefír"
    stores.rohlik.append(2)
    stores.details.clear()
    results = updater.update(["kosik", "rohlik"])

    # Only the new products are read, and a category name already known is not searched for again
    assert stores.details == ["kosik:2", "rohlik:2"]
    assert stores.searches == 1
    assert {s: (r.saved.added, r.saved.unchanged) for s, r in results.items()} == {"kosik": (1, 1), "rohlik": (1, 1)}
    assert set(updater.classifications.get_all()) == {(s, i) for s in ("kosik", "rohlik") for i in ("1", "2")}
    product = updater.catalog.get("rohlik", "2")
    assert product is not None and product.category == ["Mléko"]
    status = updater.status().stores["kosik"]
    assert (status.ok, status.added, status.listed) == (True, 1, 2)


def test_a_failed_store_changes_nothing_and_is_due_again(stores: FakeStores, updater: CatalogUpdater) -> None:
    updater.update()
    succeeded = updater.status().stores["rohlik"].succeeded_at
    stores.kosik[2] = "Kefír"
    stores.broken.add("rohlik")
    results = updater.update(["kosik", "rohlik"])

    assert list(results) == ["kosik"]
    assert [p.id for p in updater.catalog.list_products("rohlik")] == ["1"]
    assert updater.catalog.get("kosik", "2") is not None
    status = updater.status().stores["rohlik"]
    assert (status.ok, status.succeeded_at) == (False, succeeded)
    assert "rohlik" in status.error
    assert updater.due() == ["rohlik"]


def test_each_store_is_due_weekly(stores: FakeStores, updater: CatalogUpdater) -> None:
    assert updater.due() == ["kosik", "rohlik"]
    updater.update()
    assert updater.due() == []
    assert updater.update() == {}
    assert updater.due(datetime.now(timezone.utc) + IMPORT_INTERVAL) == ["kosik", "rohlik"]


def test_products_over_the_limit_wait_for_the_next_day(stores: FakeStores, updater: CatalogUpdater) -> None:
    stores.kosik = {i: f"Mléko {i}" for i in range(1, 6)}
    first = updater.update(limit=3)["kosik"]
    assert (first.saved.added, first.waiting) == (3, 2)
    assert updater.due() == ["kosik"]

    second = updater.update(limit=3)["kosik"]
    assert (second.saved.added, second.waiting) == (2, 0)
    assert updater.due() == []


def test_old_details_are_read_again_after_new_products(stores: FakeStores, updater: CatalogUpdater) -> None:
    long_ago = datetime.now(timezone.utc) - timedelta(days=60)
    for product_id, days in (("1", 0), ("2", 5)):
        product = CatalogProduct(store="kosik", id=product_id, name=f"Mléko {product_id}")
        updater.catalog.save("kosik", [product], now=long_ago + timedelta(days=days))
    stores.kosik = {i: f"Mléko {i}" for i in (1, 2, 3)}

    updater.update(["kosik"], limit=2)
    assert stores.details == ["kosik:3", "kosik:1"]


def test_manual_labels_survive_an_import(stores: FakeStores, updater: CatalogUpdater) -> None:
    updater.update()
    updater.classifications.set_manual("kosik", "1", "butter", ["bio"])
    stores.kosik[1] = "Úplně jiné jméno"
    updater.update(["kosik"])

    kept = updater.classifications.get_all()["kosik", "1"]
    assert (kept.type, kept.status, kept.labels) == ("butter", MANUAL, ["bio"])
    assert updater.classifications.needs_recheck() == [("kosik", "1")]


def test_unclassified_products_are_not_reported_as_done(
    stores: FakeStores, updater: CatalogUpdater, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail() -> Any:
        raise RuntimeError("bad rules")

    monkeypatch.setattr(updater.classifications, "apply_rules", fail)
    updater.update()

    assert "bad rules" in updater.status().stores["kosik"].error
    assert updater.due() == ["kosik", "rohlik"]


def test_products_no_longer_listed_are_kept_and_counted(stores: FakeStores, updater: CatalogUpdater) -> None:
    stores.kosik[2] = "Kefír"
    updater.update()
    del stores.kosik[2]
    updater.update(["kosik"])

    assert updater.catalog.get("kosik", "2") is not None
    assert updater.status().stores["kosik"].not_listed == 1


def test_near_expiry_copies_are_not_imported(stores: FakeStores, updater: CatalogUpdater) -> None:
    copy = KOSIK_CLEARANCE_OFFSET + 1
    updater.catalog.save("kosik", [CatalogProduct(store="kosik", id=str(copy + 1), name="Kefír")])  # from an older import
    stores.kosik[copy] = "Mléko"
    result = updater.update(["kosik"])["kosik"]

    assert (result.listed, result.saved.added, result.not_listed) == (1, 1, 0)


def test_a_few_missing_categories_are_reported_but_many_stop_early() -> None:
    importer = KosikImporter(httpx.Client(), delay=0)
    calls: List[str] = []

    def read(category: str) -> None:
        calls.append(category)
        if category in gone:
            raise IngestError(f"{category} is gone")

    gone = {"3"}
    assert importer.each_category(range(40), read) == ["3 is gone"]

    gone = {str(i) for i in range(40)}
    calls.clear()
    with pytest.raises(IngestError, match="3 of 40"):
        importer.each_category(range(40), read)
    assert len(calls) == 3


def test_import_waits_longer_when_told_to_slow_down(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: List[float] = []
    monkeypatch.setattr("app.services.catalog_ingest.time.sleep", waits.append)
    answers = iter([httpx.Response(429), httpx.Response(200, json={"productIds": [1]})])
    client = httpx.Client(transport=httpx.MockTransport(lambda request: next(answers)))

    assert RohlikImporter(client)._list_category("1") == {"1": None}
    assert max(waits) == pytest.approx(15)


def test_status_is_for_admins(updater: CatalogUpdater, stores: FakeStores) -> None:
    client = TestClient(app)
    assert client.get("/api/v1/review/import").status_code == 401
    updater.update()
    app.dependency_overrides[deps.get_catalog_updater] = lambda: updater
    app.dependency_overrides[deps.require_admin] = lambda: None
    try:
        assert client.get("/api/v1/review/import").json()["stores"]["rohlik"]["added"] == 1
    finally:
        app.dependency_overrides.clear()
