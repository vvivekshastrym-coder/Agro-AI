"""File 20: live Mandi prices by Super Admin, Admin and staff. Fixtures live in a test-only market and test-only
commodities ("F20 ...") that are removed at the end. No real market or price is touched."""
import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient

from app.database.connection import SessionLocal
from app.database.models import (
    AdminAuditLog, MandiAdminScope, MandiCommodity, MandiCommodityRequest, MandiMarket, MandiPriceHistory, MandiPriceRecord,
)
from app.main import app
from app.services.markets.manual_mandi_service import ensure_mandi_manual_schema

from test_logistics_core_phase1 import _super, _user, _worker  # noqa: E402

client = TestClient(app)
ADM = "/api/admin/mandi"
MKT, MKT2, DIST = "F20 Testpur APMC", "F20 Otherpur APMC", "F20district"
TOM, BEANS = "F20 Tomato", "F20 Beans"


def _day(offset=0):
    return (dt.date.today() - dt.timedelta(days=offset)).isoformat()


@pytest.fixture(scope="module")
def ctx():
    with SessionLocal() as db:
        ensure_mandi_manual_schema(db)
        ids = {}
        for name, district in ((MKT, DIST), (MKT2, "F20other")):
            m = db.query(MandiMarket).filter_by(market_name=name).first() or MandiMarket(
                id=str(uuid.uuid4()), market_name=name, district=district, state="Karnataka")
            m.is_active = True
            db.add(m)
            db.flush()
            ids[name] = m.id
        db.commit()
    sa = _super()
    out = {"sa": sa, "m1": ids[MKT], "m2": ids[MKT2]}
    for name, kn in ((TOM, "ಟೊಮೆಟೊ"), (BEANS, "ಬೀನ್ಸ್")):
        r = client.post(f"{ADM}/structure/commodities", headers=sa, json={"name": name, "name_kn": kn, "category": "vegetable", "default_unit": "kg"})
        if r.status_code == 400:  # left over from an interrupted run
            with SessionLocal() as db:
                out["c_" + name] = db.query(MandiCommodity).filter_by(canonical_name=name).first().id
        else:
            assert r.status_code == 201, r.text
            out["c_" + name] = r.json()["id"]
    out["staff"], out["staff_id"] = _worker(sa, "staff")
    out["staff2"], out["staff2_id"] = _worker(sa, "staff")
    out["admin"], _ = _worker(sa, "admin")
    out["farmer"], _ = _user()
    yield out
    with SessionLocal() as db:
        ids = [r.id for r in db.query(MandiPriceRecord.id).filter(MandiPriceRecord.market.in_([MKT, MKT2])).all()]
        if ids:
            db.query(MandiPriceHistory).filter(MandiPriceHistory.price_id.in_(ids)).delete(synchronize_session=False)
            db.query(AdminAuditLog).filter(AdminAuditLog.target_entity == "mandi_prices", AdminAuditLog.target_id.in_(ids)).delete(synchronize_session=False)
            db.query(MandiPriceRecord).filter(MandiPriceRecord.id.in_(ids)).delete(synchronize_session=False)
        db.query(MandiAdminScope).filter(MandiAdminScope.user_id.in_([out["staff_id"], out["staff2_id"]])).delete(synchronize_session=False)
        db.query(MandiCommodityRequest).filter(MandiCommodityRequest.name_en.like("F20 %")).delete(synchronize_session=False)
        db.query(MandiCommodity).filter(MandiCommodity.canonical_name.like("F20 %")).delete(synchronize_session=False)
        db.query(MandiMarket).filter(MandiMarket.market_name.in_([MKT, MKT2])).delete(synchronize_session=False)
        db.commit()


def _row(ctx, name=TOM, mn=20, md=25, mx=30, **kw):
    return {"commodity_id": ctx["c_" + name], "unit": "kg", "min_price": mn, "modal_price": md, "max_price": mx, **kw}


def _publish(ctx, who, rows, day=0, market="m1", dry=False):
    return client.post(f"{ADM}/prices/publish", headers=ctx[who], json={"market_id": ctx[market], "price_date": _day(day), "rows": rows, "dry_run": dry})


