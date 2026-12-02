"""Comprehensive 18-scenario test suite for Manual Mandi Price Management."""
import asyncio
from datetime import date, timedelta
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.connection import Base, get_db
from app.database.models import (
    AdminAuditLog,
    MandiConflict,
    MandiDataQualityIssue,
    MandiFreshnessRule,
    MandiMarket,
    MandiPriceHistory,
    MandiPriceRecord,
    MandiSyncRun,
)
from app.main import app
from app.services.markets.manual_mandi_service import (
    ManualMandiService,
    ensure_mandi_manual_schema,
    normalise_price_units,
)
from app.services.markets.market_service import MandiMarketService
from app.services.markets.market_validator import MandiPriceSchema


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSessionLocal()
    ensure_mandi_manual_schema(db)

    # Seed catalogue market (NO seed prices!)
    mkt = MandiMarket(
        id="mkt-mandya-1",
        market_name="Mandya APMC",
        district="Mandya",
        state="Karnataka",
        market_type="Principal Yard",
        is_active=True,
    )
    mkt2 = MandiMarket(
        id="mkt-kolar-1",
        market_name="Kolar APMC",
        district="Kolar",
        state="Karnataka",
        market_type="Principal Yard",
        is_active=True,
    )
    db.add_all([mkt, mkt2])
    db.commit()

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    yield db
    # Clean up all test records
    db.query(MandiPriceRecord).filter(MandiPriceRecord.is_test == True).delete()
    db.commit()
    app.dependency_overrides.clear()
    db.close()


def test_01_02_16_auto_fetch_success_and_failure_preserves_records(db_session, monkeypatch):
    # 1. Auto fetch succeeds and writes records
    today = date.today().isoformat()
    sample = [
        MandiPriceSchema(
            commodity="Paddy",  # alias -> Paddy (Dhan)
            market="Mandya APMC",
            district="Mandya",
            state="Karnataka",
            min_price=2200.0,
            max_price=2500.0,
            modal_price=2350.0,
            unit="quintal",
            market_date=today,
            source_name="AGMARKNET",
            verification_status="verified",
        )
    ]

    async def fake_ok(**kwargs):
        return sample

    async def fake_empty(**kwargs):
        return []

    monkeypatch.setattr("app.services.markets.market_sources.AgmarknetSource.fetch_prices", fake_ok)
    monkeypatch.setattr("app.services.markets.market_sources.EnamSource.fetch_prices", fake_empty)
    monkeypatch.setattr("app.services.markets.market_sources.KarnatakaApmcSource.fetch_prices", fake_empty)

    res = asyncio.run(MandiMarketService.refresh_market_data(db_session, actor="test-cron"))
    assert res["status"] == "success"
    assert res["records_saved"] == 1
    assert db_session.query(MandiPriceRecord).filter(MandiPriceRecord.commodity == "Paddy (Dhan)").count() == 1

    # 2 & 16. Auto fetch fails -> existing records remain untouched, sync run logged as failed
    async def fake_fail(**kwargs):
        raise RuntimeError("Upstream 503")

    monkeypatch.setattr("app.services.markets.market_sources.AgmarknetSource.fetch_prices", fake_fail)
    monkeypatch.setattr("app.services.markets.market_sources.EnamSource.fetch_prices", fake_fail)
    monkeypatch.setattr("app.services.markets.market_sources.KarnatakaApmcSource.fetch_prices", fake_fail)

    res2 = asyncio.run(MandiMarketService.refresh_market_data(db_session, actor="test-cron"))
    assert res2["status"] == "failed"
    assert db_session.query(MandiPriceRecord).filter(MandiPriceRecord.commodity == "Paddy (Dhan)").count() == 1
    assert db_session.query(MandiSyncRun).filter(MandiSyncRun.status == "failed").count() >= 1


def test_03_missing_market_appears_in_queue(db_session):
    counts = ManualMandiService.detect_data_quality_issues(db_session)
    assert counts["missing_today"] >= 2
    issues = db_session.query(MandiDataQualityIssue).filter(MandiDataQualityIssue.issue_type == "missing_today").all()
    assert any(i.market_name == "Mandya APMC" for i in issues)


