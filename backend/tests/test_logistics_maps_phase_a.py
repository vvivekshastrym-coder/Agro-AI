"""Phase A test suite for Logistics Maps, App-Only Access, and API Security."""
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.deps import get_current_user
from app.database.connection import Base, get_db
from app.database.models import (
    AdminAuditLog,
    AdminUser,
    AdminUserRole,
    AppFeatureConfig,
    Driver,
    DriverLocation,
    FarmGatePin,
    LogisticsTrip,
    MapBudgetConfig,
    TripLocationConsent,
    TripStatus,
    User,
    UserRole,
    VerificationStatus,
)
from app.main import app
from app.services.map_provider import GoogleProvider, MapResult
from app.services.security_rate_limiter import ensure_phase_a_schema


@pytest.fixture()
def ctx():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()
    ensure_phase_a_schema(db)

    farmer = User(id="farmer-1", role=UserRole.farmer, full_name="Farmer One", phone="+919999900001", is_verified=True)
    driver_user = User(id="driver-u1", role=UserRole.driver, full_name="Driver One", phone="+919999900002", is_verified=True)
    super_admin_u = User(id="sa-1", role=UserRole.admin, full_name="Super Admin", email="sa@agroai.in", is_verified=True)
    sa_rec = AdminUser(id="sa-rec-1", user_id="sa-1", role=AdminUserRole.super_admin, is_active=True)
    drv = Driver(id="driver-1", user_id="driver-u1", verification_status=VerificationStatus.verified)
    db.add_all([farmer, driver_user, super_admin_u, sa_rec, drv])
    db.commit()

    current = {"user": farmer}
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: current["user"]

    yield db, current, farmer, driver_user, super_admin_u
    app.dependency_overrides.clear()
    db.close()


def test_web_preview_coming_soon_and_verified_play_url(ctx):
    db, _, _, _, _ = ctx
    client = TestClient(app)

    # Default: no verified Play URL -> coming_soon=True, play_store_url=None
    r = client.get("/api/access/features?client_platform=web")
    assert r.status_code == 200
    lb = r.json()["features"]["logistics_booking"]
    assert lb["allowed"] is False
    assert lb["mode"] == "preview_app_required"
    assert lb["coming_soon"] is True
    assert lb["play_store_url"] is None

    # Waitlist signup works
    w = client.post("/api/access/waitlist", json={"feature_key": "logistics_booking", "email": "farmer@example.com"})
    assert w.status_code == 200

    # Configure verified Play URL
    cfg = db.query(AppFeatureConfig).filter(AppFeatureConfig.feature_key == "logistics_booking").first()
    cfg.play_store_url = "https://play.google.com/store/apps/details?id=com.agroai.kisan"
    cfg.enabled_globally = True  # store link is shown only once the feature is opened
    cfg.play_listing_verified = True
    db.commit()

    r2 = client.get("/api/access/features?client_platform=web")
    lb2 = r2.json()["features"]["logistics_booking"]
    assert lb2["coming_soon"] is False
    assert lb2["play_store_url"] == "https://play.google.com/store/apps/details?id=com.agroai.kisan"


def test_globally_disabled_feature_and_wrong_role_rejected(ctx):
    db, current, farmer, _, _ = ctx
    client = TestClient(app)

    # Globally disabled logistics_booking blocks both web and android
    cfg = db.query(AppFeatureConfig).filter(AppFeatureConfig.feature_key == "logistics_booking").first()
    cfg.enabled_globally = False
    db.commit()
    payload = {
        "pickup_address": "Mandya",
        "pickup_lat": 12.5,
        "pickup_lon": 76.9,
        "dest_address": "Bengaluru",
        "dest_lat": 12.9,
        "dest_lon": 77.5,
        "crop": "Tomato",
        "quantity_tons": 1.0,
    }
    r_web = client.post("/api/logistics/search", json=payload)
    assert r_web.status_code == 403
    r_app = client.post("/api/logistics/search", headers={"x-client-platform": "android"}, json=payload)
    assert r_app.status_code == 403

    # Farmer cannot access Super Admin logistics-maps endpoint
    current["user"] = farmer
    r_sa = client.get("/api/admin/logistics-maps/overview")
    assert r_sa.status_code in (401, 403, 404)