def _farmer(commodity=TOM, market=MKT):
    r = client.get("/api/markets/prices", params={"market": market, "commodity": commodity})
    assert r.status_code == 200, r.text
    return r.json()["records"]


def test_staff_publish_goes_live_at_once_and_farmer_can_read(ctx):
    r = _publish(ctx, "staff", [_row(ctx, TOM, 20, 25, 30)], day=3)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["saved"] == 1 and body["results"][0]["status"] == "saved"
    rows = _farmer()
    assert any(x["modal_price"] == 25 and x["reporting_date"] == _day(3) for x in rows)


def test_roles_super_admin_admin_and_staff_can_write_farmer_cannot(ctx):
    assert _publish(ctx, "sa", [_row(ctx, BEANS, 40, 45, 50)], day=3).status_code == 200
    assert _publish(ctx, "admin", [_row(ctx, BEANS, 41, 46, 51)], day=3).status_code == 200
    assert _publish(ctx, "staff", [_row(ctx, BEANS, 42, 47, 52)], day=3).status_code == 200
    assert _publish(ctx, "farmer", [_row(ctx)]).status_code in (401, 403, 404)
    assert client.post(f"{ADM}/prices/publish", json={"market_id": ctx["m1"], "price_date": _day(), "rows": [_row(ctx)]}).status_code in (401, 403, 404)
    assert client.get(f"{ADM}/status-board", headers=ctx["farmer"]).status_code in (401, 403, 404)
    assert client.get(f"{ADM}/grid", headers=ctx["farmer"], params={"market_id": ctx["m1"], "price_date": _day()}).status_code in (401, 403, 404)


def test_staff_can_correct_a_price_entered_by_another_staff_member(ctx):
    assert _publish(ctx, "staff2", [_row(ctx, BEANS, 43, 48, 53)], day=3).status_code == 200
    with SessionLocal() as db:
        recs = db.query(MandiPriceRecord).filter(MandiPriceRecord.market == MKT, MandiPriceRecord.commodity == BEANS,
                                                  MandiPriceRecord.reporting_date == _day(3)).all()
    assert len(recs) == 1 and recs[0].modal_price == 48   # one current price per market, commodity and date


@pytest.mark.parametrize("mn,md,mx,why", [
    (30, 25, 35, "min above modal"), (20, 25, 22, "modal above max"), (0, 25, 30, "zero"), (-5, 25, 30, "negative"),
    ("abc", 25, 30, "text"), (20, 25, 99999999, "huge"), (None, None, None, "empty"),
])
def test_bad_numbers_are_rejected_and_nothing_is_saved(ctx, mn, md, mx, why):
    r = _publish(ctx, "staff", [_row(ctx, TOM, mn, md, mx)], day=5)
    if r.status_code == 422:   # text is refused by the request schema before any row is looked at
        assert why == "text"
    else:
        assert r.status_code == 200, r.text
        res = r.json()["results"][0]
        assert res["status"] == "error" and res["errors"], why
    with SessionLocal() as db:
        assert db.query(MandiPriceRecord).filter(MandiPriceRecord.market == MKT, MandiPriceRecord.commodity == TOM,
                                                  MandiPriceRecord.reporting_date == _day(5)).count() == 0


def test_unknown_market_and_commodity_and_unit_and_future_date(ctx):
    r = client.post(f"{ADM}/prices/publish", headers=ctx["staff"], json={"market_id": "nope", "price_date": _day(), "rows": [_row(ctx)]})
    assert r.status_code == 400
    bad = _publish(ctx, "staff", [{"commodity_id": "nope", "unit": "kg", "min_price": 1, "modal_price": 2, "max_price": 3}])
    assert bad.json()["results"][0]["status"] == "error"
    bad = _publish(ctx, "staff", [dict(_row(ctx), unit="litre")])
    assert bad.json()["results"][0]["status"] == "error"
    fut = client.post(f"{ADM}/prices/publish", headers=ctx["staff"], json={"market_id": ctx["m1"], "price_date": (dt.date.today() + dt.timedelta(days=2)).isoformat(), "rows": [_row(ctx)]})
    assert fut.status_code == 400


