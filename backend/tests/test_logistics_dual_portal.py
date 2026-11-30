"""Tests for Agro AI Dual Logistics Partner Registration (Individual Drivers & Transport Companies),
Company Multi-Tenant Fleet Portal, Admin Verification, and Farmer Discovery Privacy.
"""
import time
import uuid
import jwt
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database.connection import SessionLocal
from backend.app.database.models import User, UserRole, AdminUser, AdminUserRole
from backend.app.auth import deps

client = TestClient(app)


def _create_user_and_token(role: UserRole = UserRole.farmer, make_admin: bool = False):
    uid = f"test_{uuid.uuid4().hex[:10]}"
    email = f"{uid}@example.com"
    db = SessionLocal()
    try:
        u = User(
            id=uid,
            full_name=f"User {uid}",
            phone=f"9{str(abs(hash(uid)))[:9].ljust(9, '0')}",
            email=email,
            role=role,
            is_active=True,
            is_verified=True,
        )
        db.add(u)
        if make_admin:
            db.add(AdminUser(
                user_id=uid,
                role=AdminUserRole.super_admin,
                hierarchy_level="SUPER_ADMIN_HEAD",
                is_active=True,
                mfa_enforced=False,
            ))
        db.commit()
    finally:
        db.close()
    token = jwt.encode(
        {"sub": uid, "email": email, "iss": "agro-ai-local", "aud": "authenticated", "exp": int(time.time()) + 3600},
        deps.GUEST_SESSION_SECRET,
        algorithm="HS256",
    )
    return uid, {"Authorization": f"Bearer {token}"}


def test_individual_driver_multi_vehicle_registration_and_strict_approval():
    _, admin_hdr = _create_user_and_token(UserRole.admin, make_admin=True)
    mobile = f"98{uuid.uuid4().int % 100000000:08d}"

    payload = {
        "full_name": "Ramesh Kumar",
        "mobile_number": mobile,
        "state": "Karnataka",
        "district": "Mandya",
        "driving_licence_number": "KA0920210099887",
        "licence_expiry": "2032-05-01",
        "dl_document_url": "/uploads/logistics_documents/dl_secret.pdf",
        "vehicles": [
            {
                "registration_number": f"KA09A{uuid.uuid4().hex[:4].upper()}",
                "vehicle_type": "Tractor with trailer",
                "model": "Mahindra Arjun",
                "capacity_value": 3.5,
                "capacity_unit": "tons",
                "rc_document_url": "/uploads/logistics_documents/rc_secret.pdf",
                "insurance_document_url": "/uploads/logistics_documents/ins_secret.pdf",
            },
            {
                "registration_number": f"KA09B{uuid.uuid4().hex[:4].upper()}",
                "vehicle_type": "Mini truck",
                "model": "Tata Ace Gold",
                "capacity_value": 900,
                "capacity_unit": "kg",
            },
        ],
        "operating_districts": ["Mandya", "Mysuru"],
        "goods_carried": ["Vegetables & Fruits", "Sugarcane"],
        "bank_details": {"account_holder": "Ramesh Kumar", "upi_id": "ramesh@upi"},
        "declaration_accepted": True,
    }

    r = client.post("/api/logistics/driver-registration", json=payload)
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["status"] == "pending"
    assert data["partner_type"] == "individual"
    assert data["vehicle_count"] == 2
    app_id = data["application_id"]

    # Status lookup works with correct credentials, fails with wrong mobile
    st_ok = client.get(f"/api/logistics/registration/status?application_id={app_id}&mobile_number={mobile}")
    assert st_ok.status_code == 200
    assert st_ok.json()["status"] == "pending"

    st_bad = client.get(f"/api/logistics/registration/status?application_id={app_id}&mobile_number=9000000000")
    assert st_bad.status_code == 404

    # Must NOT appear in available-drivers before admin approval
    avail_before = client.get("/api/logistics/available-drivers?district=Mandya")
    assert avail_before.status_code == 200
    assert not any(d["driver_name"] == "Ramesh Kumar" for d in avail_before.json()["drivers"])

    # Admin approves the individual driver
    ap = client.post(f"/api/logistics/admin/applications/{app_id}/approve", json={"notes": "All docs verified"}, headers=admin_hdr)
    assert ap.status_code == 200, ap.text
    assert ap.json()["status"] == "approved"

    # Now appears in available-drivers with masked phone and NO private docs/DL/bank info
    avail_after = client.get("/api/logistics/available-drivers?district=Mandya")
    assert avail_after.status_code == 200
    matches = [d for d in avail_after.json()["drivers"] if d["driver_name"] == "Ramesh Kumar"]
    assert len(matches) == 2
    for m in matches:
        assert m["contact_masked"] == f"******{mobile[-4:]}"
        assert "driving_licence_number" not in m
        assert "rc_document_url" not in m
        assert "bank_details" not in m

    # Suspend driver -> immediately disappears from available-drivers
    susp = client.post(f"/api/logistics/admin/applications/{app_id}/suspend", json={"reason": "Expired permit"}, headers=admin_hdr)
    assert susp.status_code == 200
    avail_susp = client.get("/api/logistics/available-drivers?district=Mandya")
    assert not any(d["driver_name"] == "Ramesh Kumar" for d in avail_susp.json()["drivers"])