def test_invalid_coords_and_farm_gate_pins(ctx):
    db, current, farmer, driver_user, _ = ctx
    client = TestClient(app)

    # Outside India bounds -> 400
    bad = client.post("/api/maps/farm-pins", json={"label": "London Farm", "lat": 51.5, "lng": -0.1})
    assert bad.status_code == 400

    # Inside India -> 200 & driver verify
    ok = client.post("/api/maps/farm-pins", json={"label": "Mandya Gate", "lat": 12.52, "lng": 76.89})
    assert ok.status_code == 200
    pin_id = ok.json()["id"]

    # Neither the owner nor a driver without a job for this farmer can mark it verified
    assert client.post(f"/api/maps/farm-pins/{pin_id}/verify").status_code == 404
    current["user"] = driver_user
    assert client.post(f"/api/maps/farm-pins/{pin_id}/verify").status_code == 404

    _add_trip(db)
    ver = client.post(f"/api/maps/farm-pins/{pin_id}/verify")
    assert ver.status_code == 200
    assert ver.json()["verified_by_driver"] is True


def test_rate_limit_429_and_budget_cap_and_provider_failure(ctx, monkeypatch):
    db, current, _, _, super_admin_u = ctx
    current["user"] = super_admin_u
    client = TestClient(app)

    # Route Matrix limit is 3/min/user -> 4th call returns 429
    payload = {"origins": [{"lat": 12.52, "lng": 76.89}], "destinations": [{"lat": 12.97, "lng": 77.59}]}
    for _ in range(3):
        assert client.post("/api/maps/route-matrix", json=payload).status_code == 200
    r4 = client.post("/api/maps/route-matrix", json=payload)
    assert r4.status_code == 429

    # Provider failure returns available=False (never guessed numbers)
    monkeypatch.setenv("GOOGLE_MAPS_SERVER_KEY", "test-key-not-real")
    monkeypatch.setattr(GoogleProvider, "route", lambda self, *a, **kw: MapResult(available=False, reason="Provider timeout", provider="google", request_id="req-fail-1"))
    r_fail = client.post("/api/maps/route", json={"origin_lat": 12.52, "origin_lng": 76.89, "dest_lat": 12.97, "dest_lng": 77.59})
    assert r_fail.status_code == 200
    assert r_fail.json()["available"] is False
    assert r_fail.json()["distance_km"] is None

    # Budget cap hard stop shuts off paid calls
    cfg = db.query(MapBudgetConfig).filter(MapBudgetConfig.id == "default").first()
    cfg.hard_stop_active = True
    db.commit()
    prov = GoogleProvider(api_key="test-key", db=db)
    # Restore real route method check on budget
    from app.services.security_rate_limiter import check_and_increment_map_budget
    allowed, reason = check_and_increment_map_budget(db, "routes", 1.0)
    assert allowed is False
    assert "budget" in reason.lower()


def test_location_consent_and_delivery_status_audit(ctx):
    db, current, farmer, driver_user, _ = ctx
    client = TestClient(app)

    _add_trip(db)

    # Without driver consent, farmer sees available=False
    current["user"] = farmer
    loc0 = client.get("/api/maps/trips/trip-1/driver-location")
    assert loc0.status_code == 200
    assert loc0.json()["available"] is False

    # Driver grants foreground consent
    current["user"] = driver_user
    c_res = client.post("/api/maps/trips/trip-1/location-consent", json={"consent_granted": True})
    assert c_res.status_code == 200
    assert c_res.json()["mode"] == "foreground_only"

    # Delivery status 'delivered' writes audit log and stops location sharing
    s_res = client.post("/api/maps/trips/trip-1/status", json={"status": "delivered", "note": "Unloaded at APMC"})
    assert s_res.status_code == 200
    assert s_res.json()["audit_logged"] is True
    assert db.query(AdminAuditLog).filter(AdminAuditLog.action == "trip_status_delivered").count() == 1


def _add_trip(db, status=TripStatus.DRIVER_ASSIGNED):
    db.add(LogisticsTrip(
        id="trip-1", farmer_id="farmer-1", driver_id="driver-1", pickup_address="Mandya",
        pickup_lat=12.52, pickup_lon=76.89, dest_address="Bengaluru", dest_lat=12.97, dest_lon=77.59,
        crop_type="Tomato", quantity_tons=1.0, status=status,
    ))
    db.commit()


def _other_driver(db):
    user = User(id="driver-u2", role=UserRole.driver, full_name="Driver Two", phone="+919999900003", is_verified=True)
    db.add_all([user, Driver(id="driver-2", user_id="driver-u2", verification_status=VerificationStatus.verified)])
    db.commit()
    return user


def test_only_the_assigned_driver_controls_a_trip(ctx):
    db, current, farmer, driver_user, _ = ctx
    client = TestClient(app)
    _add_trip(db)
    stranger = _other_driver(db)

    for who in (farmer, stranger):
        current["user"] = who
        assert client.post("/api/maps/trips/trip-1/location-consent", json={"consent_granted": True}).status_code == 404
        assert client.post("/api/maps/trips/trip-1/status", json={"status": "delivered"}).status_code == 404
    assert db.query(TripLocationConsent).count() == 0
    assert db.query(AdminAuditLog).filter(AdminAuditLog.target_id == "trip-1").count() == 0


