"""Authentication dependencies: verify Supabase access tokens on the trusted backend."""
import logging
import os
import secrets
from typing import Optional

import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from jwt import PyJWKClient
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import User, UserRole

logger = logging.getLogger(__name__)

_jwks_client: Optional[PyJWKClient] = None
_google_jwks_client: Optional[PyJWKClient] = None
_configured_session_secret = (
    os.getenv("SERVER_SESSION_SECRET", "").strip()
    or os.getenv("SUPABASE_JWT_SECRET", "").strip()
    or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
)
if len(_configured_session_secret) < 32:
    # SECURITY: never fall back to a constant that ships in source code — anyone reading the repo
    # could forge HS256 session/admin tokens for any user id. Use an unguessable per-process key
    # instead: sessions do not survive restarts, but tokens can never be forged.
    logger.critical(
        "SERVER_SESSION_SECRET is missing or shorter than 32 chars; using an ephemeral random "
        "signing key. Set SERVER_SESSION_SECRET (>=32 random chars) in the deployment environment."
    )
    _configured_session_secret = secrets.token_urlsafe(48)
GUEST_SESSION_SECRET = _configured_session_secret
ALLOWED_GOOGLE_CLIENT_IDS = {
    client_id.strip()
    for client_id in os.getenv("GOOGLE_CLIENT_IDS", os.getenv("GOOGLE_CLIENT_ID", "")).split(",")
    if client_id.strip()
}


def _unauthorized(code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"error": {"code": code, "message": message}},
        headers={"WWW-Authenticate": "Bearer"},
    )


def _get_jwks_client() -> PyJWKClient:
    global _jwks_client
    url = os.getenv("SUPABASE_JWKS_URL", "").strip()
    if not url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": {"code": "AUTH_NOT_CONFIGURED",
                              "message": "Server authentication is not configured (SUPABASE_JWKS_URL missing)."}},
        )
    if _jwks_client is None:
        _jwks_client = PyJWKClient(url, cache_keys=True, lifespan=3600, timeout=5)
    return _jwks_client


def _get_google_jwks_client() -> PyJWKClient:
    global _google_jwks_client
    if _google_jwks_client is None:
        _google_jwks_client = PyJWKClient(
            "https://www.googleapis.com/oauth2/v3/certs",
            cache_keys=True,
            lifespan=3600,
            timeout=5,
        )
    return _google_jwks_client


_firebase_jwks_client = None
FIREBASE_PROJECT_ID = os.getenv("FIREBASE_PROJECT_ID", "gen-lang-client-0224945015")


def _get_firebase_jwks_client() -> PyJWKClient:
    global _firebase_jwks_client
    if _firebase_jwks_client is None:
        _firebase_jwks_client = PyJWKClient(
            "https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com",
            cache_keys=True,
            lifespan=3600,
            timeout=5,
        )
    return _firebase_jwks_client


