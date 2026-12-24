"""File 27 Phase 3 gate: a farmer without a smartphone books by phone and staff see the trip through."""
import uuid

import pytest

import test_logistics_core_phase1 as P
from test_logistics_core_phase1 import drivers_offline, setup_module_state  # noqa: F401  (same setup)

client, API, ADM = P.client, P.API, P.ADM


@pytest.fixture(autouse=True)
def _gate(logistics_app_gate_open):
    yield


def test_phone_booking_runs_to_completion_without_a_farmer_app():
    sa = P._super()
    staff, _ = P._worker(sa, "staff")
    driver, _ = P._driver()
    phone = f"+9198{uuid.uuid4().int % 10**8:08d}"
    contact = client.post(f"{ADM}/contacts", headers=staff, json={
        "phone": phone, "name": "Phone Farmer", "village": "Testhalli", "district": P.DISTRICT, "state": P.STATE,
        "consent_method": "phone_call_verbal", "consent_text": "Farmer agreed on the call to share details for transport."})
    assert contact.status_code == 201, contact.text
    b = client.post(f"{ADM}/bookings", headers=staff, json=dict(P._booking_body(), contact_id=contact.json()["id"]))
    assert b.status_code == 201, b.text
    bid = b.json()["id"]

    r = client.post(f"{ADM}/bookings/{bid}/fee-received", headers=staff,
                    json={"mode": "received_offline", "receipt_ref": "RCPT-PHONE-1"})
    assert r.status_code == 200, r.text
    offer = P._offers(driver)[0]
    assert client.post(f"{API}/driver/offers/{offer['offer_id']}/accept", headers=driver).status_code == 200

    # staff read each code to the farmer on a call; the driver never receives it
    pins = {}
    for kind in ("pickup", "drop"):
        got = client.post(f"{ADM}/bookings/{bid}/reveal-pin", headers=staff,
                          json={"kind": kind, "reason": "Farmer has no smartphone, reading code on a call"})
        assert got.status_code == 200, got.text
        pins[kind] = got.json()["pin"]
    trip = f"{API}/driver/trips/{bid}"
    assert pins["pickup"] not in client.get(trip, headers=driver).text

    assert client.post(f"{trip}/arrive", headers=driver).status_code == 200
    assert client.post(f"{trip}/pickup-pin", headers=driver, json={"pin": pins["pickup"]}).status_code == 200
    assert client.post(f"{trip}/propose-rate", headers=driver, json={"amount_paise": 150000}).status_code == 200
    ok = client.post(f"{ADM}/bookings/{bid}/confirm-rate", headers=staff,
                     json={})   # exactly what the admin panel sends
    assert ok.status_code == 200, ok.text
    P._photo(driver, bid, "load")
    assert client.post(f"{trip}/start", headers=driver).json()["status"] == "in_transit"
    assert client.post(f"{trip}/drop-pin", headers=driver, json={"pin": pins["drop"]}).status_code == 200
    P._photo(driver, bid, "delivery")
    assert client.post(f"{trip}/deliver", headers=driver).json()["status"] == "delivered"
    done = client.post(f"{trip}/fare-received", headers=driver, json={"amount_paise": 150000, "method": "cash"})
    assert done.status_code == 200 and done.json()["status"] == "completed", done.text
    paid = client.post(f"{ADM}/bookings/{bid}/confirm-fare", headers=staff,
                       json={"reason": "Farmer confirmed the payment on the phone"})
    assert paid.status_code == 200, paid.text
