from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect, HTTPException, status
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
import logging
import time
import os

# ─── Base URL configuration ────────────────────────────────────────
USE_TUNNEL = os.getenv("USE_TUNNEL", "false").lower() == "true"
TUNNEL_URL = os.getenv("TUNNEL_URL")
DEFAULT_BASE_URL = "https://www.agroai.live"
BASE_URL = TUNNEL_URL if USE_TUNNEL and TUNNEL_URL else DEFAULT_BASE_URL

from .database.connection import engine, Base, DATABASE_URL as _ACTIVE_DB_URL
from .routers import auth, agri, weather, market, satellite, diagnosis, agro_gpt, logistics, marketplace, drone, admin, plans, payments, schemes, mart, privacy, contact, datasets_internal
from .routers.logistics import trip_manager
from .auth import feature_access
from .services.markets import markets_router

logging.basicConfig(level=logging.INFO)
# httpx logs full request URLs at INFO, which would expose API keys and OTPs in query/path.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

# ─── DB Table Creation ────────────────────────────────────────
_deployment_environment = (
    os.getenv("VERCEL_ENV") or os.getenv("ENVIRONMENT") or os.getenv("APP_ENV") or os.getenv("NODE_ENV") or ""
).strip().lower()
_is_production_env = _deployment_environment in {"production", "prod"}
if _ACTIVE_DB_URL.startswith("sqlite") and not os.getenv("VERCEL"):
    try:
        from .database import models  # noqa: F401
        Base.metadata.create_all(bind=engine)
        if not os.getenv("VERCEL"):
            from .database.schema_sync import sync_missing_columns
            sync_missing_columns(engine, Base.metadata)
    except Exception as _e:  # never block startup on transient DB/schema-sync issues
        logger.error("Schema sync failed: %s", _e)
elif _ACTIVE_DB_URL.startswith("sqlite"):
    try:
        from .database import models  # noqa: F401
        Base.metadata.create_all(bind=engine)
        if not os.getenv("VERCEL"):
            from .database.schema_sync import sync_missing_columns
            sync_missing_columns(engine, Base.metadata)
    except Exception:
        pass
else:
    logger.info("Production backend initialized on %s with managed PostgreSQL.", _deployment_environment or "production")
    _applied_migrations = set()
    try:
        from sqlalchemy import text as _sa_text
        with engine.connect() as _mig_conn:
            _rows = _mig_conn.execute(_sa_text("SELECT name FROM drone_schema_migrations")).all()
            _applied_migrations = {r[0] for r in _rows if r and r[0]}
    except Exception:
        _applied_migrations = set()

    try:
        if "drone_services_v1" not in _applied_migrations:
            from .database.drone_migration import apply_drone_migration
            apply_drone_migration(engine)
        if not {"diagnosis_free_quota_v1", "diagnosis_request_logs_telemetry_v2"}.issubset(_applied_migrations):
            from .database.diagnosis_quota_migration import apply_diagnosis_quota_migration
            apply_diagnosis_quota_migration(engine)
        if not {
            "verified_inputs_catalog_v1",
            "inputs_catalog_crop_filter_v2",
            "inputs_catalog_availability_inquiries_v3",
        }.issubset(_applied_migrations):
            from .database.inputs_catalog_migration import apply_inputs_catalog_migration
            apply_inputs_catalog_migration(engine)
        if "data_sources_registry_v1" not in _applied_migrations:
            from .database.data_sources_migration import apply_data_sources_migration
            apply_data_sources_migration(engine)
        if not os.getenv("VERCEL"):
            from .database.schema_sync import sync_missing_columns
            sync_missing_columns(engine, Base.metadata)
    except Exception as _pg_err:
        logger.warning("PostgreSQL schema initialization notice: %s", _pg_err)
    try:
        if not {"partners_and_mart_v5", "backend_tables_rls_v2"}.issubset(_applied_migrations):
            from .database.partners_and_mart_migration import apply_partners_and_mart_migration
            apply_partners_and_mart_migration(engine)
    except Exception as _pm_err:
        logger.warning("Partners & Mart PostgreSQL migration notice: %s", _pm_err)
    try:
        if "admin_security_v1" not in _applied_migrations:
            from .database.admin_security_migration import apply_admin_security_migration
            apply_admin_security_migration(engine)
        if "admin_security_v2" not in _applied_migrations:
            from .database.admin_security_migration import apply_admin_security_migration_v2
            apply_admin_security_migration_v2(engine)
    except Exception as _as_err:
        logger.warning("Admin security PostgreSQL migration notice: %s", _as_err)
    try:
        if "farmer_app_profiles_v1" not in _applied_migrations:
            from .database.farmer_app_migration import apply_farmer_app_migration
            apply_farmer_app_migration(engine)
    except Exception as _fa_err:
        logger.warning("Farmer app PostgreSQL migration notice: %s", _fa_err)
    try:
        if "governance_v1" not in _applied_migrations:
            from .database.governance_migration import apply_governance_migration
            apply_governance_migration(engine)
    except Exception as _gv_err:
        logger.warning("Governance PostgreSQL migration notice: %s", _gv_err)
    try:
        if "subscription_v1" not in _applied_migrations:
            from .database.subscription_migration import apply_subscription_migration
            apply_subscription_migration(engine)
    except Exception as _sb_err:
        logger.warning("Subscription PostgreSQL migration notice: %s", _sb_err)
    try:
        if "logistics_core_v1" not in _applied_migrations:
            from .database.logistics_core_migration import apply_logistics_core_migration
            apply_logistics_core_migration(engine)
    except Exception as _lc_err:
        logger.warning("Logistics core PostgreSQL migration notice: %s", _lc_err)
    try:
        if "phase2_content_mandi_v1" not in _applied_migrations:
            from .database.phase2_migration import apply_phase2_migration
            apply_phase2_migration(engine)
    except Exception as _p2_err:
        logger.warning("Phase 2 PostgreSQL migration notice: %s", _p2_err)
    try:
        if "file20_mandi_live_v1" not in _applied_migrations:
            from .database.file20_mandi_migration import apply_file20_mandi_migration
            apply_file20_mandi_migration(engine)
    except Exception as _f20_err:
        logger.warning("File 20 Mandi PostgreSQL migration notice: %s", _f20_err)
    try:
        if "farm_boundaries_v1" not in _applied_migrations:
            from .database.farm_boundary_migration import apply_farm_boundary_migration
            apply_farm_boundary_migration(engine)
    except Exception as _fb_err:
        logger.warning("Farm boundary PostgreSQL migration notice: %s", _fb_err)
    try:
        if "logistics_sync_v1" not in _applied_migrations:
            from .database.logistics_sync_migration import apply_logistics_sync_migration
            apply_logistics_sync_migration(engine)
    except Exception as _ls_err:
        logger.warning("Logistics sync PostgreSQL migration notice: %s", _ls_err)
    try:
        if "logistics_fee_slabs_v1" not in _applied_migrations:
            from .database.logistics_fee_slabs_migration import apply_logistics_fee_slabs_migration
            apply_logistics_fee_slabs_migration(engine)
    except Exception as _lf_err:
        logger.warning("Logistics fee slabs PostgreSQL migration notice: %s", _lf_err)
    try:
        if "logistics_discount_v1" not in _applied_migrations:
            from .database.logistics_discount_migration import apply_logistics_discount_migration
            apply_logistics_discount_migration(engine)
    except Exception as _ld_err:
        logger.warning("Logistics discount PostgreSQL migration notice: %s", _ld_err)

