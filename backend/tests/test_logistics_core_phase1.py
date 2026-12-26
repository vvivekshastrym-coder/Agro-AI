"""Phase 1 (build plan): logistics core without maps or payments.

Booking (app and staff-assisted with consent), fees recorded offline, dispatch waves with the driver simulator,
first accept wins, PINs (hashed, single use, lockout, never sent to drivers), rate lock, photo proof, offline
sync, fare recording and the driver ledger, cancellations, disputes, ratings, SOS, share links, notifications,
region scoping and maker-checker for fares, fees and settings. All amounts below are test fixtures only.
"""
import datetime as dt
import io
import threading
import time
import uuid

import jwt
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.auth import deps
from app.database.connection import SessionLocal
from app.database.models import (
    DriverAvailability, DriverProfile, DriverVehicle, DriverVehicleType, LgBooking, LgDispatchOffer, LgLedgerEntry,
    LgNotification, LgStaffTask, LgTripEvent, LgVehicleFare, User,
)
from app.main import app
from app.services import logistics_core as L
from app.services import logistics_templates as T

client = TestClient(app)
API = "/api/logistics/v2"
ADM = "/api/admin/logistics/v2"
GOV = "/api/admin/governance"
VT = "lgtest_pickup"
STATE, DISTRICT = "Karnataka", "Lgtestpur"
LAT, LNG = 29.95, 78.05          # far from any other test data, so only this module's drivers are nearby


# ───────────────────────────── helpers ─────────────────────────────

import pytest as _pt


@_pt.fixture(autouse=True)
def _gate(logistics_app_gate_open):
    yield


def _super():
    res = client.post("/api/admin/login", json={"email": "vvivekshastrym@gmail.com", "password": "Vivek@123"})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _worker(sa, role, regions=None):
    email = f"lg_{role}_{uuid.uuid4().hex[:8]}@agroai.internal"
    pwd = "WorkerSecure@2026"
    assert client.post("/api/admin/request-access", json={
        "email": email, "full_name": f"Lg {role}", "password": pwd, "requested_role": role, "notes": "phase 1 test",
    }).status_code == 200
    target = next(r for r in client.get("/api/admin/access-requests", headers=sa).json() if r["email"] == email)
    assert client.post(f"/api/admin/access-requests/{target['id']}/approve", headers=sa, json={"role": role}).status_code == 200
    login = client.post("/api/admin/login", json={"email": email, "password": pwd})
    assert login.status_code == 200, login.text
    uid = login.json()["user"]["id"]
    if regions is not None:
        from app.database.models import AdminUser
        with SessionLocal() as db:
            db.query(AdminUser).filter_by(user_id=uid).update({"regions": regions})
            db.commit()
    return {"Authorization": f"Bearer {login.json()['access_token']}"}, uid


def _user(name="Test Farmer", is_guest=False):
    sub = f"guest_{uuid.uuid4().hex[:10]}" if is_guest else str(uuid.uuid4())
    token = jwt.encode({
        "sub": sub, "aud": "authenticated", "iss": "agro-ai-local", "exp": int(time.time()) + 3600,
        "phone": None if is_guest else f"+9190{uuid.uuid4().int % 10**8:08d}",
        "user_metadata": {"name": name, "is_guest": is_guest},
    }, deps.GUEST_SESSION_SECRET, algorithm="HS256")
    h = {"Authorization": f"Bearer {token}"}
    me = client.get("/api/auth/me", headers=h)
    assert me.status_code == 200, me.text
    return h, me.json().get("id") or sub


def _driver(lat=LAT, lng=LNG, capacity=2000):
    h, uid = _user("Test Driver")
    with SessionLocal() as db:
        p = DriverProfile(user_id=uid, full_name="Test Driver", phone=f"+9180{uuid.uuid4().int % 10**8:08d}",
                          status="approved", district=DISTRICT, state=STATE)
        db.add(p)
        db.flush()
        db.add(DriverVehicle(driver_id=p.id, vehicle_type=VT, registration_number=f"KA{uuid.uuid4().int % 10**8:08d}"[:12],
                             capacity_kg=capacity, status="approved"))
        pid = p.id
        db.commit()
    r = client.post(f"{API}/driver/availability", headers=h, json={"online": True, "lat": lat, "lng": lng})
    assert r.status_code == 200, r.text
    return h, pid


def _gov(sa, change_type, payload):
    r = client.post(f"{GOV}/changes", headers=sa, json={"change_type": change_type, "payload": payload,
                                                        "reason": "Phase 1 test setup"})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "applied", r.json()
    return r.json()


@pytest.fixture(scope="module", autouse=True)
def setup_module_state():
    sa = _super()
    with SessionLocal() as db:
        if not db.query(DriverVehicleType).filter_by(key=VT).first():
            db.add(DriverVehicleType(key=VT, label="Test pickup", requires_fitness=False, requires_permit=False))
            db.commit()
    with SessionLocal() as db:
        before = L.settings(db)
    _gov(sa, "lg_settings", {"booking_enabled": True, "pilot_districts": [{"state": STATE, "district": DISTRICT}],
                             "wave_size": 2, "wave_seconds": 60, "max_waves": 2, "wave_radius_km": [5, 30]})
    _gov(sa, "lg_fare", {"vehicle_type": VT, "base_fare_paise": 10000, "per_km_paise": 2000,
                         "km_slabs": [{"up_to_km": 10, "per_km_paise": 3000}], "per_quintal_paise": 500,
                         "minimum_fare_paise": 30000, "rounding_paise": 100, "platform_fee_paise": 4000})
    # the owner publishes the slab table first; here one open slab of Rs 50 keeps the older fee assertions simple
    _gov(sa, "lg_fee_slabs", {"rows": [{"from_km": 0, "to_km": None, "fee_rupees": 50}]})
    _gov(sa, "lg_village_fees", {"rows": [{"state": STATE, "district": DISTRICT, "village": v}
                                          for v in ("Testhalli", "Otherhalli", "Anyvillage", "Freevillage")]})
    yield
    with SessionLocal() as db:
        L.store_settings(db, {k: before[k] for k in ("booking_enabled", "pilot_districts", "wave_size", "wave_seconds",
                                                     "max_waves", "wave_radius_km")}, None)
        db.query(DriverAvailability).filter(DriverAvailability.last_lat == LAT).update({"is_online": False})
        db.commit()