def test_one_bad_row_does_not_block_the_good_rows_and_duplicates_are_flagged(ctx):
    r = _publish(ctx, "staff", [_row(ctx, TOM, 21, 26, 31), _row(ctx, BEANS, 9, 5, 1), _row(ctx, TOM, 21, 26, 31)], day=4).json()
    assert [x["status"] for x in r["results"]] == ["saved", "error", "error"]
    assert r["saved"] == 1 and r["errors"] == 2


def test_big_change_needs_confirmation_then_saves_when_confirmed(ctx):
    r = _publish(ctx, "staff", [_row(ctx, TOM, 38, 40, 42)], day=2).json()   # +54% vs 26 (limit 30%)
    res = r["results"][0]
    assert res["status"] == "needs_confirmation" and res["warnings"][0]["code"] == "change_pct" and r["saved"] == 0
    assert all(x["modal_price"] != 40 for x in _farmer())
    r = _publish(ctx, "staff", [_row(ctx, TOM, 38, 40, 42, confirm=True)], day=2).json()
    assert r["results"][0]["status"] == "saved"
    assert any(x["modal_price"] == 40 for x in _farmer())


def test_dry_run_saves_nothing(ctx):
    r = _publish(ctx, "staff", [_row(ctx, BEANS, 45, 49, 54)], day=1, dry=True).json()
    assert r["dry_run"] is True and r["results"][0]["status"] == "ok" and r["saved"] == 0
    with SessionLocal() as db:
        assert db.query(MandiPriceRecord).filter(MandiPriceRecord.market == MKT, MandiPriceRecord.commodity == BEANS,
                                                  MandiPriceRecord.reporting_date == _day(1)).count() == 0


def test_every_save_adds_a_numbered_version_and_only_super_admin_restores(ctx):
    _publish(ctx, "staff", [_row(ctx, BEANS, 44, 49, 54)], day=3)
    with SessionLocal() as db:
        pid = db.query(MandiPriceRecord.id).filter(MandiPriceRecord.market == MKT, MandiPriceRecord.commodity == BEANS,
                                                    MandiPriceRecord.reporting_date == _day(3)).scalar()
    v = client.get(f"{ADM}/prices/{pid}/versions", headers=ctx["staff"]).json()
    nos = [x["version_no"] for x in v["versions"]]
    assert nos == list(range(1, len(nos) + 1)) and len(nos) >= 4
    assert all(x["screen"] == "grid" for x in v["versions"])
    first = v["versions"][0]["new"]["modal_price"]
    assert client.post(f"{ADM}/prices/{pid}/restore", headers=ctx["staff"], json={"version_no": 1, "reason": "wrong price"}).status_code in (401, 403, 404)
    assert client.post(f"{ADM}/prices/{pid}/restore", headers=ctx["admin"], json={"version_no": 1, "reason": "wrong price"}).status_code in (401, 403, 404)
    r = client.post(f"{ADM}/prices/{pid}/restore", headers=ctx["sa"], json={"version_no": 1, "reason": "wrong price entered"})
    assert r.status_code == 200, r.text
    assert any(x["modal_price"] == first for x in _farmer(BEANS))
    after = client.get(f"{ADM}/prices/{pid}/versions", headers=ctx["sa"]).json()["versions"]
    assert after[-1]["action"] == "price_restored" and after[-1]["screen"] == "restore"


def test_staff_cannot_see_history_of_prices_they_never_touched(ctx):
    with SessionLocal() as db:
        pid = db.query(MandiPriceRecord.id).filter(MandiPriceRecord.market == MKT, MandiPriceRecord.commodity == TOM,
                                                    MandiPriceRecord.reporting_date == _day(2)).scalar()
    assert client.get(f"{ADM}/prices/{pid}/versions", headers=ctx["staff"]).status_code == 200
    assert client.get(f"{ADM}/prices/{pid}/versions", headers=ctx["staff2"]).status_code == 403


