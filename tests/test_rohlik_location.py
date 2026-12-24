"""Tests for choosing the Rohlík warehouse by delivery address."""

import json
from typing import Any, Callable, List

import httpx
import pytest

import app.services.store_prices as store_prices
from app.clients.rohlik import RohlikStoreClient
from app.clients.rohlik_location import RohlikLocationError, set_delivery_location
from app.services.catalog_ingest import IngestError
from tests.conftest import Shop, rohlik_address_response


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_address_is_looked_up_confirmed_and_saved() -> None:
    requests: List[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return rohlik_address_response(request) or httpx.Response(404)

    assert set_delivery_location(_client(handler), "náměstí Míru 820/9, Praha") == 8791

    lookup, confirm, save = requests
    assert lookup.url.params["query"] == "náměstí Míru 820/9, Praha"
    assert confirm.headers["X-Custom-Sessionid"] == "s1"
    body = json.loads(save.content)
    assert (body["warehouseId"], body["addressId"], body["postalCode"]) == (8791, 7, "12000")


@pytest.mark.parametrize("answer", [httpx.Response(200, json={"suggestions": []}), httpx.Response(500), httpx.Response(200, text="x")])
def test_unusable_answers_raise(answer: httpx.Response) -> None:
    with pytest.raises(RohlikLocationError):
        set_delivery_location(_client(lambda request: answer), "nowhere")


@pytest.mark.parametrize(("answered_by", "accepted"), [(8791, True), (8801, False)])
def test_prices_from_another_warehouse_are_refused(
    shop: Shop, monkeypatch: pytest.MonkeyPatch, answered_by: int, accepted: bool
) -> None:
    product_id = shop.add("rohlik", "Máslo", "butter")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/prices"):
            price = {"productId": product_id, "price": {"amount": 50.0}, "pricePerUnit": {"amount": 200.0}, "sales": []}
            return httpx.Response(200, json=[price])
        if request.url.path.endswith("/stock"):
            stock = {"productId": product_id, "warehouseId": answered_by, "inStock": True, "sales": []}
            return httpx.Response(200, json=[stock])
        return rohlik_address_response(request) or httpx.Response(404)

    monkeypatch.setattr(store_prices, "make_client", lambda: _client(handler))
    if accepted:
        assert [p.product_id for p in shop.prices._fetch_rohlik()] == [product_id]
    else:
        with pytest.raises(IngestError, match="warehouse"):
            shop.prices._fetch_rohlik()


async def test_search_still_works_when_the_address_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    client = RohlikStoreClient()

    def fail(self: Any) -> httpx.Cookies:
        raise RohlikLocationError("down")

    monkeypatch.setattr(RohlikStoreClient, "_location_cookies", fail)
    client._http_client = httpx.AsyncClient(
        base_url=client.base_url,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"data": {"productList": []}})),
    )
    assert await client.search("cokoli") == []
    assert client._located_at is None
