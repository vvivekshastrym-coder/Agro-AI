"""Tests for Contact Submissions, Anti-Spam Honeypots, Routing and Admin Management."""
import uuid
import time
import jwt
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.auth import deps
from app.database.connection import SessionLocal
from app.database.models import User, UserRole, AdminUser, AdminUserRole, ContactSubmission
from app.services.contact_service import OFFICIAL_COMPANY_EMAIL, CEO_EMAIL

client = TestClient(app)


def _admin_token(uid: str, email: str, role: str = "super_admin"):
    now = int(time.time())
    return jwt.encode(
        {
            "sub": uid,
            "email": email,
            "iss": "agro-ai-local",
            "aud": "authenticated",
            "role": role,
            "sv": 1,
            "aal": "aal2",
            "mfa_verified": True,
            "iat": now,
            "exp": now + 3600,
        },
        deps.GUEST_SESSION_SECRET,
        algorithm="HS256",
    )


def _seed_admin(role: AdminUserRole = AdminUserRole.super_admin):
    uid = f"contact_adm_{uuid.uuid4().hex[:8]}"
    email = f"{uid}@example.com"
    db = SessionLocal()
    db.add(User(id=uid, email=email, full_name=f"Admin {uid}", role=UserRole.farmer, is_active=True, is_verified=True))
    db.add(AdminUser(
        id=str(uuid.uuid4()),
        user_id=uid,
        role=role,
        hierarchy_level="SUPER_ADMIN_HEAD" if role == AdminUserRole.super_admin else "STAFF",
        is_active=True,
        mfa_enforced=True,
        session_version=1,
    ))
    db.commit()
    db.close()
    return uid, email


def test_public_contact_submission_success():
    payload = {
        "full_name": "Ramesh Gowda",
        "email": "ramesh.gowda@example.com",
        "phone": "+91 98450 12345",
        "organization": "Mandya Organic Farmers FPO",
        "enquiry_category": "Farmer Support",
        "subject": "Assistance with Paddy blast diagnosis",
        "message": "We have 15 acres of paddy in Mandya showing spindle-shaped lesions. We would like guidance on organic bio-fungicide remedies.",
        "privacy_consent": True,
    }
    resp = client.post("/api/contact/submit", json=payload)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["success"] is True
    assert data["submission_reference"].startswith("AGRO-CN-")
    assert data["company_contact"] == OFFICIAL_COMPANY_EMAIL
    assert data["category"] == "Farmer Support"

    # Verify stored in DB
    db = SessionLocal()
    sub = db.query(ContactSubmission).filter(ContactSubmission.submission_reference == data["submission_reference"]).first()
    assert sub is not None
    assert sub.full_name == "Ramesh Gowda"
    assert sub.status == "new"
    assert sub.priority == "medium"
    assert sub.privacy_consent is True
    db.close()


def test_public_contact_submission_sanitization():
    payload = {
        "full_name": "<script>alert('xss')</script>Suresh Kumar",
        "email": "suresh.kumar@example.com",
        "phone": "+91 98765 43210",
        "enquiry_category": "Business Partnership",
        "subject": "<b>Partnership Proposal</b>",
        "message": "We represent a biological agri-inputs firm. <a href='http://bad.site'>Click here</a> to review our bio-stimulants catalog.",
        "privacy_consent": True,
    }
    resp = client.post("/api/contact/submit", json=payload)
    assert resp.status_code == 200
    ref = resp.json()["submission_reference"]

    db = SessionLocal()
    sub = db.query(ContactSubmission).filter(ContactSubmission.submission_reference == ref).first()
    assert sub is not None
    assert "<script>" not in sub.full_name
    assert "Suresh Kumar" in sub.full_name
    assert "<b>" not in sub.subject
    assert "<a href" not in sub.message
    assert sub.priority == "high"  # Business Partnership gets high priority
    db.close()


def test_public_contact_submission_validation_errors():
    # 1. Missing privacy consent
    r1 = client.post("/api/contact/submit", json={
        "full_name": "Test User",
        "email": "test@example.com",
        "enquiry_category": "General Enquiry",
        "subject": "Question",
        "message": "Valid message with more than ten chars.",
        "privacy_consent": False,
    })
    assert r1.status_code == 422

    # 2. Invalid email format
    r2 = client.post("/api/contact/submit", json={
        "full_name": "Test User",
        "email": "not-an-email",
        "enquiry_category": "General Enquiry",
        "subject": "Question",
        "message": "Valid message with more than ten chars.",
        "privacy_consent": True,
    })
    assert r2.status_code == 422

    # 3. Invalid category
    r3 = client.post("/api/contact/submit", json={
        "full_name": "Test User",
        "email": "test@example.com",
        "enquiry_category": "Cryptocurrency Investment",
        "subject": "Spam category",
        "message": "Valid message with more than ten chars.",
        "privacy_consent": True,
    })
    assert r3.status_code == 422

    # 4. Message too short
    r4 = client.post("/api/contact/submit", json={
        "full_name": "Test User",
        "email": "test@example.com",
        "enquiry_category": "General Enquiry",
        "subject": "Hi",
        "message": "Short",
        "privacy_consent": True,
    })
    assert r4.status_code == 422