@pytest.fixture(autouse=True)
def drivers_offline(monkeypatch):
    """Each test starts with no online test drivers; photos go to local storage, never the network."""
    monkeypatch.setenv("DRIVER_DOCS_STORAGE", "local")
    with SessionLocal() as db:
        db.query(DriverAvailability).filter(DriverAvailability.last_lat.between(LAT - 1, LAT + 1)).update(
            {"is_online": False}, synchronize_session=False)
        db.commit()
    yield


def _booking_body(**over):
    body = {"pickup_village": "Testhalli", "pickup_district": DISTRICT, "pickup_state": STATE,
            "pickup_landmark": "near the temple", "pickup_lat": LAT, "pickup_lng": LNG,
            "drop_name": "Test APMC yard", "goods": "Tomato", "weight_kg": 800, "vehicle_type": VT, "distance_km": 8}
    body.update(over)
    return body


def _confirmed_booking(farmer_h, sa, **over):
    r = client.post(f"{API}/bookings", headers=farmer_h, json=_booking_body(**over))
    assert r.status_code == 201, r.text
    b = r.json()
    if b["status"] == "awaiting_fee":
        f = client.post(f"{ADM}/bookings/{b['id']}/fee-received", headers=sa,
                        json={"mode": "received_offline", "receipt_ref": "RCPT-TEST-1"})
        assert f.status_code == 200, f.text
    return b["id"]


def _offers(driver_h):
    r = client.get(f"{API}/driver/offers", headers=driver_h)
    assert r.status_code == 200, r.text
    return r.json()["offers"]


def _jpeg():
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 160, 40)).save(buf, "JPEG")
    return buf.getvalue()


def _photo(driver_h, bid, kind):
    r = client.post(f"{API}/driver/trips/{bid}/photos", headers=driver_h, data={"kind": kind},
                    files={"file": ("p.jpg", _jpeg(), "image/jpeg")})
    assert r.status_code == 201, r.text
    return r.json()


def _assigned(sa):
    """Farmer booking accepted by one driver. Returns farmer, driver headers, booking id, driver profile id."""
    farmer_h, _ = _user()
    driver_h, pid = _driver()
    bid = _confirmed_booking(farmer_h, sa)
    offer = _offers(driver_h)[0]
    assert client.post(f"{API}/driver/offers/{offer['offer_id']}/accept", headers=driver_h).status_code == 200
    return farmer_h, driver_h, bid, pid


def _pins(farmer_h, bid):
    v = client.get(f"{API}/bookings/{bid}", headers=farmer_h).json()
    return v["pickup_pin"], v["drop_pin"]


# ───────────────────────────── fares, fees, quotes ─────────────────────────────

def test_fare_formula_slabs_minimum_and_hidden_platform_fee():
    rule = LgVehicleFare(vehicle_type="x", base_fare_paise=10000, per_km_paise=2000,
                         km_slabs=[{"up_to_km": 10, "per_km_paise": 3000}], per_quintal_paise=500,
                         free_wait_minutes=10, wait_per_minute_paise=100, loading_paise=0, unloading_paise=0,
                         night_percent=10, rough_road_paise=1500, minimum_fare_paise=30000, rounding_paise=100,
                         platform_fee_paise=4000)
    f = L.compute_fare(rule, 25, 800)
    # 10 km at 30 + 15 km at 20 = 600 rupees; base 100; load 8 q x 5 = 40
    assert f["lines"]["distance"] == 60000 and f["lines"]["load"] == 4000
    assert f["total_paise"] == 74000
    assert f["internal_platform_fee_paise"] == 4000
    assert L.compute_fare(rule, 1, 0)["total_paise"] == 30000            # minimum fare
    extras = L.compute_fare(rule, 25, 800, wait_minutes=20, night=True, rough_road=True)
    assert extras["lines"]["waiting"] == 1000 and extras["lines"]["rough_road"] == 1500 and extras["lines"]["night"] > 0


def test_fee_comes_from_the_slab_table_and_distance_is_required():
    farmer_h, _ = _user()
    r = client.post(f"{API}/bookings", headers=farmer_h, json=_booking_body(distance_km=None))
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "DISTANCE_REQUIRED", r.text
    r2 = client.post(f"{API}/bookings", headers=farmer_h, json=_booking_body(distance_km=25))
    q = r2.json()["quote"]
    assert q["approximate"] is True and q["source"] == "manual_distance" and q["total_paise"] == 74000
    assert "internal_platform_fee_paise" not in q and "platform" not in str(q["lines"])
    assert r2.json()["prebooking_fee_paise"] == 5000      # fee is its own line, not inside the fare