# ─── Rate Limiter ─────────────────────────────────────────────
limiter = Limiter(key_func=get_remote_address)

_is_prod = _deployment_environment in {"production", "prod"} or bool(os.getenv("VERCEL"))

# ─── App ──────────────────────────────────────────────────────
app = FastAPI(
    title='Agro AI Unified Backend API',
    description='Single Source of Truth for Leaf Diagnosis, Agro GPT, Logistics, and Inputs',
    version='2.0.0',
    docs_url=None if _is_prod else '/api/docs',
    redoc_url=None if _is_prod else '/api/redoc',
    openapi_url=None if _is_prod else '/api/openapi.json',
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

from sqlalchemy.exc import SQLAlchemyError, OperationalError, InterfaceError
@app.exception_handler(SQLAlchemyError)
async def handle_sqlalchemy_error(request: Request, exc: SQLAlchemyError):
    logger.error("Database connection/query error (%s): %s", type(exc).__name__, exc)
    is_conn = isinstance(exc, (OperationalError, InterfaceError))
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE if is_conn else status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": {"error": {
            "code": "DATABASE_UNAVAILABLE" if is_conn else "DATABASE_QUERY_ERROR",
            "message": (
                "The database is currently unreachable or sleeping in Supabase. Please verify Supabase project status or retry shortly."
                if is_conn
                else "A database schema or query error occurred. Ensure all Supabase migrations have been applied."
            ),
            "retryable": is_conn,
        }}}
    )

@app.exception_handler(Exception)
async def handle_unexpected_exception(request: Request, exc: Exception):
    import traceback
    tb = traceback.format_exc()
    logger.error("Unhandled server exception: %s\n%s", exc, tb)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": {"error": {
            "code": "INTERNAL_SERVER_ERROR",
            "category": "INTERNAL_SERVER_ERROR",
            "message": "An unexpected server error occurred during processing.",
            "retryable": True
        }}}
    )

# ─── Middleware ───────────────────────────────────────────────
_default_origins = (
    "https://agroai.live,https://www.agroai.live,"
    "https://gen-lang-client-0224945015.web.app,https://gen-lang-client-0224945015.firebaseapp.com,"
    # Capacitor Android/iOS WebView origins
    "capacitor://localhost,ionic://localhost,https://localhost"
)
if not _is_prod:
    _default_origins += (
        ",http://localhost:8000,http://127.0.0.1:8000,http://localhost:8080,http://127.0.0.1:8080,"
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:5500,http://127.0.0.1:5500"
    )
_allowed_raw = os.getenv("ALLOWED_ORIGINS", _default_origins)
ALLOWED_ORIGINS = [orig.strip() for orig in _allowed_raw.split(",") if orig.strip()]
# The installed Android/iOS app (Capacitor WebView) always calls the API from these origins.
# Keep them even when ALLOWED_ORIGINS is overridden, or every app request fails with "Failed to fetch".
_APP_WEBVIEW_ORIGINS = ("https://localhost", "capacitor://localhost", "ionic://localhost")
ALLOWED_ORIGINS += [o for o in _APP_WEBVIEW_ORIGINS if o not in ALLOWED_ORIGINS]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    # Only our own subdomains. Shared hosting suffixes (*.vercel.app, *.web.app, *.firebaseapp.com)
    # are NOT trusted: anyone can deploy there. Vercel previews call the API same-origin.
    allow_origin_regex=r"^https://([a-z0-9-]+\.)?agroai\.live$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

