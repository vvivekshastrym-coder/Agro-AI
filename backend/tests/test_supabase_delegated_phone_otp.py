"""Codes created by Supabase Auth must also work for driver, company-owner and seller phone checks."""
import time

import pytest
from fastapi import HTTPException

from app.database.connection import SessionLocal
from app.database.models import PhoneOtpRecord
from app.routers import auth as auth_router
from app.routers import drivers

PHONE = "9812345670"


def _pending(db):
    db.query(PhoneOtpRecord).filter(PhoneOtpRecord.phone == PHONE).delete()
    db.add(PhoneOtpRecord(phone=PHONE, otp_hash="SUPABASE_DELEGATED", expires_at=time.time() + 300,
                          last_sent_at=time.time(), window_start=time.time(), send_count=1, attempts=0, locked_until=0.0))
    db.commit()
    auth_router._OTP_STORE.pop(PHONE, None)


@pytest.mark.parametrize("supabase_says", [True, False])
def test_delegated_code_is_checked_by_supabase(monkeypatch, supabase_says):
    asked = []
    monkeypatch.setattr(drivers, "verify_via_supabase_auth_phone_sync",
                        lambda digits, otp: asked.append((digits, otp)) or supabase_says)
    db = SessionLocal()
    try:
        _pending(db)
        if supabase_says:
            drivers.consume_phone_otp(db, f"+91{PHONE}", "123456")
            db.commit()
            assert db.query(PhoneOtpRecord).filter(PhoneOtpRecord.phone == PHONE).first() is None
        else:
            with pytest.raises(HTTPException):
                drivers.consume_phone_otp(db, f"+91{PHONE}", "123456")
        assert asked == [(PHONE, "123456")]
    finally:
        db.close()
