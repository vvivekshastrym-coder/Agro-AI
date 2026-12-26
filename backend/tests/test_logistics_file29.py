"""File 29 settings: cancellation by stage, fare size rule, class without a fare, unpaid expiry, unconfirmed
payment, report types and the first-bookings discount. Amounts are test fixtures only."""
import datetime as dt
import uuid

import pytest

import test_logistics_core_phase1 as P
from app.database.connection import SessionLocal
from app.database.models import LgBooking, LgDispute, LgStaffTask, LgVehicleFare, User
from app.services import logistics_core as L

client, API, GOV = P.client, P.API, P.GOV
setup_module_state, drivers_offline, _gate = P.setup_module_state, P.drivers_offline, P._gate

OFF = {"farmer_payment_reminder_hours": 0, "pickup_free_wait_minutes": 0, "booking_fee_payment_timeout_minutes": 0, "farmer_payment_confirm_wait_hours": 0,
       "first_booking_discount_enabled": False, "first_booking_discount_end_date": "",
       "block_vehicle_without_fare": True}


@pytest.fixture(autouse=True)
def settings_back_to_off():
    yield
    with SessionLocal() as db:
        L.store_settings(db, {**OFF, "cancellation_rules": {"farmer_no_show": {"fee": "refund", "reliability_penalty": 0}}}, None)
        db.commit()


def _booking(bid):
    with SessionLocal() as db:
        return db.query(LgBooking).filter_by(id=bid).first()


def _tick():
    with SessionLocal() as db:
        L.advance_all(db)


def _age(bid, **fields):
    with SessionLocal() as db:
        db.query(LgBooking).filter_by(id=bid).update(fields)
        db.commit()


def test_new_settings_start_off():
    d = L.DEFAULT_SETTINGS
    assert d["first_booking_discount_enabled"] is False
    assert d["booking_fee_payment_timeout_minutes"] == 0 and d["farmer_payment_confirm_wait_hours"] == 0


@pytest.mark.parametrize("values", [
    {"booking_fee_payment_timeout_minutes": 5000}, {"farmer_payment_confirm_wait_hours": -1},
    {"first_booking_discount_count": 50}, {"first_booking_discount_end_date": "tomorrow"},
    {"first_booking_discount_applies_to": "booking_fee"}, {"block_vehicle_without_fare": "yes"},
    {"cancellation_rules": {"farmer_no_show": {"fee": "partial"}}},
])
def test_out_of_range_values_are_refused(values):
    r = client.post(f"{GOV}/changes", headers=P._super(),
                    json={"change_type": "lg_settings", "payload": values, "reason": "range check"})
    assert r.status_code == 422, r.text


def test_partial_refund_outcome():
    sa = P._super()
    P._gov(sa, "lg_settings", {"cancellation_rules": {"farmer_no_show": {"fee": "partial", "deduct_paise": 2000,
                                                                         "reliability_penalty": 0}}})
    _, driver_h, bid, _ = P._assigned(sa)
    assert client.post(f"{API}/driver/trips/{bid}/arrive", headers=driver_h).status_code == 200
    with SessionLocal() as db:
        b = db.query(LgBooking).filter_by(id=bid).first()
        L.cancel(db, b, "farmer_no_show", "staff", "staff", "Not at the field")
        db.commit()
    b = _booking(bid)
    assert b.fee_status == "refunded" and b.refund_due_paise == b.prebooking_fee_paise - 2000


def test_bigger_vehicle_cannot_be_cheaper():
    with SessionLocal() as db:
        db.query(LgVehicleFare).filter(LgVehicleFare.vehicle_type.in_(L.SIZE_ORDER)).delete(synchronize_session=False)
        db.commit()
    sa = P._super()
    P._gov(sa, "lg_fare", {"vehicle_type": "pickup", "base_fare_paise": 45000, "per_km_paise": 5000})
    r = client.post(f"{GOV}/changes", headers=sa, json={"change_type": "lg_fare", "reason": "too cheap",
                    "payload": {"vehicle_type": "mini_truck", "base_fare_paise": 45000, "per_km_paise": 4000}})
    assert r.status_code == 422 and "BIGGER_CHEAPER" in r.text
    r = client.post(f"{GOV}/changes", headers=sa, json={"change_type": "lg_fare", "reason": "smaller dearer",
                    "payload": {"vehicle_type": "auto_mini", "base_fare_paise": 90000, "per_km_paise": 5000}})
    assert r.status_code == 422
    P._gov(sa, "lg_fare", {"vehicle_type": "mini_truck", "base_fare_paise": 45000, "per_km_paise": 5000})
    with SessionLocal() as db:
        db.query(LgVehicleFare).filter(LgVehicleFare.vehicle_type.in_(L.SIZE_ORDER)).delete(synchronize_session=False)
        db.commit()