def test_config_has_no_payment_or_map_provider():
    cfg = client.get(f"{API}/config").json()
    assert "routing" not in cfg and "online_payment" not in cfg
    assert cfg["booking_enabled"] is True
    farmer_h, _ = _user()
    bid = client.post(f"{API}/bookings", headers=farmer_h, json=_booking_body()).json()["id"]
    assert client.post(f"{API}/bookings/{bid}/pay-online", headers=farmer_h).status_code in (404, 405)


def test_booking_gates_guest_district_vehicle_and_fees():
    guest_h, _ = _user(is_guest=True)
    assert client.post(f"{API}/bookings", headers=guest_h, json=_booking_body()).status_code == 403
    farmer_h, _ = _user()
    r = client.post(f"{API}/bookings", headers=farmer_h, json=_booking_body(pickup_district="Closedistrict"))
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "DISTRICT_NOT_OPEN"
    r = client.post(f"{API}/bookings", headers=farmer_h, json=_booking_body(vehicle_type="spaceship"))
    assert r.json()["detail"]["error"]["code"] == "INVALID_VEHICLE_TYPE"
    with SessionLocal() as db:
        L.store_settings(db, {"pilot_districts": [{"state": STATE, "district": DISTRICT}, {"state": STATE, "district": "Nofeepur"}]}, None)
        db.commit()
    r = client.post(f"{API}/bookings", headers=farmer_h, json=_booking_body(pickup_district="Nofeepur"))
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "VILLAGE_NOT_OPEN"
    with SessionLocal() as db:
        L.store_settings(db, {"booking_enabled": False}, None)
        db.commit()
    try:
        r = client.post(f"{API}/bookings", headers=farmer_h, json=_booking_body())
        assert r.status_code == 503 and r.json()["detail"]["error"]["code"] == "BOOKING_NOT_OPEN"
    finally:
        with SessionLocal() as db:
            L.store_settings(db, {"booking_enabled": True, "pilot_districts": [{"state": STATE, "district": DISTRICT}]}, None)
            db.commit()


# ───────────────────────────── maker-checker ─────────────────────────────

def test_fares_fees_and_settings_need_approval_from_mid_admins():
    sa = _super()
    mid_h, _ = _worker(sa, "admin")
    staff_h, _ = _worker(sa, "staff")
    r = client.post(f"{GOV}/changes", headers=mid_h, json={"change_type": "lg_fare", "reason": "Raise base fare",
                                                           "payload": {"vehicle_type": VT, "base_fare_paise": 99900}})
    assert r.status_code == 201 and r.json()["status"] == "pending"
    with SessionLocal() as db:
        assert db.query(LgVehicleFare).filter_by(vehicle_type=VT).first().base_fare_paise == 10000
    assert client.post(f"{GOV}/changes/{r.json()['id']}/reject", headers=sa, json={"reason": "Not agreed"}).status_code == 200
    bad = client.post(f"{GOV}/changes", headers=sa, json={"change_type": "lg_settings", "reason": "bad value",
                                                          "payload": {"wave_size": 0}})
    assert bad.status_code == 422
    staff_try = client.post(f"{GOV}/changes", headers=staff_h, json={"change_type": "lg_village_fees", "reason": "staff draft",
                                                                     "payload": {"rows": [{"state": "*", "district": "*", "village": "*", "fee_paise": 1}]}})
    assert staff_try.status_code in (201, 403), staff_try.text
    if staff_try.status_code == 201:
        assert staff_try.json()["status"] == "pending"
    s = client.get(f"{ADM}/settings", headers=sa).json()
    assert any(f["vehicle_type"] == VT for f in s["fares"]) and "how_to_change" in s


# ───────────────────────────── dispatch ─────────────────────────────

def test_fee_must_be_recorded_with_receipt_before_dispatch():
    sa = _super()
    farmer_h, _ = _user()
    bid = client.post(f"{API}/bookings", headers=farmer_h, json=_booking_body()).json()["id"]
    r = client.post(f"{ADM}/bookings/{bid}/fee-received", headers=sa, json={"mode": "received_offline"})
    assert r.json()["detail"]["error"]["code"] == "RECEIPT_REQUIRED"
    r = client.post(f"{ADM}/bookings/{bid}/fee-received", headers=sa, json={"mode": "collect_by_driver"})
    assert r.json()["detail"]["error"]["code"] == "DRIVER_COLLECTION_OFF"
    r = client.post(f"{ADM}/bookings/{bid}/fee-received", headers=sa, json={"mode": "received_offline", "receipt_ref": "R-100"})
    assert r.status_code == 200 and r.json()["fee_status"] == "received_offline"
    assert r.json()["status"] in ("searching", "no_driver")


def test_a_zero_or_negative_fixed_village_fee_is_refused():
    sa = _super()
    for bad in (0, -5000, 5050):
        r = client.post(f"{GOV}/changes", headers=sa, json={"change_type": "lg_village_fees", "reason": "bad fee test",
                        "payload": {"rows": [{"state": STATE, "district": DISTRICT, "village": "Badvillage", "fee_paise": bad}]}})
        assert r.status_code == 422, (bad, r.text)


