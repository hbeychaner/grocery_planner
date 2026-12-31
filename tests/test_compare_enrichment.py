"""Tests for enriched compare listings, Open Food Facts EAN image lookup, and user classification reports."""

from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List

import pytest

from app.api.v1.compare import ListedKupiDeal, ListedProduct
from app.clients.kupi import KupiDeal
from app.models.enums import StoreType, UnitType
from app.models.product import FoundProduct
from app.services.catalog import CatalogProduct, CatalogService
from app.services.classification_store import ClassificationService
from app.services.openfoodfacts import OpenFoodFactsImageService


def test_listed_product_exposes_brand_public_labels_and_off_image() -> None:
    prod = FoundProduct(
        store=StoreType.ROHLIK,
        product_id="101",
        name="Yutto BIO Sójový nápoj 1 l",
        brand="Yutto",
        ean="8590000000012",
        price=Decimal("39.90"),
        original_price=Decimal("49.90"),
        is_on_sale=True,
        discount_percentage=20,
        unit_type=UnitType.LITER,
        unit_price=Decimal("39.90"),
        labels=["bio", "unsweetened", "also:milk"],
        image_url="https://cdn.rohlik.cz/should-not-be-hotlinked.jpg",
    )
    listed = ListedProduct.of(prod, off_image_url="https://images.openfoodfacts.org/images/products/123.jpg")
    assert listed.brand == "Yutto"
    assert listed.labels == ["bio", "unsweetened"]
    assert listed.image_url == "https://images.openfoodfacts.org/images/products/123.jpg"
    assert listed.pack == Decimal("1.000")
    assert listed.is_on_sale is True
    assert listed.discount_percentage == 20


def test_listed_kupi_deal_computes_pack_size() -> None:
    deal = KupiDeal(
        store="Albert",
        product_name="Madeta Jihočeské máslo",
        price=Decimal("49.90"),
        unit_price=Decimal("199.60"),
        unit_type=UnitType.KILOGRAM,
        url="https://www.kupi.cz/sleva/maslo",
    )
    listed = ListedKupiDeal.of(deal)
    assert listed.store == "Albert"
    assert listed.pack == Decimal("0.250")


async def test_off_image_service_batches_and_caches(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: List[Dict[str, Any]] = []

    class _FakeResp:
        status_code = 200

        def json(self) -> Dict[str, Any]:
            return {
                "products": [
                    {
                        "code": "8590000000012",
                        "image_front_small_url": "https://images.openfoodfacts.org/front.jpg",
                    }
                ]
            }

    class _FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "_FakeClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, url: str, params: Dict[str, Any]) -> _FakeResp:
            calls.append({"url": url, "params": params})
            return _FakeResp()

    monkeypatch.setattr("app.services.openfoodfacts.httpx.AsyncClient", _FakeClient)
    svc = OpenFoodFactsImageService()
    first = await svc.lookup_many(["8590000000012", "9999999999999", None])
    second = await svc.lookup_many(["8590000000012", "9999999999999"])
    assert first == {"8590000000012": "https://images.openfoodfacts.org/front.jpg"}
    assert second == first
    assert len(calls) == 1


def test_flag_incorrect_marks_needs_recheck_and_records_history(tmp_path: Path) -> None:
    catalog = CatalogService(db_path=tmp_path / "cat.db")
    catalog.save(
        "rohlik",
        [
            CatalogProduct(
                store="rohlik",
                id="42",
                name="Yutto BIO Sójový nápoj",
                brand="Yutto",
                category=["Mléčné"],
            )
        ],
    )
    classifications = ClassificationService(catalog)
    classifications.apply_rules()

    assert classifications.flag_incorrect("rohlik", "42", "query=milk; wrong category") is True
    assert ("rohlik", "42") in classifications.needs_recheck()
    assert classifications.flag_incorrect("rohlik", "nonexistent", "test") is False
