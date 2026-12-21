"""Synced logistics screens: one trip stage, quote before booking, completion after the farmer agrees,
and Super Admin approval for vehicle types."""
from concurrent.futures import ThreadPoolExecutor

from app.database.connection import SessionLocal
from app.database.models import DriverVehicleType, LgBooking, LgDriverStanding
from app.services import logistics_core as L

import test_logistics_core_phase1 as P
from test_logistics_core_phase1 import setup_module_state, drivers_offline  # noqa: F401  (module setup)

client, API, ADM = P.client, P.API, P.ADM


import pytest as _pt


@_pt.fixture(autouse=True)
def _gate(logistics_app_gate_open):
    yield


def quote_body(**over):
    return {**{k: P._booking_body()[k] for k in ("pickup_state", "pickup_district", "pickup_village", "vehicle_type", "weight_kg")}, **over}


def test_quote_shows_fee_and_fare_and_saves_nothing():
    farmer, _ = P._user()
    with SessionLocal() as db:
        before = db.query(LgBooking).count()
    r = client.post(f"{API}/quote", headers=farmer, json=quote_body(distance_km=20))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["booking_fee_paise"] == 5000 and body["quote"]["approximate"] is True
    assert "internal_platform_fee_paise" not in str(body)
    no_km = client.post(f"{API}/quote", headers=farmer, json=quote_body())   # distance is required now
    assert no_km.status_code == 422 and no_km.json()["detail"]["error"]["code"] == "DISTANCE_REQUIRED"
    with SessionLocal() as db:
        assert db.query(LgBooking).count() == before


def test_stage_follows_the_trip_and_completes_only_after_the_farmer_agrees():
    sa = P._super()
    farmer, driver, bid, _ = P._assigned(sa)
    stage = lambda: client.get(f"{API}/bookings/{bid}", headers=farmer).json()["stage"]
    pickup, drop = P._pins(farmer, bid)
    post = lambda path, **body: client.post(f"{API}/driver/trips/{bid}/{path}", headers=driver, json=body)
    assert stage() == "driver_assigned"
    assert post("arrive").status_code == 200 and stage() == "driver_arrived"
    assert post("pickup-pin", pin=pickup).status_code == 200 and stage() == "pickup_verified"
    assert post("propose-rate", amount_paise=70000).status_code == 200
    assert client.post(f"{API}/bookings/{bid}/confirm-rate", headers=farmer).status_code == 200 and stage() == "rate_locked"
    P._photo(driver, bid, "load")
    assert stage() == "loaded"
    assert post("start").status_code == 200 and stage() == "in_transit"
    assert post("drop-pin", pin=drop).status_code == 200 and stage() == "arrived_drop"
    P._photo(driver, bid, "delivery")
    assert post("deliver").status_code == 200 and stage() == "delivered"
    assert post("fare-received", amount_paise=70000, method="cash").status_code == 200
    assert stage() == "fare_received"
    assert client.post(f"{API}/bookings/{bid}/confirm-fare", headers=farmer).status_code == 200
    assert stage() == "completed"


def test_contacts_reach_the_driver_only_after_acceptance():
    sa = P._super()
    farmer, _ = P._user()
    driver, _ = P._driver()
    bid = P._confirmed_booking(farmer, sa, drop_contact="Market agent", payment_method="upi")
    offer = P._offers(driver)[0]
    assert "Market agent" not in str(offer)
    r = client.post(f"{API}/driver/offers/{offer['offer_id']}/accept", headers=driver)
    assert r.status_code == 200, r.text
    trip = client.get(f"{API}/driver/trips/{bid}", headers=driver).json()
    assert trip["drop_contact"] == "Market agent" and trip["payment_method"] == "upi"
    assert "drop_pin" not in trip and "pickup_pin" not in trip


def test_new_driver_standing_survives_simultaneous_requests():
    _, pid = P._driver()
    with SessionLocal() as db:
        db.query(LgDriverStanding).filter_by(driver_profile_id=pid).delete()
        db.commit()

    def go(_):
        with SessionLocal() as db:
            L.standing(db, pid)
            db.commit()

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(go, range(8)))
    with SessionLocal() as db:
        assert db.query(LgDriverStanding).filter_by(driver_profile_id=pid).count() == 1


def test_admin_cannot_publish_a_vehicle_type():
    sa = P._super()
    admin, _ = P._worker(sa, "admin")
    body = {"key": "lgsync_cart", "label": "Test cart", "requires_fitness": False, "requires_permit": False}
    r = client.put("/api/admin/drivers/vehicle-types", headers=admin, json=body)
    assert r.status_code == 202 and r.json()["pending_approval"] is True, r.text
    exists = lambda: SessionLocal().query(DriverVehicleType).filter_by(key="lgsync_cart").first()
    assert exists() is None
    change = r.json()["change_id"]
    assert client.post(f"{P.GOV}/changes/{change}/approve", headers=admin, json={"reason": "mine"}).status_code == 403
    assert client.post(f"{P.GOV}/changes/{change}/approve", headers=sa, json={"reason": "checked"}).status_code == 200
    assert exists() is not None
    client.put("/api/admin/drivers/vehicle-types", headers=sa, json={**body, "is_active": False})


def test_driver_trip_list_carries_goods_stage_and_payment():
    sa = P._super()
    farmer, driver, bid, _ = P._assigned(sa)
    row = next(t for t in client.get(f"{API}/driver/trips", headers=driver).json()["trips"] if t["id"] == bid)
    assert row["stage"] == "driver_assigned" and row["goods"] and row["weight_kg"] > 0 and row["fare_method"] is None
    other, _ = P._driver()
    assert client.get(f"{API}/driver/trips", headers=other).json()["trips"] == []