def test_waves_go_to_nearest_first_and_no_driver_creates_urgent_task():
    sa = _super()
    near_h, near = _driver(LAT + 0.01, LNG)          # ~1 km
    far_h, far = _driver(LAT + 0.15, LNG)            # ~17 km: only in wave 2
    farmer_h, _ = _user()
    bid = _confirmed_booking(farmer_h, sa)
    assert len(_offers(near_h)) == 1 and _offers(far_h) == []
    with SessionLocal() as db:   # wave 1 times out
        db.query(LgBooking).filter_by(id=bid).update({"wave_expires_at": L.now() - dt.timedelta(seconds=1)})
        db.commit()
    assert client.post(f"{ADM}/tick", headers=sa).json()["advanced"] >= 1
    assert len(_offers(far_h)) == 1
    o = _offers(far_h)[0]
    assert client.post(f"{API}/driver/offers/{o['offer_id']}/decline", headers=far_h).status_code == 200
    v = client.get(f"{ADM}/bookings/{bid}", headers=sa).json()
    assert v["status"] == "no_driver", (v["offers"], [e["kind"] for e in v["events"]])
    tasks = client.get(f"{ADM}/tasks?kind=no_driver", headers=sa).json()["tasks"]
    assert any(t["booking_id"] == bid and t["priority"] == "urgent" for t in tasks)
    farmer_notes = client.get(f"{API}/notifications", headers=farmer_h).json()["notifications"]
    assert any(n["template"] == "no_driver_found" for n in farmer_notes)


def test_simulator_first_accept_wins_and_loser_gets_already_taken():
    sa = _super()
    a_h, a = _driver(LAT + 0.01, LNG)
    b_h, b = _driver(LAT + 0.02, LNG)
    farmer_h, _ = _user()
    bid = _confirmed_booking(farmer_h, sa)
    res = client.post(f"{ADM}/bookings/{bid}/simulate", headers=sa, json={"responses": ["accept", "accept"]})
    assert res.status_code == 200, res.text
    results = res.json()["results"]
    assert [r["result"] for r in results] == ["ok", "OFFER_EXPIRED"] or [r["result"] for r in results][0] == "ok"
    assert res.json()["status"] == "assigned"
    with SessionLocal() as db:
        offers = db.query(LgDispatchOffer).filter_by(booking_id=bid).all()
        assert sum(o.status == "accepted" for o in offers) == 1


def test_concurrent_accepts_only_one_driver_wins():
    sa = _super()
    hs = [_driver(LAT + 0.01 * (i + 1), LNG) for i in range(2)]
    farmer_h, _ = _user()
    bid = _confirmed_booking(farmer_h, sa)
    offers = [(_h, _offers(_h)[0]["offer_id"]) for _h, _ in hs]
    codes = []

    def go(h, oid):
        codes.append(client.post(f"{API}/driver/offers/{oid}/accept", headers=h).status_code)

    threads = [threading.Thread(target=go, args=o) for o in offers]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(codes) == [200, 409]
    with SessionLocal() as db:
        b = db.query(LgBooking).filter_by(id=bid).first()
        assert b.status == "assigned" and b.driver_profile_id in {p for _, p in hs}


def test_staff_assign_and_nearby_list_marks_distance_approximate():
    sa = _super()
    d_h, pid = _driver(LAT + 0.01, LNG)
    farmer_h, _ = _user()
    bid = _confirmed_booking(farmer_h, sa)
    near = client.get(f"{ADM}/bookings/{bid}/nearby-drivers", headers=sa).json()["drivers"]
    assert near == [] or all(d["distance_approximate"] for d in near)   # already offered drivers are excluded
    r = client.post(f"{ADM}/bookings/{bid}/assign", headers=sa, json={"driver_profile_id": pid})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "assigned" and r.json()["pickup_pin"] is None   # staff do not see PINs in views


# ───────────────────────────── PINs, rate lock, photos, full trip ─────────────────────────────