from fastapi.responses import JSONResponse

_BLOCKED_PREFIXES = (
    "/backend", "/supabase", "/prisma", "/exports", "/scripts", "/releases",
    "/android", "/ios", "/flutter_app", "/node_modules", "/utils", "/docs/"
)
_BLOCKED_EXTENSIONS = (
    ".db", ".sqlite", ".sqlite3", ".sql", ".py", ".pyc", ".env",
    ".bak", ".jks", ".aab", ".apk", ".toml", ".lock", ".ts"
)
_BLOCKED_FILENAMES = {
    "package.json", "package-lock.json", "skills-lock.json",
    "dockerfile", "procfile", "vercel.json", "components.json"
}

@app.middleware('http')
async def add_security_headers(request: Request, call_next):
    raw_path = request.url.path or "/"
    norm_path = raw_path.lower()
    segments = [seg for seg in norm_path.split("/") if seg]
    # Block dot-files/directories (.env, .git, .claude, etc.) and internal server directories
    if (
        any(seg.startswith(".") for seg in segments)
        or any(norm_path == p or norm_path.startswith(p + "/") for p in _BLOCKED_PREFIXES)
        or (not norm_path.startswith("/api/") and norm_path.endswith(_BLOCKED_EXTENSIONS))
        or (segments and segments[-1] in _BLOCKED_FILENAMES)
    ):
        return JSONResponse(status_code=404, content={"detail": "Not Found"})

    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-XSS-Protection'] = '1; mode=block'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['Permissions-Policy'] = 'camera=(self), microphone=(self), geolocation=(self)'
    response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
    response.headers['Cross-Origin-Opener-Policy'] = 'same-origin-allow-popups'
    # setdefault: routes may set a STRICTER policy (e.g. sandboxed private documents)
    response.headers.setdefault('Content-Security-Policy', "default-src 'self'; script-src 'self' https://verify.msg91.com https://verify.phone91.com https://control.msg91.com https://js.hcaptcha.com https://*.hcaptcha.com https://www.google.com 'unsafe-inline' 'unsafe-eval' https://apis.google.com https://accounts.google.com https://www.gstatic.com https://cdn.jsdelivr.net https://cdnjs.cloudflare.com https://sdk.cashfree.com; style-src 'self' https://verify.msg91.com https://verify.phone91.com https://*.hcaptcha.com 'unsafe-inline' https://fonts.googleapis.com https://cdnjs.cloudflare.com https://accounts.google.com; font-src 'self' https://fonts.gstatic.com https://cdnjs.cloudflare.com data:; img-src 'self' data: blob: https:; connect-src 'self' https://*.msg91.com https://*.phone91.com https://*.hcaptcha.com https://api.db-ip.com https://ipinfo.io https://*.supabase.co https://*.googleapis.com https://accounts.google.com https://www.gstatic.com https://agroai.live https://www.agroai.live https://api.open-meteo.com https://nominatim.openstreetmap.org https://sdk.cashfree.com https://sandbox.cashfree.com https://api.cashfree.com https://payments.cashfree.com https://payments-test.cashfree.com; frame-src 'self' https://*.cashfree.com https://api.cashfree.com https://*.msg91.com https://*.phone91.com https://*.hcaptcha.com https://www.google.com https://accounts.google.com https://gen-lang-client-0224945015.firebaseapp.com https://sdk.cashfree.com https://payments.cashfree.com https://payments-test.cashfree.com https://sandbox.cashfree.com; frame-ancestors 'none'; object-src 'none'; base-uri 'self';")
    if norm_path.startswith('/api/admin') or norm_path == '/admin' or norm_path.startswith('/admin/') or norm_path.startswith('/admin-console'):
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, private, max-age=0'
        response.headers['Pragma'] = 'no-cache'
        # Admin console: much stricter than the farmer site (no inline/eval scripts, no third-party
        # scripts or frames, forms only to ourselves) and never framed, cached or referred.
        response.headers['Content-Security-Policy'] = (
            "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "font-src 'self' data:; img-src 'self' data: blob: https:; "
            "connect-src 'self' https://*.supabase.co; manifest-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'"
        )
        response.headers['Strict-Transport-Security'] = 'max-age=63072000; includeSubDomains; preload'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cross-Origin-Opener-Policy'] = 'same-origin'
        response.headers['Cross-Origin-Resource-Policy'] = 'same-origin'
        response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=(), payment=()'
        response.headers['X-Robots-Tag'] = 'noindex, nofollow, noarchive'
    elif raw_path in ('/', '/index.html', '/sw.js', '/privacy', '/delete-account') or raw_path.endswith(('.html', '.js')):
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    return response

@app.middleware('http')
async def enforce_global_feature_controls(request: Request, call_next):
    """Server-authoritative global feature & platform maintenance gate: blocks disabled/maintenance/
    emergency-shutdown features on API requests without affecting auth recovery, admin, or unrelated modules."""
    path = request.url.path or ""
    if request.method != "OPTIONS" and path.startswith("/api/") and not path.startswith(("/api/admin", "/api/privacy", "/api/health", "/api/public", "/api/base-url")):
        from .services.feature_control import check_path_allowed
        from .database.connection import SessionLocal
        db = SessionLocal()
        try:
            allowed, block_payload = check_path_allowed(path, db)
        finally:
            db.close()
        if not allowed and block_payload:
            return JSONResponse(status_code=503, content={"detail": block_payload})
    return await call_next(request)