def verify_supabase_token(token: str) -> dict:
    """Return verified claims or raise 401. Never returns unverified data."""
    legacy_secret = os.getenv("SUPABASE_JWT_SECRET", "").strip()
    try:
        try:
            unverified = jwt.decode(token, options={"verify_signature": False})
        except Exception:
            unverified = {}

        iss = unverified.get("iss", "")
        if iss in ("https://accounts.google.com", "accounts.google.com"):
            # Google signs ID tokens with RS256 only; never take the algorithm from the token.
            key = _get_google_jwks_client().get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                options={
                    "require": ["exp", "sub", "aud", "iss"],
                    "verify_aud": False,  # validated against the explicit allowlist below
                },
            )
            aud_val = claims.get("aud", "")
            aud_str = aud_val[0] if isinstance(aud_val, list) and aud_val else str(aud_val)
            # Only OAuth clients owned by Agro AI. Never accept tokens minted for arbitrary
            # third-party Google clients (token replay / confused-deputy).
            is_valid_client = (
                (aud_str in ALLOWED_GOOGLE_CLIENT_IDS) or
                (aud_str.startswith("390368260977-") and aud_str.endswith(".apps.googleusercontent.com"))
            )
            if not is_valid_client:
                raise _unauthorized("INVALID_TOKEN", "Invalid Google token audience.")
            claims["user_metadata"] = {
                "full_name": claims.get("name"),
                "name": claims.get("name"),
                "avatar_url": claims.get("picture"),
            }
            return claims

        firebase_iss = f"https://securetoken.google.com/{FIREBASE_PROJECT_ID}"
        if iss == firebase_iss:
            key = _get_firebase_jwks_client().get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=FIREBASE_PROJECT_ID,
                issuer=firebase_iss,
                options={"require": ["exp", "sub", "aud", "iss"]},
            )
            claims["user_metadata"] = {
                "full_name": claims.get("name"),
                "name": claims.get("name"),
                "avatar_url": claims.get("picture"),
            }
            return claims

        if iss == "agro-ai-local":
            header = jwt.get_unverified_header(token)
            alg = header.get("alg", "")
            if alg != "HS256":
                raise _unauthorized("INVALID_TOKEN", "Unsupported token algorithm.")
            claims = jwt.decode(
                token,
                GUEST_SESSION_SECRET,
                algorithms=["HS256"],
                audience="authenticated",
                options={
                    "require": ["exp", "sub", "iss"],
                },
            )
            return claims

        header = jwt.get_unverified_header(token)
        alg = header.get("alg", "")
        if alg == "HS256":
            if not legacy_secret:
                raise _unauthorized("INVALID_TOKEN", "HS256 tokens are not accepted by this server.")
            key = legacy_secret
        elif alg in ("ES256", "RS256"):
            key = _get_jwks_client().get_signing_key_from_jwt(token).key
        else:  # includes 'none'
            raise _unauthorized("INVALID_TOKEN", "Unsupported token algorithm.")
        claims = jwt.decode(
            token,
            key,
            algorithms=[alg],
            audience="authenticated",
            options={
                "require": ["exp", "sub"],
            },
        )
    except HTTPException:
        raise
    except jwt.ExpiredSignatureError:
        raise _unauthorized("TOKEN_EXPIRED", "Session expired. Please sign in again.")
    except (jwt.PyJWTError, ValueError) as exc:
        logger.warning("Rejected invalid token: %s", type(exc).__name__)
        raise _unauthorized("INVALID_TOKEN", "Invalid authentication token.")
    except Exception as exc:  # JWKS fetch/network failure
        logger.error("Token verification infrastructure failure: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": {"code": "AUTH_PROVIDER_UNAVAILABLE",
                              "message": "Could not verify session right now. Please retry."}},
        )
    return claims


_THIRD_PARTY_ISSUERS = ("https://accounts.google.com", "accounts.google.com", "https://securetoken.google.com/")


def _email_is_verified(claims: dict) -> bool:
    """Whether the token's email may be trusted to find/link an existing account.

    Google/Firebase tokens must carry email_verified=true (Firebase permits unverified
    email/password sign-ups). Tokens from our own Supabase project and server-minted
    `agro-ai-local` tokens are trusted: Supabase issues sessions only for confirmed
    emails when "Confirm email" is enabled (see SECURITY_REPORT.md manual steps)."""
    iss = str(claims.get("iss") or "")
    if not iss.startswith(_THIRD_PARTY_ISSUERS):
        return True
    meta = claims.get("user_metadata") or {}
    for v in (claims.get("email_verified"), meta.get("email_verified")):
        if v is True or (isinstance(v, str) and v.lower() == "true"):
            return True
    return False


