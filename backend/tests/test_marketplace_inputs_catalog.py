from datetime import datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient

from app.database.connection import SessionLocal
from app.database.models import MarketplaceProduct, MarketplaceSeller
from app.main import app

client = TestClient(app)


def _catalog_record(**product_overrides):
    sid = f"input-seller-{uuid.uuid4().hex}"
    pid = f"input-product-{uuid.uuid4().hex}"
    seller = MarketplaceSeller(
        id=sid, name="Verified District Dealer", seller_type="Authorized dealer",
        license_number="LIC-TEST-001", district="Mandya", state="Karnataka", is_verified=True,
    )
    values = dict(
        id=pid, seller_id=sid, title="Verified DAP 18-46-0", category="Fertilizer",
        brand="Farm Brand", manufacturer="Farm Manufacturer", pack_size="50 kg",
        pack_size_value=50, unit="kg", suitable_crops=["Tomato"], current_price=1350, mrp=1400,
        is_verified=True, verification_status="verified", verified_at=datetime.now(timezone.utc), price_status="verified_current",
        price_verified_at=datetime.now(timezone.utc), source_url="https://manufacturer.example/product",
        price_source_url="https://dealer.example/price", data_source="Authorized seller feed",
    )
    values.update(product_overrides)
    with SessionLocal() as db:
        db.add_all([seller, MarketplaceProduct(**values)])
        db.commit()
    return pid, sid


def _cleanup(records):
    with SessionLocal() as db:
        for pid, sid in records:
            db.query(MarketplaceProduct).filter_by(id=pid).delete()
            db.query(MarketplaceSeller).filter_by(id=sid).delete()
        db.commit()


def test_inputs_catalog_returns_real_empty_state_without_seeding_products():
    response = client.get("/api/market/inputs")
    assert response.status_code == 200
    body = response.json()
    assert body["data_status"] in {"empty", "available"}
    assert isinstance(body["products"], list)
    assert body["total"] >= len(body["products"])
    assert "verified" in body["message"].lower()


def test_inputs_admin_console_requires_super_admin():
    response = client.get("/api/admin/inputs-catalog")
    assert response.status_code in {401, 403}


def test_only_recently_verified_products_and_prices_are_public():
    records = []
    try:
        good = _catalog_record()
        records.append(good)
        unverified = _catalog_record(is_verified=False)
        records.append(unverified)
        stale = _catalog_record(price_verified_at=datetime.now(timezone.utc) - timedelta(days=8))
        records.append(stale)
        no_source = _catalog_record(price_source_url=None)
        records.append(no_source)
        pesticide_no_registration = _catalog_record(category="Pesticide", registration_reference=None)
        records.append(pesticide_no_registration)

        response = client.get("/api/market/inputs?category=Fertilizer&brand=Farm+Brand&location=Mandya")
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 1
        product = body["products"][0]
        assert product["product_id"] == good[0]
        assert product["price_per_unit"] == 27.0
        assert product["unit"] == "kg"
        assert product["price_status"] == "verified_current"
        assert product["price_source_url"] == "https://dealer.example/price"
        assert product["in_stock"] is None
        assert "mrp" not in product
        crop = client.get("/api/market/inputs?crop=Tomato")
        assert crop.status_code == 200
        assert good[0] in {row["product_id"] for row in crop.json()["products"]}
        assert client.get("/api/market/inputs?min_price=1400").json()["total"] == 0
        assert client.get("/api/market/inputs?min_price=1400&max_price=1300").status_code == 422

        pesticide = client.get("/api/market/inputs?category=Pesticide")
        assert pesticide.status_code == 200
        assert all(item["registration_reference"] for item in pesticide.json()["products"])
    finally:
        _cleanup(records)


def test_inputs_catalog_supports_pagination_and_rejects_invalid_sort():
    records = []
    try:
        records.extend([_catalog_record(title=f"Catalog item {i}") for i in range(3)])
        response = client.get("/api/market/inputs?page=2&page_size=1&sort=relevance")
        assert response.status_code == 200
        assert response.json()["total"] >= 3
        assert len(response.json()["products"]) == 1
        assert client.get("/api/market/inputs?sort=unknown").status_code == 422
    finally:
        _cleanup(records)
