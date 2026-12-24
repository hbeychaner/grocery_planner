from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import pytest
from httpx import ASGITransport, AsyncClient

from sqlalchemy.orm import Session

from app.main import app
from app.models.enums import UnitType
from app.services.price_history import PriceHistoryService, PriceSnapshotRecord
from app.services.tracker_runner import PriceTrackerRunner
from tests.conftest import Shop


def test_price_history_service_records_and_queries_series(shop: Shop) -> None:
    history = PriceHistoryService(db_path=Path(":memory:"))
    history.add_tracked_item("butter", query_cs="máslo", category="dairy")

    t1 = datetime.now(timezone.utc) - timedelta(days=35)
    t2 = datetime.now(timezone.utc)

    shop.add("rohlik", "Máslo", "butter", unit_price="210")
    shop.add("kosik", "Máslo", "butter", unit_price="235")
    history.record_prices("butter", shop.search.search("butter"), recorded_at=t1)
    shop.add("rohlik", "Levné máslo", "butter", unit_price="199")
    history.record_prices("butter", shop.search.search("butter"), recorded_at=t2)

    series = history.get_item_history("butter", days=90)
    assert series.query == "butter"
    assert series.unit_type == "kg"
    assert len(series.rohlik_series) == 2
    assert len(series.kosik_series) == 2
    assert series.rohlik_series[0].unit_price == 210.0
    assert series.rohlik_series[1].unit_price == 199.0

    items = history.list_tracked_items()
    assert len(items) == 1
    assert items[0].latest_rohlik_unit_price == 199.0
    assert items[0].latest_kosik_unit_price == 235.0
    history.close()


async def test_tracker_runner_sweeps_watchlist(shop: Shop) -> None:
    history = PriceHistoryService(db_path=Path(":memory:"))
    for item in ("butter", "milk"):
        history.add_tracked_item(item)
        shop.add("rohlik", item, item)
        shop.add("kosik", item, item)

    result = await PriceTrackerRunner(shop.search, shop.prices, history).run()

    assert (result.total_items, result.succeeded, result.failed) == (2, 2, 0)
    assert (result.snapshots_recorded, result.stale_stores) == (4, [])
    history.close()


@pytest.mark.asyncio
async def test_trends_page_and_history_endpoints() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        trends_resp = await ac.get("/trends")
        assert trends_resp.status_code == 200
        assert "Grocery Planner" in trends_resp.text or "Weekly Grocery Price Trends" in trends_resp.text

        items_resp = await ac.get("/api/v1/history/items")
        assert items_resp.status_code == 200
        data = items_resp.json()
        assert data["stats"]["tracked_items_count"] > 0

        analytics_resp = await ac.get("/api/v1/history/analytics?mode=generic")
        assert analytics_resp.status_code == 200
        analytics = analytics_resp.json()
        assert analytics["overall"]["category"] == "overall"
        assert len(analytics["categories"]) > 0

        comp_resp = await ac.get("/api/v1/history/analytics?mode=comparison")
        assert comp_resp.status_code == 200
        assert comp_resp.json()["overall"]["category"] == "overall"

        cat_series_resp = await ac.get("/api/v1/history/analytics/series?category=overall&days=90&mode=comparison")
        assert cat_series_resp.status_code == 200
        cat_series = cat_series_resp.json()
        assert cat_series["category"] == "overall"


def test_price_history_separates_regular_bio_and_frozen_series(shop: Shop) -> None:
    history = PriceHistoryService(db_path=Path(":memory:"))
    history.add_tracked_item("spinach", query_cs="špenát", category="vegetables")
    shop.add("rohlik", "Špenát", "spinach", ["fresh"], unit_price="204.90")
    shop.add("rohlik", "BIO špenát", "spinach", ["fresh", "bio"], unit_price="333.17")
    shop.add("rohlik", "Špenát protlak", "spinach", ["frozen"], unit_price="44.22")
    shop.add("kosik", "Špenát", "spinach", ["fresh"], unit_price="237.45")

    assert history.record_prices("spinach", shop.search.search("spinach")) == 4

    series = history.get_item_history("spinach")
    assert [p.unit_price for p in series.rohlik_series if not p.is_frozen] == [204.9]
    assert [p.unit_price for p in series.rohlik_bio_series] == [333.17]
    assert [p.unit_price for p in series.kosik_series] == [237.45]
    with Session(history.engine) as session:
        frozen = session.query(PriceSnapshotRecord).filter_by(is_frozen=True).all()
        assert [(r.store, r.unit_price) for r in frozen] == [("rohlik", 44.22)]
    history.close()