def test_consent_and_position_belong_to_one_driver_and_trip(ctx):
    db, current, farmer, driver_user, _ = ctx
    client = TestClient(app)
    _add_trip(db)
    current["user"] = driver_user
    assert client.post("/api/maps/trips/trip-1/location-consent", json={"consent_granted": True}).status_code == 200

    # A ping that is not tagged with this trip is never shown to the farmer
    db.add(DriverLocation(id="loc-other", driver_id="driver-1", trip_id=None, lat=13.0, lon=77.0))
    db.commit()
    current["user"] = farmer
    assert client.get("/api/maps/trips/trip-1/driver-location").json()["available"] is False

    db.add(DriverLocation(id="loc-trip", driver_id="driver-1", trip_id="trip-1", lat=12.6, lon=77.0))
    db.commit()
    seen = client.get("/api/maps/trips/trip-1/driver-location").json()
    assert (seen["available"], seen["lat"], seen["lng"]) == (True, 12.6, 77.0)

    # Reassigned trip: the old driver's consent does not carry over
    _other_driver(db)
    db.query(LogisticsTrip).filter(LogisticsTrip.id == "trip-1").update({"driver_id": "driver-2"})
    db.commit()
    assert client.get("/api/maps/trips/trip-1/driver-location").json()["available"] is False


def test_paid_routes_are_admin_only_and_matrix_is_capped(ctx, monkeypatch):
    db, current, farmer, _, super_admin_u = ctx
    client = TestClient(app)
    point = {"lat": 12.52, "lng": 76.89}
    route = {"origin_lat": 12.52, "origin_lng": 76.89, "dest_lat": 12.97, "dest_lng": 77.59}

    current["user"] = farmer
    assert client.post("/api/maps/route", json=route).status_code in (403, 404)
    assert client.post("/api/maps/route-matrix", json={"origins": [point], "destinations": [point]}).status_code in (403, 404)

    current["user"] = super_admin_u
    too_big = {"origins": [point] * 11, "destinations": [point]}
    assert client.post("/api/maps/route-matrix", json=too_big).status_code == 400
    assert client.post("/api/maps/route-matrix", json={"origins": [], "destinations": [point]}).status_code == 400


def test_rejected_key_is_reported_as_unavailable(ctx, monkeypatch):
    class Rejected:
        status_code = 403

        def json(self):
            return {"error": {"status": "PERMISSION_DENIED"}}

    monkeypatch.setattr("httpx.Client.post", lambda self, url, **kw: Rejected())
    res = GoogleProvider(api_key="bad-key").autocomplete("Mandya")
    assert res.available is False
    assert "403" in res.reason


def _switch_on(db, monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_SERVER_KEY", "test-key-not-real")
    cfg = db.query(AppFeatureConfig).filter(AppFeatureConfig.feature_key == "maps_address_search").first()
    cfg.enabled_globally = True
    db.commit()


def _fake_google(monkeypatch, handler):
    """Replace only the provider's HTTP client; the TestClient keeps the real one."""

    class Fake:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, **kw):
            return handler(url)

        post = get

    monkeypatch.setattr("app.services.map_provider.httpx.Client", Fake)


class _Reply:
    def __init__(self, status_code, body):
        self.status_code, self._body = status_code, body

    def json(self):
        return self._body


def test_address_search_is_off_until_switched_on(ctx, monkeypatch):
    db, _, _, _, _ = ctx
    client = TestClient(app)
    monkeypatch.setenv("GOOGLE_MAPS_SERVER_KEY", "test-key-not-real")

    def no_network(url):
        raise AssertionError("Google must not be called while the switch is off")

    _fake_google(monkeypatch, no_network)
    assert client.get("/api/maps/status").json() == {"address_search": False}
    assert client.post("/api/maps/autocomplete", json={"query": "Maddur"}).status_code == 503
    assert client.post("/api/maps/reverse", json={"lat": 12.52, "lng": 76.89}).status_code == 503
    assert client.post("/api/maps/geocode", json={"address": "Mandya"}).status_code == 503


def test_quota_and_outage_are_reported_as_unavailable(ctx, monkeypatch):
    db, _, _, _, _ = ctx
    client = TestClient(app)
    _switch_on(db, monkeypatch)
    assert client.get("/api/maps/status").json() == {"address_search": True}

    _fake_google(monkeypatch, lambda url: _Reply(429, {"error": {"status": "RESOURCE_EXHAUSTED"}}))
    res = client.post("/api/maps/autocomplete", json={"query": "Maddur"}).json()
    assert res["available"] is False and res["suggestions"] == []

    def down(url):
        raise RuntimeError("https://maps.googleapis.com/x?key=test-key-not-real")

    _fake_google(monkeypatch, down)
    res = GoogleProvider(api_key="test-key-not-real", db=db).reverse_geocode(12.52, 76.89)
    assert res.available is False
    # The stored error never carries the request URL or key
    assert db.query(MapBudgetConfig).first().last_provider_error == "RuntimeError"