@app.middleware('http')
async def enforce_app_only_features(request: Request, call_next):
    # Operational/GPS APIs are mobile-app only (see auth/feature_access.py).
    if (
        request.method != "OPTIONS"
        and feature_access.enforcement_enabled()
        and feature_access.is_app_only_path(request.url.path)
    ):
        if feature_access.client_platform(request.headers) != "app":
            return JSONResponse(
                status_code=403,
                content={"detail": {"error": {
                    "code": "APP_REQUIRED",
                    "message": "This operational logistics feature is strictly available in the Agro AI mobile app.",
                    "retryable": False,
                }}},
            )
        if request.url.path.lower().startswith("/api/drone"):
            is_attested, attest_err = feature_access.verify_drone_app_attestation(request.headers)
        else:
            is_attested, attest_err = feature_access.verify_app_attestation(request.headers)
        if not is_attested:
            return JSONResponse(
                status_code=403,
                content={"detail": {"error": {
                    "code": "APP_ATTESTATION_FAILED",
                    "message": f"App integrity verification failed: {attest_err}. Verified mobile client binary required.",
                    "retryable": False,
                }}},
            )
    return await call_next(request)

@app.middleware('http')
async def add_process_time_header(request: Request, call_next):
    start_time = time.time()
    response = await call_next(request)
    process_time = (time.time() - start_time) * 1000
    response.headers['X-Process-Time'] = f'{process_time:.2f}ms'
    return response

@app.middleware('http')
async def log_requests(request: Request, call_next):
    logger.info(f'→ {request.method} {request.url.path}')
    response = await call_next(request)
    logger.info(f'← {response.status_code} {request.url.path}')
    return response

from urllib.parse import parse_qsl, urlencode

# Zero-trust admin gate. Registered BEFORE rewrite_vercel_serverless_path so that it runs AFTER the
# path rewrite (Starlette runs the most recently added middleware first) and therefore always sees
# the real destination path; a client cannot dodge the gate with the serverless rewrite headers.
from .auth.admin_security import admin_gate as _admin_gate
app.middleware('http')(_admin_gate)

@app.middleware('http')
async def rewrite_vercel_serverless_path(request: Request, call_next):
    raw_path = request.url.path or "/"
    if raw_path in ("/api/index.py", "/api/index", "/api", "/index.py", "/index", ""):
        p = request.query_params.get("path")
        if p:
            clean = p.lstrip("/")
            if not clean.startswith("api/"):
                clean = f"api/{clean}"
            request.scope["path"] = f"/{clean}".split("?")[0]
            request.scope["raw_path"] = request.scope["path"].encode("utf-8")
            qs = request.scope.get("query_string", b"").decode("latin-1")
            filtered = [(k, v) for k, v in parse_qsl(qs) if k != "path"]
            request.scope["query_string"] = urlencode(filtered).encode("latin-1")
        else:
            for header_name in ("x-forwarded-uri", "x-original-url", "x-real-path"):
                h_val = request.headers.get(header_name)
                if h_val:
                    h_val = h_val.split("?")[0].strip()
                    if h_val and h_val not in ("/api/index.py", "/api/index", "/api", "/index.py", "/index", ""):
                        clean = h_val.lstrip("/")
                        if not clean.startswith("api/"):
                            clean = f"api/{clean}"
                        request.scope["path"] = f"/{clean}"
                        request.scope["raw_path"] = request.scope["path"].encode("utf-8")
                        break
    return await call_next(request)