def test_04_05_manual_entry_and_invalid_price_rejections(db_session):
    today = date.today().isoformat()
    # 4. Valid manual entry (is_test=True for test isolation)
    res = ManualMandiService.submit_manual_price(
        db_session,
        market_name="Mandya APMC",
        commodity_name="Tomato",
        min_price=1700.0,
        max_price=2100.0,
        modal_price=1900.0,
        unit="quintal",
        reporting_date=today,
        source_name="APMC Bulletin",
        has_evidence=True,
        save_as_draft=True,
        actor_id="admin-1",
        actor_role="admin",
        is_test=True,
    )
    assert res["verification_status"] == "draft"

    # 5. Invalid prices rejected
    bad_cases = [
        dict(min_price=2200.0, max_price=2000.0, modal_price=2100.0),  # min > max
        dict(min_price=0.0, max_price=100.0, modal_price=50.0),       # zero
        dict(min_price=-10.0, max_price=100.0, modal_price=50.0),     # negative
        dict(reporting_date=(date.today() + timedelta(days=2)).isoformat()),  # future date
        dict(unit=""),                                                # missing unit
        dict(market_name="NonExistent APMC"),                         # unknown market
    ]
    for overrides in bad_cases:
        kw = dict(
            market_name="Mandya APMC",
            commodity_name="Tomato",
            min_price=1700.0,
            max_price=2100.0,
            modal_price=1900.0,
            unit="quintal",
            reporting_date=today,
            source_name="APMC Bulletin",
            actor_id="admin-1",
            actor_role="admin",
            is_test=True,
        )
        kw.update(overrides)
        with pytest.raises(ValueError):
            ManualMandiService.submit_manual_price(db_session, **kw)


def test_06_07_08_09_10_maker_checker_and_farmer_visibility(db_session):
    today = date.today().isoformat()
    # 6. Admin submits for verification
    sub = ManualMandiService.submit_manual_price(
        db_session,
        market_name="Mandya APMC",
        commodity_name="Tomato",
        min_price=1700.0,
        max_price=2100.0,
        modal_price=1900.0,
        unit="quintal",
        reporting_date=today,
        source_name="APMC Bulletin",
        has_evidence=True,
        save_as_draft=False,
        actor_id="maker-1",
        actor_role="admin",
        is_test=False,  # tested via verified farmer query below, then deleted in cleanup
    )
    assert sub["verification_status"] == "pending_verification"

    # 8. Pending record must NOT appear in farmer queries (guest or farmer)
    farmer_res = ManualMandiService.get_farmer_prices(db_session, market="Mandya APMC", commodity="Tomato")
    assert farmer_res["total"] == 0

    # 7. Maker CANNOT verify own record
    with pytest.raises(PermissionError):
        ManualMandiService.review_manual_price(
            db_session,
            price_id=sub["id"],
            decision="approve",
            actor_id="maker-1",
            actor_role="supervisor",
        )

    # 7. Supervisor verifies
    rev = ManualMandiService.review_manual_price(
        db_session,
        price_id=sub["id"],
        decision="approve",
        actor_id="supervisor-1",
        actor_role="supervisor",
    )
    assert rev["verification_status"] == "verified"

    # 9 & 10. Verified record appears in shared API with "Manually Updated" label and no admin fields
    client = TestClient(app)
    resp = client.get("/api/markets/prices?market=Mandya%20APMC&commodity=Tomato")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    rec = body["records"][0]
    assert rec["origin_label"] == "Manually Updated"
    assert rec["source_label"] == "Manually updated by Agro AI team - source supported"
    assert "entered_by" not in rec
    assert "verified_by" not in rec

    # Cleanup
    db_session.query(MandiPriceRecord).filter(MandiPriceRecord.id == sub["id"]).delete()
    db_session.commit()


def test_11_12_expiry_and_history_retained(db_session):
    old_date = (date.today() - timedelta(days=10)).isoformat()
    rec = MandiPriceRecord(
        id=str(uuid.uuid4()),
        commodity="Tomato",
        market="Mandya APMC",
        district="Mandya",
        state="Karnataka",
        min_price=1000.0,
        max_price=1400.0,
        modal_price=1200.0,
        unit="quintal",
        unit_original="quintal",
        market_date=old_date,
        reporting_date=old_date,
        source_name="AGMARKNET",
        verification_status="verified",
        is_test=False,
    )
    db_session.add(rec)
    db_session.commit()

    expired_count = ManualMandiService.expire_old_records(db_session)
    assert expired_count == 1
    db_session.refresh(rec)
    assert rec.verification_status == "expired"
    assert db_session.query(MandiPriceHistory).filter(MandiPriceHistory.price_id == rec.id).count() == 1


