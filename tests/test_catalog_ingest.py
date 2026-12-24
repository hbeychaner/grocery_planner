"""Tests for the product catalog and store category import."""

import json
from typing import Any, Dict, List

import httpx
import pytest

from app.services.catalog import CatalogProduct, CatalogService
from app.services.catalog_ingest import IngestError, KosikImporter, RohlikImporter
from tests.conftest import rohlik_address_response


def _client(handler: Any) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _rohlik_handler(category_ids: Dict[str, List[int]]) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        address = rohlik_address_response(request)
        if address is not None:
            return address
        path = request.url.path
        if "/categories/normal/" in path:
            return httpx.Response(200, json={"productIds": category_ids[path.split("/")[-2]]})
        ids = [int(i) for i in request.url.params.get_list("products")]
        if path.endswith("/composition"):
            return httpx.Response(200, json=[{"productId": i, "ingredients": [{"title": "Borůvky"}]} for i in ids])
        if path.endswith("/api/v1/products"):
            return httpx.Response(
                200, json=[{"id": i, "name": f"P{i}", "mainCategoryId": 2, "badges": [{"type": "bio"}]} for i in ids]
            )
        if path.endswith("flat.json"):
            tree = {"1": {"name": "Ovoce"}, "2": {"name": "Jahody", "parentId": 1}}
            return httpx.Response(200, json={"navigation": tree})
        return httpx.Response(404)

    return handler


def test_rohlik_import_stores_metadata_once_per_product() -> None:
    catalog = CatalogService(":memory:")  # type: ignore[arg-type]
    importer = RohlikImporter(_client(_rohlik_handler({"10": [1, 2], "11": [2]})), delay=0)

    result = importer.run([10, 11], catalog)

    assert (result.listed, result.saved.added) == (2, 2)
    product = catalog.get("rohlik", "2")
    assert product is not None
    assert product.category == ["Ovoce", "Jahody"]
    assert product.listed_in == ["10", "11"]
    assert product.ingredients == "Borůvky"
    assert product.flags == ["bio"]
    assert importer.run([10, 11], catalog).saved.unchanged == 2


def test_products_can_be_fetched_by_id() -> None:
    def kosik(request: httpx.Request) -> httpx.Response:
        product_id = int(request.url.path.split("/")[-1])
        if product_id == 9:
            return httpx.Response(404)
        return httpx.Response(200, json={"product": {"id": product_id, "name": "Mléko"}, "breadcrumbs": []})

    assert [p.id for p in RohlikImporter(_client(_rohlik_handler({})), delay=0).fetch(["1", "2"])] == ["1", "2"]
    assert [p.id for p in KosikImporter(_client(kosik), delay=0).fetch(["8", "9"])] == ["8"]


def test_empty_category_writes_nothing() -> None:
    catalog = CatalogService(":memory:")  # type: ignore[arg-type]
    importer = RohlikImporter(_client(_rohlik_handler({"10": [1], "11": []})), delay=0)

    with pytest.raises(IngestError, match="empty"):
        importer.run([10, 11], catalog)

    assert catalog.list_products() == []


def test_kosik_import_follows_cursor_skips_withdrawn_and_reuses_recent_details() -> None:
    detail_calls: List[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/front/page/products":
            items = [{"id": 1, "name": "Mléko"}]
            return httpx.Response(200, json={"products": {"items": items, "totalCount": 3, "cursor": "a"}})
        if path == "/api/front/products/more":
            assert json.loads(request.content)["cursor"] == "a"
            return httpx.Response(200, json={"products": [{"id": 2, "name": "Kefír"}, {"id": 3, "name": "Pryč"}]})
        product_id = path.rsplit("/", 1)[1]
        detail_calls.append(product_id)
        if product_id == "3":
            return httpx.Response(404)
        name = {"1": "Mléko", "2": "Kefír"}[product_id]
        return httpx.Response(
            200,
            json={
                "product": {
                    "id": int(product_id),
                    "name": name,
                    "price": 20,
                    "detail": {"ingredients": [{"value": "<p>Ml&eacute;ko.</p>"}]},
                },
                "breadcrumbs": [{"id": 5, "name": "Mléčné"}],
            },
        )

    catalog = CatalogService(":memory:")  # type: ignore[arg-type]
    importer = KosikImporter(_client(handler), delay=0)

    first = importer.run(["c1"], catalog)
    assert (first.listed, first.saved.added, first.skipped) == (3, 2, 1)
    product = catalog.get("kosik", "1")
    assert product is not None
    assert product.ingredients == "Mléko."
    assert "price" not in product.raw["product"]

    detail_calls.clear()
    second = importer.run(["c1"], catalog)
    assert second.saved.unchanged == 2
    assert detail_calls == ["3"]


def test_incomplete_kosik_listing_is_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"products": {"items": [{"id": 1, "name": "x"}], "totalCount": 50}})

    with pytest.raises(IngestError, match="1 of 50"):
        KosikImporter(_client(handler), delay=0).run(["c1"], CatalogService(":memory:"))  # type: ignore[arg-type]


def test_changed_metadata_is_counted() -> None:
    catalog = CatalogService(":memory:")  # type: ignore[arg-type]
    product = CatalogProduct(store="rohlik", id="1", name="Mléko", category=["Mléčné"])
    catalog.save("rohlik", [product])

    result = catalog.save("rohlik", [product.model_copy(update={"category": ["Nápoje"]})])

    assert result.changed == 1
