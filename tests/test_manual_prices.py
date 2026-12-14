from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import deps
from app.core.config import settings
from app.main import app
from app.services.auth import AuthService
from app.services.price_history import PriceHistoryService, infer_unit_price


@pytest.fixture
def history() -> PriceHistoryService:
    h = PriceHistoryService(db_path=Path(":memory:"))
    h.add_tracked_item("milk", category="dairy")
    return h


def test_infer_unit_price_converts_to_base_unit() -> None:
    assert infer_unit_price(25.0, 500, "g") == (50.0, "kg")
    assert infer_unit_price(30.0, 750, "ml") == (40.0, "l")
    assert infer_unit_price(60.0, 10, "pcs") == (6.0, "pcs")
    with pytest.raises(ValueError):
        infer_unit_price(10.0, 1, "oz")


def test_explicit_unit_price_takes_precedence(history: PriceHistoryService) -> None:
    g = history.add_grocer("Albert")
    entry = history.record_manual_price(
        g.id, "milk", date.today(), unit_price=22.0, unit_type="l", price=99.0, package_size=1, package_unit="l"
    )
    assert entry.unit_price == 22.0 and entry.unit_type == "l"


def test_unknown_item_and_missing_price_rejected(history: PriceHistoryService) -> None:
    g = history.add_grocer("Albert")
    with pytest.raises(LookupError):
        history.record_manual_price(g.id, "unicorn", date.today(), unit_price=1, unit_type="kg")
    with pytest.raises(ValueError):
        history.record_manual_price(g.id, "milk", date.today())


def test_manual_prices_appear_in_trends_without_affecting_wow(history: PriceHistoryService) -> None:
    g = history.add_grocer("Albert")
    today = date.today()
    history.record_manual_price(g.id, "milk", today - timedelta(days=2), unit_price=20.0, unit_type="l")
    history.record_manual_price(g.id, "milk", today, price=25.0, package_size=500, package_unit="ml")

    analytics = history.get_category_analytics()
    assert analytics.overall.manual_unit_prices == {"Albert": 50.0}
    assert analytics.overall.wow_change_pct is None

    series = history.get_category_series(days=30)
    assert [p.manual for p in series.points] == [{"Albert": 20.0}, {"Albert": 50.0}]
    assert history.get_category_series("meat", days=30).points == []

    rebased = history.get_category_series(days=30, rebase_index=True)
    assert [p.manual["Albert"] for p in rebased.points] == [100.0, 250.0]


def test_delete_only_removes_manual_entries(history: PriceHistoryService) -> None:
    g = history.add_grocer("Albert")
    e = history.record_manual_price(g.id, "milk", date.today(), unit_price=20.0, unit_type="l")
    assert history.delete_manual_price(e.id) is True
    assert history.list_manual_prices() == []


def test_manual_endpoints_require_admin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, history: PriceHistoryService) -> None:
    auth = AuthService(db_path=tmp_path / "auth.db")
    monkeypatch.setattr(deps, "_auth_service", auth)
    monkeypatch.setattr(deps, "_price_history_service", history)
    monkeypatch.setattr(settings, "admin_emails", "boss@example.com")
    auth.register_user("user@example.com", "secret123", "User")
    auth.register_user("boss@example.com", "secret123", "Boss")
    client = TestClient(app)

    assert client.get("/api/v1/manual/grocers").status_code == 401

    for email, expected in (("user@example.com", 403), ("boss@example.com", 200)):
        client.cookies.clear()
        assert client.post("/api/v1/auth/login", json={"email": email, "password": "secret123"}).status_code == 200
        assert client.get("/api/v1/manual/grocers").status_code == expected

    resp = client.post("/api/v1/manual/grocers", json={"name": "Albert"})
    gid = resp.json()["id"]
    resp = client.post(
        "/api/v1/manual/prices",
        json={"grocer_id": gid, "item_query": "milk", "recorded_on": "2026-12-01", "price": 25, "package_size": 500, "package_unit": "ml"},
    )
    assert resp.status_code == 200 and resp.json()["unit_price"] == 50.0
    assert client.post("/api/v1/manual/prices", json={"grocer_id": gid, "item_query": "milk", "recorded_on": "2026-12-01"}).status_code == 422
    auth.close()