def test_csu_bls_matched_basket_analytics_and_series() -> None:
    """Comparison mode restricts all sources to shared items; generic mode averages all items."""
    history = PriceHistoryService(db_path=Path(":memory:"))
    history.add_tracked_item("plain flour", query_cs="hladká mouka", category="baking")
    history.add_tracked_item("honey", query_cs="med", category="baking")
    history.add_tracked_item("pilsner urquell", query_cs="pilsner urquell", category="alcohol")

    ts = datetime(2026, 3, 1, tzinfo=timezone.utc)
    with Session(history.engine) as session:
        session.add_all(
            [
                # plain flour has ALL 4 core sources (rohlik, kosik, csu, bls)
                PriceSnapshotRecord(
                    item_query="plain flour",
                    store="rohlik",
                    product_name="Rohlík plain flour",
                    price=24.0,
                    unit_price=24.0,
                    unit_type="kg",
                    recorded_at=ts,
                ),
                PriceSnapshotRecord(
                    item_query="plain flour",
                    store="kosik",
                    product_name="Košík plain flour",
                    price=26.0,
                    unit_price=26.0,
                    unit_type="kg",
                    recorded_at=ts,
                ),
                PriceSnapshotRecord(
                    item_query="plain flour",
                    store="csu",
                    product_name="ČSÚ plain flour",
                    price=20.0,
                    unit_price=20.0,
                    unit_type="kg",
                    recorded_at=ts,
                ),
                PriceSnapshotRecord(
                    item_query="plain flour",
                    store="bls",
                    product_name="BLS plain flour",
                    price=30.0,
                    unit_price=30.0,
                    unit_type="kg",
                    recorded_at=ts,
                ),
                # honey is only in ČSÚ + Rohlík (not BLS/Košík) — excluded in comparison, included in generic
                PriceSnapshotRecord(
                    item_query="honey",
                    store="rohlik",
                    product_name="Rohlík honey",
                    price=200.0,
                    unit_price=200.0,
                    unit_type="kg",
                    recorded_at=ts,
                ),
                PriceSnapshotRecord(
                    item_query="honey",
                    store="csu",
                    product_name="ČSÚ honey",
                    price=250.0,
                    unit_price=250.0,
                    unit_type="kg",
                    recorded_at=ts,
                ),
                # pilsner urquell is only in ČSÚ under alcohol
                PriceSnapshotRecord(
                    item_query="pilsner urquell",
                    store="csu",
                    product_name="ČSÚ pilsner urquell",
                    price=60.0,
                    unit_price=60.0,
                    unit_type="l",
                    recorded_at=ts,
                ),
            ]
        )
        session.commit()

    # 1. Comparison mode: two independent bundles (Rohlík ∩ Košík) and (ČSÚ ∩ BLS)
    comp_analytics = history.get_category_analytics(mode="comparison")
    comp_by_cat = {row.category: row for row in comp_analytics.categories}
    assert comp_by_cat["baking"].item_count == 1
    assert comp_by_cat["baking"].avg_rohlik_unit_price == 24.0
    assert comp_by_cat["baking"].avg_csu_unit_price == 20.0
    assert comp_by_cat["baking"].avg_bls_unit_price == 30.0
    assert comp_by_cat["alcohol"].display_name == "Alcoholic Beverages"
    assert comp_by_cat["alcohol"].item_count == 0
    assert comp_by_cat["alcohol"].avg_csu_unit_price is None
    assert comp_analytics.overall.avg_rohlik_unit_price == 24.0
    assert comp_analytics.overall.avg_csu_unit_price == 20.0
    assert comp_analytics.overall.avg_bls_unit_price == 30.0

    # Verify the two bundles do NOT interfere with each other:
    # An item in ČSÚ+BLS only (no Rohlík/Košík) still counts in ČSÚ∩BLS;
    # an item in Rohlík+Košík only (no ČSÚ/BLS) still counts in Rohlík∩Košík.
    history.add_tracked_item("sugar", query_cs="cukr", category="baking")
    history.add_tracked_item("yeast", query_cs="droždí", category="baking")
    with Session(history.engine) as session:
        session.add_all(
            [
                PriceSnapshotRecord(
                    item_query="sugar", store="csu", product_name="ČSÚ sugar",
                    price=30.0, unit_price=30.0, unit_type="kg", recorded_at=ts,
                ),
                PriceSnapshotRecord(
                    item_query="sugar", store="bls", product_name="BLS sugar",
                    price=40.0, unit_price=40.0, unit_type="kg", recorded_at=ts,
                ),
                PriceSnapshotRecord(
                    item_query="yeast", store="rohlik", product_name="Rohlík yeast",
                    price=10.0, unit_price=10.0, unit_type="kg", recorded_at=ts,
                ),
                PriceSnapshotRecord(
                    item_query="yeast", store="kosik", product_name="Košík yeast",
                    price=12.0, unit_price=12.0, unit_type="kg", recorded_at=ts,
                ),
            ]
        )
        session.commit()

    comp_2 = history.get_category_analytics(mode="comparison")
    by_cat_2 = {row.category: row for row in comp_2.categories}
    assert by_cat_2["baking"].avg_rohlik_unit_price == 17.0  # (24 + 10) / 2
    assert by_cat_2["baking"].avg_kosik_unit_price == 19.0  # (26 + 12) / 2
    assert by_cat_2["baking"].avg_csu_unit_price == 25.0  # (20 + 30) / 2
    assert by_cat_2["baking"].avg_bls_unit_price == 35.0  # (30 + 40) / 2

    comp_baking_series = history.get_category_series("baking", days=3650, mode="comparison")
    assert len(comp_baking_series.points) == 1
    assert comp_baking_series.points[0].avg_rohlik == 17.0
    assert comp_baking_series.points[0].avg_csu == 25.0
    assert comp_baking_series.points[0].avg_bls == 35.0

    comp_alcohol_series = history.get_category_series("alcohol", days=3650, mode="comparison")
    assert comp_alcohol_series.points == []

    # 2. Generic mode: each source averages over all items it has
    gen_analytics = history.get_category_analytics(mode="generic")
    gen_by_cat = {row.category: row for row in gen_analytics.categories}
    assert round(gen_by_cat["baking"].avg_rohlik_unit_price or 0, 2) == 78.0  # (24 + 200 + 10) / 3
    assert gen_by_cat["baking"].avg_csu_unit_price == 100.0  # (20 + 250 + 30) / 3
    assert gen_by_cat["baking"].avg_bls_unit_price == 35.0
    assert gen_by_cat["alcohol"].avg_csu_unit_price == 60.0

    gen_baking_series = history.get_category_series("baking", days=3650, mode="generic")
    assert len(gen_baking_series.points) == 1
    assert gen_baking_series.points[0].avg_rohlik == 78.0
    assert gen_baking_series.points[0].avg_csu == 100.0
    history.close()