# ─── Routers ──────────────────────────────────────────────────
app.include_router(auth.router,        prefix='/api/auth',        tags=['Authentication'])
app.include_router(diagnosis.router,   prefix='/api/diagnosis',   tags=['Leaf Diagnosis'])
app.include_router(agro_gpt.router,    prefix='/api/agro-gpt',    tags=['Agro GPT'])
app.include_router(agro_gpt.router,    prefix='/api/agrogpt',     tags=['Agro GPT Alias'])
app.include_router(datasets_internal.router, prefix='/api/internal/datasets', tags=['Internal Datasets'])
from .routers import company_partners as company_partners_router, admin_company_partners as admin_company_partners_router
app.include_router(company_partners_router.router, prefix='/api/logistics/company-application', tags=['Transport Company Partners'])  # before logistics.router
app.include_router(admin_company_partners_router.router, prefix='/api/admin/logistics/companies', tags=['Transport Company Partners Admin'])  # before admin.router
from .routers import logistics_v2 as logistics_v2_router
app.include_router(logistics_v2_router.router, prefix='/api/logistics/v2', tags=['Logistics Core (Phase 1)'])  # before logistics.router
app.include_router(logistics_v2_router.share_router, prefix='/api/trip-share', tags=['Trip Share'])
app.include_router(logistics.router,   prefix='/api/logistics',   tags=['Logistics'])
app.include_router(marketplace.router, prefix='/api/market',      tags=['Input Marketplace'])
app.include_router(drone.router,       prefix='/api/drone',       tags=['Drone Scout'])
from .routers import farmer_app as farmer_app_router
app.include_router(farmer_app_router.profile_router, prefix='/api/farmer-profile', tags=['Farmer Profile'])
app.include_router(farmer_app_router.pest_router, prefix='/api/pest-reports', tags=['Pest Radar'])
app.include_router(drone.admin_router, prefix='/api/admin/drone', tags=['Drone Operations Admin'])
app.include_router(market.router,      prefix='/api/market',      tags=['Mandi Prices'])
app.include_router(markets_router,     prefix='/api/markets',     tags=['Real-Time Mandi Markets'])
app.include_router(weather.router,     prefix='/api/weather',     tags=['Weather'])
app.include_router(agri.router,        prefix='/api/agri',        tags=['Agriculture'])
app.include_router(satellite.router,   prefix='/api/satellite',   tags=['Satellite'])
from .routers import drivers as drivers_router, admin_drivers as admin_drivers_router, admin_mandi as admin_mandi_router, logistics_maps as logistics_maps_router, app_access as app_access_router, admin_logistics_maps as admin_logistics_maps_router
app.include_router(admin_mandi_router.router, prefix='/api/admin/mandi', tags=['Mandi Management Admin'])  # before admin.router
app.include_router(admin_logistics_maps_router.router, prefix='/api/admin/logistics-maps', tags=['Logistics Maps Super Admin'])  # before admin.router
app.include_router(logistics_maps_router.router, prefix='/api/maps', tags=['Logistics Maps'])
from .routers import farm_boundaries as farm_boundaries_router
app.include_router(farm_boundaries_router.router, prefix='/api/farm-boundaries', tags=['Farm Boundaries'])
app.include_router(app_access_router.router, prefix='/api/access', tags=['App Access & Waitlist'])
app.include_router(admin_drivers_router.router, prefix='/api/admin/drivers', tags=['Driver Network Admin'])  # before admin.router
app.include_router(admin_drivers_router.internal_router, prefix='/api/internal/drivers', tags=['Driver Network Jobs'])
app.include_router(drivers_router.router, prefix='/api/drivers', tags=['Driver Network'])
from .routers import mart_v1 as mart_v1_router, admin_mart_v1 as admin_mart_v1_router
app.include_router(admin_mart_v1_router.router, prefix='/api/admin/mart/v1', tags=['Agro AI Mart Admin (Phase 1)'])  # before admin.router
app.include_router(mart_v1_router.router, prefix='/api/mart/v1', tags=['Agro AI Mart (Phase 1)'])  # before mart.router
from .routers import mart_v1_orders as mart_v1_orders_router, admin_mart_v1_orders as admin_mart_v1_orders_router
from .routers import mart_v1_phase3 as mart_v1_phase3_router, admin_mart_v1_phase3 as admin_mart_v1_phase3_router
app.include_router(admin_mart_v1_phase3_router.router, prefix='/api/admin/mart/v1', tags=['Agro AI Mart Admin (Phase 3)'])
app.include_router(mart_v1_phase3_router.router, prefix='/api/mart/v1', tags=['Agro AI Mart (Phase 3)'])
app.include_router(admin_mart_v1_orders_router.router, prefix='/api/admin/mart/v1', tags=['Agro AI Mart Admin (Phase 2)'])
app.include_router(admin_mart_v1_orders_router.internal_router, prefix='/api/internal/mart', tags=['Agro AI Mart Jobs'])
app.include_router(mart_v1_orders_router.router, prefix='/api/mart/v1', tags=['Agro AI Mart (Phase 2)'])
from .routers import admin_governance as admin_governance_router, coming_soon as coming_soon_router
app.include_router(admin_governance_router.router, prefix='/api/admin/governance', tags=['Admin Governance'])  # before admin.router
from .routers import admin_logistics_v2 as admin_logistics_v2_router
app.include_router(admin_logistics_v2_router.router, prefix='/api/admin/logistics/v2', tags=['Logistics Core Admin'])  # before admin.router
app.include_router(admin_logistics_v2_router.internal_router, prefix='/api/internal/logistics', tags=['Logistics Core Jobs'])
from .routers import admin_content as admin_content_router
app.include_router(admin_content_router.router, prefix='/api/admin/content', tags=['Content & Schemes Admin'])  # before admin.router
app.include_router(admin_content_router.public_router, prefix='/api/content', tags=['Content'])
app.include_router(coming_soon_router.router, prefix='/api/coming-soon', tags=['Coming Soon'])
app.include_router(admin.router,       prefix='/api/admin',       tags=['Admin Console'])
app.include_router(plans.router,       prefix='/api/plans',       tags=['Subscription Plans'])
app.include_router(payments.router,    prefix='/api/payments',    tags=['Payments'])
from .routers import admin_subscriptions as admin_subscriptions_router
app.include_router(admin_subscriptions_router.router, prefix='/api/admin/subscriptions', tags=['Subscriptions Admin'])
app.include_router(schemes.router,     prefix='/api/schemes',     tags=['Government Schemes'])
app.include_router(mart.router,        prefix='/api/mart',        tags=['Agro AI Mart'])
app.include_router(mart.admin_router,  prefix='/api/admin/mart',  tags=['Agro AI Mart Admin'])
app.include_router(privacy.router,     prefix='/api/privacy',     tags=['Privacy & Consent'])
app.include_router(contact.router,     prefix='/api/contact',     tags=['Contact & Leadership'])

@app.get('/docs', include_in_schema=False)
async def redirect_docs():
    return RedirectResponse('/api/docs')