def test_13_14_15_conflict_resolution_audit_and_rbac(db_session):
    today = date.today().isoformat()
    official = MandiPriceRecord(
        id="off-1",
        commodity="Tomato",
        market="Kolar APMC",
        district="Kolar",
        state="Karnataka",
        min_price=1500.0,
        max_price=1800.0,
        modal_price=1650.0,
        unit="quintal",
        unit_original="quintal",
        market_date=today,
        reporting_date=today,
        source_name="AGMARKNET",
        origin="official_feed",
        origin_class="official",
        source_priority=1,
        verification_status="verified",
        is_test=False,
    )
    db_session.add(official)
    db_session.commit()

    # Submit manual price for same day/market/commodity with super_admin override
    sub = ManualMandiService.submit_manual_price(
        db_session,
        market_name="Kolar APMC",
        commodity_name="Tomato",
        min_price=1600.0,
        max_price=2000.0,
        modal_price=1850.0,
        unit="quintal",
        reporting_date=today,
        source_name="APMC Slip",
        has_evidence=True,
        actor_id="admin-2",
        actor_role="super_admin",
        override_reason="Verified APMC slip differs from feed",
    )
    # 15. Unauthorised role (staff) cannot verify
    with pytest.raises(PermissionError):
        ManualMandiService.review_manual_price(
            db_session, price_id=sub["id"], decision="approve", actor_id="staff-1", actor_role="staff"
        )

    # 13. Supervisor approves -> conflict created
    rev = ManualMandiService.review_manual_price(
        db_session, price_id=sub["id"], decision="approve", actor_id="sup-1", actor_role="supervisor"
    )
    assert rev["conflict_flag"] is True
    assert rev["conflict_id"] is not None

    resolved = ManualMandiService.resolve_price_conflict(
        db_session,
        conflict_id=rev["conflict_id"],
        resolution="keep_a",
        reason="Official feed confirmed accurate",
        actor_id="super-1",
        actor_role="super_admin",
    )
    assert resolved["status"] == "resolved"
    # 14. Audit log written
    assert db_session.query(AdminAuditLog).filter(AdminAuditLog.action == "mandi_conflict_resolved").count() == 1


def test_17_unit_conversion_and_original_preserved():
    u_kg, mn, mx, md = normalise_price_units("kg", 15.0, 20.0, 18.0)
    assert u_kg == "Rs/quintal"
    assert (mn, mx, md) == (1500.0, 2000.0, 1800.0)

    u_t, mn_t, mx_t, md_t = normalise_price_units("tonne", 20000.0, 24000.0, 22000.0)
    assert (mn_t, mx_t, md_t) == (2000.0, 2400.0, 2200.0)

    u_o, mn_o, mx_o, md_o = normalise_price_units("other", 50.0, 70.0, 60.0)
    assert (mn_o, mx_o, md_o) == (None, None, None)


def test_18_manual_cannot_overwrite_newer_official_without_super_admin_override(db_session):
    today = date.today().isoformat()
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    official = MandiPriceRecord(
        id="off-newer",
        commodity="Onion",
        market="Mandya APMC",
        district="Mandya",
        state="Karnataka",
        min_price=1800.0,
        max_price=2200.0,
        modal_price=2000.0,
        unit="quintal",
        unit_original="quintal",
        market_date=today,
        reporting_date=today,
        source_name="AGMARKNET",
        origin="official_feed",
        origin_class="official",
        source_priority=1,
        verification_status="verified",
        is_test=False,
    )
    db_session.add(official)
    db_session.commit()

    with pytest.raises(ValueError):
        ManualMandiService.submit_manual_price(
            db_session,
            market_name="Mandya APMC",
            commodity_name="Onion",
            min_price=1700.0,
            max_price=2100.0,
            modal_price=1900.0,
            unit="quintal",
            reporting_date=yesterday,
            source_name="Manual",
            actor_id="admin-1",
            actor_role="admin",
        )
