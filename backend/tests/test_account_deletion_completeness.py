"""Account deletion erases the personal data that is not ledger history, and never strips the Super Admin by accident."""
import uuid

from fastapi.testclient import TestClient

from app.main import app
from app.database.connection import SessionLocal
from app.database.models import (AdminUser, AdminUserRole, AIContext, AppLaunchWaitlist, DriverKycDocument, DriverProfile,
                                 FarmerAppProfile, LgLedgerEntry, LogisticsWaitlist, MartAddress, MartCart, MartWaitlist, User, UserRole)
from backend.tests.test_security_privacy_audit import _make_user_token

client = TestClient(app)


def _user(db):
    uid = str(uuid.uuid4())
    email = f"del_{uid[:8]}@example.invalid"
    db.add(User(id=uid, email=email, full_name="To Delete", role=UserRole.farmer, is_active=True))
    db.flush()
    return uid, {"Authorization": f"Bearer {_make_user_token(uid, email)}"}


def test_deletion_erases_addresses_cart_context_profile_waitlists_and_driver_files():
    db = SessionLocal()
    uid, headers = _user(db)
    profile = DriverProfile(id=str(uuid.uuid4()), user_id=uid, full_name="To Delete")
    db.add_all([
        MartAddress(user_id=uid, name="A", phone_e164="+910000000000", line1="x", city="x", district="x", state="x", pincode="560001"),
        MartCart(user_id=uid), AIContext(farmer_id=uid, last_known_lat=1.0, last_known_lon=1.0),
        FarmerAppProfile(user_id=uid, full_name="To Delete"), MartWaitlist(user_id=uid, pincode="560001"),
        LogisticsWaitlist(user_id=uid, phone="+910000000000", wants="driver"),
        AppLaunchWaitlist(user_id=uid, feature_key="transport"), profile,
    ])
    db.flush()
    db.add(DriverKycDocument(driver_id=profile.id, doc_type="licence", storage_key="missing/test.jpg",
                             content_type="image/jpeg", size_bytes=1))
    db.commit()
    pid = profile.id
    db.close()

    assert client.delete("/api/auth/me", headers=headers).status_code == 200

    db = SessionLocal()
    try:
        for model in (MartAddress, MartCart, FarmerAppProfile, MartWaitlist, LogisticsWaitlist, AppLaunchWaitlist, DriverProfile):
            assert db.query(model).filter(model.user_id == uid).count() == 0, model.__name__
        assert db.query(AIContext).filter(AIContext.farmer_id == uid).count() == 0
        assert db.query(DriverKycDocument).filter(DriverKycDocument.driver_id == pid).count() == 0
    finally:
        db.close()


def test_super_admin_cannot_delete_their_own_account_from_the_app():
    db = SessionLocal()
    uid, headers = _user(db)
    db.add(AdminUser(user_id=uid, role=AdminUserRole.super_admin, is_active=True))
    db.commit()
    db.close()

    res = client.delete("/api/auth/me", headers=headers)

    db = SessionLocal()
    try:
        row = db.query(AdminUser).filter(AdminUser.user_id == uid).first()
        state = (res.status_code, db.get(User, uid).is_active, row.is_active)
        db.delete(row)             # leave no Super Admin behind for other tests
        db.commit()
    finally:
        db.close()
    assert state == (409, True, True)


def test_driver_with_money_history_keeps_the_driver_record():
    db = SessionLocal()
    uid, headers = _user(db)
    profile = DriverProfile(id=str(uuid.uuid4()), user_id=uid, full_name="Owes a fee")
    db.add(profile)
    db.flush()
    db.add(LgLedgerEntry(driver_profile_id=profile.id, kind="fee_collected", amount_paise=100, recorded_by=uid))
    db.commit()
    pid = profile.id
    db.close()

    assert client.delete("/api/auth/me", headers=headers).status_code == 200

    db = SessionLocal()
    try:
        assert db.get(DriverProfile, pid) is not None
    finally:
        db.close()
