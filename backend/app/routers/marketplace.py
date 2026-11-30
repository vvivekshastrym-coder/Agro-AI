from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import cast, func, or_, String
from typing import Optional
import math
from ..database.connection import get_db
from ..database.models import MarketplaceInquiry, MarketplaceProduct, MarketplaceSeller, User, UserRole
from ..auth.deps import get_current_user
from ..demo_data import demo_data_enabled

router = APIRouter()

CATEGORY_VALUES = {
    "seed": ("seed", "seeds"),
    "fertilizer": ("fertilizer", "fertilizers"),
    "pesticide": ("pesticide", "pesticides"),
}


def _category_values(category: Optional[str]):
    if category is None or category.strip().casefold() in {"", "all", "all products"}:
        return None
    value = category.strip().casefold()
    for canonical, variants in CATEGORY_VALUES.items():
        if value in variants:
            return variants
    raise HTTPException(status_code=422, detail="Category must be Seeds, Fertilizers, or Pesticides.")


def verified_inputs_query(db: Session, now: Optional[datetime] = None):
    now = now or datetime.now(timezone.utc)
    fresh_since = now - timedelta(days=7)
    return db.query(MarketplaceProduct).join(
        MarketplaceSeller, MarketplaceSeller.id == MarketplaceProduct.seller_id
    ).filter(
        func.lower(func.trim(MarketplaceProduct.category)).in_(("seed", "seeds", "fertilizer", "fertilizers", "pesticide", "pesticides")),
        MarketplaceSeller.is_verified.is_(True),
        MarketplaceSeller.is_active.is_(True),
        MarketplaceSeller.name.is_not(None),
        MarketplaceSeller.name != "",
        MarketplaceProduct.verification_status == "verified",
        MarketplaceProduct.is_verified.is_(True),
        MarketplaceProduct.verified_at.is_not(None),
        MarketplaceProduct.price_status == "verified_current",
        MarketplaceProduct.price_verified_at.is_not(None),
        MarketplaceProduct.price_verified_at >= fresh_since,
        MarketplaceProduct.current_price.is_not(None),
        MarketplaceProduct.current_price > 0,
        MarketplaceProduct.pack_size_value.is_not(None),
        MarketplaceProduct.pack_size_value > 0,
        MarketplaceProduct.unit.is_not(None),
        MarketplaceProduct.source_url.ilike("https://%"),
        MarketplaceProduct.price_source_url.ilike("https://%"),
        MarketplaceProduct.in_stock.is_(True),
        MarketplaceProduct.availability_verified_at.is_not(None),
        MarketplaceProduct.availability_verified_at >= fresh_since,
    )


class InputInquiryRequest(BaseModel):
    message: str = Field(..., min_length=5, max_length=1000)

def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2)**2
    return round(R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 1)

def _ensure_default_inputs(db: Session):
    if not demo_data_enabled():
        return
    if db.query(MarketplaceProduct).count() > 0:
        return
    seller = db.query(MarketplaceSeller).filter(MarketplaceSeller.id == "seller_iffco_mandya").first()
    if not seller:
        seller = MarketplaceSeller(
            id="seller_iffco_mandya",
            name="IFFCO eBazar & Raitha Samparka Kendra",
            seller_type="Co-operative",
            license_number="KA-MND-FERT-2024-089",
            district="Mandya",
            state="Karnataka",
            lat=12.5218,
            lon=76.8951,
            rating=4.9,
            is_verified=True
        )
        db.add(seller)
        try:
            db.commit()
        except Exception:
            db.rollback()
            return

    default_products = [
        ("inp_nano_urea", "IFFCO Nano Urea Liquid Fertilizer", "Fertilizer", "IFFCO", "500 ml", 0.5, 240.0, 225.0, 0.0, 1),
        ("inp_dap_50kg", "IFFCO DAP (18-46-0) Basal Fertilizer", "Fertilizer", "IFFCO", "50 kg", 50.0, 1350.0, 1350.0, 40.0, 1),
        ("inp_npk_19", "Coromandel Gromor 19:19:19 Water Soluble", "Fertilizer", "Coromandel", "1 kg", 1.0, 165.0, 145.0, 20.0, 1),
        ("inp_mancozeb", "Indofil M-45 (Mancozeb 75% WP Fungicide)", "Pesticide", "Indofil", "500 g", 0.5, 340.0, 295.0, 25.0, 1),
        ("inp_amistar", "Syngenta Amistar Top (Azoxystrobin + Difenoconazole)", "Pesticide", "Syngenta", "200 ml", 0.2, 980.0, 860.0, 25.0, 2),
        ("inp_neem_oil", "Katyayani Azadirachtin 10,000 ppm Organic Neem Oil", "Pesticide", "Katyayani Organics", "1 Litre", 1.0, 650.0, 520.0, 20.0, 1),
        ("inp_tomato_seed", "Syngenta Abhinav F1 Hybrid Tomato Seeds", "Seed", "Syngenta", "10 g (approx 3000 seeds)", 0.01, 680.0, 610.0, 15.0, 1),
        ("inp_paddy_seed", "Kaveri Sona Masoori (BPT-5204) Certified Paddy Seed", "Seed", "Kaveri Seeds", "25 kg", 25.0, 1250.0, 1120.0, 40.0, 2),
        ("inp_onion_seed", "NHRDF Bhima Super Red Onion Certified Seeds", "Seed", "NHRDF", "500 g", 0.5, 950.0, 840.0, 20.0, 2),
    ]
    for pid, title, cat, brand, psize, pval, mrp, cur_p, deliv, days in default_products:
        db.add(MarketplaceProduct(
            id=pid,
            seller_id=seller.id,
            title=title,
            category=cat,
            brand=brand,
            pack_size=psize,
            pack_size_value=pval,
            mrp=mrp,
            current_price=cur_p,
            in_stock=True,
            stock_count=50,
            delivery_charge=deliv,
            delivery_estimate_days=days,
            data_source="IFFCO eBazar / Raitha Samparka Kendra Verified Feed"
        ))
    try:
        db.commit()
    except Exception:
        db.rollback()