def test_contact_honeypot_spam_trap():
    payload = {
        "full_name": "Spam Bot 3000",
        "email": "spambot@automateddomain.xyz",
        "enquiry_category": "General Enquiry",
        "subject": "Buy cheap goods now",
        "message": "Automated spam message targeting agricultural contact form.",
        "privacy_consent": True,
        "company_fax": "https://spamlink.ru/payload",  # Bot fills out hidden honeypot
    }
    resp = client.post("/api/contact/submit", json=payload)
    assert resp.status_code == 200
    ref = resp.json()["submission_reference"]

    db = SessionLocal()
    sub = db.query(ContactSubmission).filter(ContactSubmission.submission_reference == ref).first()
    assert sub is not None
    assert sub.status == "spam"
    db.close()


def test_contact_duplicate_prevention():
    payload = {
        "full_name": "Kavitha Sharma",
        "email": "kavitha.unique@example.com",
        "enquiry_category": "Technology Collaboration",
        "subject": "University Research Agreement",
        "message": "Proposal for joint AI crop scouting research with University of Agricultural Sciences.",
        "privacy_consent": True,
    }
    r1 = client.post("/api/contact/submit", json=payload)
    assert r1.status_code == 200
    ref1 = r1.json()["submission_reference"]

    # Immediate second submission with identical email & subject
    r2 = client.post("/api/contact/submit", json=payload)
    assert r2.status_code == 200
    ref2 = r2.json()["submission_reference"]
    assert ref1 == ref2
    assert "already received" in r2.json()["message"]


def test_investor_enquiry_routing_flags():
    payload = {
        "full_name": "Venture Agritech Partners",
        "email": "partner@agritechvc.com",
        "organization": "Venture Partners India",
        "enquiry_category": "Investor Enquiry",
        "subject": "Seed Round Investment Proposal",
        "message": "We would like to connect directly with the CEO regarding Agro AI's seed capital expansion.",
        "privacy_consent": True,
    }
    resp = client.post("/api/contact/submit", json=payload)
    assert resp.status_code == 200
    ref = resp.json()["submission_reference"]

    db = SessionLocal()
    sub = db.query(ContactSubmission).filter(ContactSubmission.submission_reference == ref).first()
    assert sub is not None
    assert sub.enquiry_category == "Investor Enquiry"
    assert sub.priority == "high"
    db.close()


def test_admin_contact_stats_and_rbac():
    # Unauthenticated rejected
    r_unauth = client.get("/api/contact/admin/stats")
    assert r_unauth.status_code in (401, 403)

    uid, email = _seed_admin()
    token = _admin_token(uid, email, role="super_admin")
    headers = {"Authorization": f"Bearer {token}"}

    r_stats = client.get("/api/contact/admin/stats", headers=headers)
    assert r_stats.status_code == 200
    stats = r_stats.json()
    assert "total" in stats
    assert "new" in stats
    assert stats["company_email"] == OFFICIAL_COMPANY_EMAIL
    assert stats["ceo_email"] == CEO_EMAIL


def test_admin_contact_lifecycle_and_notes():
    # 1. Create a submission
    payload = {
        "full_name": "Anand Patel",
        "email": "anand.patel@example.com",
        "enquiry_category": "Drone Services Partnership",
        "subject": "DGCA Certified Drone Fleet Partnership",
        "message": "We have 8 agricultural spray drones in North Karnataka and wish to integrate with your mobile services network.",
        "privacy_consent": True,
    }
    r = client.post("/api/contact/submit", json=payload)
    ref = r.json()["submission_reference"]

    uid, email = _seed_admin()
    token = _admin_token(uid, email, role="super_admin")
    headers = {"Authorization": f"Bearer {token}"}

    # 2. List submissions
    r_list = client.get(f"/api/contact/admin/submissions?search={ref}", headers=headers)
    assert r_list.status_code == 200
    items = r_list.json()["items"]
    assert len(items) >= 1
    sub_id = items[0]["id"]

    # 3. Patch status to in_progress
    r_patch = client.patch(
        f"/api/contact/admin/submissions/{sub_id}",
        json={"status": "in_progress", "priority": "high"},
        headers=headers,
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["status"] == "in_progress"
    assert r_patch.json()["priority"] == "high"

    # 4. Add private internal note
    r_note = client.post(
        f"/api/contact/admin/submissions/{sub_id}/notes",
        json={"note": "Verified DGCA remote pilot certification and insurance documents. Good candidate for Hubballi region."},
        headers=headers,
    )
    assert r_note.status_code == 200
    notes = r_note.json()["notes"]
    assert len(notes) >= 1
    assert "DGCA remote pilot certification" in notes[0]["note"]

    # 5. Record official response
    r_resp = client.post(
        f"/api/contact/admin/submissions/{sub_id}/respond",
        json={"channel": "email", "summary": "Sent partner onboarding deck and rate schedule via email."},
        headers=headers,
    )
    assert r_resp.status_code == 200
    assert r_resp.json()["status"] == "responded"
    assert len(r_resp.json()["response_history"]) >= 1

    # 6. Flag as spam
    r_spam = client.post(f"/api/contact/admin/submissions/{sub_id}/spam", headers=headers)
    assert r_spam.status_code == 200
    assert r_spam.json()["status"] == "spam"