def test_transport_company_registration_tenant_isolation_and_separate_approvals():
    _, admin_hdr = _create_user_and_token(UserRole.admin, make_admin=True)
    _, owner_a_hdr = _create_user_and_token(UserRole.farmer)
    _, owner_b_hdr = _create_user_and_token(UserRole.farmer)

    cmp_mobile = f"97{uuid.uuid4().int % 100000000:08d}"
    veh1_reg = f"KA01C{uuid.uuid4().hex[:4].upper()}"
    veh2_reg = f"KA01D{uuid.uuid4().hex[:4].upper()}"

    cmp_payload = {
        "company_name": f"Kaveri Fleet {uuid.uuid4().hex[:5]}",
        "business_type": "Private Limited",
        "owner_name": "Suresh Rao",
        "mobile_number": cmp_mobile,
        "email": "ops@kaverifleet.in",
        "address": "12 APMC Yard, Tumakuru",
        "state": "Karnataka",
        "district": "Tumakuru",
        "gstin": "29ABCDE1234F1Z5",
        "vehicles": [
            {"registration_number": veh1_reg, "vehicle_type": "Truck", "capacity_value": 6.0, "capacity_unit": "tons"},
            {"registration_number": veh2_reg, "vehicle_type": "Refrigerated vehicle", "capacity_value": 3.5, "capacity_unit": "tons"},
        ],
        "drivers": [
            {
                "full_name": "Company Driver One",
                "mobile": "9845011122",
                "driving_licence_number": "KA0620190011223",
                "assigned_vehicle_reg": veh1_reg,
            }
        ],
        "declaration_accepted": True,
    }

    r = client.post("/api/logistics/company-registration", json=cmp_payload, headers=owner_a_hdr)
    assert r.status_code == 201, r.text
    res = r.json()
    app_id = res["application_id"]
    company_id = res["company_id"]
    assert res["status"] == "pending"

    # Company A owner can view their fleet
    my_fleet = client.get("/api/logistics/company/my-fleet", headers=owner_a_hdr)
    assert my_fleet.status_code == 200
    assert my_fleet.json()["company"]["id"] == company_id
    assert len(my_fleet.json()["vehicles"]) == 2

    # Company B owner CANNOT add vehicles or drivers to Company A (403 Tenant Isolation)
    veh3_reg = f"KA01E{uuid.uuid4().hex[:4].upper()}"
    cross_add = client.post(
        f"/api/logistics/company/{company_id}/vehicles",
        json={"registration_number": veh3_reg, "vehicle_type": "Lorry", "capacity_value": 10.0, "capacity_unit": "tons"},
        headers=owner_b_hdr,
    )
    assert cross_add.status_code == 403

    # Company A owner CANNOT approve their own company, vehicle, or driver (403)
    self_approve = client.post(f"/api/logistics/admin/applications/{app_id}/approve", json={}, headers=owner_a_hdr)
    assert self_approve.status_code == 403

    # Company A owner adds a second driver -> starts pending
    add_drv = client.post(
        f"/api/logistics/company/{company_id}/drivers",
        json={
            "full_name": "Company Driver Two",
            "mobile": "9845033344",
            "driving_licence_number": "KA0620200044556",
            "assigned_vehicle_reg": veh2_reg,
        },
        headers=owner_a_hdr,
    )
    assert add_drv.status_code == 201
    assert add_drv.json()["verification_status"] == "pending"

    # Admin approves the company itself (without approving fleet yet)
    ap_cmp = client.post(
        f"/api/logistics/admin/applications/{app_id}/approve",
        json={"notes": "Company docs verified", "approve_all_fleet": False},
        headers=admin_hdr,
    )
    assert ap_cmp.status_code == 200

    # Still NOT visible in available-drivers because vehicles & drivers are still pending
    avail_none = client.get("/api/logistics/available-drivers?district=Tumakuru")
    assert not any(d.get("company_name") == cmp_payload["company_name"] for d in avail_none.json()["drivers"])

    # Admin inspects detail & approves ONLY veh1 and Driver One
    det = client.get(f"/api/logistics/admin/applications/{app_id}", headers=admin_hdr).json()
    v1_id = next(v["id"] for v in det["fleet_vehicles"] if v["registration_number"] == veh1_reg)
    d1_id = next(d["id"] for d in det["company_drivers"] if d["full_name"] == "Company Driver One")

    assert client.post(f"/api/logistics/admin/vehicles/{v1_id}/decision", json={"decision": "approve"}, headers=admin_hdr).status_code == 200
    assert client.post(f"/api/logistics/admin/company-drivers/{d1_id}/decision", json={"decision": "approve"}, headers=admin_hdr).status_code == 200

    # Now ONLY Driver One appears for Tumakuru; Driver Two remains hidden
    avail_one = client.get("/api/logistics/available-drivers?district=Tumakuru").json()["drivers"]
    comp_drivers = [d for d in avail_one if d.get("company_name") == cmp_payload["company_name"]]
    assert len(comp_drivers) == 1
    assert comp_drivers[0]["driver_name"] == "Company Driver One"
    assert comp_drivers[0]["vehicle_type"] == "Truck"
    assert "driving_licence_number" not in comp_drivers[0]

    # Audit trail contains submitted + company approve + vehicle approve + driver approve
    det_after = client.get(f"/api/logistics/admin/applications/{app_id}", headers=admin_hdr).json()
    actions = [a["action"] for a in det_after["audit_logs"]]
    assert "submitted" in actions
    assert "approve" in actions
