"""File 14: booking confirmation fee by distance slabs, village override, locked quote, staff review above the cap,
closed areas, and the append-only fee ledger with Super Admin approved refunds."""
import datetime as dt
import uuid

import pytest

from app.database.connection import SessionLocal
from app.database.models import AdminAuditLog, LgBooking, LgFeeLedger, LgFeeSlab, LgVillageFee, PendingChange
from app.services import logistics_core as L
from app.services import logistics_fees as F

import test_logistics_core_phase1 as P
from test_logistics_core_phase1 import setup_module_state, drivers_offline  # noqa: F401  (module setup)

client, API, ADM, GOV, STATE, DISTRICT = P.client, P.API, P.ADM, P.GOV, P.STATE, P.DISTRICT

START = [{"from_km": 0, "to_km": 10, "fee_rupees": 70}, {"from_km": 11, "to_km": 20, "fee_rupees": 100},
         {"from_km": 21, "to_km": 30, "fee_rupees": 130}, {"from_km": 31, "to_km": 40, "fee_rupees": 160, "step_rupees": 30}]


@pytest.fixture(autouse=True)
def _gate(logistics_app_gate_open):
    yield


@pytest.fixture()
def starting_table():
    """Publish the owner's starting table as the newest version for one test, then switch it off again."""
    sa = P._super()
    P._gov(sa, "lg_fee_slabs", {"rows": START})
    with SessionLocal() as db:
        top = max(r.version for r in db.query(LgFeeSlab).all())
    yield top
    with SessionLocal() as db:
        db.query(LgFeeSlab).filter(LgFeeSlab.version == top).delete()
        db.commit()


def _fee(km, village="Testhalli", **cfg):
    with SessionLocal() as db:
        return F.compute_booking_fee(db, {**L.settings(db), **cfg}, STATE, DISTRICT, village, km)


# ───────────────────────────── slabs ─────────────────────────────

