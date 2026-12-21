"""Phase 2 (build plan): mandi direct publish with automatic holds and undo, bulk CSV, monthly aggregates,
labels and stale greying, wrong-price reports, anonymous rate limit; schemes trust fields and outdated reports;
diagnosis history delete/export; About Us content. All prices below are test fixtures in a test-only market
("P2 Testpur APMC") and are deleted at the end of the module.
"""
import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient

from app.database.connection import SessionLocal
from app.database.models import (
    AdminAuditLog, ApiRateLimit, DiagnosisReport, GovernmentScheme, MandiDataQualityIssue, MandiMarket,
    MandiPriceHistory, MandiPriceRecord, MandiPublishSettings, SchemeOutdatedReport, SiteContent,
)
from app.main import app
from app.services.markets.manual_mandi_service import ManualMandiService, ensure_mandi_manual_schema
from app.services.markets import mandi_publish as P

from test_logistics_core_phase1 import _super, _user, _worker  # noqa: E402  (same admin/user helpers)

client = TestClient(app)
ADM = "/api/admin/mandi"
MKT = "P2 Testpur APMC"
MKT2 = "P2 Otherpur APMC"
MKT3 = "P2 Govpur APMC"
COMM = "Onion"


def _today(offset=0):
    return (dt.date.today() - dt.timedelta(days=offset)).isoformat()


@pytest.fixture(scope="module", autouse=True)
def mandi_market():
    with SessionLocal() as db:
        ensure_mandi_manual_schema(db)
        for name in (MKT, MKT2, MKT3):
            if not db.query(MandiMarket).filter(MandiMarket.market_name == name).first():
                db.add(MandiMarket(id=str(uuid.uuid4()), market_name=name, district="P2district", state="Karnataka"))
        db.query(MandiPublishSettings).delete()
        db.commit()
    yield
    with SessionLocal() as db:
        ids = [r.id for r in db.query(MandiPriceRecord.id).filter(MandiPriceRecord.market.in_([MKT, MKT2, MKT3])).all()]
        if ids:
            db.query(MandiPriceHistory).filter(MandiPriceHistory.price_id.in_(ids)).delete(synchronize_session=False)
            db.query(MandiPriceRecord).filter(MandiPriceRecord.id.in_(ids)).delete(synchronize_session=False)
        db.query(MandiDataQualityIssue).filter(MandiDataQualityIssue.market_name.in_([MKT, MKT2, MKT3])).delete(synchronize_session=False)
        db.query(MandiMarket).filter(MandiMarket.market_name.in_([MKT, MKT2, MKT3])).delete(synchronize_session=False)
        db.query(MandiPublishSettings).delete()
        db.commit()


@pytest.fixture(autouse=True)
def no_rate_limit_carryover():
    with SessionLocal() as db:
        db.query(ApiRateLimit).filter(ApiRateLimit.bucket_key.like("mandi_%")).delete(synchronize_session=False)
        db.query(ApiRateLimit).filter(ApiRateLimit.bucket_key.like("scheme_report:%")).delete(synchronize_session=False)
        db.commit()


def _submit(db, modal, actor="staff-a", role="staff", day=0, market=MKT, **kw):
    return ManualMandiService.submit_manual_price(
        db, market_name=market, commodity_name=COMM, min_price=modal - 100, max_price=modal + 100, modal_price=modal,
        unit="quintal", reporting_date=_today(day), source_name="APMC notice board", actor_id=actor, actor_role=role, **kw,
    )


def _farmer_rows(market=MKT):
    r = client.get("/api/markets/prices", params={"market": market, "commodity": COMM})
    assert r.status_code == 200, r.text
    return r.json()["records"]


# ── holds and direct publish ────────────────────────────────────────────────

def test_first_ever_price_is_held_then_released_by_someone_else():
    with SessionLocal() as db:
        res = _submit(db, 2000, day=3)
    assert res["verification_status"] == "pending_verification"
    assert res["published"] is False
    assert any("First price" in h for h in res["hold_reasons"])
    assert _farmer_rows() == []
    with SessionLocal() as db:
        with pytest.raises(PermissionError):  # author cannot release own hold
            ManualMandiService.review_manual_price(db, price_id=res["id"], decision="approve", actor_id="staff-a", actor_role="supervisor")
        out = ManualMandiService.review_manual_price(db, price_id=res["id"], decision="approve", actor_id="mid-1", actor_role="admin")
    assert out["verification_status"] == "verified"
    rows = _farmer_rows()
    assert len(rows) == 1 and rows[0]["modal_price"] == 2000
    assert rows[0]["display_label"].startswith("Manually updated by Agro AI, ")
    assert "entered_by" not in rows[0] and "hold_reason" not in rows[0]