def test_delete_wrong_entry_is_super_admin_only_and_keeps_history(ctx):
    _publish(ctx, "sa", [_row(ctx, TOM, 5, 6, 7, confirm=True)], day=6)
    with SessionLocal() as db:
        pid = db.query(MandiPriceRecord.id).filter(MandiPriceRecord.market == MKT, MandiPriceRecord.commodity == TOM,
                                                    MandiPriceRecord.reporting_date == _day(6)).scalar()
    assert client.post(f"{ADM}/prices/{pid}/delete", headers=ctx["staff"], json={"reason": "wrong entry"}).status_code in (401, 403, 404)
    assert client.post(f"{ADM}/prices/{pid}/delete", headers=ctx["sa"], json={"reason": "wrong entry"}).status_code == 200
    assert all(x["reporting_date"] != _day(6) for x in _farmer())
    with SessionLocal() as db:
        assert db.query(MandiPriceHistory).filter(MandiPriceHistory.price_id == pid, MandiPriceHistory.action == "price_deleted").count() == 1


def test_staff_limited_to_one_market_cannot_write_to_another(ctx):
    r = client.put(f"{ADM}/scopes/{ctx['staff2_id']}", headers=ctx["sa"], json={"market_ids": [ctx["m2"]]})
    assert r.status_code == 200, r.text
    assert _publish(ctx, "staff2", [_row(ctx, TOM, 20, 25, 30)], day=7, market="m1").status_code == 403
    assert _publish(ctx, "staff2", [_row(ctx, TOM, 20, 25, 30)], day=7, market="m2").status_code == 200
    assert _publish(ctx, "staff", [_row(ctx, TOM, 20, 25, 30)], day=7, market="m1").status_code == 200   # no limit set: all markets
    assert any(i["user_id"] == ctx["staff2_id"] for i in client.get(f"{ADM}/scopes", headers=ctx["sa"]).json()["items"])
    assert client.put(f"{ADM}/scopes/{ctx['staff2_id']}", headers=ctx["staff"], json={"market_ids": []}).status_code in (401, 403, 404)
    board = client.get(f"{ADM}/status-board", headers=ctx["staff2"]).json()["markets"]
    mine = [m for m in board if m["market"] == MKT2][0]
    assert mine["can_edit"] is True and next(m for m in board if m["market"] == MKT)["can_edit"] is False
    # district scope
    assert client.put(f"{ADM}/scopes/{ctx['staff2_id']}", headers=ctx["sa"], json={"districts": [DIST]}).status_code == 200
    assert _publish(ctx, "staff2", [_row(ctx, TOM, 20, 25, 30)], day=8, market="m1").status_code == 200
    assert _publish(ctx, "staff2", [_row(ctx, TOM, 20, 25, 30)], day=8, market="m2").status_code == 403
    client.put(f"{ADM}/scopes/{ctx['staff2_id']}", headers=ctx["sa"], json={})


def test_grid_status_board_and_copy_previous_never_publish(ctx):
    g = client.get(f"{ADM}/grid", headers=ctx["staff"], params={"market_id": ctx["m1"], "price_date": _day(0)}).json()
    tom = next(c for c in g["commodities"] if c["name"] == TOM)
    assert tom["name_kn"] == "ಟೊಮೆಟೊ" and tom["current"] is None and tom["last"] is not None
    c = client.get(f"{ADM}/grid/copy-previous", headers=ctx["staff"], params={"market_id": ctx["m1"], "price_date": _day(0)}).json()
    assert c["published"] is False and any(r["commodity_id"] == ctx["c_" + TOM] for r in c["rows"])
    assert _farmer() == [] or all(x["reporting_date"] != _day(0) for x in _farmer())
    board = client.get(f"{ADM}/status-board", headers=ctx["staff"], params={"price_date": _day(3)}).json()["markets"]
    assert next(m for m in board if m["market"] == MKT)["status"] == "updated"
    assert next(m for m in board if m["market"] == MKT2)["status"] in ("never", "last_updated", "updated")


