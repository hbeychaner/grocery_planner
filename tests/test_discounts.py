from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from fastapi.testclient import TestClient

from app.clients.rohlik import RohlikStoreClient
from app.main import app
from app.api.deps import get_price_history_service, get_product_search, get_store_prices
from app.models.enums import StoreType, UnitType
from app.models.product import ProductSale, StoreProduct
from app.services.catalog import CatalogProduct
from app.services.price_history import PriceHistoryService, PriceSnapshotRecord
from sqlalchemy.orm import Session
from tests.conftest import Shop


def test_rohlik_parse_product_applies_premium_sale_and_keeps_all_sales() -> None:
    client = RohlikStoreClient()
    raw_item = {
        "productId": 1482618,
        "productName": "Miil Německé Máslo jemně kyselé",
        "brand": "Miil",
        "unit": "kg",
        "textualAmount": "250 g",
        "price": {"full": 44.9},
        "pricePerUnit": {"full": 179.6},
        "originalPrice": {"full": 0},
        "link": "?productPopup=1482618-miil-nemecke-maslo-jemne-kysele",
        "inStock": True,
        "sales": [
            {
                "id": 15658360,
                "type": "expiration",
                "remaining": 203,
                "price": {"full": 33.67},
                "priceForUnit": {"full": 134.68},
                "originalPrice": {"full": 44.9},
                "discountPercentage": 25,
                "startedAt": "2026-11-21 22:38:03",
                "endsAt": "2026-11-24 23:59:59",
                "active": True,
                "welcomePrice": False,
                "silent": False,
            },
            {
                "id": 14634429,
                "type": "premium",
                "remaining": 697,
                "price": {"full": 40.41},
                "priceForUnit": {"full": 161.64},
                "originalPrice": {"full": 44.9},
                "discountPercentage": 10,
                "startedAt": "2026-07-02 02:30:57",
                "endsAt": None,
                "active": True,
                "welcomePrice": True,
                "silent": False,
            },
        ],
    }

    parsed = client._parse_product(raw_item)
    assert parsed is not None
    # Effective price uses the non-expiration 'premium' sale (40.41 CZK), not 44.90 or 33.67 clearance
    assert parsed.price == Decimal("40.41")
    assert parsed.original_price == Decimal("44.9")
    assert parsed.unit_price == Decimal("161.64")
    assert parsed.is_on_sale is True
    assert parsed.discount_percentage == 10
    assert parsed.sale_type == "premium"
    # Both active sales are retained for the Discount Tracker
    assert len(parsed.sales) == 2
    assert {s.sale_type for s in parsed.sales} == {"expiration", "premium"}


def test_discounts_endpoint_filters_expiration_and_store(shop: Shop) -> None:
    expiring = ProductSale(sale_type="expiration", price=Decimal("30"), discount_percentage=40, remaining=3)
    premium = ProductSale(sale_type="premium", price=Decimal("40"), discount_percentage=10, welcome_price=True)
    both = shop.add("rohlik", "Miil Máslo", "butter", sales=[premium, expiring])
    shop.add("kosik", "Máslo", "butter", sales=[expiring])
    shop.add("kosik", "Máslové sušenky", "biscuit", ["butter"], sales=[expiring])
    history = PriceHistoryService(db_path=Path(":memory:"))
    history.add_tracked_item("butter", category="dairy")

    app.dependency_overrides[get_product_search] = lambda: shop.search
    app.dependency_overrides[get_store_prices] = lambda: shop.prices
    app.dependency_overrides[get_price_history_service] = lambda: history
    try:
        client = TestClient(app)
        everything = client.get("/api/v1/discounts").json()
        assert everything["total_discounts"] == 2
        assert everything["items"][0]["best_sale"]["discount_percentage"] == 40
        assert {i["category"] for i in everything["items"]} == {"dairy"}
        assert everything["fetched_at"]

        lasting = client.get("/api/v1/discounts?include_expiration=false").json()
        assert [(i["product"]["product_id"], i["best_sale"]["sale_type"]) for i in lasting["items"]] == [(both, "premium")]

        assert client.get("/api/v1/discounts?store=kosik").json()["total_discounts"] == 1
        cut = client.get("/api/v1/discounts?limit=1").json()
        assert (len(cut["items"]), cut["total_discounts"]) == (1, 2)

        # Search is by type, so butter biscuits are not butter
        assert client.get("/api/v1/discounts?q=máslo").json()["total_discounts"] == 2
        unknown = client.get("/api/v1/discounts?q=zzz").json()
        assert (unknown["known_type"], unknown["items"]) == (False, [])
    finally:
        app.dependency_overrides.clear()
        history.close()


def test_daily_series_granularity_and_recorded_sale_prices(shop: Shop) -> None:
    svc = PriceHistoryService(db_path=Path(":memory:"))
    svc.add_tracked_item("butter", category="dairy")

    day1 = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)
    day2 = datetime(2026, 11, 21, 9, 0, tzinfo=timezone.utc)
    with Session(svc.engine) as session:
        session.add_all(
            [
                PriceSnapshotRecord(
                    item_query="butter",
                    store="rohlik",
                    product_id="1",
                    product_name="Butter",
                    price=44.9,
                    unit_price=179.6,
                    unit_type="kg",
                    is_on_sale=False,
                    recorded_at=day1,
                ),
                PriceSnapshotRecord(
                    item_query="butter",
                    store="rohlik",
                    product_id="1",
                    product_name="Butter",
                    price=40.41,
                    unit_price=161.64,
                    unit_type="kg",
                    is_on_sale=True,
                    recorded_at=day2,
                ),
            ]
        )
        session.commit()

    # The snapshot dates are fixed, so the window must not expire as time passes
    all_time = 36500
    daily = svc.get_category_series(category="overall", days=all_time, mode="generic", granularity="daily")
    assert [p.recorded_at for p in daily.points] == ["2026-11-20", "2026-11-21"]
    assert daily.points[0].avg_rohlik == 179.6
    assert daily.points[1].avg_rohlik == 161.64

    monthly = svc.get_category_series(category="overall", days=all_time, mode="generic", granularity="monthly")
    assert [p.recorded_at for p in monthly.points] == ["2026-11"]

    shop.add("rohlik", "Other Butter", "butter", price="42.00", unit_price="168.00")
    on_sale = StoreProduct(
        store=StoreType.ROHLIK,
        product_id="1482618",
        name="Miil Německé Máslo",
        price=Decimal("40.41"),
        original_price=Decimal("44.90"),
        is_on_sale=True,
        discount_percentage=10,
        sale_type="premium",
        unit_type=UnitType.KILOGRAM,
        unit_price=Decimal("161.64"),
    )
    shop.catalog.save("rohlik", [CatalogProduct(store="rohlik", id="1482618", name=on_sale.name)])
    shop.classifications.set_manual("rohlik", "1482618", "butter", [])
    shop.prices.save("rohlik", [*shop.stock["rohlik"], on_sale])

    # The discounted unit price is the cheapest, and the regular price is kept next to it
    svc.record_prices("butter", shop.search.search("butter"), recorded_at=day2)
    with Session(svc.engine) as session:
        all_recs = session.query(PriceSnapshotRecord).filter_by(product_id="1482618").all()
        assert len(all_recs) == 1
        assert all_recs[0].price == 40.41
        assert all_recs[0].original_price == 44.9
        assert all_recs[0].unit_price == 161.64
        assert all_recs[0].original_unit_price == 179.6
        assert all_recs[0].discount_percentage == 10
        assert all_recs[0].sale_type == "premium"

    svc.close()