def test_normal_price_publishes_directly_and_shows_label():
    with SessionLocal() as db:
        res = _submit(db, 2200, day=2)  # +10% vs 30-day average → no hold
    assert res["verification_status"] == "verified" and res["published"] is True and res["hold_reasons"] == []
    with SessionLocal() as db:
        rec = db.get(MandiPriceRecord, res["id"])
        assert rec.direct_publish is True and rec.verified_by is None
    assert any(r["modal_price"] == 2200 for r in _farmer_rows())


def test_big_change_is_held_with_reason():
    with SessionLocal() as db:
        res = _submit(db, 3200, day=1)  # ~52% above the 2100 average
    assert res["verification_status"] == "pending_verification"
    assert any("% away from the 30-day average" in h for h in res["hold_reasons"])
    assert all(r["modal_price"] != 3200 for r in _farmer_rows())
    # Visible in the admin queue with its reason
    sa = _super()
    q = client.get(f"{ADM}/queue/verification", headers=sa).json()["items"]
    item = next(i for i in q if i["id"] == res["id"])
    assert item["hold_reasons"]


def test_old_reporting_date_is_held():
    with SessionLocal() as db:
        res = _submit(db, 2100, day=12)
    assert res["verification_status"] == "pending_verification"
    assert any("older than 7 days" in h for h in res["hold_reasons"])


def test_out_of_order_prices_are_refused():
    with SessionLocal() as db:
        with pytest.raises(ValueError):
            ManualMandiService.submit_manual_price(
                db, market_name=MKT, commodity_name=COMM, min_price=2500, max_price=2600, modal_price=2000,
                unit="quintal", reporting_date=_today(), source_name="x", actor_id="staff-a", actor_role="staff")


def _raw_row(db, market, day, modal, *, official):
    mkt = db.query(MandiMarket).filter_by(market_name=market).first()
    db.add(MandiPriceRecord(
        id=str(uuid.uuid4()), market_id=mkt.id, commodity=COMM, market=market, district="P2district", state="Karnataka",
        min_price=modal - 100, max_price=modal + 100, modal_price=modal, unit="quintal", market_date=day, reporting_date=day,
        origin="official_feed" if official else "admin_entered_unverified", origin_class="official" if official else "manual",
        source_priority=1 if official else 5, source_name="AGMARKNET" if official else "Staff entry",
        verification_status="verified", is_manual=not official, direct_publish=not official, is_test=False,
        unit_original="quintal", min_price_original=modal - 100, max_price_original=modal + 100, modal_price_original=modal,
    ))


def test_government_row_supersedes_staff_row_same_date():
    day = _today(4)
    with SessionLocal() as db:
        _raw_row(db, MKT3, day, 2120, official=False)  # staff price entered before the feed arrived
        _raw_row(db, MKT3, day, 2150, official=True)
        db.commit()
        with pytest.raises(ValueError):  # staff cannot enter a price over a government row for that date
            _submit(db, 2130, day=4, market=MKT3)
    same_day = [r for r in _farmer_rows(MKT3) if r["reporting_date"] == day]
    assert len(same_day) == 1 and same_day[0]["modal_price"] == 2150
    assert same_day[0]["display_label"].startswith("Government (data.gov.in), updated ")


def test_stale_after_seven_days_is_greyed_not_hidden():
    with SessionLocal() as db:
        rec = db.query(MandiPriceRecord).filter(MandiPriceRecord.market == MKT, MandiPriceRecord.modal_price == 2000).first()
        rec.reporting_date = rec.market_date = _today(9)
        db.commit()
    rows = _farmer_rows()
    old = next(r for r in rows if r["modal_price"] == 2000)
    assert old["stale"] is True and old["stale_warning"] is True
    fresh = next(r for r in rows if r["modal_price"] == 2200)
    assert fresh["stale"] is False and fresh["freshness"] != "stale"


# ── undo ────────────────────────────────────────────────────────────────────

def test_author_can_undo_new_entry_within_window():
    with SessionLocal() as db:
        res = _submit(db, 2150, day=0, actor="staff-b")
    assert res["verification_status"] == "verified"
    with SessionLocal() as db:
        with pytest.raises(PermissionError):
            P.undo_entry(db, price_id=res["id"], actor_id="staff-other", actor_role="staff", reason="not mine")
        out = P.undo_entry(db, price_id=res["id"], actor_id="staff-b", actor_role="staff", reason="typo in price")
    assert out["outcome"] == "withdrawn"
    assert all(r["modal_price"] != 2150 for r in _farmer_rows())
    with SessionLocal() as db:
        with pytest.raises(ValueError):  # nothing left to undo
            P.undo_entry(db, price_id=res["id"], actor_id="staff-b", actor_role="staff", reason="again")
        assert db.query(AdminAuditLog).filter(AdminAuditLog.action == "manual_price_undone", AdminAuditLog.target_id == res["id"]).count() == 1


