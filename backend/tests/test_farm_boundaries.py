"""Farm outline geometry, consent, ownership and deletion."""
import math

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.deps import get_current_user
from app.database.connection import Base, get_db
from app.database.models import AppFeatureConfig, FarmBoundary, User, UserRole
from app.main import app
from app.services.farm_geometry import BoundaryError, check_boundary
from app.services.security_rate_limiter import ensure_phase_a_schema

LAT, LNG = 12.52, 76.89
# Roughly a 100 m x 100 m field near Mandya
SQUARE = [(LAT, LNG), (LAT, LNG + 0.00092), (LAT + 0.000904, LNG + 0.00092), (LAT + 0.000904, LNG)]


def _sphere_area_m2(ring):
    """Independent check: area on a sphere (authalic radius)."""
    r, total = 6371007.2, 0.0
    for i, (lat1, lng1) in enumerate(ring):
        lat2, lng2 = ring[(i + 1) % len(ring)]
        total += math.radians(lng2 - lng1) * (2 + math.sin(math.radians(lat1)) + math.sin(math.radians(lat2)))
    return abs(total) * r * r / 2


def test_area_agrees_with_an_independent_method():
    _, area = check_boundary(SQUARE)
    assert area == pytest.approx(10000, rel=0.02)
    assert area == pytest.approx(_sphere_area_m2(SQUARE), rel=0.01)
    # Drawing direction and a repeated closing point do not change the result
    assert check_boundary(list(reversed(SQUARE)))[1] == pytest.approx(area)
    assert check_boundary(SQUARE + [SQUARE[0]])[1] == pytest.approx(area)


@pytest.mark.parametrize("points, message", [
    ([(51.5, -0.1), (51.6, -0.1), (51.6, 0.0)], "inside India"),
    ([SQUARE[0], SQUARE[2], SQUARE[1], SQUARE[3]], "cross"),
    ([SQUARE[0], SQUARE[1], SQUARE[0]], "at least 3"),
    ([(LAT, LNG), (LAT, LNG + 0.001), (LAT, LNG + 0.002)], "cross|too small"),
    ([(LAT, LNG), (LAT, LNG + 0.00002), (LAT + 0.00002, LNG)], "too small"),
    ([(LAT, LNG), (LAT, LNG + 0.1), (LAT + 0.1, LNG + 0.1), (LAT + 0.1, LNG)], "too large"),
    ([(float("nan"), LNG), SQUARE[1], SQUARE[2]], "valid location"),
])
def test_bad_outlines_are_rejected(points, message):
    with pytest.raises(BoundaryError, match=message):
        check_boundary(points)


@pytest.fixture()
def ctx():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    ensure_phase_a_schema(db)
    one = User(id="f-1", role=UserRole.farmer, full_name="One", phone="+919999900011", is_verified=True)
    two = User(id="f-2", role=UserRole.farmer, full_name="Two", phone="+919999900012", is_verified=True)
    db.add_all([one, two])
    db.commit()
    current = {"user": one}
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: current["user"]
    yield db, current, one, two, TestClient(app)
    app.dependency_overrides.clear()
    db.close()


def _switch(db, on):
    db.query(AppFeatureConfig).filter(AppFeatureConfig.feature_key == "farm_boundary").first().enabled_globally = on
    db.commit()


def _body(**extra):
    return {"name": "North field", "points": SQUARE, "consent": True, **extra}


def test_off_by_default_and_consent_required(ctx):
    db, _, _, _, client = ctx
    assert client.get("/api/farm-boundaries/config").json()["enabled"] is False
    assert client.post("/api/farm-boundaries", json=_body()).status_code == 503
    _switch(db, True)
    assert client.post("/api/farm-boundaries", json=_body(consent=False)).status_code == 422
    assert db.query(FarmBoundary).count() == 0

    saved = client.post("/api/farm-boundaries", json=_body())
    assert saved.status_code == 201
    assert saved.json()["area_hectares"] == pytest.approx(1.0, rel=0.02)
    assert saved.json()["area_acres"] == pytest.approx(2.47, rel=0.02)
    assert "not a land record" in saved.json()["disclaimer"]


def test_owner_only_and_delete_works_when_switched_off(ctx):
    db, current, one, two, client = ctx
    _switch(db, True)
    boundary_id = client.post("/api/farm-boundaries", json=_body()).json()["id"]
    current["user"] = two
    assert client.get("/api/farm-boundaries").json()["boundaries"] == []
    assert client.delete(f"/api/farm-boundaries/{boundary_id}").status_code == 404
    current["user"] = one
    _switch(db, False)
    assert client.delete(f"/api/farm-boundaries/{boundary_id}").status_code == 200


def test_account_deletion_removes_outlines_and_survives_a_missing_table(ctx):
    db, current, _, two, client = ctx
    _switch(db, True)
    client.post("/api/farm-boundaries", json=_body())
    assert client.delete("/api/auth/me").status_code == 200
    assert db.query(FarmBoundary).count() == 0

    current["user"] = two
    db.connection().exec_driver_sql("DROP TABLE farm_gate_pins")
    db.commit()
    assert client.delete("/api/auth/me").status_code == 200