def test_reverse_lookup_returns_district_and_village(ctx, monkeypatch):
    body = {"status": "OK", "results": [{"formatted_address": "Dudda, Karnataka", "address_components": [
        {"long_name": "Dudda", "types": ["locality"]},
        {"long_name": "Mandya District", "types": ["administrative_area_level_3"]},
        {"long_name": "Mysore Division", "types": ["administrative_area_level_2"]},
        {"long_name": "Karnataka", "types": ["administrative_area_level_1"]},
    ]}]}
    _fake_google(monkeypatch, lambda url: _Reply(200, body))
    res = GoogleProvider(api_key="test-key-not-real").reverse_geocode(12.52, 76.89)
    assert (res.village, res.district, res.state) == ("Dudda", "Mandya", "Karnataka")


def test_only_the_owner_can_delete_a_pickup_point(ctx):
    db, current, farmer, driver_user, _ = ctx
    client = TestClient(app)
    pin_id = client.post("/api/maps/farm-pins", json={"label": "Gate", "lat": 12.52, "lng": 76.89}).json()["id"]
    current["user"] = driver_user
    assert client.delete(f"/api/maps/farm-pins/{pin_id}").status_code == 404
    current["user"] = farmer
    assert client.delete(f"/api/maps/farm-pins/{pin_id}").status_code == 200
    assert client.get("/api/maps/farm-pins").json()["pins"] == []


def test_account_deletion_removes_saved_pickup_points(ctx):
    db, _, _, _, _ = ctx
    client = TestClient(app)
    client.post("/api/maps/farm-pins", json={"label": "Gate", "lat": 12.52, "lng": 76.89})
    assert db.query(FarmGatePin).count() == 1
    assert client.delete("/api/auth/me").status_code == 200
    assert db.query(FarmGatePin).count() == 0


# ── File 10: logistics mode truth table, audit and permissions ─────────────────────────────

def _set_cfg(db, **kw):
    cfg = db.query(AppFeatureConfig).filter(AppFeatureConfig.feature_key == "logistics_booking").first()
    for k, v in kw.items():
        setattr(cfg, k, v)
    db.commit()


def test_logistics_default_is_closed_and_web_shows_only_the_app_card(ctx):
    db, _, _, _, _ = ctx
    cfg = db.query(AppFeatureConfig).filter(AppFeatureConfig.feature_key == "logistics_booking").first()
    assert (cfg.enabled_globally, cfg.web_mode, cfg.app_mode) == (False, "preview_app_required", "full")
    client = TestClient(app)
    web = client.get("/api/access/features?client_platform=web").json()["features"]["logistics_booking"]
    assert web["allowed"] is False and web["mode"] == "preview_app_required"


def test_logistics_truth_table_every_combination(ctx):
    from app.services.app_access_service import evaluate_feature_access
    db, _, _, _, _ = ctx
    rows = []
    for glob in (False, True):
        for web_mode in ("off", "preview_app_required", "full"):
            for app_mode in ("disabled", "full"):
                _set_cfg(db, enabled_globally=glob, web_mode=web_mode, app_mode=app_mode)
                got_web = evaluate_feature_access(db, feature_key="logistics_booking", client_platform="web")["allowed"]
                got_app = evaluate_feature_access(db, feature_key="logistics_booking", client_platform="android")["allowed"]
                exp_web = glob and web_mode == "full"
                exp_app = glob and app_mode == "full"
                rows.append((glob, web_mode, app_mode, got_web, got_app, exp_web, exp_app))
                assert got_web == exp_web, rows[-1]
                assert got_app == exp_app, rows[-1]
    assert len(rows) == 12


def test_booking_api_refuses_web_and_obeys_the_admin_switch(ctx):
    db, current, farmer, _, _ = ctx
    client = TestClient(app)
    body = {"pickup_lat": 12.52, "pickup_lon": 76.89, "dest_lat": 12.3, "dest_lon": 76.6}
    # web client (no app header): always refused with "app required", even when everything is ON
    _set_cfg(db, enabled_globally=True, web_mode="full", app_mode="full")
    r = client.post("/api/logistics/v2/bookings", headers={"X-Agro-Client": "web"}, json=body)
    assert r.status_code == 403 and "APP_REQUIRED" in r.text
    r = client.get("/api/logistics/v2/bookings", headers={"X-Agro-Client": "web"})
    assert r.status_code == 403 and "APP_REQUIRED" in r.text