def test_undo_restores_previous_values_and_window_applies_to_staff_only():
    with SessionLocal() as db:
        first = _submit(db, 2180, day=5, actor="staff-c")
        second = _submit(db, 2190, day=5, actor="staff-c")  # same row edited
    assert first["id"] == second["id"]
    with SessionLocal() as db:
        hist = (db.query(MandiPriceHistory).filter(MandiPriceHistory.price_id == second["id"])
                .order_by(MandiPriceHistory.changed_at.asc()).all())
        for i, h in enumerate(hist):  # move both entries back in time, keeping their order
            h.changed_at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=4) + dt.timedelta(minutes=i)
        db.commit()
        with pytest.raises(PermissionError):
            P.undo_entry(db, price_id=second["id"], actor_id="staff-c", actor_role="staff", reason="late undo")
        out = P.undo_entry(db, price_id=second["id"], actor_id="mid-2", actor_role="admin", reason="restore previous")
        assert out["outcome"] == "restored"
        rec = db.get(MandiPriceRecord, second["id"])
        assert rec.modal_price == 2180


def test_admin_undo_endpoint_and_recent_entries():
    sa = _super()
    with SessionLocal() as db:
        res = _submit(db, 2140, day=6, actor="staff-d")
    r = client.get(f"{ADM}/recent-entries", headers=sa)
    assert r.status_code == 200 and any(i["id"] == res["id"] for i in r.json()["items"])
    r = client.post(f"{ADM}/prices/{res['id']}/undo", headers=sa, json={"reason": "checked with APMC"})
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "withdrawn"


# ── thresholds ──────────────────────────────────────────────────────────────

def test_only_super_admin_changes_thresholds_and_it_is_logged():
    sa = _super()
    staff_h, _ = _worker(sa, "staff")
    assert client.put(f"{ADM}/publish-settings", headers=staff_h, json={"hold_change_pct": 50}).status_code == 403
    assert client.put(f"{ADM}/publish-settings", headers=sa, json={"hold_change_pct": 1}).status_code == 400
    r = client.put(f"{ADM}/publish-settings", headers=sa, json={"hold_change_pct": 30, "undo_window_minutes": 30})
    assert r.status_code == 200 and r.json()["hold_change_pct"] == 30
    assert client.get(f"{ADM}/publish-settings", headers=staff_h).status_code == 200
    with SessionLocal() as db:
        assert db.query(AdminAuditLog).filter(AdminAuditLog.action == "mandi_publish_settings_changed").count() >= 1


# ── bulk CSV ────────────────────────────────────────────────────────────────

def _csv(rows):
    head = "market,commodity,unit,min_price,max_price,modal_price,reporting_date,source_name\n"
    return (head + "\n".join(rows) + "\n").encode()


