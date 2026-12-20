"""FastAPI routes for the Real-Time Mandi Markets module."""
import logging
from typing import Optional, List, Dict, Any

from fastapi import APIRouter, Depends, Query, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ...database.connection import get_db
from ...database.models import User, UserRole
from ...auth.deps import require_role, get_current_user
from .market_service import MandiMarketService

logger = logging.getLogger(__name__)

router = APIRouter()


def _anon_read_limit(request: Request, db: Session = Depends(get_db)) -> None:
    """Owner decision (Phase 2): anonymous website visitors may read prices, with a per-IP rate limit.
    Signed-in requests (Authorization header) are not limited here."""
    if request.headers.get("authorization"):
        return
    from ...auth.admin_security import get_client_ip
    from ...services.security_rate_limiter import check_rate_limit
    from .mandi_publish import get_publish_settings

    ip = get_client_ip(request) or "unknown"
    check_rate_limit(
        db, bucket_key=f"mandi_anon_read:{ip}", limit=int(get_publish_settings(db).anon_reads_per_minute),
        window_seconds=60, ip_address=ip, endpoint=request.url.path,
    )


def _version_read_limit(request: Request, db: Session = Depends(get_db)) -> None:
    """The change-token poll is tiny and runs every ~30 s per open screen, so it gets a looser per-IP limit
    (phones on one mobile network share an address)."""
    from ...auth.admin_security import get_client_ip
    from ...services.security_rate_limiter import check_rate_limit
    from .mandi_publish import get_publish_settings

    ip = get_client_ip(request) or "unknown"
    check_rate_limit(
        db, bucket_key=f"mandi_anon_version:{ip}", limit=max(300, 4 * int(get_publish_settings(db).anon_reads_per_minute)),
        window_seconds=60, ip_address=ip, endpoint=request.url.path,
    )


@router.get("/prices")
def get_market_prices(
    commodity: Optional[str] = Query(None, description="Commodity or crop name (e.g. Tomato, Paddy)"),
    state: Optional[str] = Query(None, description="State (e.g. Karnataka)"),
    district: Optional[str] = Query(None, description="District (e.g. Mandya, Mysuru)"),
    market: Optional[str] = Query(None, description="Market or APMC name (e.g. Mandya APMC)"),
    market_date: Optional[str] = Query(None, description="Observation date (YYYY-MM-DD)"),
    search: Optional[str] = Query(None, description="Search market, district, or commodity"),
    min_price: Optional[float] = Query(None, ge=0, description="Minimum price filter"),
    max_price: Optional[float] = Query(None, ge=0, description="Maximum price filter"),
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(50, ge=1, le=50, description="Items per page (max 50)"),
    db: Session = Depends(get_db),
    _rl: None = Depends(_anon_read_limit),
):
    """
    GET /api/markets/prices
    Retrieves verified, non-test agricultural commodity prices with filters, pagination, and per-price source/freshness metadata.
    """
    return MandiMarketService.get_prices(
        db=db,
        commodity=commodity,
        state=state,
        district=district,
        market=market,
        market_date=market_date,
        search=search,
        min_price=min_price,
        max_price=max_price,
        limit=limit,
        page=page,
    )


@router.get("/live/catalogue")
def live_catalogue(
    response: Response,
    state: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    _rl: None = Depends(_anon_read_limit),
):
    """States, districts, markets and commodities (English and Kannada) for the farmer pickers."""
    from . import mandi_live
    response.headers["Cache-Control"] = "public, max-age=60"
    return mandi_live.farmer_catalogue(db, state=state)


