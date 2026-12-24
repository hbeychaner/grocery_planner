"""Tells Rohlík where to deliver.

Rohlík's products, prices and stock depend on the warehouse that serves the delivery address.
Without an address it guesses from the caller's location, so a server abroad and a computer in
Prague can get different answers.
"""

import httpx

ROHLIK_URL = "https://www.rohlik.cz"


class RohlikLocationError(RuntimeError):
    """The delivery address could not be set."""


def set_delivery_location(client: httpx.Client, address: str) -> int:
    """Attach ``address`` to the client's anonymous Rohlík session and return the warehouse that serves it."""
    try:
        found = client.get(f"{ROHLIK_URL}/api/v3/address/autocomplete", params={"query": address})
        found.raise_for_status()
        lookup = found.json()
        if not lookup["suggestions"]:
            raise RohlikLocationError(f"Rohlík does not know the address '{address}'")
        suggestion = lookup["suggestions"][0]

        confirmed = client.post(
            f"{ROHLIK_URL}/api/v4/address/autocomplete/confirm",
            json=suggestion,
            headers={"X-Custom-Sessionid": lookup["sessionId"], "X-Origin": "WEB"},
        )
        confirmed.raise_for_status()
        place = confirmed.json()
        warehouse = place.get("warehouseId")
        if not place.get("isValid") or not warehouse:
            raise RohlikLocationError(f"Rohlík does not deliver to '{address}'")

        saved = client.post(
            f"{ROHLIK_URL}/services/frontend-service/delivery-address/set-and-delete",
            json={
                "fullAddress": place["displayAddress"],
                "warehouseId": warehouse,
                "streetWithNumber": place["displayAddress"].split(",")[0],
                "city": suggestion["city"],
                "postalCode": (suggestion.get("postalNumber") or "").replace(" ", ""),
                "isGeocodeResult": True,
                "addressId": place["id"],
                "flatDetails": {"floor": "", "door": ""},
            },
        )
        saved.raise_for_status()
        return int(warehouse)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise RohlikLocationError(f"Rohlík delivery address could not be set: {exc!r}") from exc