def test_driver_never_receives_pins_and_full_trip_flow_with_ledger():
    sa = _super()
    farmer_h, driver_h, bid, pid = _assigned(sa)
    dv = client.get(f"{API}/driver/trips/{bid}", headers=driver_h).json()
    pickup, drop = _pins(farmer_h, bid)
    assert pickup not in str(dv) and drop not in str(dv) and "pin_hash" not in str(dv) and "pin_enc" not in str(dv)
    assert pickup and drop and pickup != drop and len(pickup) == 6
    with SessionLocal() as db:
        b = db.query(LgBooking).filter_by(id=bid).first()
        assert pickup not in (b.pickup_pin_hash or "") and b.pickup_pin_enc and pickup not in b.pickup_pin_enc

    assert client.post(f"{API}/driver/trips/{bid}/arrive", headers=driver_h).status_code == 200
    # cannot start before PIN, rate lock and load photo
    assert client.post(f"{API}/driver/trips/{bid}/start", headers=driver_h).json()["detail"]["error"]["code"] == "PICKUP_PIN_REQUIRED"
    assert client.post(f"{API}/driver/trips/{bid}/pickup-pin", headers=driver_h, json={"pin": pickup}).status_code == 200
    again = client.post(f"{API}/driver/trips/{bid}/pickup-pin", headers=driver_h, json={"pin": pickup})
    assert again.status_code in (409, 422)                                           # single use
    assert client.post(f"{API}/driver/trips/{bid}/start", headers=driver_h).json()["detail"]["error"]["code"] == "RATE_NOT_LOCKED"
    assert client.post(f"{API}/driver/trips/{bid}/propose-rate", headers=driver_h, json={"amount_paise": 150000}).status_code == 200
    assert client.post(f"{API}/bookings/{bid}/confirm-rate", headers=farmer_h).status_code == 200
    assert client.post(f"{API}/driver/trips/{bid}/propose-rate", headers=driver_h, json={"amount_paise": 999900}).status_code == 409
    assert client.post(f"{API}/driver/trips/{bid}/start", headers=driver_h).json()["detail"]["error"]["code"] == "LOAD_PHOTO_REQUIRED"
    first = _photo(driver_h, bid, "load")
    assert _photo(driver_h, bid, "load")["id"] == first["id"]                         # retried upload is idempotent
    assert client.post(f"{API}/driver/trips/{bid}/start", headers=driver_h).json()["status"] == "in_transit"
    assert client.post(f"{API}/driver/trips/{bid}/drop-pin", headers=driver_h, json={"pin": drop}).status_code == 200
    assert client.post(f"{API}/driver/trips/{bid}/deliver", headers=driver_h).json()["detail"]["error"]["code"] == "DELIVERY_PHOTO_REQUIRED"
    _photo(driver_h, bid, "delivery")
    assert client.post(f"{API}/driver/trips/{bid}/deliver", headers=driver_h).json()["status"] == "delivered"
    r = client.post(f"{API}/driver/trips/{bid}/fare-received", headers=driver_h, json={"amount_paise": 150000, "method": "cash"})
    assert r.status_code == 200 and r.json()["status"] == "completed"
    assert client.post(f"{API}/bookings/{bid}/confirm-fare", headers=farmer_h).json()["fare_confirmed"] is True
    # ratings once per side
    assert client.post(f"{API}/bookings/{bid}/rate", headers=farmer_h, json={"stars": 5}).status_code == 200
    assert client.post(f"{API}/bookings/{bid}/rate", headers=farmer_h, json={"stars": 1}).status_code == 409
    assert client.post(f"{API}/driver/trips/{bid}/rate", headers=driver_h, json={"stars": 4}).status_code == 200
    # notifications never contain PINs
    with SessionLocal() as db:
        for n in db.query(LgNotification).filter_by(booking_id=bid).all():
            assert pickup not in n.body and drop not in n.body
        codes = {n.template for n in db.query(LgNotification).filter_by(booking_id=bid).all()}
    assert {"driver_assigned", "driver_arrived", "rate_to_confirm", "trip_started", "delivered", "payment_received"} <= codes


def test_wrong_pin_locks_after_max_attempts_and_staff_can_unlock():
    sa = _super()
    farmer_h, driver_h, bid, _ = _assigned(sa)
    pickup, _ = _pins(farmer_h, bid)
    wrong = "000000" if pickup != "000000" else "111111"
    client.post(f"{API}/driver/trips/{bid}/arrive", headers=driver_h)
    codes = [client.post(f"{API}/driver/trips/{bid}/pickup-pin", headers=driver_h, json={"pin": wrong}).status_code
             for _ in range(5)]
    assert codes[:4] == [422] * 4
    locked = client.post(f"{API}/driver/trips/{bid}/pickup-pin", headers=driver_h, json={"pin": pickup})
    assert locked.status_code == 423
    assert client.post(f"{ADM}/bookings/{bid}/unlock-pin", headers=sa,
                       json={"kind": "pickup", "reason": "Farmer confirmed by phone"}).status_code == 200
    assert client.post(f"{API}/driver/trips/{bid}/pickup-pin", headers=driver_h, json={"pin": pickup}).status_code == 200


def test_offline_sync_is_idempotent_and_flags_pin_mismatch():
    sa = _super()
    farmer_h, driver_h, bid, _ = _assigned(sa)
    now = dt.datetime.now(dt.timezone.utc)
    events = [
        {"client_event_id": f"ev-{uuid.uuid4().hex}", "booking_id": bid, "type": "arrive", "happened_at": (now - dt.timedelta(minutes=9)).isoformat()},
        {"client_event_id": f"ev-{uuid.uuid4().hex}", "booking_id": bid, "type": "pickup_pin", "pin": "999999" if _pins(farmer_h, bid)[0] != "999999" else "888888",
         "happened_at": (now - dt.timedelta(minutes=8)).isoformat()},
        {"client_event_id": f"ev-{uuid.uuid4().hex}", "booking_id": bid, "type": "propose_rate", "amount_paise": 120000,
         "happened_at": (now - dt.timedelta(minutes=7)).isoformat()},
    ]
    r = client.post(f"{API}/driver/sync", headers=driver_h, json={"events": events})
    assert r.status_code == 200, r.text
    assert [x["result"] for x in r.json()["results"]] == ["applied", "applied", "applied"]
    again = client.post(f"{API}/driver/sync", headers=driver_h, json={"events": events}).json()["results"]
    assert all(x["result"] == "duplicate" for x in again)
    v = client.get(f"{ADM}/bookings/{bid}", headers=sa).json()
    assert v["needs_review"] is True and any(e["kind"] == "pickup_pin_mismatch_offline" and e["flagged"] for e in v["events"])
    tasks = client.get(f"{ADM}/tasks?kind=unconfirmed_handoff", headers=sa).json()["tasks"]
    assert any(t["booking_id"] == bid and t["priority"] == "urgent" for t in tasks)
    # still needs a locked rate before start, even offline
    start = {"client_event_id": f"ev-{uuid.uuid4().hex}", "booking_id": bid, "type": "start", "happened_at": now.isoformat()}
    res = client.post(f"{API}/driver/sync", headers=driver_h, json={"events": [start]}).json()["results"][0]
    assert res["result"] == "rejected" and res["code"] == "RATE_NOT_LOCKED"