@router.get("/live/prices")
def live_market_prices(
    response: Response,
    market_id: str = Query(..., min_length=8, max_length=64),
    db: Session = Depends(get_db),
    _rl: None = Depends(_anon_read_limit),
):
    """Latest published price per commodity for one market, with age, "old" flag and real-history trend."""
    from . import mandi_live
    try:
        data = mandi_live.farmer_market_prices(db, market_id=market_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    response.headers["Cache-Control"] = "public, max-age=10"
    return data


@router.get("/live/version")
def live_version(
    response: Response,
    market_id: Optional[str] = Query(None, max_length=64),
    db: Session = Depends(get_db),
    _rl: None = Depends(_version_read_limit),
):
    """Cheap change token for polling: reload the prices only when it changes."""
    from . import mandi_live
    try:
        data = mandi_live.market_version(db, market_id=market_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    response.headers["Cache-Control"] = "no-cache"
    return data


@router.get("/filters")
def get_market_filters(
    state: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    _rl: None = Depends(_anon_read_limit),
):
    """
    GET /api/markets/filters
    Returns only states, districts, and canonical commodities where verified, non-test price data exists.
    """
    from .manual_mandi_service import ManualMandiService
    return ManualMandiService.get_farmer_filters(db=db, state=state)


@router.get("/monthly")
def get_monthly_aggregates(
    market: str = Query(..., min_length=2, max_length=150),
    commodity: str = Query(..., min_length=2, max_length=100),
    months: int = Query(12, ge=1, le=36),
    db: Session = Depends(get_db),
    _rl: None = Depends(_anon_read_limit),
):
    """GET /api/markets/monthly: average modal, lowest min, highest max, days reported and month-over-month
    change for one market and commodity, from published prices only."""
    from .mandi_publish import monthly_aggregates

    return monthly_aggregates(db, market=market, commodity=commodity, months=months)


class WrongPriceReport(BaseModel):
    note: str = Field("", max_length=500)


@router.post("/prices/{price_id}/report")
def report_wrong_price(
    price_id: str,
    body: WrongPriceReport,
    request: Request,
    db: Session = Depends(get_db),
):
    """POST /api/markets/prices/{id}/report: 'this price looks wrong'. Creates an open item in the staff
    data-quality queue. Limited to 5 reports per IP per 10 minutes."""
    from ...auth.admin_security import get_client_ip
    from ...services.security_rate_limiter import check_rate_limit
    from .mandi_publish import report_wrong_price as _report

    ip = get_client_ip(request) or "unknown"
    check_rate_limit(db, bucket_key=f"mandi_report:{ip}", limit=5, window_seconds=600, ip_address=ip,
                     endpoint="/api/markets/prices/report")
    try:
        return _report(db, price_id=price_id, note=body.note, reporter="signed_in" if request.headers.get("authorization") else "anonymous")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/prices/{commodity}")
def get_commodity_prices(
    commodity: str,
    state: Optional[str] = Query(None),
    district: Optional[str] = Query(None),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """
    GET /api/markets/prices/{commodity}
    Retrieves price observations for a specific commodity across available APMC markets.
    """
    return MandiMarketService.get_commodity_prices(
        db=db,
        commodity=commodity,
        state=state,
        district=district,
        limit=limit,
    )


@router.get("/districts")
def list_market_districts(
    state: Optional[str] = Query(None, description="Filter districts by state"),
    db: Session = Depends(get_db),
):
    """
    GET /api/markets/districts
    Lists supported agricultural districts.
    """
    districts = MandiMarketService.get_districts(db=db, state=state)
    return {
        "state": state or "All",
        "total": len(districts),
        "districts": districts,
    }


@router.get("/locations")
def list_market_locations(
    state: Optional[str] = Query(None),
    district: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """
    GET /api/markets/locations
    Lists registered APMC wholesale market yards and locations.
    """
    locations = MandiMarketService.get_locations(db=db, state=state, district=district)
    return {
        "state": state or "All",
        "district": district or "All",
        "total": len(locations),
        "locations": locations,
    }


@router.get("/sources")
def get_market_sources_info(
    db: Session = Depends(get_db),
):
    """
    GET /api/markets/sources
    Provides transparency regarding data sources, record counts, and latest synchronization status.
    """
    return MandiMarketService.get_sources_info(db=db)


@router.post("/refresh")
async def trigger_market_data_refresh(
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_role(UserRole.admin)),
):
    """
    POST /api/markets/refresh
    Triggers an immediate multi-source market data refresh. Restriced to authorized administrators.
    """
    actor_id = getattr(admin_user, "email", None) or getattr(admin_user, "id", "admin")
    result = await MandiMarketService.refresh_market_data(db=db, actor=actor_id)
    return result
