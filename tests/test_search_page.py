"""Tests for the search page's product list and suggestions."""

from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from app.api import deps
from app.core.config import settings
from app.main import app
from app.mcp_server import create_mcp_server
from app.services.product_typing import default_rules, resolve_query
from app.services.suggestions import all_suggestions, kinds, related
from tests.conftest import Shop


@pytest.fixture
def client(shop: Shop, sample_rohlik_butter, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(settings, "require_auth", False)
    app.dependency_overrides[deps.get_comparison_service] = lambda: shop.comparator([sample_rohlik_butter])
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_both_stores_are_in_one_list_by_unit_price(client: TestClient, shop: Shop) -> None:
    shop.add("rohlik", "Drahé máslo", "butter", unit_price="300", price="75")
    shop.add("kosik", "Levné máslo", "butter", unit_price="150", price="30")
    shop.add("rohlik", "Bio máslo", "butter", ["bio"], unit_price="200", price="50")

    found = client.get("/api/v1/compare/list", params={"q": "butter"}).json()
    assert [p["name"] for p in found["products"]] == ["Levné máslo", "Bio máslo", "Drahé máslo"]
    assert (found["verified"], found["total"]) == (True, 3)
    assert (float(found["products"][0]["pack"]), found["products"][0]["unit"]) == (0.2, "kg")

    bio = client.get("/api/v1/compare/list", params={"q": "butter", "filters": "bio"}).json()
    assert [p["name"] for p in bio["products"]] == ["Bio máslo"]
    short = client.get("/api/v1/compare/list", params={"q": "butter", "limit": 1}).json()
    assert (len(short["products"]), short["total"]) == (1, 3)


def test_unknown_products_are_marked_unverified(client: TestClient) -> None:
    found = client.get("/api/v1/compare/list", params={"q": "zzz"}).json()
    assert (found["verified"], found["total"], found["prices_updated_at"]) == (False, 1, None)


def test_every_suggestion_is_understood() -> None:
    rules = default_rules()
    broken = [s.en for s in all_suggestions() if None in (resolve_query(s.en, rules).type, resolve_query(s.cs, rules).type)]
    assert broken == []


def test_broad_searches_offer_kinds_and_single_types_offer_neighbours() -> None:
    assert {"gouda", "brie"} <= {s.en for s in kinds("cheese")}
    assert kinds("gouda") == []
    near = [s.en for s in related("gouda")]
    assert near[0] == "cheese" and "gouda" not in near
    assert "body lotion" not in [s.en for s in related("milk")]  # "tělové mléko" is not a milk


def test_search_page_needs_a_login(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "require_auth", True)
    for path in ("list?q=butter", "suggestions"):
        assert TestClient(app).get(f"/api/v1/compare/{path}").status_code == 401


async def test_agent_does_not_get_the_page_endpoints() -> None:
    names = [tool.name for tool in await create_mcp_server(app).list_tools()]
    assert not [n for n in names if "suggestions" in n or n.startswith("list_products")]