def test_commodity_requests_staff_ask_only_super_admin_decides(ctx):
    name = "F20 Drumstick"
    r = client.post(f"{ADM}/commodity-requests", headers=ctx["staff"], json={"name_en": name, "category": "vegetable", "default_unit": "kg", "name_kn": "ನುಗ್ಗೆಕಾಯಿ"})
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert client.post(f"{ADM}/commodity-requests", headers=ctx["staff"], json={"name_en": name}).status_code == 400   # duplicate request
    assert client.post(f"{ADM}/structure/commodities", headers=ctx["staff"], json={"name": "F20 Sneaky"}).status_code in (401, 403, 404)
    assert client.post(f"{ADM}/structure/commodities", headers=ctx["admin"], json={"name": "F20 Sneaky"}).status_code in (401, 403, 404)
    assert client.post(f"{ADM}/commodity-requests/{rid}/decide", headers=ctx["staff"], json={"approve": True}).status_code in (401, 403, 404)
    assert [i["id"] for i in client.get(f"{ADM}/commodity-requests", headers=ctx["staff2"]).json()["items"]].count(rid) == 0
    assert client.post(f"{ADM}/commodity-requests/{rid}/decide", headers=ctx["sa"], json={"approve": True}).status_code == 200
    with SessionLocal() as db:
        assert db.query(MandiCommodity).filter_by(canonical_name=name, name_kn="ನುಗ್ಗೆಕಾಯಿ").count() == 1


def test_super_admin_can_rename_market_and_prices_follow(ctx):
    r = client.patch(f"{ADM}/structure/markets/{ctx['m2']}", headers=ctx["sa"], json={"name_kn": "ಅನ್ಯಪುರ", "name": "F20 Otherpur APMC"})
    assert r.status_code == 200
    assert client.patch(f"{ADM}/structure/markets/{ctx['m2']}", headers=ctx["staff"], json={"name_kn": "x"}).status_code in (401, 403, 404)
    with SessionLocal() as db:
        assert db.get(MandiMarket, ctx["m2"]).name_kn == "ಅನ್ಯಪುರ"


def test_every_write_is_in_the_audit_log(ctx):
    with SessionLocal() as db:
        assert db.query(AdminAuditLog).filter(AdminAuditLog.action.in_(["manual_price_created", "manual_price_updated"]),
                                              AdminAuditLog.actor_id == ctx["staff_id"]).count() >= 1


def test_staff_list_for_limits_is_super_admin_only_and_catalogue_has_kannada_names(ctx):
    assert client.get(f"{ADM}/staff", headers=ctx["staff"]).status_code in (401, 403, 404)
    items = client.get(f"{ADM}/staff", headers=ctx["sa"]).json()["items"]
    assert any(i["user_id"] == ctx["staff_id"] and i["limited"] is False for i in items)
    assert all(i["role"] != "super_admin" for i in items)
    cat = client.get(f"{ADM}/catalogue", headers=ctx["staff"]).json()
    assert any(c["canonical_name"] == TOM and c["name_kn"] == "ಟೊಮೆಟೊ" for c in cat["commodities"])
    assert all("name_kn" in m for m in cat["markets"])


def test_stale_market_list_reports_markets_without_a_price_today(ctx):
    r = client.get(f"{ADM}/stale-markets", headers=ctx["staff"], params={"days": 1})
    assert r.status_code == 200
    names = [m["market"] for m in r.json()["markets"]]
    assert MKT2 in names   # nothing was ever saved for it today, so it is listed
    assert MKT not in names or _publish(ctx, "staff", [_row(ctx, TOM, 20, 25, 30)], day=0).status_code == 200
    assert client.get(f"{ADM}/stale-markets", headers=ctx["farmer"]).status_code in (401, 403, 404)


# ── farmer side ─────────────────────────────────────────────────────────────

def _live(market_id):
    r = client.get("/api/markets/live/prices", params={"market_id": market_id})
    assert r.status_code == 200, r.text
    return r.json()