def test_normalize_piece_unit_price() -> None:
    """Piece-priced items with approx weight normalize to kg/l."""
    from app.clients.base import normalize_piece_unit_price

    ut, up = normalize_piece_unit_price(
        name="Okurka hadovka (cca 260 g)",
        textual_amount="1 ks",
        price=Decimal("24.90"),
        unit_type=UnitType.PIECE,
        unit_price=Decimal("24.90"),
    )
    assert ut == UnitType.KILOGRAM
    assert up == Decimal("95.77")

    ut_eggs, up_eggs = normalize_piece_unit_price(
        name="Vejce čerstvá 10 ks",
        textual_amount="10 ks",
        price=Decimal("59.90"),
        unit_type=UnitType.PIECE,
        unit_price=Decimal("5.99"),
    )
    assert ut_eggs == UnitType.PIECE
    assert up_eggs == Decimal("5.99")


def test_income_normalized_analytics_and_series() -> None:
    """Income normalization scales CZ prices by Czech median wage and US prices by Midwest US income."""
    history = PriceHistoryService(db_path=Path(":memory:"))
    history.add_tracked_item("whole milk", query_cs="plnotučné mléko", category="dairy")
    ts = datetime(2025, 10, 1, tzinfo=timezone.utc)  # 2025-Q4: CZ median = 45,523 CZK; US 2025 = $4,945/mo

    with Session(history.engine) as session:
        session.add_all(
            [
                PriceSnapshotRecord(
                    item_query="whole milk",
                    store="csu",
                    product_name="ČSÚ mléko",
                    price=25.0,
                    unit_price=25.0,
                    unit_type="l",
                    recorded_at=ts,
                ),
                PriceSnapshotRecord(
                    item_query="whole milk",
                    store="bls",
                    product_name="Whole milk, fresh ($4.00/gal @ 20.00 CZK/USD)",
                    price=80.0,
                    unit_price=21.13,
                    unit_type="l",
                    recorded_at=ts,
                ),
            ]
        )
        session.commit()

    analytics = history.get_category_analytics(mode="comparison", normalize_by_income=True)
    # 25.0 / 45523 * 100 = 0.0549%
    assert analytics.overall.avg_csu_unit_price == round((25.0 / 45523.0) * 100.0, 4)
    # 21.13 / (4945 * 20.0) * 100 = 0.0214%
    assert analytics.overall.avg_bls_unit_price == round((21.13 / (4945.0 * 20.0)) * 100.0, 4)

    series = history.get_category_series("overall", days=3650, mode="comparison", normalize_by_income=True)
    assert len(series.points) == 1
    assert series.points[0].avg_csu == analytics.overall.avg_csu_unit_price
    assert series.points[0].avg_bls == analytics.overall.avg_bls_unit_price
    history.close()