def test_class_without_a_fare_cannot_be_booked():
    farmer_h, _ = P._user()
    with SessionLocal() as db:
        db.query(LgVehicleFare).filter_by(vehicle_type=P.VT).update({"is_active": False})
        db.commit()
    try:
        r = client.post(f"{API}/bookings", headers=farmer_h, json=P._booking_body())
        assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "VEHICLE_FARE_NOT_SET"
    finally:
        with SessionLocal() as db:
            db.query(LgVehicleFare).filter_by(vehicle_type=P.VT).update({"is_active": True})
            db.commit()


def test_unpaid_booking_expires_only_when_a_time_is_set():
    farmer_h, _ = P._user()
    bid = client.post(f"{API}/bookings", headers=farmer_h, json=P._booking_body()).json()["id"]
    _age(bid, created_at=L.now() - dt.timedelta(minutes=30))
    _tick()
    assert _booking(bid).status == "awaiting_fee"
    P._gov(P._super(), "lg_settings", {"booking_fee_payment_timeout_minutes": 15})
    _tick()
    b = _booking(bid)
    assert b.status == "cancelled" and b.refund_due_paise == 0


def test_unconfirmed_payment_goes_to_staff_and_is_never_auto_confirmed():
    sa = P._super()
    _, _, bid, _ = P._assigned(sa)
    _age(bid, status="completed", completed_at=L.now() - dt.timedelta(hours=30))
    P._gov(sa, "lg_settings", {"farmer_payment_confirm_wait_hours": 24})
    _tick()
    with SessionLocal() as db:
        assert db.query(LgStaffTask).filter_by(booking_id=bid, kind="payment_unconfirmed").count() == 1
    assert _booking(bid).fare_confirmed_by_farmer_at is None


def test_paid_not_received_report_is_urgent():
    sa = P._super()
    farmer_h, _, bid, _ = P._assigned(sa)
    r = client.post(f"{API}/bookings/{bid}/disputes", headers=farmer_h,
                    json={"category": "marked_paid_unpaid", "description": "I did not pay the driver yet"})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        assert db.query(LgStaffTask).filter_by(booking_id=bid, kind="dispute").one().priority == "urgent"
        assert db.query(LgDispute).filter_by(booking_id=bid).one().category == "marked_paid_unpaid"


def test_no_show_needs_the_driver_to_have_waited():
    sa = P._super()
    P._gov(sa, "lg_settings", {"pickup_free_wait_minutes": 30,
                               "cancellation_rules": {"farmer_no_show": {"fee": "keep", "reliability_penalty": 0}}})
    _, driver_h, bid, _ = P._assigned(sa)
    assert client.post(f"{API}/driver/trips/{bid}/arrive", headers=driver_h).status_code == 200
    r = client.post(f"{P.ADM}/bookings/{bid}/cancel", headers=sa, json={"kind": "farmer_no_show", "reason": "Not there"})
    assert r.status_code == 409 and r.json()["detail"]["error"]["code"] == "STILL_WAITING"
    _age(bid, arrived_at=L.now() - dt.timedelta(minutes=31))
    r = client.post(f"{P.ADM}/bookings/{bid}/cancel", headers=sa, json={"kind": "farmer_no_show", "reason": "Not there"})
    assert r.status_code == 200, r.text
    assert _booking(bid).fee_status == "kept" and _booking(bid).refund_due_paise == 0