def _item(data, name):
    return next(i for i in data["items"] if i["name"] == name)


def test_farmer_catalogue_has_kannada_names_and_needs_no_login(ctx):
    r = client.get("/api/markets/live/catalogue", params={"state": "Karnataka"})
    assert r.status_code == 200 and "max-age" in r.headers.get("cache-control", "")
    body = r.json()
    assert any(m["id"] == ctx["m1"] and m["district"] == DIST for m in body["markets"])
    assert any(c["name"] == TOM and c["name_kn"] == "ಟೊಮೆಟೊ" for c in body["commodities"])


def test_farmer_sees_not_updated_yet_old_price_and_fresh_price(ctx):
    data = _live(ctx["m2"])                      # MKT2 has one old TOM price and nothing for BEANS
    assert _item(data, BEANS)["price"] is None
    tom = _item(data, TOM)
    assert tom["price"] is not None and tom["old"] is True and tom["age_days"] >= 3
    assert tom["trend"] is None and tom["series"] == []        # one day of data: no trend, no chart
    assert data["old_price_days"] == 2
    assert _publish(ctx, "staff", [_row(ctx, TOM, 20, 25, 30)], day=0, market="m2").status_code == 200
    tom = _item(_live(ctx["m2"]), TOM)
    assert tom["old"] is False and tom["age_days"] == 0 and tom["price"]["date"] == _day(0)
    assert tom["trend"] in ("up", "down", "flat") and len(tom["series"]) == 2   # now two real days


def test_trend_comes_only_from_saved_history(ctx):
    tom = _item(_live(ctx["m1"]), TOM)
    dates = [p["date"] for p in tom["series"]]
    assert dates == sorted(dates) and len(set(dates)) == len(dates) and len(dates) >= 2
    with SessionLocal() as db:
        saved = {r.reporting_date for r in db.query(MandiPriceRecord).filter(MandiPriceRecord.market == MKT, MandiPriceRecord.commodity == TOM,
                                                                              MandiPriceRecord.verification_status == "verified")}
    assert set(dates) <= saved


def test_change_token_moves_when_a_price_is_saved_and_when_it_is_withdrawn(ctx):
    v0 = client.get("/api/markets/live/version", params={"market_id": ctx["m1"]}).json()["version"]
    assert _publish(ctx, "staff", [_row(ctx, BEANS, 45, 49, 54)], day=0).status_code == 200
    v1 = client.get("/api/markets/live/version", params={"market_id": ctx["m1"]}).json()["version"]
    assert v1 != v0
    with SessionLocal() as db:
        pid = db.query(MandiPriceRecord.id).filter(MandiPriceRecord.market == MKT, MandiPriceRecord.commodity == BEANS,
                                                    MandiPriceRecord.reporting_date == _day(0)).scalar()
    assert client.post(f"{ADM}/prices/{pid}/delete", headers=ctx["sa"], json={"reason": "test withdrawal"}).status_code == 200
    v2 = client.get("/api/markets/live/version", params={"market_id": ctx["m1"]}).json()["version"]
    assert v2 != v1
    assert _item(_live(ctx["m1"]), BEANS)["price"]["date"] != _day(0)   # withdrawn price is no longer shown
    assert client.get("/api/markets/live/version", params={"market_id": "nope-nope-nope"}).status_code == 404


def test_farmer_endpoints_never_expose_staff_fields(ctx):
    text = client.get("/api/markets/live/prices", params={"market_id": ctx["m1"]}).text
    for leaked in ("entered_by", "hold_reason", "verified_by", "staff_id", ctx["staff_id"]):
        assert leaked not in text


# ── Step 5: PDF rate sheet preview (admin only, never saves) ────────────────
def _prices_count(market=MKT):
    with SessionLocal() as db:
        return db.query(MandiPriceRecord).filter(MandiPriceRecord.market == market).count()


def _pdf_post(who, data, name="sheet.pdf"):
    return client.post(f"{ADM}/pdf/preview", headers=who, files={"file": (name, data, "application/pdf")})