def test_rank_tracked_items_ignores_accents() -> None:
    """Typing 'ovesne' without diacritics must rank 'ovesné mléko' first without dropping items."""
    history = PriceHistoryService(db_path=Path(":memory:"))
    history.add_tracked_item("butter", query_cs="máslo", category="dairy")
    history.add_tracked_item("oat milk", query_cs="ovesné mléko", category="milk_alternatives")
    history.add_tracked_item("whole milk", query_cs="plnotučné mléko", category="dairy")

    ranked = history.rank_tracked_items("ovesne")
    assert len(ranked) == 3
    assert ranked[0].query == "oat milk"
    history.close()


def test_relative_inflation_rebase_index_100() -> None:
    """rebase_index=True should rebase each series to 100.0 at its first available month."""
    history = PriceHistoryService(db_path=Path(":memory:"))
    history.add_tracked_item("whole milk", query_cs="plnotučné mléko", category="dairy")
    t1 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    t2 = datetime(2026, 2, 1, tzinfo=timezone.utc)

    with Session(history.engine) as session:
        session.add_all(
            [
                PriceSnapshotRecord(item_query="whole milk", store="csu", product_name="Mléko", price=20.0, unit_price=20.0, unit_type="l", recorded_at=t1),
                PriceSnapshotRecord(item_query="whole milk", store="csu", product_name="Mléko", price=25.0, unit_price=25.0, unit_type="l", recorded_at=t2),
                PriceSnapshotRecord(item_query="whole milk", store="bls", product_name="Milk ($4/gal @ 20.00 CZK/USD)", price=80.0, unit_price=40.0, unit_type="l", recorded_at=t1),
                PriceSnapshotRecord(item_query="whole milk", store="bls", product_name="Milk ($4.4/gal @ 20.00 CZK/USD)", price=88.0, unit_price=44.0, unit_type="l", recorded_at=t2),
            ]
        )
        session.commit()

    series = history.get_category_series("overall", days=3650, mode="comparison", rebase_index=True)
    assert len(series.points) == 2
    assert series.points[0].avg_csu == 100.0
    assert series.points[1].avg_csu == 125.0
    assert series.points[0].avg_bls == 100.0
    assert series.points[1].avg_bls == 110.0
    history.close()


def test_ice_cream_is_recorded_as_a_regular_price(shop: Shop) -> None:
    history = PriceHistoryService(db_path=Path(":memory:"))
    shop.add("rohlik", "Zmrzlina", "ice_cream", ["frozen"])
    shop.add("rohlik", "Mražené borůvky", "blueberries", ["frozen"])

    for item in ("ice cream", "blueberries"):
        history.record_prices(item, shop.search.search(item))

    assert len(history.get_item_history("ice cream").rohlik_series) == 1
    assert history.get_item_history("blueberries").rohlik_series == []
    history.close()


def test_tracker_stays_with_the_unit_a_line_already_uses(shop: Shop) -> None:
    history = PriceHistoryService(db_path=Path(":memory:"))
    shop.add("rohlik", "Limetky síť", "limes", ["fresh"], unit_price="90", unit=UnitType.GRAM)
    history.record_prices("limes", shop.search.search("limes"))
    for name in ("Limetka", "Limetka velká"):
        shop.add("rohlik", name, "limes", ["fresh"], unit_price="10", unit=UnitType.PIECE)
    history.record_prices("limes", shop.search.search("limes"), datetime.now(timezone.utc) + timedelta(days=40))

    assert [p.product_name for p in history.get_item_history("limes").rohlik_series] == ["Limetky síť"] * 2
    history.close()