def test_payment_reminder_reaches_the_farmer_once():
    sa = P._super()
    _, _, bid, _ = P._assigned(sa)
    _age(bid, status="completed", completed_at=L.now() - dt.timedelta(hours=3), fare_received_paise=90000)
    P._gov(sa, "lg_settings", {"farmer_payment_reminder_hours": 2})
    _tick()
    _tick()
    with SessionLocal() as db:
        assert db.query(P.LgNotification).filter_by(booking_id=bid, template="confirm_payment").count() == 1


def test_staff_booking_gets_the_discount_only_with_a_checked_phone_and_the_limit_is_per_number():
    sa = P._super()
    P._gov(sa, "lg_settings", {"first_booking_discount_enabled": True, "first_booking_discount_count": 1})
    phone = f"+9170{uuid.uuid4().int % 10**8:08d}"
    c = client.post(f"{P.ADM}/contacts", headers=sa, json={
        "phone": phone, "name": "Phone Farmer", "village": "Testhalli", "district": P.DISTRICT, "state": P.STATE,
        "consent_method": "phone_call_verbal", "consent_text": "Farmer agreed on the call"})
    assert c.status_code == 201, c.text

    def book(**extra):
        r = client.post(f"{P.ADM}/bookings", headers=sa, json={**P._booking_body(**extra), "contact_id": c.json()["id"]})
        assert r.status_code == 201, r.text
        return _booking(r.json()["id"]).discount_paise

    try:
        assert book(goods="Unchecked") == 0
        assert book(goods="Checked", phone_confirmed="staff_called_back") == 20000
        assert book(goods="Second", phone_confirmed="staff_called_back") == 0
    finally:
        with SessionLocal() as db:
            L.store_settings(db, {"first_booking_discount_count": 3}, None)
            db.commit()


def _verified_farmer():
    h, uid = P._user()
    with SessionLocal() as db:
        db.query(User).filter_by(id=uid).update({"phone_verified_at": L.now()})
        db.commit()
    return h, uid


def _book(farmer_h, **over):
    r = client.post(f"{API}/bookings", headers=farmer_h, json=P._booking_body(**over))
    assert r.status_code == 201, r.text
    return r.json()


def test_discount_on_first_three_bookings_and_cancel_gives_it_back():
    P._gov(P._super(), "lg_settings", {"first_booking_discount_enabled": True})
    farmer_h, _ = _verified_farmer()
    got = [_book(farmer_h, goods=f"Load {i}") for i in range(4)]
    assert [_booking(b["id"]).discount_paise for b in got] == [20000, 20000, 20000, 0]
    r = client.post(f"{API}/bookings/{got[0]['id']}/cancel", headers=farmer_h, json={"reason": "Not needed"})
    assert r.status_code == 200, r.text
    assert _booking(_book(farmer_h, goods="Load again")["id"]).discount_paise == 20000


def test_discount_needs_a_verified_phone_and_respects_end_date():
    sa = P._super()
    P._gov(sa, "lg_settings", {"first_booking_discount_enabled": True})
    _, unverified = P._user()
    with SessionLocal() as db:
        db.query(User).filter_by(id=unverified).update({"phone_verified_at": None})
        db.commit()
        assert L.discount_promise(db, L.settings(db), unverified) == 0
    P._gov(sa, "lg_settings", {"first_booking_discount_end_date": "2020-01-01"})
    farmer_h, _ = _verified_farmer()
    assert _booking(_book(farmer_h)["id"]).discount_paise == 0


def test_driver_sees_the_discounted_fare_and_it_stops_at_the_minimum():
    sa = P._super()
    P._gov(sa, "lg_settings", {"first_booking_discount_enabled": True})
    farmer_h, _ = _verified_farmer()
    driver_h, _ = P._driver()
    P._confirmed_booking(farmer_h, sa)
    offer = P._offers(driver_h)[0]["booking"]
    with SessionLocal() as db:
        floor = db.query(LgVehicleFare).filter_by(vehicle_type=P.VT).one().minimum_fare_paise
    assert offer["discount_paise"] == min(20000, max(0, offer["quote_total_paise"] - floor))
    with SessionLocal() as db:
        b = LgBooking(vehicle_type=P.VT, discount_paise=20000)
        assert L.applied_discount(db, b, floor + 5000) == 5000 and L.applied_discount(db, b, floor) == 0
        assert L.farmer_pays(db, b, floor + 50000) == floor + 30000