# ─── Health & Honest Status ────────────────────────────────────
@app.get('/health', tags=['Health'])
@app.get('/api/health', tags=['Health'])
async def health_check():
    from .database.connection import SessionLocal
    from sqlalchemy import text
    db_ok = False
    try:
        db = SessionLocal()
        db.execute(text("SELECT 1"))
        db_ok = True
        db.close()
    except Exception:
        db_ok = False

    return {
        'status': 'healthy' if db_ok else 'degraded',
        'version': '2.0.0',
        'service': 'Agro AI Production Backend',
        'database_connected': db_ok,
        'demo_seed_mode': os.getenv('ALLOW_DEMO_SEED') == '1',
        'supabase_configured': bool(os.getenv('SUPABASE_URL') and os.getenv('SUPABASE_PUBLISHABLE_KEY')),
        'cashfree_configured': bool(os.getenv('CASHFREE_APP_ID') and os.getenv('CASHFREE_SECRET_KEY')),
        'openweather_configured': bool(os.getenv('OPENWEATHER_API_KEY')),
        'gemini_configured': bool(os.getenv('GEMINI_API_KEY')),
        'google_maps_configured': bool(os.getenv('GOOGLE_MAPS_SERVER_KEY') or os.getenv('GOOGLE_MAPS_API_KEY')),
        'whatsapp_configured': bool(os.getenv('WHATSAPP_ACCESS_TOKEN') and os.getenv('WHATSAPP_PHONE_NUMBER_ID')),
    }

@app.get('/api/base-url', tags=['Configuration'])
async def get_base_url():
    """Return the base URL used for QR‑code and download‑app links.
    When USE_TUNNEL is true the tunnel URL is used, otherwise the safe local address.
    """
    return {"base_url": BASE_URL}


@app.get('/api/public/features', tags=['Configuration'])
async def get_public_feature_statuses():
    """Read-only feature availability & maintenance map for the Farmer App UI (no admin metadata exposed)."""
    from .services.feature_control import get_all_feature_states, get_platform_maintenance
    from .database.connection import SessionLocal
    db = SessionLocal()
    try:
        states = get_all_feature_states(db, use_cache=True)
        pm = get_platform_maintenance(db)
    finally:
        db.close()
    return {
        "platform_maintenance": {"enabled": pm["enabled"], "message": pm["message"], "estimated_restore_at": pm["estimated_restore_at"]},
        "features": {
            k: {
                "name": v["name"],
                "status": v["status"],
                "maintenance_message": v["maintenance_message"],
                "estimated_restore_at": v["estimated_restore_at"],
            }
            for k, v in states.items()
        }
    }

@app.on_event('startup')
def patch_outbound_requests():
    """Monkey‑patch outbound HTTP clients to block any request to *.lhr.life.
    This prevents the server from unintentionally contacting the public tunnel.
    """
    import httpx
    # httpx async client patch
    _orig_httpx_request = httpx.AsyncClient.request
    async def _blocked_httpx(self, method, url, *args, **kwargs):
        try:
            host = httpx.URL(url).host
        except Exception:
            host = ''
        if host.endswith('.lhr.life'):
            raise httpx.HTTPError('Outbound requests to .lhr.life are blocked')
        return await _orig_httpx_request(self, method, url, *args, **kwargs)
    httpx.AsyncClient.request = _blocked_httpx
    # requests sync client patch (optional if requests is installed)
    try:
        import requests
        _orig_requests_request = requests.sessions.Session.request
        def _blocked_requests(self, method, url, *args, **kwargs):
            parsed = requests.utils.urlparse(url)
            hostname = parsed.hostname or ''
            if hostname.endswith('.lhr.life'):
                raise requests.RequestException('Outbound requests to .lhr.life are blocked')
            return _orig_requests_request(self, method, url, *args, **kwargs)
        requests.sessions.Session.request = _blocked_requests
    except ImportError:
        pass


# ─── Public Farmer Broadcasts & Promotional Offers ─────────────
@app.get('/api/broadcasts', tags=['Announcements & Offers'])
def get_public_broadcasts():
    """Returns all Super Admin-approved announcements, advisory tips, and promotional offers live for farmers."""
    from .database.connection import SessionLocal
    from .database.models import BroadcastItem, BroadcastStatus
    import datetime
    db = SessionLocal()
    try:
        now = datetime.datetime.now(datetime.timezone.utc)
        items = db.query(BroadcastItem).filter(
            BroadcastItem.status == BroadcastStatus.approved
        ).order_by(BroadcastItem.created_at.desc()).all()

        out = []
        for it in items:
            # Check validity dates if set
            if it.valid_until and it.valid_until < now:
                continue
            out.append({
                "id": it.id,
                "item_type": it.item_type.value,
                "title": it.title,
                "content": it.content,
                "discount_percent": it.discount_percent,
                "discount_code": it.discount_code,
                "target_plan_slug": it.target_plan_slug,
                "banner_url": it.banner_url,
                "tags": it.tags or [],
                "valid_until": it.valid_until.isoformat() if it.valid_until else None,
                "created_at": it.created_at.isoformat() if it.created_at else None
            })
        return out
    finally:
        db.close()


@app.get('/api/offers', tags=['Announcements & Offers'])
def get_public_offers():
    """Returns active promotional discount offers approved by Super Admin."""
    all_broadcasts = get_public_broadcasts()
    return [b for b in all_broadcasts if b["item_type"] == "offer"]

