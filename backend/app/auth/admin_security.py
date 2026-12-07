"""Zero-trust security primitives for the /admin console and every /api/admin/* endpoint.

Layers implemented here (see ADMIN_SECURITY_AUDIT.md for the full threat model):

* real client IP / geo capture behind Vercel or another trusted proxy
* optional network allow-list (ADMIN_ALLOWED_IPS)
* HttpOnly + Secure + SameSite=Strict session cookie with a sliding idle timeout
* double-submit CSRF token + Origin check for cookie-authenticated state-changing requests
* RFC 6238 TOTP (stdlib only) with encrypted-at-rest secrets and replay protection
* shared (database-backed) failed-attempt counters so lockouts hold across serverless instances
* the ASGI "gate" that answers 404 to anything that is not a fully verified, active administrator
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import logging
import os
import secrets
import struct
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote, unquote, urlparse

import jwt
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from .deps import GUEST_SESSION_SECRET, verify_supabase_token

logger = logging.getLogger(__name__)

ADMIN_SESSION_COOKIE = "agro_admin_session"
ADMIN_CSRF_COOKIE = "agro_admin_csrf"
CSRF_HEADER = "x-csrf-token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# Endpoints that must stay reachable without an admin session. Each enforces its own throttling.
PUBLIC_ADMIN_PATHS = frozenset({
    "/api/admin/login",
    "/api/admin/request-access",
    "/api/admin/mfa/verify",
    "/api/admin/mfa/enroll/start",
    "/api/admin/mfa/enroll/confirm",
    "/api/admin/logout",
})
# Capability URLs authenticated by a short-lived HMAC token in the query string (used by <img>/<a>).
PUBLIC_ADMIN_PREFIXES = ("/api/admin/mandi/evidence/file/",)


def _truthy(value: Optional[str]) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def is_production() -> bool:
    return (
        os.getenv("ENVIRONMENT", "development").strip().lower() in ("production", "prod")
        or os.getenv("VERCEL_ENV", "").strip().lower() in ("production", "preview")
        or bool(os.getenv("VERCEL"))
    )


# ─────────────────────────────── client IP / geo ───────────────────────────────

def _valid_ip(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    candidate = value.strip().strip("[]")
    if candidate.count(":") == 1 and "." in candidate:  # ipv4:port
        candidate = candidate.rsplit(":", 1)[0]
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def _behind_trusted_proxy() -> bool:
    return bool(os.getenv("VERCEL")) or _truthy(os.getenv("TRUST_PROXY_HEADERS"))


def get_client_ip(request: Optional[Request]) -> Optional[str]:
    """Best-effort real client IP.

    Forwarding headers are honoured ONLY when running behind a proxy we control (Vercel sets them
    itself and overwrites client-supplied values; set TRUST_PROXY_HEADERS=1 for another proxy).
    Direct connections can never spoof their address with a header.
    """
    if request is None:
        return None
    headers = request.headers
    if _behind_trusted_proxy():
        for name in ("x-vercel-forwarded-for", "x-real-ip"):
            ip = _valid_ip((headers.get(name) or "").split(",")[0])
            if ip:
                return ip
        if _truthy(os.getenv("ADMIN_TRUST_CF_HEADER")):
            ip = _valid_ip(headers.get("cf-connecting-ip"))
            if ip:
                return ip
        for part in (headers.get("x-forwarded-for") or "").split(","):
            ip = _valid_ip(part)
            if ip:
                return ip
    return _valid_ip(request.client.host) if request.client else None


def get_geo(request: Optional[Request]) -> Dict[str, str]:
    """Coarse geo-metadata supplied by the edge (Vercel / Cloudflare). Empty when unavailable."""
    if request is None:
        return {}
    h = request.headers
    geo = {
        "country": h.get("x-vercel-ip-country") or h.get("cf-ipcountry") or "",
        "region": h.get("x-vercel-ip-country-region") or "",
        "city": unquote(h.get("x-vercel-ip-city") or ""),
    }
    return {k: v[:60] for k, v in geo.items() if v}


def audit_request_context(request: Optional[Request]) -> Tuple[Optional[str], Optional[str], Dict[str, str]]:
    """(ip, user_agent, geo) for audit rows. Real IPs are stored for admin security logs unless
    ADMIN_AUDIT_STORE_RAW_IP=false, in which case a keyed, non-reversible token is stored."""
    ip = get_client_ip(request)
    if ip and os.getenv("ADMIN_AUDIT_STORE_RAW_IP", "true").strip().lower() in ("0", "false", "no", "off"):
        from .privacy import redact_ip
        ip = redact_ip(ip)
    ua = (request.headers.get("user-agent") if request is not None else None) or None
    return ip, (ua[:255] if ua else None), get_geo(request)


def admin_ip_allowed(request: Request) -> bool:
    """ADMIN_ALLOWED_IPS="203.0.113.7,198.51.100.0/24,2001:db8::/32". Unset = allow all.
    Set but unparsable = deny all (fail closed)."""
    raw = os.getenv("ADMIN_ALLOWED_IPS", "").strip()
    if not raw:
        return True
    ip = get_client_ip(request)
    if not ip:
        return False
    addr = ipaddress.ip_address(ip)
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        try:
            if addr in ipaddress.ip_network(item, strict=False):
                return True
        except ValueError:
            logger.warning("Ignoring invalid ADMIN_ALLOWED_IPS entry")
    return False


# ─────────────────────────────── cookies / CSRF ────────────────────────────────

def session_idle_seconds() -> int:
    """Idle timeout for admin sessions (default 20 min, clamped to 5–30 min)."""
    try:
        value = int(os.getenv("ADMIN_SESSION_IDLE_SECONDS", "1200"))
    except ValueError:
        value = 1200
    return max(300, min(value, 1800))


def session_absolute_seconds() -> int:
    try:
        return max(900, int(os.getenv("ADMIN_SESSION_MAX_SECONDS", "28800")))
    except ValueError:
        return 28800


def _cookie_secure(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").split(",")[0].strip().lower()
    return proto == "https" or is_production()


def set_session_cookies(response: Response, request: Request, token: str, csrf: Optional[str] = None) -> str:
    csrf = csrf or secrets.token_urlsafe(32)
    secure = _cookie_secure(request)
    max_age = session_idle_seconds()
    response.set_cookie(
        ADMIN_SESSION_COOKIE, token, max_age=max_age, httponly=True, secure=secure,
        samesite="strict", path="/api/admin",
    )
    # Readable by the SPA (double-submit); useless without the HttpOnly session cookie.
    response.set_cookie(
        ADMIN_CSRF_COOKIE, csrf, max_age=max_age, httponly=False, secure=secure,
        samesite="strict", path="/",
    )
    return csrf


def clear_session_cookies(response: Response) -> None:
    response.delete_cookie(ADMIN_SESSION_COOKIE, path="/api/admin")
    response.delete_cookie(ADMIN_CSRF_COOKIE, path="/")


def _origin_allowed(request: Request) -> bool:
    origin = request.headers.get("origin")
    if not origin:
        ref = request.headers.get("referer")
        if not ref:
            return False
        parsed = urlparse(ref)
        origin = f"{parsed.scheme}://{parsed.netloc}"
    netloc = urlparse(origin).netloc.lower()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip().lower()
    if netloc and netloc == host:
        return True
    extra = {urlparse(o.strip()).netloc.lower() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()}
    return netloc in extra


def csrf_valid(request: Request) -> bool:
    cookie = request.cookies.get(ADMIN_CSRF_COOKIE) or ""
    header = request.headers.get(CSRF_HEADER) or ""
    return bool(cookie and header and hmac.compare_digest(cookie, header)) and _origin_allowed(request)


# ──────────────────────────────── TOTP (RFC 6238) ──────────────────────────────

def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def totp_code(secret_b32: str, step: int) -> str:
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f"{value:06d}"


def verify_totp(secret_b32: str, code: str, last_step: int = 0, now: Optional[float] = None) -> Optional[int]:
    """Returns the accepted time-step, or None. A step at or before last_step is a replay."""
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(code) != 6:
        return None
    current = int((now if now is not None else time.time()) // 30)
    for offset in (0, -1, 1):
        step = current + offset
        if step <= int(last_step or 0):
            continue
        if hmac.compare_digest(totp_code(secret_b32, step), code):
            return step
    return None


def otpauth_uri(email: str, secret_b32: str) -> str:
    issuer = "Agro AI Admin"
    return (
        f"otpauth://totp/{quote(issuer)}:{quote(email or 'admin')}"
        f"?secret={secret_b32}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"
    )


def _fernet():
    from cryptography.fernet import Fernet
    key = hashlib.sha256(b"agro-admin-totp-v1:" + GUEST_SESSION_SECRET.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_secret(plain: str) -> str:
    return _fernet().encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str) -> Optional[str]:
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except Exception:
        return None


def mfa_required_for_admins() -> bool:
    """MFA is mandatory in production unless explicitly disabled with ADMIN_MFA_REQUIRED=false."""
    flag = os.getenv("ADMIN_MFA_REQUIRED", "").strip().lower()
    if flag in ("0", "false", "no", "off"):
        return False
    if flag in ("1", "true", "yes", "on"):
        return True
    return is_production()


# Short-lived tokens that bridge "password OK" → "second factor OK". They use a different issuer /
# audience from session tokens, so they can never be replayed as a session.
_CHALLENGE_ISS = "agro-ai-admin-challenge"


def create_challenge_token(user_id: str, purpose: str, ttl: int = 300) -> str:
    now = int(time.time())
    return jwt.encode(
        {"sub": user_id, "iss": _CHALLENGE_ISS, "aud": "admin-challenge", "purpose": purpose,
         "iat": now, "exp": now + ttl, "jti": uuid.uuid4().hex},
        GUEST_SESSION_SECRET, algorithm="HS256",
    )


def read_challenge_token(token: str, purpose: str) -> Optional[str]:
    try:
        claims = jwt.decode(token, GUEST_SESSION_SECRET, algorithms=["HS256"], audience="admin-challenge",
                            issuer=_CHALLENGE_ISS, options={"require": ["exp", "sub", "purpose"]})
    except jwt.PyJWTError:
        return None
    return claims["sub"] if claims.get("purpose") == purpose else None


# ─────────────────────── shared failed-attempt counters (DB) ───────────────────────

def _bucket(scope: str, key: str) -> str:
    return f"adm:{scope}:{hashlib.sha256(key.encode('utf-8')).hexdigest()[:40]}"


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def lockout_remaining(db: Session, scope: str, key: str, limit: int, window: int) -> int:
    """Seconds left on a lockout (0 = not locked)."""
    from ..database.models import ApiRateLimit
    try:
        row = db.query(ApiRateLimit).filter(ApiRateLimit.bucket_key == _bucket(scope, key)).first()
    except Exception:
        db.rollback()
        return 0
    if not row or row.hit_count < limit:
        return 0
    left = window - (datetime.now(timezone.utc) - _aware(row.window_start)).total_seconds()
    return max(0, int(left))


def record_failure(db: Session, scope: str, key: str, window: int) -> int:
    """Count one failed attempt in a fixed window; returns the new count."""
    from ..database.models import ApiRateLimit
    now = datetime.now(timezone.utc)
    bucket = _bucket(scope, key)
    try:
        row = db.query(ApiRateLimit).filter(ApiRateLimit.bucket_key == bucket).first()
        if row and (now - _aware(row.window_start)).total_seconds() < window:
            row.hit_count += 1
        elif row:
            row.window_start, row.hit_count = now, 1
        else:
            row = ApiRateLimit(bucket_key=bucket, window_start=now, hit_count=1)
            db.add(row)
        db.commit()
        return row.hit_count
    except Exception:
        db.rollback()
        return 0


def clear_failures(db: Session, scope: str, key: str) -> None:
    from ..database.models import ApiRateLimit
    try:
        db.query(ApiRateLimit).filter(ApiRateLimit.bucket_key == _bucket(scope, key)).delete(synchronize_session=False)
        db.commit()
    except Exception:
        db.rollback()


LOGIN_WINDOW = int(os.getenv("ADMIN_LOGIN_LOCKOUT_SECONDS", "900"))
LOGIN_MAX_PER_ACCOUNT = int(os.getenv("ADMIN_LOGIN_MAX_ATTEMPTS", "5"))
LOGIN_MAX_PER_IP = int(os.getenv("ADMIN_LOGIN_MAX_ATTEMPTS_PER_IP", "20"))
PROBE_MAX_PER_IP = int(os.getenv("ADMIN_PROBE_MAX_ATTEMPTS", "5"))


def throttled_response(seconds: int) -> JSONResponse:
    minutes = max(1, (seconds + 59) // 60)
    return JSONResponse(
        status_code=429,
        content={"detail": {"error": {"code": "RATE_LIMITED",
                                      "message": f"Too many failed attempts. Try again in {minutes} minute(s)."}}},
        headers={"Retry-After": str(max(1, seconds))},
    )


# ───────────────────────────── MFA factor storage ─────────────────────────────

_FACTOR_TABLE_READY = False


def ensure_admin_security_tables(db: Session) -> None:
    global _FACTOR_TABLE_READY
    if _FACTOR_TABLE_READY:
        return
    from ..database.models import AdminMfaFactor
    try:
        AdminMfaFactor.__table__.create(bind=db.get_bind(), checkfirst=True)
        _FACTOR_TABLE_READY = True
    except Exception as exc:  # pragma: no cover - surfaced by the first MFA call instead
        logger.error("Could not ensure admin_mfa_factors table: %s", exc)


def get_factor(db: Session, user_id: str):
    from ..database.models import AdminMfaFactor
    ensure_admin_security_tables(db)
    return db.query(AdminMfaFactor).filter(AdminMfaFactor.user_id == user_id).first()


# ───────────────────────────────── the gate ─────────────────────────────────────

def _not_found() -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": "Not Found"},
                        headers={"Cache-Control": "no-store, private", "Pragma": "no-cache"})


def _normalise(path: str) -> str:
    path = (path or "/").lower()
    return path.rstrip("/") or "/"


def _extract_token(request: Request) -> Tuple[Optional[str], bool]:
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer ") and auth[7:].strip():
        return auth[7:].strip(), False
    cookie = request.cookies.get(ADMIN_SESSION_COOKIE)
    return (cookie, True) if cookie else (None, False)


def strict_local_sessions() -> bool:
    """Production-like environments accept ONLY locally issued, revocable admin tokens (cookie or
    bearer). Provider tokens (Supabase / Google / Firebase / guest) carry no session version, so a
    stolen one could never be revoked and would also skip cookie, CSRF and MFA handling.
    Dev/test default is lenient so existing fixtures keep working; ADMIN_REQUIRE_LOCAL_SESSION=true forces it."""
    flag = os.getenv("ADMIN_REQUIRE_LOCAL_SESSION", "").strip().lower()
    if flag in ("0", "false", "no", "off"):
        return False
    return is_production() or flag in ("1", "true", "yes", "on")


def _claims_if_valid_admin_token(token: str) -> Optional[dict]:
    """Cryptographic verification of a locally issued admin token (never a Supabase/guest token)."""
    try:
        claims = verify_supabase_token(token)
    except Exception:
        return None
    if claims.get("iss") != "agro-ai-local" or claims.get("sv") is None:
        return None
    return claims


async def admin_gate(request: Request, call_next):
    """Zero-trust middleware for /admin and /api/admin.

    Anything that is not a fully verified, active administrator receives a bare 404 so route
    existence cannot be enumerated. Fine-grained RBAC still happens in require_admin().
    """
    path = _normalise(request.url.path)
    is_api = path == "/api/admin" or path.startswith("/api/admin/")
    is_shell = path == "/admin" or path.startswith("/admin/") or path.startswith("/admin-console")
    if not (is_api or is_shell) or request.method == "OPTIONS":
        return await call_next(request)

    if not admin_ip_allowed(request):
        return _not_found()
    if is_shell:
        return await call_next(request)
    if path in PUBLIC_ADMIN_PATHS or path.startswith(PUBLIC_ADMIN_PREFIXES):
        return await call_next(request)

    token, via_cookie = _extract_token(request)
    if not token:
        return _not_found()  # nothing to verify: cheap 404, never counted against legitimate visitors

    from ..database.connection import SessionLocal
    from ..database.models import AdminUser

    ip = get_client_ip(request) or "unknown"
    passthrough = False
    db = SessionLocal()
    try:
        locked = lockout_remaining(db, "probe_ip", ip, PROBE_MAX_PER_IP, LOGIN_WINDOW)
        if locked:
            return throttled_response(locked)

        claims = _claims_if_valid_admin_token(token)
        if claims is None and not via_cookie and not strict_local_sessions():
            # Dev/test only: provider-issued bearer tokens are still authorised downstream by
            # require_admin(), which answers 404 unless an active AdminUser record exists.
            passthrough = True
        admin = None
        if claims:
            admin = db.query(AdminUser).filter(
                AdminUser.user_id == claims.get("sub"), AdminUser.is_active == True  # noqa: E712
            ).first()
            if admin and int(claims["sv"]) != int(getattr(admin, "session_version", 1) or 1):
                admin = None  # revoked ("token_version" bump)
        if not admin and not passthrough:
            record_failure(db, "probe_ip", ip, LOGIN_WINDOW)
            response = _not_found()
            if via_cookie:
                clear_session_cookies(response)
            return response
        if admin:
            claims_iat = int(claims.get("iat") or 0)
            claims_abs = int(claims.get("abs") or 0)
            admin_role, admin_user_id, admin_email = admin.role.value, admin.user_id, claims.get("email")
            admin_sv = int(admin.session_version or 1)
            admin_name = (claims.get("user_metadata") or {}).get("full_name")
            mfa_ok = bool(claims.get("mfa_verified"))
    finally:
        db.close()  # released BEFORE the request is handled downstream

    if passthrough:
        return await call_next(request)

    if via_cookie:
        if request.method not in SAFE_METHODS and not csrf_valid(request):
            return JSONResponse(
                status_code=403,
                content={"detail": {"error": {"code": "CSRF_FAILED", "message": "Request verification failed."}}},
            )
        # Hand the verified credential to the existing dependencies as a normal bearer token.
        request.scope["headers"] = [
            (k, v) for k, v in request.scope["headers"] if k.lower() != b"authorization"
        ] + [(b"authorization", f"Bearer {token}".encode("latin-1"))]

    response = await call_next(request)

    # Sliding idle timeout: re-issue at most once a minute, never beyond the absolute lifetime.
    if via_cookie and response.status_code < 400 and path != "/api/admin/logout":
        now = int(time.time())
        if now - claims_iat >= 60:
            from ..routers.admin import create_admin_jwt
            fresh = create_admin_jwt(
                admin_user_id, admin_email or "", admin_name, admin_role,
                session_version=admin_sv, mfa_verified=mfa_ok,
                abs_expires_at=claims_abs or (claims_iat + session_absolute_seconds()),
            )
            set_session_cookies(response, request, fresh, request.cookies.get(ADMIN_CSRF_COOKIE))
    return response
