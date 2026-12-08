"""Farmer profile/onboarding and Pest Radar through the backend (works for phone/email OTP farmers)."""
import time
import uuid

import jwt
from fastapi.testclient import TestClient

from app.auth import deps
from app.main import app

client = TestClient(app)


def H(sub=None, guest=False):
    sub = sub or f"farmer-{uuid.uuid4().hex[:8]}"
    claims = {"sub": sub, "aud": "authenticated", "iss": "agro-ai-local", "exp": int(time.time()) + 3600,
              "email": f"{sub}@example.com"}
    if guest:
        claims["user_metadata"] = {"is_guest": True}
        claims.pop("email")
    return {"Authorization": "Bearer " + jwt.encode(claims, deps.GUEST_SESSION_SECRET, algorithm="HS256")}


PROFILE = {"full_name": "Ravi Kumar", "language": "kn", "state": "Karnataka", "district": "Mandya",
           "taluk": "Maddur", "village": "Kestur", "onboarding_status": "draft",
           "notification_preferences": {"sms": True, "whatsapp": False, "weather_alerts": True}}


def test_requires_sign_in():
    assert client.get("/api/farmer-profile").status_code == 401
    assert client.get("/api/pest-reports?village=Kestur").status_code == 401


def test_otp_farmer_saves_and_reads_profile_and_farms():
    h = H()
    assert client.get("/api/farmer-profile", headers=h).json() == {"profile": None, "farms": []}

    r = client.put("/api/farmer-profile", headers=h, json=PROFILE)
    assert r.status_code == 200, r.text
    assert r.json()["profile"]["village"] == "Kestur"

    farms = {"farms": [{"name": "", "farming_types": ["dryland"], "area_value": 2.5, "area_unit": "acres",
                        "ownership": "own", "irrigation": ["borewell"],
                        "crops": [{"crop_name": "Ragi", "area_value": 1.5, "sown_on": "2026-07-01"}]}]}
    r = client.put("/api/farmer-profile/farms", headers=h, json=farms)
    assert r.status_code == 200, r.text
    saved = r.json()["farms"][0]
    assert saved["id"] and saved["name"] == "Farm 1" and saved["crops"][0]["farm_id"] == saved["id"]

    # Completing onboarding is persisted, so the farmer is not sent back to onboarding next login.
    client.put("/api/farmer-profile", headers=h, json={**PROFILE, "onboarding_status": "complete"})
    got = client.get("/api/farmer-profile", headers=h).json()
    assert got["profile"]["onboarding_status"] == "complete"
    assert got["farms"][0]["crops"][0]["crop_name"] == "Ragi"


def test_profile_is_private_per_user():
    a, b = H(), H()
    client.put("/api/farmer-profile", headers=a, json=PROFILE)
    assert client.get("/api/farmer-profile", headers=b).json()["profile"] is None


def test_strict_validation_blocks_unknown_fields_and_bad_values():
    h = H()
    assert client.put("/api/farmer-profile", headers=h, json={**PROFILE, "role": "admin"}).status_code == 422
    assert client.put("/api/farmer-profile", headers=h, json={**PROFILE, "language": "xx"}).status_code == 422
    bad_date = {"farms": [{"crops": [{"crop_name": "Ragi", "sown_on": "01-07-2026"}]}]}
    assert client.put("/api/farmer-profile/farms", headers=h, json=bad_date).status_code == 422


def test_guest_cannot_save_profile_or_report_but_can_read_pests():
    g = H(sub=f"guest_{uuid.uuid4()}", guest=True)
    assert client.get("/api/farmer-profile", headers=g).json() == {"profile": None, "farms": []}
    assert client.put("/api/farmer-profile", headers=g, json=PROFILE).status_code == 403
    assert client.post("/api/pest-reports", headers=g, json={"crop": "Ragi", "symptom": "Leaf blast spots", "village": "Kestur"}).status_code == 403
    assert client.get("/api/pest-reports?village=Kestur", headers=g).status_code == 200


def test_pest_report_round_trip_hides_reporter_and_rate_limits():
    h = H()
    village = f"Village{uuid.uuid4().hex[:6]}"
    r = client.post("/api/pest-reports", headers=h, json={"crop": "Tomato", "symptom": "Fruit borer holes", "village": village})
    assert r.status_code == 201, r.text
    assert "user_id" not in r.json()
    listed = client.get(f"/api/pest-reports?village={village.lower()}", headers=H()).json()["reports"]
    assert len(listed) == 1 and listed[0]["crop"] == "Tomato" and "user_id" not in listed[0]
    for _ in range(9):
        client.post("/api/pest-reports", headers=h, json={"crop": "Tomato", "symptom": "Fruit borer holes", "village": village})
    r = client.post("/api/pest-reports", headers=h, json={"crop": "Tomato", "symptom": "Fruit borer holes", "village": village})
    assert r.status_code == 429


def test_postgres_migration_module_compiles_and_targets_both_tables():
    # Production runs this only on PostgreSQL, so make sure it at least imports (a syntax error here
    # silently left the tables missing in production).
    import importlib

    mod = importlib.import_module("app.database.farmer_app_migration")
    assert mod.TABLES == ("farmer_app_profiles", "community_pest_reports")
    assert mod.apply_farmer_app_migration.__name__ == "apply_farmer_app_migration"
