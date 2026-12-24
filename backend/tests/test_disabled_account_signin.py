"""A disabled or banned account must stay disabled after a one-time-code sign-in."""
from app.database import models as m
from app.database.connection import SessionLocal
from test_otp_verification_and_linking import client, auth_router, _rand_email


def test_email_code_sign_in_does_not_restore_a_banned_account(monkeypatch):
    codes = []

    async def fake_send(addr, code):
        codes.append(code)
        return {"success": True, "delegated_verify": False, "status": "delivered"}

    monkeypatch.setattr(auth_router, "send_email_otp", fake_send)
    email = _rand_email()

    def sign_in():
        client.post("/api/auth/email-otp/send", json={"email": email})
        return client.post("/api/auth/email-otp/verify", json={"email": email, "otp": codes[-1]})

    assert sign_in().status_code == 200
    db = SessionLocal()
    user = db.query(m.User).filter(m.User.email == email).first()
    user.is_active, user.account_status = False, "banned"
    db.query(m.EmailOtpRecord).delete()
    db.commit()
    auth_router._OTP_STORE.clear()

    sign_in()
    db.expire_all()
    assert db.query(m.User).filter(m.User.email == email).first().is_active is False
    db.close()