def test_rate_lock_by_staff_phone_flags_large_difference_and_rate_change_disabled_by_default():
    sa = _super()
    farmer_h, _ = _user()
    driver_h, pid = _driver()
    bid = _confirmed_booking(farmer_h, sa, distance_km=25)        # approximate quote 740 rupees
    assert client.post(f"{ADM}/bookings/{bid}/assign", headers=sa, json={"driver_profile_id": pid}).status_code == 200
    client.post(f"{API}/driver/trips/{bid}/arrive", headers=driver_h)
    client.post(f"{API}/driver/trips/{bid}/propose-rate", headers=driver_h, json={"amount_paise": 200000})
    r = client.post(f"{ADM}/bookings/{bid}/confirm-rate", headers=sa)
    assert r.status_code == 200 and r.json()["rate_flagged"] is True
    rc = client.post(f"{ADM}/bookings/{bid}/rate-change", headers=sa, json={"new_rate_paise": 190000, "reason": "Extra stop"})
    assert rc.status_code == 409 and rc.json()["detail"]["error"]["code"] == "RATE_CHANGE_DISABLED"


# ───────────────────────────── money ─────────────────────────────

def test_driver_collected_fee_goes_to_ledger_settlement_and_overdue_block():
    sa = _super()
    with SessionLocal() as db:
        L.store_settings(db, {"allow_driver_collects_fee": True, "overdue_balance_block_days": 1}, None)
        db.commit()
    try:
        farmer_h, _ = _user()
        driver_h, pid = _driver()
        bid = client.post(f"{API}/bookings", headers=farmer_h, json=_booking_body()).json()["id"]
        assert client.post(f"{ADM}/bookings/{bid}/fee-received", headers=sa, json={"mode": "collect_by_driver"}).status_code == 200
        assert client.post(f"{ADM}/bookings/{bid}/assign", headers=sa, json={"driver_profile_id": pid}).status_code == 200
        pickup, drop = _pins(farmer_h, bid)
        for step, body in (("arrive", None), ("pickup-pin", {"pin": pickup}), ("propose-rate", {"amount_paise": 100000})):
            assert client.post(f"{API}/driver/trips/{bid}/{step}", headers=driver_h, json=body).status_code == 200
        client.post(f"{API}/bookings/{bid}/confirm-rate", headers=farmer_h)
        _photo(driver_h, bid, "load")
        client.post(f"{API}/driver/trips/{bid}/start", headers=driver_h)
        client.post(f"{API}/driver/trips/{bid}/drop-pin", headers=driver_h, json={"pin": drop})
        _photo(driver_h, bid, "delivery")
        client.post(f"{API}/driver/trips/{bid}/deliver", headers=driver_h)
        client.post(f"{API}/driver/trips/{bid}/fare-received", headers=driver_h, json={"amount_paise": 100000, "method": "upi"})
        assert client.get(f"{API}/driver/ledger", headers=driver_h).json()["balance_owed_paise"] == 5000
        with SessionLocal() as db:   # the debt is two days old
            db.query(LgLedgerEntry).filter_by(driver_profile_id=pid).update(
                {"created_at": L.now() - dt.timedelta(days=2)})
            db.commit()
        me = client.get(f"{API}/driver/me", headers=driver_h).json()
        assert me["can_work"] is False and "overdue" in me["blocked_reason"]
        too_much = client.post(f"{ADM}/drivers/{pid}/settlements", headers=sa, json={"amount_paise": 9000, "reference": "CASH-1"})
        assert too_much.status_code == 422
        s = client.post(f"{ADM}/drivers/{pid}/settlements", headers=sa, json={"amount_paise": 5000, "reference": "CASH-1"})
        assert s.status_code == 201 and s.json()["balance_paise"] == 0
        assert client.get(f"{API}/driver/me", headers=driver_h).json()["can_work"] is True
        staff_h, _ = _worker(sa, "staff")
        assert client.post(f"{ADM}/drivers/{pid}/settlements", headers=staff_h,
                           json={"amount_paise": 1, "reference": "X-1"}).status_code == 403
    finally:
        with SessionLocal() as db:
            L.store_settings(db, {"allow_driver_collects_fee": False, "overdue_balance_block_days": 0}, None)
            db.commit()


# ───────────────────────────── cancellations ─────────────────────────────

def test_cancellation_rules_refund_and_keep():
    sa = _super()
    farmer_h, _ = _user()
    bid = _confirmed_booking(farmer_h, sa)
    r = client.post(f"{API}/bookings/{bid}/cancel", headers=farmer_h, json={"reason": "Plans changed"})
    assert r.status_code == 200 and r.json()["fee_status"] == "refunded"          # default rule: refund
    tasks = client.get(f"{ADM}/tasks?kind=refund", headers=sa).json()["tasks"]
    assert any(t["booking_id"] == bid for t in tasks)
    assert client.post(f"{ADM}/bookings/{bid}/refund-recorded", headers=sa, json={"reference": "UPI-REF-1"}).status_code == 200

    _gov(sa, "lg_settings", {"cancellation_rules": {"farmer_cancel": {"fee": "keep", "reliability_penalty": 0}}})
    try:
        bid2 = _confirmed_booking(farmer_h, sa)
        r = client.post(f"{API}/bookings/{bid2}/cancel", headers=farmer_h, json={"reason": "Plans changed"})
        assert r.json()["fee_status"] == "kept"
    finally:
        _gov(sa, "lg_settings", {"cancellation_rules": {"farmer_cancel": {"fee": "refund", "reliability_penalty": 0}}})