# ─── WebSocket — Real-time Driver GPS ─────────────────────────
@app.websocket('/ws/trip/{trip_id}')
async def websocket_trip_tracking(websocket: WebSocket, trip_id: str, token: str = ''):
    """
    Real-time GPS tracking channel for a trip.
    - Customer connects here to receive live driver location updates.
    - Driver pushes GPS via POST /api/logistics/drivers/location which
      broadcasts to all connected customers for that trip_id.
    """
    from .database.connection import SessionLocal
    from .database.models import LogisticsTrip
    import hmac as _hmac
    _db = SessionLocal()
    try:
        _trip = _db.query(LogisticsTrip).filter(LogisticsTrip.id == trip_id).first()
        _ok = bool(_trip and token and _trip.share_token and _hmac.compare_digest(token, _trip.share_token))
    finally:
        _db.close()
    if not _ok:
        await websocket.close(code=4403)
        return
    await trip_manager.connect(trip_id, websocket)
    logger.info(f'[WS] Client connected to trip {trip_id}')
    try:
        while True:
            # Keep connection alive; actual messages are pushed via trip_manager.broadcast
            data = await websocket.receive_text()
            if data == 'ping':
                await websocket.send_text('pong')
    except WebSocketDisconnect:
        trip_manager.disconnect(trip_id, websocket)
        logger.info(f'[WS] Client disconnected from trip {trip_id}')

# ─── Mount Frontend Static Files & Admin Console SPA ─────────
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
admin_dist = os.path.join(project_root, "admin", "dist")

if os.path.exists(admin_dist):
    admin_assets = os.path.join(admin_dist, "assets")
    if os.path.exists(admin_assets):
        app.mount("/admin/assets", StaticFiles(directory=admin_assets), name="admin_assets")

    @app.get("/admin")
    @app.get("/admin/")
    @app.get("/admin/{full_path:path}")
    async def serve_admin_spa(full_path: str = ""):
        # Check if requesting a direct existing file in admin_dist
        if full_path:
            target_file = os.path.join(admin_dist, full_path)
            if os.path.isfile(target_file):
                return FileResponse(target_file)
        # Fallback to SPA index.html for client-side routing
        index_file = os.path.join(admin_dist, "index.html")
        if os.path.isfile(index_file):
            return FileResponse(index_file)
        raise HTTPException(status_code=404, detail="Admin console build not found")
@app.get("/admin-console")
@app.get("/admin-console/")
@app.get("/admin-console/{full_path:path}")
async def serve_admin_console(full_path: str = ""):
    # Serve static files from the admin build if they exist
    if full_path:
        target_file = os.path.join(admin_dist, full_path)
        if os.path.isfile(target_file):
            return FileResponse(target_file)
    # Fallback to the SPA index.html for client‑side routing
    index_file = os.path.join(admin_dist, "index.html")
    if os.path.isfile(index_file):
        return FileResponse(index_file)
    raise HTTPException(status_code=404, detail="Admin console build not found")


@app.get("/api/download/testing-apk", include_in_schema=False)
@app.get("/AgroAI_Testing.apk", include_in_schema=False)
async def download_testing_apk():
    apk_candidates = [
        os.path.join(project_root, "releases", "AgroAI_Testing.apk"),
        os.path.join(project_root, "android", "app", "build", "outputs", "apk", "debug", "app-debug.apk"),
    ]
    for candidate in apk_candidates:
        if os.path.isfile(candidate):
            return FileResponse(
                candidate,
                media_type="application/vnd.android.package-archive",
                filename="AgroAI_Testing.apk"
            )
    raise HTTPException(status_code=404, detail="Testing APK not found")


@app.get("/privacy", include_in_schema=False)
async def serve_privacy_policy():
    privacy_file = os.path.join(project_root, "privacy.html")
    if os.path.isfile(privacy_file):
        return FileResponse(privacy_file)
    raise HTTPException(status_code=404, detail="Privacy policy not found")


@app.get("/terms", include_in_schema=False)
async def serve_terms_conditions():
    terms_file = os.path.join(project_root, "terms.html")
    if os.path.isfile(terms_file):
        return FileResponse(terms_file)
    raise HTTPException(status_code=404, detail="Terms & Conditions not found")


@app.get("/driver-partner-terms", include_in_schema=False)
async def serve_driver_partner_terms():
    """Placeholder Driver Partner terms (draft pending legal review)."""
    f = os.path.join(project_root, "driver-partner-terms.html")
    if os.path.isfile(f):
        return FileResponse(f)
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/login", include_in_schema=False)
async def serve_login():
    """Login screen of the web app (/login?as=driver preselects the Driver variant)."""
    f = os.path.join(project_root, "index.html")
    if os.path.isfile(f):
        return FileResponse(f, headers={"Cache-Control": "no-store"})
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/auth/callback", include_in_schema=False)
async def serve_auth_callback():
    """OAuth return URL. index.html finishes the Supabase code exchange client-side.
    Mirrors the /auth/callback -> /index.html rewrite in vercel.json for local runs."""
    f = os.path.join(project_root, "index.html")
    if os.path.isfile(f):
        return FileResponse(f, headers={"Cache-Control": "no-store"})
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/cookies", include_in_schema=False)
async def serve_cookie_policy():
    cookies_file = os.path.join(project_root, "cookies.html")
    if os.path.isfile(cookies_file):
        return FileResponse(cookies_file)
    raise HTTPException(status_code=404, detail="Cookie policy not found")