def test_slab_boundaries_round_up_first(starting_table):
    kms = [1, 10, 10.1, 11, 20, 21, 30, 31, 40, 41, 50, 51]
    want = [70, 70, 100, 100, 100, 130, 130, 160, 160, 190, 190, 220]
    got = [_fee(km, fee_cap_km=500)["fee_paise"] // 100 for km in kms]
    assert got == want, list(zip(kms, got))


def test_fee_never_contains_tolls_and_gst_is_hidden_unless_enabled(starting_table):
    info = _fee(15)
    assert info["fee_paise"] == 10000 and info["gst_paise"] == 0 and "toll" not in str(info).lower()
    on = _fee(15, gst_enabled=True, gst_percent=5)
    assert on["base_fee_paise"] == 10000 and on["gst_paise"] == 500 and on["fee_paise"] == 10500


def test_village_override_beats_the_slab_and_off_falls_back(starting_table):
    sa = P._super()
    P._gov(sa, "lg_village_fees", {"rows": [{"state": STATE, "district": DISTRICT, "village": "Overridehalli",
                                              "taluk": "Mandya", "fee_paise": 25000}]})
    assert _fee(15, village="Overridehalli")["fee_paise"] == 25000 and _fee(15, village="Overridehalli")["rule_type"] == "village"
    P._gov(sa, "lg_village_fees", {"rows": [{"state": STATE, "district": DISTRICT, "village": "Overridehalli",
                                              "fee_paise": 25000, "active": False}]})
    with SessionLocal() as db:
        db.query(LgVillageFee).filter_by(village="Overridehalli").update({"active": False})
        db.commit()
    assert F.listed_village is not None
    with SessionLocal() as db:
        assert F.listed_village(db, STATE, DISTRICT, "Overridehalli") is None     # switched off: no longer on the list
        db.query(LgVillageFee).filter_by(village="Overridehalli").update({"active": True, "fee_paise": None})
        db.commit()
    assert _fee(15, village="Overridehalli")["rule_type"] == "slab" and _fee(15, village="Overridehalli")["fee_paise"] == 10000
    with SessionLocal() as db:
        db.query(LgVillageFee).filter_by(village="Overridehalli").delete()
        db.commit()


@pytest.mark.parametrize("rows,why", [
    ([{"from_km": 0, "to_km": 10, "fee_rupees": 70}, {"from_km": 10, "to_km": 20, "fee_rupees": 100, "step_rupees": 30}], "overlap"),
    ([{"from_km": 0, "to_km": 10, "fee_rupees": 70}, {"from_km": 12, "to_km": 20, "fee_rupees": 100, "step_rupees": 30}], "gap"),
    ([{"from_km": 0, "to_km": 10, "fee_rupees": 0}], "zero fee"),
    ([{"from_km": 0, "to_km": 10, "fee_rupees": -70}], "negative fee"),
    ([{"from_km": 0, "to_km": 10, "fee_rupees": 70}], "last slab neither open nor stepped"),
    ([{"from_km": 1, "to_km": None, "fee_rupees": 70}], "does not start at 0"),
    ([{"from_km": 0, "to_km": 10, "fee_rupees": 70.5}], "fraction"),
])
def test_bad_slab_tables_are_refused(rows, why):
    sa = P._super()
    r = client.post(f"{GOV}/changes", headers=sa, json={"change_type": "lg_fee_slabs", "payload": {"rows": rows},
                                                        "reason": f"validation: {why}"})
    assert r.status_code == 422, (why, r.text)


def test_unknown_district_is_refused_for_a_village():
    sa = P._super()
    r = client.post(f"{GOV}/changes", headers=sa, json={"change_type": "lg_village_fees", "reason": "unknown district",
                    "payload": {"rows": [{"state": STATE, "district": "Nowhereistan", "village": "X"}]}})
    assert r.status_code == 422 and "UNKNOWN_DISTRICT" in r.text


def test_admin_requests_super_admin_publishes_and_it_is_audited():
    sa = P._super()
    admin_h, _ = P._worker(sa, "admin")
    r = client.post(f"{GOV}/changes", headers=admin_h, json={"change_type": "lg_fee_slabs", "payload": {"rows": START},
                                                             "reason": "Starting fee table"})
    assert r.status_code == 201 and r.json()["status"] == "pending"
    cid = r.json()["id"]
    with SessionLocal() as db:
        before = db.query(LgFeeSlab).count()
    assert client.post(f"{GOV}/changes/{cid}/approve", headers=admin_h, json={}).status_code in (401, 403, 404)   # no self-approval
    with SessionLocal() as db:
        assert db.query(LgFeeSlab).count() == before
    ok = client.post(f"{GOV}/changes/{cid}/approve", headers=sa, json={})
    assert ok.status_code == 200 and ok.json()["status"] == "applied"
    with SessionLocal() as db:
        top = max(x.version for x in db.query(LgFeeSlab).all())
        assert db.query(LgFeeSlab).filter_by(version=top).count() == 4
        assert db.query(AdminAuditLog).filter(AdminAuditLog.target_id == cid).count() >= 1
        db.query(LgFeeSlab).filter(LgFeeSlab.version == top).delete()
        db.commit()


# ───────────────────────────── booking rules ─────────────────────────────

def test_distance_village_and_slab_table_gates(starting_table):
    farmer_h, _ = P._user()
    r = client.post(f"{API}/bookings", headers=farmer_h, json=P._booking_body(distance_km=None))
    assert r.json()["detail"]["error"]["code"] == "DISTANCE_REQUIRED"
    r = client.post(f"{API}/bookings", headers=farmer_h, json=P._booking_body(pickup_village="Notonthelist"))
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "VILLAGE_NOT_OPEN"
    r = client.post(f"{API}/bookings", headers=farmer_h, json=P._booking_body(pickup_district="Closedistrict"))
    assert r.json()["detail"]["error"]["code"] == "DISTRICT_NOT_OPEN"


def test_booking_is_closed_with_no_approved_slab_table():
    farmer_h, _ = P._user()
    with SessionLocal() as db:
        live = [r.id for r in db.query(LgFeeSlab).filter(LgFeeSlab.active.is_(True)).all()]   # every published version
        db.query(LgFeeSlab).filter(LgFeeSlab.id.in_(live)).update({"active": False}, synchronize_session=False)
        db.commit()
    try:
        assert client.get(f"{API}/config").json()["booking_enabled"] is False
        r = client.post(f"{API}/bookings", headers=farmer_h, json=P._booking_body())
        assert r.status_code == 503 and r.json()["detail"]["error"]["code"] == "BOOKING_NOT_OPEN"
        assert client.post(f"{API}/quote", headers=farmer_h, json={k: v for k, v in P._booking_body().items()
                                                                     if k in ("pickup_state", "pickup_district", "pickup_village", "vehicle_type", "weight_kg", "distance_km")}).status_code == 503
    finally:
        with SessionLocal() as db:
            db.query(LgFeeSlab).filter(LgFeeSlab.id.in_(live)).update({"active": True}, synchronize_session=False)
            db.commit()


def test_trip_over_the_cap_goes_to_staff_review_and_is_not_dispatched(starting_table):
    sa = P._super()
    farmer_h, _ = P._user()
    r = client.post(f"{API}/bookings", headers=farmer_h, json=P._booking_body(distance_km=60))
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["status"] == "staff_review" and b["prebooking_fee_paise"] == 0
    q = client.post(f"{API}/quote", headers=farmer_h, json={"pickup_state": STATE, "pickup_district": DISTRICT,
                    "pickup_village": "Testhalli", "vehicle_type": P.VT, "weight_kg": 800, "distance_km": 60}).json()
    assert q["needs_staff_review"] is True and q["booking_fee_paise"] is None
    tasks = client.get(f"{ADM}/tasks?kind=fee_review", headers=sa).json()["tasks"]
    assert any(t["booking_id"] == b["id"] for t in tasks)
    # the fee cannot be recorded as received while it is under review
    assert client.post(f"{ADM}/bookings/{b['id']}/fee-received", headers=sa,
                       json={"mode": "received_offline", "receipt_ref": "UPI-0001"}).status_code == 409
    mid, _ = P._worker(sa, "admin")
    assert client.post(f"{ADM}/bookings/{b['id']}/review-fee", headers=mid,
                       json={"fee_rupees": 1, "note": "not allowed"}).status_code == 403
    done = client.post(f"{ADM}/bookings/{b['id']}/review-fee", headers=sa, json={"fee_rupees": 250, "note": "Long trip, agreed by phone"})
    assert done.status_code == 200 and done.json()["status"] == "awaiting_fee" and done.json()["prebooking_fee_paise"] == 25000


def test_existing_booking_keeps_its_locked_fee_when_the_table_changes(starting_table):
    sa = P._super()
    farmer_h, _ = P._user()
    b = client.post(f"{API}/bookings", headers=farmer_h, json=P._booking_body(distance_km=15)).json()
    assert b["prebooking_fee_paise"] == 10000
    P._gov(sa, "lg_fee_slabs", {"rows": [{"from_km": 0, "to_km": None, "fee_rupees": 999}]})
    try:
        with SessionLocal() as db:
            row = db.query(LgBooking).filter_by(id=b["id"]).first()
            assert row.prebooking_fee_paise == 10000 and row.fee_rule_type == "slab" and row.fee_rule_id
            assert row.fee_distance_km == 15 and row.distance_source == "typed"
        assert _fee(15)["fee_paise"] == 99900
    finally:
        with SessionLocal() as db:
            db.query(LgFeeSlab).filter(LgFeeSlab.version == max(r.version for r in db.query(LgFeeSlab).all())).delete()
            db.commit()


def test_staff_correction_recomputes_the_fee_only_before_it_is_received(starting_table):
    sa = P._super()
    farmer_h, _ = P._user()
    b = client.post(f"{API}/bookings", headers=farmer_h, json=P._booking_body(distance_km=8)).json()
    assert b["prebooking_fee_paise"] == 7000
    fixed = client.post(f"{ADM}/bookings/{b['id']}/distance", headers=sa, json={"distance_km": 25}).json()
    assert fixed["prebooking_fee_paise"] == 13000
    with SessionLocal() as db:
        assert db.query(LgBooking).filter_by(id=b["id"]).first().distance_source == "staff"
    client.post(f"{ADM}/bookings/{b['id']}/fee-received", headers=sa, json={"mode": "received_offline", "receipt_ref": "UPI-0002"})
    after = client.post(f"{ADM}/bookings/{b['id']}/distance", headers=sa, json={"distance_km": 5}).json()
    assert after["prebooking_fee_paise"] == 13000          # the fee is locked once received


def test_config_offers_only_open_villages(starting_table):
    names = [v["village"] for v in client.get(f"{API}/config").json()["open_villages"]]
    assert "Testhalli" in names and "*" not in names and "Notonthelist" not in names


def test_any_village_setting_opens_the_district_but_keeps_switched_off_villages_closed(starting_table):
    sa = P._super()
    farmer_h, _ = P._user()
    body = P._booking_body(pickup_village="Unlistedhalli")
    assert client.post(f"{API}/bookings", headers=farmer_h, json=body).status_code == 422
    P._gov(sa, "lg_settings", {"any_village_in_open_district": True})
    try:
        assert client.get(f"{API}/config").json()["any_village"] is True
        r = client.post(f"{API}/bookings", headers=farmer_h, json=body)
        assert r.status_code == 201 and r.json()["prebooking_fee_paise"] == 7000, r.text
        r = client.post(f"{API}/bookings", headers=farmer_h, json=P._booking_body(pickup_district="Closedistrict"))
        assert r.json()["detail"]["error"]["code"] == "DISTRICT_NOT_OPEN"      # other districts stay closed
        with SessionLocal() as db:
            db.add(LgVillageFee(state=STATE, district=DISTRICT, village="Shuthalli", active=False))
            db.commit()
        r = client.post(f"{API}/bookings", headers=farmer_h, json=P._booking_body(pickup_village="Shuthalli"))
        assert r.json()["detail"]["error"]["code"] == "VILLAGE_NOT_OPEN"
    finally:
        with SessionLocal() as db:
            db.query(LgVillageFee).filter_by(village="Shuthalli").delete()
            db.commit()
        P._gov(sa, "lg_settings", {"any_village_in_open_district": False})


# ───────────────────────────── receipt, dispatch, refunds ─────────────────────────────

def _ledger(bid):
    with SessionLocal() as db:
        return [(e.kind, e.amount_paise, e.approved_by is not None) for e in
                db.query(LgFeeLedger).filter_by(booking_id=bid).order_by(LgFeeLedger.created_at).all()]


def test_no_dispatch_before_receipt_and_receipt_needs_a_reference(starting_table):
    sa = P._super()
    farmer_h, _ = P._user()
    b = client.post(f"{API}/bookings", headers=farmer_h, json=P._booking_body(distance_km=8)).json()
    assert b["status"] == "awaiting_fee"
    assert client.post(f"{ADM}/bookings/{b['id']}/fee-received", headers=sa, json={"mode": "received_offline"}).status_code == 422
    assert _ledger(b["id"]) == []
    ok = client.post(f"{ADM}/bookings/{b['id']}/fee-received", headers=sa, json={"mode": "received_offline", "receipt_ref": "UPI-0003"})
    assert ok.status_code == 200 and ok.json()["status"] in ("searching", "no_driver")
    assert _ledger(b["id"]) == [("receipt", 7000, False)]


def test_ledger_is_append_only(starting_table):
    sa = P._super()
    farmer_h, _ = P._user()
    bid = P._confirmed_booking(farmer_h, sa)
    with SessionLocal() as db:
        e = db.query(LgFeeLedger).filter_by(booking_id=bid).first()
        e.amount_paise = 1
        with pytest.raises(Exception):
            db.commit()
        db.rollback()
        e = db.query(LgFeeLedger).filter_by(booking_id=bid).first()
        db.delete(e)
        with pytest.raises(Exception):
            db.commit()
        db.rollback()
    assert len(_ledger(bid)) == 1


def _cancel(h, bid):
    r = client.post(f"{API}/bookings/{bid}/cancel", headers=h, json={"reason": "Plans changed"})
    assert r.status_code == 200, r.text
    return r.json()


def _approve_refund(sa, bid, ref="UPI-REFUND-1"):
    return client.post(f"{ADM}/bookings/{bid}/refund-recorded", headers=sa, json={"reference": ref})


def test_refund_before_a_driver_accepts_is_full_and_only_the_super_admin_books_it(starting_table):
    sa = P._super()
    admin_h, _ = P._worker(sa, "admin")
    farmer_h, _ = P._user()
    bid = P._confirmed_booking(farmer_h, sa)
    assert _cancel(farmer_h, bid)["fee_status"] == "refunded"
    with SessionLocal() as db:
        assert db.query(LgBooking).filter_by(id=bid).first().refund_due_paise == 7000
    assert _approve_refund(admin_h, bid).status_code in (401, 403, 404)
    assert _ledger(bid) == [("receipt", 7000, False)]
    assert _approve_refund(sa, bid).status_code == 200
    assert _ledger(bid) == [("receipt", 7000, False), ("refund", -7000, True)]
    assert _approve_refund(sa, bid).status_code == 409                       # not twice


def test_refund_when_no_driver_accepts_is_full(starting_table):
    sa = P._super()
    farmer_h, _ = P._user()
    bid = P._confirmed_booking(farmer_h, sa)
    with SessionLocal() as db:
        db.query(LgBooking).filter_by(id=bid).update({"status": "no_driver"})
        db.commit()
    assert _cancel(farmer_h, bid)["fee_status"] == "refunded"
    assert _approve_refund(sa, bid).status_code == 200
    assert _ledger(bid)[-1] == ("refund", -7000, True)


def test_farmer_cancel_after_acceptance_full_until_the_driver_arrives_then_minus_the_charge(starting_table):
    sa = P._super()
    P._gov(sa, "lg_settings", {"cancellation_charge_paise": 1500})
    try:
        farmer_h, driver_h, bid, _ = P._assigned(sa)
        assert _cancel(farmer_h, bid)["fee_status"] == "refunded"                        # accepted, not arrived: full
        assert _approve_refund(sa, bid).status_code == 200 and _ledger(bid)[-1] == ("refund", -7000, True)
        farmer_h, driver_h, bid, _ = P._assigned(sa)
        assert client.post(f"{API}/driver/trips/{bid}/arrive", headers=driver_h).status_code == 200
        _cancel(farmer_h, bid)
        assert _approve_refund(sa, bid).status_code == 200 and _ledger(bid)[-1] == ("refund", -5500, True)   # 7000 - 1500
    finally:
        P._gov(sa, "lg_settings", {"cancellation_charge_paise": 0})


def test_driver_cancel_returns_the_booking_to_dispatch_and_refunds_nothing(starting_table):
    sa = P._super()
    farmer_h, driver_h, bid, _ = P._assigned(sa)
    r = client.post(f"{API}/driver/trips/{bid}/cancel", headers=driver_h, json={"reason": "Vehicle broke down"})
    assert r.status_code == 200
    with SessionLocal() as db:
        b = db.query(LgBooking).filter_by(id=bid).first()
        assert b.status in ("searching", "no_driver") and b.fee_status == "received_offline" and b.refund_due_paise == 0
    assert _ledger(bid) == [("receipt", 7000, False)]


def test_after_pickup_the_farmer_cannot_cancel_and_nothing_is_refunded(starting_table):
    sa = P._super()
    farmer_h, driver_h, bid, _ = P._assigned(sa)
    with SessionLocal() as db:
        db.query(LgBooking).filter_by(id=bid).update({"status": "in_transit"})
        db.commit()
    r = client.post(f"{API}/bookings/{bid}/cancel", headers=farmer_h, json={"reason": "Changed my mind"})
    assert r.status_code == 409
    assert _ledger(bid) == [("receipt", 7000, False)]


def test_whole_state_setting_opens_every_karnataka_district_only(starting_table):
    sa = P._super()
    farmer_h, _ = P._user()
    with SessionLocal() as db:
        before = L.settings(db)
    P._gov(sa, "lg_settings", {"pilot_districts": [{"state": STATE, "district": "*"}], "any_village_in_open_district": True})
    try:
        r = client.post(f"{API}/bookings", headers=farmer_h,
                        json=P._booking_body(pickup_district="Kolar", pickup_village="Anyplace"))
        assert r.status_code == 201, r.text
        r = client.post(f"{API}/bookings", headers=farmer_h, json=P._booking_body(pickup_state="Kerala", pickup_district="Wayanad"))
        assert r.json()["detail"]["error"]["code"] == "DISTRICT_NOT_OPEN"
    finally:
        P._gov(sa, "lg_settings", {k: before[k] for k in ("pilot_districts", "any_village_in_open_district")})