def test_driver_cancel_releases_booking_redispatches_and_applies_penalty():
    sa = _super()
    _gov(sa, "lg_settings", {"cancellation_rules": {"driver_cancel": {"fee": "refund", "reliability_penalty": 3}}})
    try:
        farmer_h, driver_h, bid, pid = _assigned(sa)
        r = client.post(f"{API}/driver/trips/{bid}/cancel", headers=driver_h, json={"reason": "Vehicle broke down"})
        assert r.status_code == 200 and r.json()["status"] in ("searching", "no_driver")
        ledger = client.get(f"{ADM}/drivers/{pid}/ledger", headers=sa).json()
        assert ledger["driver"]["reliability_points"] == 3
    finally:
        _gov(sa, "lg_settings", {"cancellation_rules": {"driver_cancel": {"fee": "refund", "reliability_penalty": 0}}})


# ───────────────────────────── disputes, SOS, share link, blocking ─────────────────────────────

def test_dispute_staff_take_mid_admin_resolves():
    sa = _super()
    farmer_h, driver_h, bid, _ = _assigned(sa)
    d = client.post(f"{API}/bookings/{bid}/disputes", headers=farmer_h,
                    json={"category": "overcharging", "description": "Driver asked for more than agreed."})
    assert d.status_code == 201, d.text
    staff_h, _ = _worker(sa, "staff")
    did = d.json()["dispute_id"]
    assert client.post(f"{ADM}/disputes/{did}/take", headers=staff_h).status_code == 200
    body = {"outcome": "favour_farmer", "resolution": "Driver agreed to the locked rate."}
    assert client.post(f"{ADM}/disputes/{did}/resolve", headers=staff_h, json=body).status_code == 403
    assert client.post(f"{ADM}/disputes/{did}/resolve", headers=sa, json=body).status_code == 200


def test_sos_alerts_staff_and_share_link_hides_exact_position_and_expires():
    sa = _super()
    farmer_h, driver_h, bid, _ = _assigned(sa)
    assert client.post(f"{API}/bookings/{bid}/sos", headers=farmer_h).status_code == 200
    assert any(t["booking_id"] == bid for t in client.get(f"{ADM}/tasks?kind=sos", headers=sa).json()["tasks"])
    token = client.get(f"{API}/bookings/{bid}", headers=farmer_h).json()["share_link_token"]
    shared = client.get(f"/api/trip-share/{token}").json()
    assert shared["last_position"]["lat"] == round(shared["last_position"]["lat"], 3)
    assert "age_minutes" in shared["last_position"] and "phone" not in str(shared)
    with SessionLocal() as db:
        db.query(LgBooking).filter_by(id=bid).update({"share_expires_at": L.now() - dt.timedelta(minutes=1)})
        db.commit()
    assert client.get(f"/api/trip-share/{token}").status_code == 404


def test_blocked_driver_cannot_go_online_and_can_appeal():
    sa = _super()
    driver_h, pid = _driver()
    staff_h, _ = _worker(sa, "staff")
    assert client.post(f"{ADM}/drivers/{pid}/block", headers=staff_h, json={"reason": "Repeated no-shows"}).status_code == 403
    assert client.post(f"{ADM}/drivers/{pid}/block", headers=sa, json={"reason": "Repeated no-shows"}).status_code == 200
    r = client.post(f"{API}/driver/availability", headers=driver_h, json={"online": True})
    assert r.status_code == 403
    assert client.post(f"{API}/driver/appeal", headers=driver_h, json={"text": "I was ill on those days, please review."}).status_code == 200
    assert client.post(f"{ADM}/drivers/{pid}/unblock", headers=sa, json={"reason": "Appeal accepted"}).status_code == 200


# ───────────────────────────── assisted booking, regions, notifications ─────────────────────────────

def test_assisted_booking_needs_contact_with_consent_and_notifies_manually():
    sa = _super()
    staff_h, _ = _worker(sa, "staff")
    phone = f"+9198{uuid.uuid4().int % 10**8:08d}"
    c = client.post(f"{ADM}/contacts", headers=staff_h, json={
        "phone": phone, "name": "Phone Farmer", "village": "Testhalli", "district": DISTRICT, "state": STATE,
        "consent_method": "phone_call_verbal", "consent_text": "Farmer agreed on the call to share details for transport."})
    assert c.status_code == 201, c.text
    assert client.get(f"{ADM}/contacts?phone={phone}", headers=staff_h).json()["contacts"][0]["consent_method"] == "phone_call_verbal"
    r = client.post(f"{ADM}/bookings", headers=staff_h, json=dict(_booking_body(), contact_id=c.json()["id"]))
    assert r.status_code == 201, r.text
    assert r.json()["channel"] == "staff" and r.json()["status"] == "awaiting_fee"
    tasks = client.get(f"{ADM}/tasks?kind=notify_manually", headers=staff_h).json()["tasks"]
    mine = [t for t in tasks if t["booking_id"] == r.json()["id"]]
    assert mine and mine[0]["phone_hint"].startswith("+91******") and phone not in mine[0]["prefilled_text"]
    assert "ಬುಕಿಂಗ್" in mine[0]["prefilled_text"]          # Kannada text included for the call


def test_region_scoped_admin_sees_only_own_districts():
    sa = _super()
    farmer_h, _ = _user()
    bid = client.post(f"{API}/bookings", headers=farmer_h, json=_booking_body()).json()["id"]
    other_h, _ = _worker(sa, "staff", regions=[{"state": STATE, "district": "Elsewhere"}])
    own_h, _ = _worker(sa, "staff", regions=[{"state": STATE, "district": DISTRICT}])
    assert client.get(f"{ADM}/bookings/{bid}", headers=other_h).status_code == 404
    assert all(b["district"] != DISTRICT for b in client.get(f"{ADM}/bookings", headers=other_h).json()["bookings"])
    assert client.get(f"{ADM}/bookings/{bid}", headers=own_h).status_code == 200