def test_bulk_preview_saves_nothing_and_lists_errors():
    content = _csv([
        f"{MKT},{COMM},quintal,2000,2300,2150,{_today()},APMC board",
        f"Nowhere APMC,{COMM},quintal,2000,2300,2150,{_today()},APMC board",
        f"{MKT},{COMM},quintal,2500,2300,2150,{_today()},APMC board",
    ])
    sa = _super()
    with SessionLocal() as db:
        before = db.query(MandiPriceRecord).filter(MandiPriceRecord.market == MKT).count()
    r = client.post(f"{ADM}/bulk/preview", headers=sa, files={"file": ("p.csv", content, "text/csv")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 3 and body["valid"] == 1 and body["errors"] == 2
    assert "Unknown market" in body["error_csv"] and "out of order" in body["error_csv"]
    with SessionLocal() as db:
        assert db.query(MandiPriceRecord).filter(MandiPriceRecord.market == MKT).count() == before


def test_bulk_commit_publishes_at_once_and_flagged_rows_wait_for_confirmation():
    """File 20 replaced the whole-file hold: unflagged rows go live, flagged rows are saved only when confirmed."""
    content = _csv([
        f"{MKT2},{COMM},quintal,900,1100,1000,{_today()},APMC board",
        f"{MKT},{COMM},quintal,2050,2250,2150,{_today(1)},APMC board",
    ])
    sa = _super()
    r = client.post(f"{ADM}/bulk/preview", headers=sa, files={"file": ("c.csv", content, "text/csv")})
    assert r.status_code == 200 and r.json()["file_hold"] is False
    r = client.post(f"{ADM}/bulk/commit", headers=sa, files={"file": ("c.csv", content, "text/csv")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["file_hold"] is False and body["held"] == 0 and body["saved"] == body["published"]
    with SessionLocal() as db:
        recs = db.query(MandiPriceRecord).filter(MandiPriceRecord.bulk_batch_id == body["batch_id"]).all()
        assert all(x.verification_status == "verified" and not x.hold_reason for x in recs)


def test_bulk_rejects_missing_columns():
    sa = _super()
    r = client.post(f"{ADM}/bulk/preview", headers=sa, files={"file": ("m.csv", b"market,commodity\nA,B\n", "text/csv")})
    assert r.status_code == 400 and "Missing columns" in r.text


# ── monthly, reports, anonymous rate limit ──────────────────────────────────

def test_monthly_aggregates_flag_limited_data():
    r = client.get("/api/markets/monthly", params={"market": MKT, "commodity": COMM})
    assert r.status_code == 200, r.text
    months = r.json()["months"]
    assert months, r.json()
    m = months[-1]
    assert {"average_modal", "lowest_min", "highest_max", "days_reported", "limited_data"} <= set(m)
    assert m["limited_data"] is (m["days_reported"] < 5)


def test_wrong_price_report_creates_staff_queue_item_once():
    row = _farmer_rows()[0]
    for _ in range(2):
        r = client.post(f"/api/markets/prices/{row['id']}/report", json={"note": "board shows a different price"})
        assert r.status_code == 200, r.text
    with SessionLocal() as db:
        items = [i for i in db.query(MandiDataQualityIssue).filter_by(issue_type="farmer_report", market_name=MKT).all()
                 if (i.details or {}).get("price_id") == row["id"]]
        assert len(items) == 1 and items[0].details["reports"] == 2
    assert client.post("/api/markets/prices/not-a-real-id/report", json={}).status_code == 404


def test_anonymous_reads_are_rate_limited_signed_in_are_not():
    with SessionLocal() as db:
        P.get_publish_settings(db).anon_reads_per_minute = 5
        db.commit()
    try:
        codes = [client.get("/api/markets/filters").status_code for _ in range(7)]
        assert codes[:5] == [200] * 5 and 429 in codes[5:]
        h, _ = _user()
        assert client.get("/api/markets/filters", headers=h).status_code == 200
    finally:
        with SessionLocal() as db:
            P.get_publish_settings(db).anon_reads_per_minute = 60
            db.query(ApiRateLimit).filter(ApiRateLimit.bucket_key.like("mandi_anon_read:%")).delete(synchronize_session=False)
            from app.database.models import AbuseBlock, RateLimitViolation
            db.query(RateLimitViolation).filter(RateLimitViolation.endpoint == "/api/markets/filters").delete(synchronize_session=False)
            db.query(AbuseBlock).filter(AbuseBlock.subject_key == "testclient").delete(synchronize_session=False)
            db.commit()


def test_app_mandi_endpoint_includes_published_staff_prices():
    r = client.get("/api/market/mandi", params={"state": "Karnataka", "commodity": COMM, "market": MKT})
    assert r.status_code == 200, r.text
    recs = [x for x in r.json().get("records", []) if x.get("market_name") == MKT]
    assert recs, r.json()
    assert all(x["metadata"]["label"] for x in recs)
    assert any(x["metadata"]["stale"] for x in recs)


# ── schemes ─────────────────────────────────────────────────────────────────

def test_schemes_carry_source_and_recheck_fields_on_every_endpoint():
    lst = client.get("/api/schemes").json()
    assert lst and all({"official_source_url", "last_verified_at", "needs_recheck", "disclaimer"} <= set(s) for s in lst)
    one = client.get(f"/api/schemes/{lst[0]['slug']}").json()
    assert one["official_source_url"] and one["disclaimer"]
    elig = client.get("/api/schemes/my-eligibility").json()["schemes"]
    assert all("needs_recheck" in s for s in elig)


def test_scheme_verify_and_outdated_report_flow():
    sa = _super()
    lst = client.get("/api/admin/content/schemes", headers=sa).json()["items"]
    target = lst[0]
    r = client.post(f"/api/schemes/{target['slug']}/report-outdated", json={"note": "amount changed this year"})
    assert r.status_code == 201
    reports = client.get("/api/admin/content/scheme-reports", headers=sa).json()["items"]
    rep = next(x for x in reports if x["scheme_id"] == target["id"])
    assert client.post(f"/api/admin/content/schemes/{target['id']}/verify", headers=sa,
                       json={"official_source_url": "http://insecure.example"}).status_code == 400
    v = client.post(f"/api/admin/content/schemes/{target['id']}/verify", headers=sa,
                    json={"official_source_url": target["official_source_url"] if target["official_source_url"].startswith("https://") else "https://agriwelfare.gov.in/"})
    assert v.status_code == 200 and v.json()["needs_recheck"] is False
    assert client.post(f"/api/admin/content/scheme-reports/{rep['id']}/resolve", headers=sa,
                       json={"status": "resolved", "note": "checked official page"}).status_code == 200
    one = client.get(f"/api/schemes/{target['slug']}").json()
    assert one["last_verified_at"] and one["needs_recheck"] is False
    with SessionLocal() as db:
        db.query(SchemeOutdatedReport).filter(SchemeOutdatedReport.id == rep["id"]).delete()
        s = db.get(GovernmentScheme, target["id"])
        s.last_verified_at = None
        s.last_verified_by = None
        s.official_source_url = None
        db.commit()


def test_farmer_cannot_use_content_admin():
    h, _ = _user()
    assert client.get("/api/admin/content/schemes", headers=h).status_code in (401, 403, 404)


# ── diagnosis history ───────────────────────────────────────────────────────

def test_diagnosis_history_same_list_delete_and_export():
    h, uid = _user()
    other_h, other_uid = _user()
    with SessionLocal() as db:
        mine = DiagnosisReport(id=str(uuid.uuid4()), farmer_id=uid, crop="Tomato", disease="Early blight (test)",
                               confidence=0.7, severity="mild", evidence=["spots"], prevention=["rotate"])
        theirs = DiagnosisReport(id=str(uuid.uuid4()), farmer_id=other_uid, crop="Ragi", disease="Blast (test)")
        db.add_all([mine, theirs])
        db.commit()
        mine_id, theirs_id = mine.id, theirs.id
    items = client.get("/api/diagnosis/history/summary", headers=h).json()["items"]
    assert [i["id"] for i in items] == [mine_id]
    csv_r = client.get("/api/diagnosis/history/export.csv", headers=h)
    assert csv_r.status_code == 200 and "Early blight (test)" in csv_r.text and "Blast" not in csv_r.text
    # someone else's report cannot be deleted; deleting is idempotent
    assert client.delete(f"/api/diagnosis/history/{theirs_id}", headers=h).json()["deleted"] is False
    assert client.delete(f"/api/diagnosis/history/{mine_id}", headers=h).json()["deleted"] is True
    assert client.delete(f"/api/diagnosis/history/{mine_id}", headers=h).json()["deleted"] is False
    assert client.get("/api/diagnosis/history/summary", headers=h).json()["items"] == []
    assert client.get("/api/diagnosis/history/summary", headers=other_h).json()["items"][0]["id"] == theirs_id
    assert client.get("/api/diagnosis/history/summary").status_code in (401, 403)
    with SessionLocal() as db:
        db.query(DiagnosisReport).filter(DiagnosisReport.id == theirs_id).delete()
        db.commit()


# ── About Us ────────────────────────────────────────────────────────────────

def test_about_page_not_shown_until_published_and_staff_cannot_publish():
    sa = _super()
    with SessionLocal() as db:
        db.query(SiteContent).filter(SiteContent.key == "about").delete()
        db.commit()
    assert client.get("/api/content/about").json()["available"] is False
    staff_h, _ = _worker(sa, "content_manager")
    r = client.put("/api/admin/content/pages/about/en", headers=staff_h,
                   json={"title": "About (test draft)", "body": "Draft text written in a test."})
    assert r.status_code == 200, r.text
    assert client.get("/api/content/about").json()["available"] is False  # draft is not public
    assert client.post("/api/admin/content/pages/about/en/publish", headers=staff_h).status_code == 403
    assert client.post("/api/admin/content/pages/about/en/publish", headers=sa).status_code == 200
    pub = client.get("/api/content/about", params={"locale": "kn"}).json()
    assert pub["available"] is True and pub["locale"] == "en"  # Kannada falls back to English
    assert client.post("/api/admin/content/pages/about/en/unpublish", headers=sa).status_code == 200
    assert client.get("/api/content/about").json()["available"] is False
    assert client.get("/api/content/unknown").status_code == 404
    with SessionLocal() as db:
        db.query(SiteContent).filter(SiteContent.key == "about").delete()
        db.commit()
