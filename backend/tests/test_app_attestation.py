"""General app-only attestation (logistics APIs): no unverified tokens, no built-in secret."""
import hashlib
import hmac
import time

from app.auth import feature_access as fa


def _prod(monkeypatch, strict=True):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("ENFORCE_APP_ATTESTATION", "true" if strict else "false")


def test_fake_app_check_token_is_rejected_even_when_not_strict(monkeypatch):
    _prod(monkeypatch, strict=False)
    ok, reason = fa.verify_app_attestation({"x-firebase-appcheck": "x" * 40})
    assert ok is False
    assert "App Check" in reason


def test_old_hardcoded_secret_no_longer_works(monkeypatch):
    _prod(monkeypatch)
    monkeypatch.delenv("AGRO_MOBILE_HMAC_SECRET", raising=False)
    ts = str(int(time.time()))
    sig = hmac.new(b"agro-mobile-client-sec-2025", ts.encode(), hashlib.sha256).hexdigest()
    ok, _ = fa.verify_app_attestation({"x-agro-app-signature": f"{ts}.{sig}"})
    assert ok is False


def test_configured_hmac_secret_still_verifies(monkeypatch):
    _prod(monkeypatch)
    secret = "s3cret-configured-on-server-only"
    monkeypatch.setenv("AGRO_MOBILE_HMAC_SECRET", secret)
    ts = str(int(time.time()))
    sig = hmac.new(secret.encode(), ts.encode(), hashlib.sha256).hexdigest()
    assert fa.verify_app_attestation({"x-agro-app-signature": f"{ts}.{sig}"}) == (True, "verified_hmac")
    assert fa.verify_app_attestation({"x-agro-app-signature": f"{ts}.{'0' * 64}"})[0] is False


def test_valid_app_check_token_accepted(monkeypatch):
    _prod(monkeypatch)
    monkeypatch.setattr(fa, "_verify_app_check_token", lambda t: (True, "verified_firebase_app_check"))
    assert fa.verify_app_attestation({"x-firebase-appcheck": "signed.jwt.token"}) == (True, "verified_firebase_app_check")


def test_strict_mode_requires_a_credential(monkeypatch):
    _prod(monkeypatch)
    assert fa.verify_app_attestation({})[0] is False