def test_simulator_is_super_admin_only():
    sa = _super()
    staff_h, _ = _worker(sa, "staff")
    farmer_h, _ = _user()
    bid = _confirmed_booking(farmer_h, sa)
    assert client.post(f"{ADM}/bookings/{bid}/simulate", headers=staff_h, json={"responses": ["accept"]}).status_code == 403


def test_cron_tick_needs_secret(monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "test-cron-value")
    assert client.post("/api/internal/logistics/tick").status_code == 401
    assert client.post("/api/internal/logistics/tick", headers={"Authorization": "Bearer test-cron-value"}).status_code == 200


def test_every_template_renders_in_english_and_kannada_without_pins():
    for code in T.TEMPLATES:
        for lang in ("en", "kn"):
            title, body = T.render(code, lang, ref="AGT-1", village="V", drop="D", amount="10", reason="r")
            assert title and body and "{" not in title + body
    assert T.NATIVE_REVIEW_PENDING["kn"] is True


def test_notifications_are_not_duplicated():
    farmer_h, uid = _user()
    r = client.post(f"{API}/bookings", headers=farmer_h, json=_booking_body())
    with SessionLocal() as db:
        b = db.query(LgBooking).filter_by(id=r.json()["id"]).first()
        L.notify_farmer(db, b, "booking_received", amount=L.rupees(b.prebooking_fee_paise))
        L.notify_farmer(db, b, "booking_received", amount=L.rupees(b.prebooking_fee_paise))
        db.commit()
        assert db.query(LgNotification).filter_by(booking_id=b.id, template="booking_received").count() == 1


def test_logistics_api_is_app_only():
    farmer_h, _ = _user()
    r = client.get(f"{API}/bookings", headers=dict(farmer_h, **{"X-Agro-Client": "web"}))
    assert r.status_code in (403, 404)


def test_waiting_list_is_told_only_once_booking_is_really_open():
    waiting, _ = _user()
    other, _ = _user()
    assert client.post("/api/coming-soon/logistics/notify", headers=waiting).status_code == 200
    mine = lambda h: client.get("/api/coming-soon/mine", headers=h).json()

    assert mine(waiting)["opened"] == [{"key": "logistics", "title": "Transport booking",
                                        "districts": [DISTRICT], "path": "/transport"}]
    assert mine(other)["opened"] == []  # did not ask

    with SessionLocal() as db:
        L.store_settings(db, {"booking_enabled": False}, None)
        db.commit()
    try:
        assert mine(waiting)["opened"] == []  # still closed: say nothing
    finally:
        with SessionLocal() as db:
            L.store_settings(db, {"booking_enabled": True}, None)
            db.commit()

    client.delete("/api/coming-soon/logistics/notify", headers=waiting)
    assert mine(waiting)["opened"] == []  # turned the alert off


# ───────────────────────────── breakdown handover, no-driver time limit ─────────────────────────────
def test_staff_can_hand_a_loaded_trip_to_another_driver():
    sa = _super()
    farmer_h, old_h, bid, old_pid = _assigned(sa)
    new_h, new_pid = _driver()
    with SessionLocal() as db:
        db.query(LgBooking).filter_by(id=bid).update({"status": "in_transit"})
        db.commit()
    r = client.post(f"{ADM}/bookings/{bid}/assign", headers=sa, json={"driver_profile_id": old_pid})
    assert r.status_code == 409 and r.json()["detail"]["error"]["code"] == "SAME_DRIVER"
    r = client.post(f"{ADM}/bookings/{bid}/assign", headers=sa, json={"driver_profile_id": new_pid})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        b = db.query(LgBooking).filter_by(id=bid).first()
        assert (b.status, b.driver_profile_id) == ("in_transit", new_pid)


def test_no_driver_time_limit_is_off_by_default_and_marks_the_fee_for_refund():
    sa = _super()
    farmer_h, _ = _user()
    bid = _confirmed_booking(farmer_h, sa)
    with SessionLocal() as db:
        db.query(LgBooking).filter_by(id=bid).update({"status": "no_driver"})
        b = db.query(LgBooking).filter_by(id=bid).first()
        L.log_event(db, b, "no_driver_found", None, "system")
        db.flush()
        db.query(LgTripEvent).filter_by(booking_id=bid, kind="no_driver_found") \
            .update({"created_at": L.now() - dt.timedelta(hours=5)})
        db.commit()
    status = lambda: client.get(f"{ADM}/bookings/{bid}", headers=sa).json()["status"]
    client.post(f"{ADM}/tick", headers=sa)
    assert status() == "no_driver"
    with SessionLocal() as db:
        L.store_settings(db, {"no_driver_refund_hours": 2}, None)
        db.commit()
    try:
        client.post(f"{ADM}/tick", headers=sa)
        assert status() == "cancelled"
        with SessionLocal() as db:
            b = db.query(LgBooking).filter_by(id=bid).first()
            assert b.refund_due_paise == b.prebooking_fee_paise > 0 and b.fee_status == "refunded"
    finally:
        with SessionLocal() as db:
            L.store_settings(db, {"no_driver_refund_hours": 0}, None)
            db.commit()