async def get_current_user(
    request: Request,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise _unauthorized("MISSING_TOKEN", "Authentication required.")
    claims = verify_supabase_token(authorization[7:].strip())
    uid = claims["sub"]

    user = db.query(User).filter(User.id == uid).first()
    meta = claims.get("user_metadata") or {}
    app_meta = claims.get("app_metadata") or {}
    iss = str(claims.get("iss") or "")
    is_google_token = iss in ("https://accounts.google.com", "accounts.google.com") or (
        app_meta.get("provider") == "google"
    ) or ("google" in (app_meta.get("providers") or []))
    is_guest_token = bool(meta.get("is_guest"))

    email = (claims.get("email") or "").strip().lower() or None
    if email and email.endswith("@farmer.agroai.in"):
        email = None
    phone = claims.get("phone") or None
    if email and not _email_is_verified(claims):
        # SECURITY: an unverified email must never be used to find/link an existing account,
        # otherwise anyone could sign up elsewhere with a victim's address and take it over.
        email = None

    if user is None and is_google_token:
        user = db.query(User).filter(User.google_sub == uid).first()
    if user is None and email:
        user = db.query(User).filter(User.email == email).first()
    if user is None and phone:
        from ..services.sms_service import normalize_indian_phone
        norm_p = normalize_indian_phone(phone) or phone
        user = db.query(User).filter(User.phone.in_([phone, norm_p, f"+91{norm_p}"])).first()

    import datetime as _dt
    now_utc = _dt.datetime.now(_dt.timezone.utc)

    if user is not None:
        # Existing account found; sync verified identity metadata if missing
        updated = False
        full_name = meta.get("full_name") or meta.get("name")
        if not user.full_name and full_name:
            user.full_name = full_name
            updated = True
        if not user.avatar_url and meta.get("avatar_url"):
            user.avatar_url = meta.get("avatar_url")
            updated = True
        if email and getattr(user, "email_verified_at", None) is None and not is_guest_token:
            user.email_verified_at = now_utc
            updated = True
        if phone and getattr(user, "phone_verified_at", None) is None and not is_guest_token:
            user.phone_verified_at = now_utc
            updated = True
        if is_google_token and not getattr(user, "google_sub", None):
            user.google_sub = uid
            updated = True
        if not getattr(user, "auth_provider", None):
            user.auth_provider = "guest" if is_guest_token else ("google" if is_google_token else ("phone_otp" if phone else "email_otp"))
            updated = True
        if not user.is_verified and (email or phone) and not is_guest_token:
            user.is_verified = True
            updated = True
        if updated:
            try:
                db.commit()
                db.refresh(user)
            except Exception:
                db.rollback()
    else:
        # Role is never taken from the client; new accounts are farmers.
        user = User(
            id=uid,
            email=email,
            phone=phone,
            full_name=meta.get("full_name") or meta.get("name"),
            avatar_url=meta.get("avatar_url"),
            role=UserRole.farmer,
            is_verified=bool((email or phone) and not is_guest_token),
            email_verified_at=now_utc if (email and not is_guest_token) else None,
            phone_verified_at=now_utc if (phone and not is_guest_token) else None,
            google_sub=uid if is_google_token else None,
            auth_provider="guest" if is_guest_token else ("google" if is_google_token else ("phone_otp" if phone else "email_otp")),
        )
        db.add(user)
        try:
            db.commit()
        except Exception:
            db.rollback()  # concurrent first-login race: reload
            user = db.query(User).filter(User.id == uid).first()
            if user is None and email:
                user = db.query(User).filter(User.email == email).first()
            if user is None:
                raise
        else:
            db.refresh(user)
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "ACCOUNT_DISABLED", "message": "This account is disabled."}},
        )
    acct_status = getattr(user, "account_status", "active") or "active"
    path = (request.url.path or "").lower()
    if acct_status in ("pending_parental_consent", "pending_age_verification", "suspended"):
        if not (path.startswith("/api/auth/") or path.startswith("/api/privacy/")):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": {
                    "code": "PARENTAL_CONSENT_REQUIRED",
                    "message": "Account requires age verification or verifiable parental consent before accessing this feature.",
                    "account_status": acct_status,
                }},
            )
    return user


def require_role(*roles: UserRole):
    async def _dep(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            logger.warning("Forbidden: user %s role %s needs %s", user.id, user.role, roles)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": {"code": "FORBIDDEN", "message": "Not permitted."}},
            )
        return user
    return _dep


async def get_optional_current_user(
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> Optional[User]:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    try:
        claims = verify_supabase_token(authorization[7:].strip())
        uid = claims.get("sub")
        if not uid:
            return None
        return db.query(User).filter(User.id == uid).first()
    except Exception:
        return None


async def get_authenticated_user(
    request: Request,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> User:
    """Dependency that strictly requires an authenticated, non-guest user.
    
    Rejects missing tokens, expired tokens, guest sessions, and unverified guest accounts
    with HTTP 401 Unauthorized (code: GUEST_ACCESS_DENIED or MISSING_TOKEN).
    Used to protect AgroGPT and other member-only features.
    """
    if not authorization or not authorization.lower().startswith("bearer "):
        raise _unauthorized("MISSING_TOKEN", "Authentication required. Please log in to access AgroGPT.")

    token = authorization[7:].strip()
    claims = verify_supabase_token(token)

    # 1. Reject guest tokens via JWT claims
    meta = claims.get("user_metadata") or {}
    sub = str(claims.get("sub", ""))
    is_guest = (
        meta.get("is_guest") is True
        or claims.get("is_guest") is True
        or sub.startswith("guest_")
        or sub == "farmer_guest"
    )
    if is_guest:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "GUEST_ACCESS_DENIED", "message": "AgroGPT is available only to authenticated users. Please log in to continue."}},
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 2. Retrieve user model
    user = await get_current_user(request=request, authorization=authorization, db=db)

    # 3. Reject unverified guest accounts (no phone, no email, not verified)
    if (not user.email and not user.phone and not user.is_verified) or (user.id and (user.id.startswith("guest_") or user.id == "farmer_guest")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "GUEST_ACCESS_DENIED", "message": "AgroGPT is available only to authenticated users. Please log in to continue."}},
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user

