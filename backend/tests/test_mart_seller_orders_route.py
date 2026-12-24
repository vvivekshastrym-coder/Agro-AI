"""Road distance on the seller's order (Geocoding + Routes, faked: no network, no key)."""
from types import SimpleNamespace

import test_mart_phase2 as M
from test_mart_phase2 import admins, gateway, shop_open  # noqa: F401  (pytest fixtures)
from app.routers import mart_v1_orders as R


class Maps:
    def __init__(self):
        self.geocoded = []

    def geocode(self, address, pincode=None):
        self.geocoded.append(pincode)
        return SimpleNamespace(available=True, reason=None, lat=12.5, lng=76.9)

    def route(self, *ends):
        assert ends == (12.5, 76.9, 12.5, 76.9)
        return SimpleNamespace(available=True, reason=None, distance_km=12.3, duration_min=25.0)


def test_route_is_off_by_default_private_and_works_when_switched_on(admins, monkeypatch):
    seller, _, pid = M.shop(admins)
    buyer = M.customer()
    oid = M.buy(buyer, pid)["order"]["id"]
    url = f"/api/mart/v1/seller/orders/{oid}/route"
    fake = Maps()
    monkeypatch.setattr(R, "get_map_provider", lambda db=None: fake)
    monkeypatch.setattr(R, "get_routing_provider", lambda db=None: fake)

    monkeypatch.setattr(R.maps, "_address_search_on", lambda db: False)
    assert M.client.get(url, headers=seller).json()["available"] is False
    assert fake.geocoded == []                      # switch off: no paid call

    monkeypatch.setattr(R.maps, "_address_search_on", lambda db: True)
    assert M.client.get(url, headers=buyer).status_code in (403, 404)    # the buyer is not the seller
    other, _, _ = M.shop(admins)
    assert M.client.get(url, headers=other).status_code in (403, 404)    # nor is another seller
    assert fake.geocoded == []

    r = M.client.get(url, headers=seller)
    assert r.status_code == 200, r.text
    assert r.json() == {"available": True, "reason": None, "distance_km": 12.3, "duration_min": 25.0}
    assert fake.geocoded[1] == M.PIN_POD
