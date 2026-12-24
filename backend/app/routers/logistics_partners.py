"""Logistics partner helpers kept from the dual-portal work (migration 0009).

Registration moved to secure, sign-in-only draft flows:
  * individual drivers  -> /api/drivers                         (routers/drivers.py)
  * transport companies -> /api/logistics/company-application   (routers/company_partners.py)
  * admin verification  -> /api/admin/drivers and /api/admin/logistics/companies
The old guest one-shot endpoints (/driver-registration, /company-registration), the public
status lookup, unbound uploads and the role-less /admin/* routes were removed: they trusted a
client-supplied otp_verified flag, stored full PAN/bank data and let any admin role approve.

What remains: the vehicle category list and approved-partner discovery for the (disabled)
booking flow.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from typing import Optional, List, Dict, Any
import re

from ..auth.deps import get_current_user
from ..database.connection import get_db
from ..database.models import (
    LogisticsPartnerApplication, TransportCompany, IndividualDriverVehicle,
)

router = APIRouter()


VEHICLE_CATEGORIES = [
    {"id": "Tractor with trailer", "label": "Tractor with trailer", "default_capacity_tons": 3.0},
    {"id": "Mini truck", "label": "Mini truck", "default_capacity_tons": 1.0},
    {"id": "Pickup vehicle", "label": "Pickup vehicle", "default_capacity_tons": 1.5},
    {"id": "Tata Ace", "label": "Tata Ace", "default_capacity_tons": 0.8},
    {"id": "Goods auto", "label": "Goods auto", "default_capacity_tons": 0.5},
    {"id": "Truck", "label": "Truck", "default_capacity_tons": 6.0},
    {"id": "Lorry", "label": "Lorry", "default_capacity_tons": 10.0},
    {"id": "Refrigerated vehicle", "label": "Refrigerated vehicle", "default_capacity_tons": 3.5},
    {"id": "Other commercial vehicles", "label": "Other commercial vehicles", "default_capacity_tons": 2.0},
]


def _normalize_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) >= 10:
        return digits[-10:]
    return digits


def _mask_phone(phone: Optional[str]) -> Optional[str]:
    digits = _normalize_phone(phone or "")
    if len(digits) < 4:
        return None
    return "******" + digits[-4:]


@router.get("/vehicle-categories")
async def list_vehicle_categories():
    return {"categories": VEHICLE_CATEGORIES}


# ─── Farmer Discovery (Strictly Verified Partners, Masked Private Info) ───────

@router.get("/available-drivers")
async def list_available_verified_drivers(
    district: Optional[str] = Query(None),
    vehicle_type: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    """Returns ONLY admin-approved and active Individual Drivers and Company Drivers with approved vehicles.
    Pending, rejected, or suspended drivers/companies/vehicles are strictly hidden.
    Driving licence numbers, raw RC/insurance docs, and bank details are never exposed.
    """
    results: List[Dict[str, Any]] = []

    # 1. Approved Individual Drivers
    ind_apps = (
        db.query(LogisticsPartnerApplication)
        .filter(
            LogisticsPartnerApplication.partner_type == "individual",
            LogisticsPartnerApplication.status == "approved",
        )
        .all()
    )
    for app_row in ind_apps:
        if district and (app_row.district or "").lower() != district.strip().lower():
            areas = (app_row.service_areas_data or {}).get("operating_districts") or []
            if not any(d.lower() == district.strip().lower() for d in areas):
                continue
        approved_vehicles = (
            db.query(IndividualDriverVehicle)
            .filter_by(application_id=app_row.application_id, verification_status="approved", is_active=True)
            .all()
        )
        if not approved_vehicles:
            continue
        for v in approved_vehicles:
            if vehicle_type and vehicle_type.strip().lower() not in (v.vehicle_type or "").lower():
                continue
            results.append({
                "partner_type": "individual",
                "driver_name": app_row.full_name,
                "contact_masked": _mask_phone(app_row.mobile_number),
                "district": app_row.district,
                "state": app_row.state,
                "vehicle_type": v.vehicle_type,
                "vehicle_model": v.model or v.brand,
                "capacity_tons": v.capacity_tons,
                "operating_districts": (app_row.service_areas_data or {}).get("operating_districts", [app_row.district]),
                "goods_carried": (app_row.service_areas_data or {}).get("goods_carried", []),
                "verified": True,
            })

    # 2. Approved Company Drivers with Approved Company & Approved Vehicle
    approved_companies = (
        db.query(TransportCompany)
        .filter(TransportCompany.verification_status == "approved", TransportCompany.is_active == True)
        .all()
    )
    for comp in approved_companies:
        if district and (comp.district or "").lower() != district.strip().lower():
            continue
        approved_fleet = {
            v.registration_number: v
            for v in comp.fleet_vehicles
            if v.verification_status == "approved" and v.is_active
        }
        if not approved_fleet:
            continue
        for cd in comp.company_drivers:
            if cd.verification_status != "approved" or not cd.is_active:
                continue
            assigned_v = approved_fleet.get(cd.assigned_vehicle_reg) if cd.assigned_vehicle_reg else next(iter(approved_fleet.values()), None)
            if not assigned_v:
                continue
            if vehicle_type and vehicle_type.strip().lower() not in (assigned_v.vehicle_type or "").lower():
                continue
            results.append({
                "partner_type": "company",
                "company_name": comp.company_name,
                "driver_name": cd.full_name,
                "contact_masked": _mask_phone(cd.mobile),
                "district": comp.district,
                "state": comp.state,
                "vehicle_type": assigned_v.vehicle_type,
                "vehicle_model": assigned_v.model or assigned_v.brand,
                "capacity_tons": assigned_v.capacity_tons,
                "verified": True,
            })

    return {"count": len(results), "drivers": results}