@router.get("/inputs")
async def search_input_marketplace(
    category: Optional[str] = Query(None, max_length=30),
    query: Optional[str] = Query(None, max_length=120),
    brand: Optional[str] = Query(None, max_length=100),
    crop: Optional[str] = Query(None, max_length=100),
    location: Optional[str] = Query(None, max_length=100),
    min_price: Optional[float] = Query(None, ge=0),
    max_price: Optional[float] = Query(None, ge=0),
    sort: str = Query("price", pattern="^(price|relevance)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=50),
    lat: Optional[float] = Query(None),
    lon: Optional[float] = Query(None),
    db: Session = Depends(get_db)
):
    """
    Return only Super Admin-reviewed products with a recently verified seller price.
    No production sample catalog or fallback price is generated.
    """
    now = datetime.now(timezone.utc)
    q = verified_inputs_query(db, now)
    if category:
        category_values = _category_values(category)
        if category_values:
            q = q.filter(func.lower(func.trim(MarketplaceProduct.category)).in_(category_values))
        if category.strip().casefold() in {"pesticide", "pesticides"}:
            q = q.filter(MarketplaceProduct.registration_reference.is_not(None))
    if query:
        term = f"%{query.strip()}%"
        q = q.filter(or_(MarketplaceProduct.title.ilike(term), MarketplaceProduct.brand.ilike(term), MarketplaceProduct.manufacturer.ilike(term)))
    if brand:
        q = q.filter(MarketplaceProduct.brand.ilike(f"%{brand.strip()}%"))
    if crop:
        q = q.filter(cast(MarketplaceProduct.suitable_crops, String).ilike(f"%{crop.strip()}%"))
    if location:
        term = f"%{location.strip()}%"
        q = q.filter(or_(MarketplaceSeller.district.ilike(term), MarketplaceSeller.state.ilike(term)))
    if min_price is not None and max_price is not None and min_price > max_price:
        raise HTTPException(status_code=422, detail="Minimum price cannot exceed maximum price.")
    if min_price is not None:
        q = q.filter(MarketplaceProduct.current_price >= min_price)
    if max_price is not None:
        q = q.filter(MarketplaceProduct.current_price <= max_price)

    total = q.count()
    if sort == "price":
        q = q.order_by((MarketplaceProduct.current_price / func.nullif(MarketplaceProduct.pack_size_value, 0)).asc())
    else:
        q = q.order_by(MarketplaceProduct.title.asc())
    products = q.offset((page - 1) * page_size).limit(page_size).all()

    results = []
    for p in products:
        seller = p.seller
        divisor = p.pack_size_value if p.pack_size_value and p.pack_size_value > 0 else None
        price_per_unit = round(p.current_price / divisor, 2) if divisor else None
        dist_km = None
        if lat is not None and lon is not None and seller and seller.lat is not None and seller.lon is not None:
            dist_km = haversine_km(lat, lon, seller.lat, seller.lon)
        results.append({
            "product_id": p.id,
            "title": p.title,
            "category": p.category,
            "brand": p.brand,
            "manufacturer": p.manufacturer,
            "description": p.description,
            "pack_size": p.pack_size,
            "image_url": p.image_url if p.image_url and p.image_url.lower().startswith("https://") else None,
            "pack_size_value": p.pack_size_value,
            "unit": p.unit,
            "suitable_crops": p.suitable_crops or [],
            "current_price": p.current_price,
            "currency": p.currency or "INR",
            "price_per_unit": price_per_unit,
            "price_status": p.price_status,
            "price_verified_at": p.price_verified_at.isoformat() if p.price_verified_at else None,
            "price_source_url": p.price_source_url,
            "product_verified_at": p.verified_at.isoformat() if p.verified_at else None,
            "registration_reference": p.registration_reference,
            "in_stock": p.in_stock,
            "availability_verified_at": p.availability_verified_at.isoformat() if p.availability_verified_at else None,
            "availability": "Available" if p.in_stock is True else "Unknown",
            "seller_name": seller.name,
            "seller": {
                "name": seller.name,
                "type": seller.seller_type,
                "district": seller.district,
                "state": seller.state,
                "distance_km": dist_km,
                "distance_type": "Straight-line distance (GPS)" if dist_km is not None else None,
            },
            "metadata": {
                "source_url": p.source_url,
                "last_updated": p.last_updated.isoformat() if p.last_updated else None,
            }
        })
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "products": results,
        "data_status": "available" if total else "empty",
        "message": "Verified current product prices are available." if total else "No verified products are currently available in this category.",
        "as_of": now.isoformat(),
    }


@router.post("/inputs/{product_id}/inquiries", status_code=201)
async def create_input_inquiry(
    product_id: str,
    body: InputInquiryRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if user.role != UserRole.farmer or not user.is_verified:
        raise HTTPException(status_code=403, detail="A verified farmer account is required to inquire about products.")
    product = verified_inputs_query(db).filter(MarketplaceProduct.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="This product is not currently available for inquiry.")
    inquiry = MarketplaceInquiry(
        user_id=user.id,
        product_id=product.id,
        seller_id=product.seller_id,
        message=body.message.strip(),
    )
    db.add(inquiry)
    db.commit()
    db.refresh(inquiry)
    return {"success": True, "inquiry_id": inquiry.id, "created_at": inquiry.created_at.isoformat() if inquiry.created_at else None}