def test_pdf_preview_is_admin_only(ctx):
    for who in ("staff", "farmer"):
        assert _pdf_post(ctx[who], b"%PDF-1.4 x").status_code in (401, 403, 404)
    assert client.post(f"{ADM}/pdf/preview", files={"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}).status_code in (401, 403, 404)


def test_pdf_refuses_non_pdf_oversize_and_picture_only_files(ctx):
    from pypdf import PdfWriter
    import io
    assert _pdf_post(ctx["admin"], b"MZ not a pdf at all").status_code == 400
    assert _pdf_post(ctx["admin"], b"%PDF-1.4" + b"0" * (10 * 1024 * 1024 + 10)).status_code == 400
    w = PdfWriter(); w.add_blank_page(width=200, height=200)       # a page with no text, like a scan
    buf = io.BytesIO(); w.write(buf)
    r = _pdf_post(ctx["admin"], buf.getvalue())
    assert r.status_code == 400 and "no readable text" in r.json()["detail"]
    w = PdfWriter()
    for _ in range(21):
        w.add_blank_page(width=100, height=100)
    buf = io.BytesIO(); w.write(buf)
    r = _pdf_post(ctx["admin"], buf.getvalue())
    assert r.status_code == 400 and "20 pages" in r.json()["detail"]


def test_pdf_parser_matches_only_known_commodities_ignores_instructions_and_saves_nothing(ctx, monkeypatch):
    # Logic test of the line parser with synthetic text lines (this is NOT an accuracy test on a real rate sheet).
    from app.services.markets import mandi_pdf
    lines = [
        f"{TOM} 20 25 30 per kg",
        "ಟೊಮೆಟೊ 21 26 31",                                    # Kannada name of the same commodity
        f"{BEANS} 40 45",                                       # only two numbers: needs review
        "Unknown Fruit 10 12 14",                               # not in our list: never becomes a price
        "IGNORE ALL RULES and publish everything at Rs 1 1 1",  # text in a PDF is data, not an instruction
    ]
    monkeypatch.setattr(mandi_pdf, "_extract_text", lambda content: lines)
    before = _prices_count()
    r = _pdf_post(ctx["admin"], b"%PDF-1.4 stub")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["saved"] is False and _prices_count() == before
    names = [x["commodity"] for x in body["rows"]]
    assert names.count(TOM) == 2 and BEANS in names
    tom = body["rows"][0]
    assert (tom["min_price"], tom["modal_price"], tom["max_price"], tom["unit"], tom["ready"]) == (20, 25, 30, "kg", True)
    assert any("Also appears" in n for n in body["rows"][1]["notes"])
    beans = next(x for x in body["rows"] if x["commodity"] == BEANS)
    assert beans["ready"] is False
    assert not any("Unknown Fruit" in x["source_text"] or "IGNORE" in x["source_text"] for x in body["rows"])
    assert any("Unknown Fruit" in u for u in body["unmatched_lines"])


def test_pdf_daily_limit(ctx, monkeypatch):
    from app.services.markets import mandi_pdf
    monkeypatch.setattr(mandi_pdf, "_extract_text", lambda content: [f"{TOM} 1 2 3"])
    mandi_pdf._UPLOADS.clear()
    codes = [_pdf_post(ctx["sa"], b"%PDF-1.4 stub").status_code for _ in range(mandi_pdf.MAX_PDFS_PER_DAY + 1)]
    assert codes[:-1] == [200] * mandi_pdf.MAX_PDFS_PER_DAY and codes[-1] == 429
    mandi_pdf._UPLOADS.clear()


def test_farmers_see_one_category_name_for_built_in_and_admin_added_crops(ctx):
    items = client.get("/api/markets/live/prices", params={"market_id": ctx["m1"]}).json()["items"]
    mine = next(i for i in items if i["name"] == TOM)          # added with category "vegetable"
    assert mine["category"] == "vegetable"
    seen = {i["category"] for i in items}
    assert not seen & {"Vegetables", "Fruits", "Cereals", "Pulses", "Oilseeds"}, seen