@app.get("/robots.txt", include_in_schema=False)
async def serve_robots_txt():
    robots_file = os.path.join(project_root, "robots.txt")
    if os.path.isfile(robots_file):
        return FileResponse(robots_file, media_type="text/plain")
    raise HTTPException(status_code=404, detail="robots.txt not found")


@app.get("/llms.txt", include_in_schema=False)
async def serve_llms_txt():
    llms_file = os.path.join(project_root, "llms.txt")
    if os.path.isfile(llms_file):
        return FileResponse(llms_file, media_type="text/plain; charset=utf-8")
    raise HTTPException(status_code=404, detail="llms.txt not found")


@app.get("/llm.txt", include_in_schema=False)
async def redirect_llm_txt():
    return RedirectResponse(url="/llms.txt", status_code=301)


@app.get("/sitemap.xml", include_in_schema=False)
async def serve_dynamic_sitemap():
    """Dynamically generates canonical XML sitemap from actual public, indexable routes."""
    from fastapi.responses import Response as _Response
    from . import seo_pages
    return _Response(content=seo_pages.build_sitemap_xml(project_root), media_type="application/xml")


@app.get("/diagnose", include_in_schema=False)
@app.get("/agrogpt", include_in_schema=False)
@app.get("/weather", include_in_schema=False)
@app.get("/mandi", include_in_schema=False)
@app.get("/schemes", include_in_schema=False)
@app.get("/my-land", include_in_schema=False)
@app.get("/plans", include_in_schema=False)
@app.get("/about", include_in_schema=False)
@app.get("/contact", include_in_schema=False)
async def serve_spa_seo_route(request: Request):
    from fastapi.responses import HTMLResponse
    from . import seo_pages
    html_body = seo_pages.render_spa_seo_html(request.url.path, project_root)
    if html_body:
        return HTMLResponse(content=html_body)
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/guides", include_in_schema=False)
async def serve_guides_index():
    from fastapi.responses import HTMLResponse
    from . import seo_pages
    return HTMLResponse(content=seo_pages.render_guides_index_html())


@app.get("/guides/{slug}", include_in_schema=False)
async def serve_guide_article(slug: str):
    from fastapi.responses import HTMLResponse
    from . import seo_pages
    html_body = seo_pages.render_guide_article_html(f"/guides/{slug}")
    if html_body:
        return HTMLResponse(content=html_body)
    raise HTTPException(status_code=404, detail="Guide not found")


@app.get("/drive", include_in_schema=False)
@app.get("/drive/{sub_path:path}", include_in_schema=False)
async def serve_driver_network_page(sub_path: str = ""):
    """Drive with Agro AI: landing, registration wizard and status page (one static page)."""
    for candidate in (os.path.join(project_root, "public", "drive.html"), os.path.join(project_root, "drive.html")):
        if os.path.isfile(candidate):
            return FileResponse(candidate, headers={"Cache-Control": "no-store"})
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/delete-account", include_in_schema=False)
async def serve_delete_account_page():
    delete_file = os.path.join(project_root, "delete-account.html")
    if os.path.isfile(delete_file):
        return FileResponse(delete_file)
    raise HTTPException(status_code=404, detail="Account deletion page not found")


@app.get("/logistics/driver-registration", include_in_schema=False)
@app.get("/logistics/partner-registration", include_in_schema=False)
@app.get("/logistics-driver-registration", include_in_schema=False)
async def redirect_old_logistics_registration():
    """The old one-shot form was retired; registration now lives under /logistics."""
    return RedirectResponse(url="/logistics", status_code=308)


@app.get("/logistics/register/driver", include_in_schema=False)
async def serve_logistics_driver_registration():
    """Individual drivers use the Driver Network wizard (drive.html opens its wizard on this path)."""
    for candidate in (os.path.join(project_root, "public", "drive.html"), os.path.join(project_root, "drive.html")):
        if os.path.isfile(candidate):
            return FileResponse(candidate, headers={"Cache-Control": "no-store"})
    raise HTTPException(status_code=404, detail="Page not found")


@app.get("/logistics", include_in_schema=False)
@app.get("/logistics/{sub_path:path}", include_in_schema=False)
async def serve_logistics_partner_pages(sub_path: str = ""):
    """Logistics overview, company wizard, partner login and application status (one static page)."""
    for candidate in (os.path.join(project_root, "public", "logistics.html"), os.path.join(project_root, "logistics.html")):
        if os.path.isfile(candidate):
            return FileResponse(candidate, headers={"Cache-Control": "no-store"})
    raise HTTPException(status_code=404, detail="Page not found")


# NOTE: no public /uploads mount. KYC/partner documents live in private storage and are
# served only through short-lived signed links (services/driver_storage.py).


@app.api_route("/api/{unmatched_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"], include_in_schema=False)
async def handle_unmatched_api_route(request: Request, unmatched_path: str):
    return JSONResponse(
        status_code=404,
        content={
            "error": {
                "code": "NOT_FOUND",
                "message": f"API route /api/{unmatched_path} not found."
            }
        }
    )


public_dir = os.path.join(project_root, "public")
if os.path.exists(public_dir):
    app.mount("/", StaticFiles(directory=public_dir, html=True), name="frontend")
elif os.path.exists(project_root):
    app.mount("/", StaticFiles(directory=project_root, html=True), name="frontend")


