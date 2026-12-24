"""File 20: live Mandi prices entered by Super Admin, Admin and staff.

One write function (`publish_rows`) serves the quick-entry grid, the single-price form, and (later) the PDF
preview. It checks the caller's role and market scope, validates every number, flags unusual prices for the
staff member to confirm, writes the price, its numbered history version and the audit log in ONE transaction,
and is rate limited. Published prices are live at once: there is no approval step (owner decision).

Only the Super Admin can change structure (districts, markets, commodities, staff scope, the warning limit),
restore an old version, or delete a wrong entry. Admin and staff can only ask for a new commodity.
No market, commodity or price is ever created or guessed here.
"""
from __future__ import annotations

import time
import uuid
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import desc, func, or_
from sqlalchemy.orm import Session

from ...database.models import (
    AdminUser,
    MandiAdminScope,
    MandiCommodity,
    MandiCommodityRequest,
    MandiMarket,
    MandiPriceHistory,
    MandiPriceRecord,
)
from .manual_mandi_service import (
    ManualMandiService,
    _check_admin_scope,
    _write_audit,
    _write_history,
    ensure_mandi_manual_schema,
    normalise_price_units,
    resolve_canonical_commodity,
)
from .mandi_publish import best_rows, compute_warnings, display_label, farmer_visible_filter, get_publish_settings

CATEGORIES = ("vegetable", "fruit", "cereal", "pulse", "oilseed", "flower", "other")
UNITS = ("kg", "quintal")
# Built-in crops are stored as "Vegetables"; the admin form saves "vegetable". Farmers must see one filter,
# and the screens' Kannada names are keyed on the singular form.
_SINGULAR = {"vegetables": "vegetable", "fruits": "fruit", "cereals": "cereal", "pulses": "pulse",
             "oilseeds": "oilseed", "flowers": "flower"}


def category_label(category):
    return _SINGULAR.get((category or "").strip().lower(), category)

MAX_PRICE_PER_UNIT = {"kg": 5000.0, "quintal": 500000.0}   # sensible upper limits (rupees per unit)
MAX_ROWS_PER_CALL = 400
CALLS_PER_10_MIN = 60
_CALLS: Dict[str, List[float]] = defaultdict(list)


def _rate_limit(actor_id: str) -> None:
    now = time.time()
    recent = [t for t in _CALLS[actor_id] if now - t < 600]
    if len(recent) >= CALLS_PER_10_MIN:
        raise PermissionError("Too many saves in a short time. Please wait a few minutes.")
    recent.append(now)
    _CALLS[actor_id] = recent


def _require_super(role: str, what: str) -> None:
    if role != "super_admin":
        raise PermissionError(f"Only the Super Admin can {what}.")


def _num(v: Any) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        if isinstance(v, str):
            v = v.replace(",", "").strip()
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if n == n and n not in (float("inf"), float("-inf")) else None


def _market(db: Session, market_id: str) -> MandiMarket:
    m = db.query(MandiMarket).filter(MandiMarket.id == market_id).first()
    if not m or not m.is_active:
        raise ValueError("Unknown or inactive market.")
    return m


def _parse_date(raw: str) -> date:
    try:
        d = datetime.strptime((raw or "").strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("Price date must be YYYY-MM-DD.")
    if d > date.today():
        raise ValueError("Price date cannot be in the future.")
    return d


# ── the single write function ───────────────────────────────────────────────

def publish_rows(
    db: Session,
    *,
    market_id: str,
    price_date: str,
    rows: List[Dict[str, Any]],
    actor_id: str,
    actor_role: str,
    source_name: str = "Staff visit",
    source_screen: str = "grid",
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Validate and save price rows for one market and date.

    Each row: commodity_id (or commodity), unit, min_price, modal_price, max_price, optional variety,
    arrival_quantity, remarks and `confirm` (true once the staff member accepted that row's warnings).
    A row is saved only if it has no error and every warning on it is confirmed. Everything saved goes in
    one transaction. Returns one result per row: saved, needs_confirmation, error or ok (dry run)."""
    ensure_mandi_manual_schema(db)
    if len(rows) > MAX_ROWS_PER_CALL:
        raise ValueError(f"At most {MAX_ROWS_PER_CALL} rows at a time.")
    if not rows:
        raise ValueError("There are no prices to save.")
    if not dry_run:
        _rate_limit(actor_id)
    market = _market(db, market_id)
    _check_admin_scope(db, actor_id, actor_role, market)  # PermissionError if outside the staff member's limit
    rep = _parse_date(price_date)
    settings = get_publish_settings(db)
    results: List[Dict[str, Any]] = []
    seen = set()
    for i, row in enumerate(rows):
        res: Dict[str, Any] = {"index": i, "commodity_id": row.get("commodity_id"), "status": "error", "errors": [], "warnings": []}
        results.append(res)
        comm = (db.query(MandiCommodity).filter(MandiCommodity.id == row["commodity_id"]).first()
                if row.get("commodity_id") else resolve_canonical_commodity(db, str(row.get("commodity") or "")))
        if not comm or not comm.is_active:
            res["errors"].append("Unknown commodity (ask the Super Admin to add it).")
            continue
        res["commodity_id"], res["commodity"] = comm.id, comm.canonical_name
        unit = str(row.get("unit") or comm.default_unit or "").strip().lower()
        variety = str(row.get("variety") or "").strip()[:100]
        key = (comm.id, variety, unit)
        if key in seen:
            res["errors"].append("This commodity appears twice in the list.")
            continue
        seen.add(key)
        mn, md, mx = _num(row.get("min_price")), _num(row.get("modal_price")), _num(row.get("max_price"))
        if unit not in UNITS:
            res["errors"].append("Unit must be kg or quintal.")
        if mn is None or md is None or mx is None:
            res["errors"].append("Enter minimum, modal and maximum as numbers.")
        else:
            if min(mn, md, mx) <= 0:
                res["errors"].append("Prices must be more than zero.")
            elif not (mn <= md <= mx):
                res["errors"].append("Minimum must not be above modal, and modal must not be above maximum.")
            if unit in MAX_PRICE_PER_UNIT and max(mn, md, mx) > MAX_PRICE_PER_UNIT[unit]:
                res["errors"].append(f"A price above ₹{MAX_PRICE_PER_UNIT[unit]:,.0f} per {unit} looks like a typing mistake.")
        arrival = _num(row.get("arrival_quantity"))
        if row.get("arrival_quantity") not in (None, "") and (arrival is None or arrival < 0):
            res["errors"].append("Arrival quantity must be a number.")
        if res["errors"]:
            continue
        res["warnings"] = compute_warnings(db, market=market, commodity=comm, unit=unit, modal_price=md, rep_date=rep, settings=settings)
        if res["warnings"] and not row.get("confirm"):
            res["status"] = "needs_confirmation"
            continue
        if dry_run:
            res["status"] = "ok"
            continue
        try:
            with db.begin_nested():
                saved = ManualMandiService.submit_manual_price(
                    db, market_id=market.id, commodity_name=comm.canonical_name, variety=variety,
                    min_price=mn, max_price=mx, modal_price=md, unit=unit, reporting_date=rep.isoformat(),
                    source_name=(source_name or "Staff visit").strip()[:100], remarks=(str(row.get("remarks") or "").strip() or None),
                    actor_id=actor_id, actor_role=actor_role, skip_holds=True, commit=False,
                    source_screen=source_screen, arrival_quantity=arrival,
                )
            res.update(status="saved", id=saved["id"])
        except PermissionError:
            raise
        except ValueError as exc:
            res["errors"].append(str(exc))
    if dry_run:
        db.rollback()
    else:
        db.commit()
    counts: Dict[str, int] = defaultdict(int)
    for r in results:
        counts[r["status"]] += 1
    return {"market_id": market.id, "market": market.market_name, "price_date": rep.isoformat(), "dry_run": dry_run,
            "saved": counts["saved"], "needs_confirmation": counts["needs_confirmation"], "errors": counts["error"], "results": results}


# ── grid, copy yesterday, status board ──────────────────────────────────────

def _price_view(r: MandiPriceRecord) -> Dict[str, Any]:
    return {
        "id": r.id, "min_price": r.min_price_original if r.min_price_original is not None else r.min_price,
        "modal_price": r.modal_price_original if r.modal_price_original is not None else r.modal_price,
        "max_price": r.max_price_original if r.max_price_original is not None else r.max_price,
        "unit": r.unit_original or r.unit, "variety": r.variety or "", "arrival_quantity": r.arrival_quantity,
        "date": r.reporting_date or r.market_date, "source_name": r.source_name,
        "updated_at": (r.entered_at or r.retrieved_at).isoformat() if (r.entered_at or r.retrieved_at) else None,
    }


def _live_filter(q, market: MandiMarket):
    return q.filter(MandiPriceRecord.market == market.market_name, MandiPriceRecord.is_test == False,  # noqa: E712
                    MandiPriceRecord.verification_status == "verified")


def grid_for_market(db: Session, *, market_id: str, price_date: str) -> Dict[str, Any]:
    """Every active commodity for the market with the price already saved for that date (if any) and the
    latest earlier price. Nothing is invented: a commodity with no price has current = null."""
    ensure_mandi_manual_schema(db)
    market = _market(db, market_id)
    rep = _parse_date(price_date).isoformat()
    day = func.coalesce(MandiPriceRecord.reporting_date, MandiPriceRecord.market_date)
    current: Dict[str, MandiPriceRecord] = {}
    for r in _live_filter(db.query(MandiPriceRecord), market).filter(day == rep).order_by(MandiPriceRecord.retrieved_at).all():
        current[r.commodity_id or r.commodity] = r
    last: Dict[str, MandiPriceRecord] = {}
    for r in _live_filter(db.query(MandiPriceRecord), market).filter(day < rep).order_by(desc(day), desc(MandiPriceRecord.retrieved_at)).all():
        last.setdefault(r.commodity_id or r.commodity, r)
    items = []
    for c in db.query(MandiCommodity).filter(MandiCommodity.is_active == True).order_by(MandiCommodity.canonical_name).all():  # noqa: E712
        cur, prev = current.get(c.id) or current.get(c.canonical_name), last.get(c.id) or last.get(c.canonical_name)
        items.append({
            "commodity_id": c.id, "name": c.canonical_name, "name_kn": c.name_kn, "category": c.category,
            "default_unit": c.default_unit, "current": _price_view(cur) if cur else None, "last": _price_view(prev) if prev else None,
        })
    return {"market": {"id": market.id, "name": market.market_name, "name_kn": market.name_kn, "district": market.district, "state": market.state},
            "price_date": rep, "commodities": items}


def copy_previous(db: Session, *, market_id: str, price_date: str) -> Dict[str, Any]:
    """Rows from the latest earlier date, for the grid to show for editing. Saves nothing."""
    grid = grid_for_market(db, market_id=market_id, price_date=price_date)
    rows = [{"commodity_id": i["commodity_id"], "unit": i["last"]["unit"], "min_price": i["last"]["min_price"],
             "modal_price": i["last"]["modal_price"], "max_price": i["last"]["max_price"], "from_date": i["last"]["date"]}
            for i in grid["commodities"] if i["last"] and not i["current"]]
    return {"price_date": grid["price_date"], "rows": rows, "published": False,
            "note": "These are earlier prices for editing. Nothing is saved until you press Save and publish."}


def status_board(db: Session, *, price_date: str, actor_id: str, actor_role: str) -> Dict[str, Any]:
    ensure_mandi_manual_schema(db)
    rep = _parse_date(price_date).isoformat()
    day = func.coalesce(MandiPriceRecord.reporting_date, MandiPriceRecord.market_date)
    last_by = {(m or n): d for m, n, d in db.query(MandiPriceRecord.market_id, MandiPriceRecord.market, func.max(day)).filter(
        MandiPriceRecord.is_test == False, MandiPriceRecord.verification_status == "verified").group_by(  # noqa: E712
        MandiPriceRecord.market_id, MandiPriceRecord.market).all()}
    today_by = {(m or n): c for m, n, c in db.query(MandiPriceRecord.market_id, MandiPriceRecord.market, func.count(func.distinct(MandiPriceRecord.commodity))).filter(
        MandiPriceRecord.is_test == False, MandiPriceRecord.verification_status == "verified", day == rep).group_by(  # noqa: E712
        MandiPriceRecord.market_id, MandiPriceRecord.market).all()}
    total_comm = db.query(func.count(MandiCommodity.id)).filter(MandiCommodity.is_active == True).scalar() or 0  # noqa: E712
    scope = _scope_row(db, actor_id)
    out = []
    for m in db.query(MandiMarket).filter(MandiMarket.is_active == True).all():  # noqa: E712
        last_date = last_by.get(m.id) or last_by.get(m.market_name)
        n = today_by.get(m.id) or today_by.get(m.market_name) or 0
        state = "updated" if n else ("last_updated" if last_date else "never")
        out.append({"market_id": m.id, "market": m.market_name, "name_kn": m.name_kn, "district": m.district, "state": m.state,
                    "status": state, "updated_commodities": n, "total_commodities": total_comm, "last_updated_on": last_date,
                    "mine": _in_scope(scope, m), "can_edit": actor_role == "super_admin" or _in_scope(scope, m)})
    out.sort(key=lambda x: (not (x["mine"] and _is_limited(scope)), x["status"] == "updated", x["district"] or "", x["market"]))
    return {"price_date": rep, "markets": out}


def stale_markets(db: Session, *, days: int = 1) -> List[Dict[str, Any]]:
    """Markets with no update today (days=1) or for two days (days=2); for the admin dashboard."""
    board = status_board(db, price_date=date.today().isoformat(), actor_id="", actor_role="super_admin")["markets"]
    cutoff = date.fromordinal(date.today().toordinal() - (days - 1)).isoformat()
    return [m for m in board if m["status"] != "updated" and (m["last_updated_on"] or "") < cutoff]


# ── staff scope ─────────────────────────────────────────────────────────────

def _scope_row(db: Session, user_id: str) -> Optional[MandiAdminScope]:
    return db.query(MandiAdminScope).filter(MandiAdminScope.user_id == user_id).first() if user_id else None


def _is_limited(scope: Optional[MandiAdminScope]) -> bool:
    return bool(scope and (scope.assigned_states or scope.assigned_market_ids or getattr(scope, "assigned_districts", None)))


def _in_scope(scope: Optional[MandiAdminScope], m: MandiMarket) -> bool:
    if not _is_limited(scope):
        return True
    return m.state in (scope.assigned_states or []) or m.id in (scope.assigned_market_ids or []) or m.district in (scope.assigned_districts or [])


def list_scopes(db: Session) -> List[Dict[str, Any]]:
    """Who is limited, and to what (so the Super Admin can see it at a glance)."""
    out = []
    for s in db.query(MandiAdminScope).all():
        if not _is_limited(s):
            continue
        adm = db.query(AdminUser).filter(AdminUser.user_id == s.user_id).first()
        out.append({"user_id": s.user_id, "role": (adm.role.value if adm and hasattr(adm.role, "value") else None),
                    "states": s.assigned_states or [], "districts": s.assigned_districts or [], "market_ids": s.assigned_market_ids or []})
    return out


def list_staff(db: Session) -> List[Dict[str, Any]]:
    """Active admin and staff accounts the Super Admin can limit, with their current limit."""
    from ...database.models import User

    out = []
    for a in db.query(AdminUser).filter(AdminUser.is_active == True).all():  # noqa: E712
        role = a.role.value if hasattr(a.role, "value") else str(a.role)
        if role == "super_admin":
            continue
        u = db.query(User).filter(User.id == a.user_id).first()
        sc = _scope_row(db, a.user_id)
        out.append({"user_id": a.user_id, "role": role, "name": (u.full_name if u else None) or (u.email if u else None) or a.user_id,
                    "email": u.email if u else None, "limited": _is_limited(sc),
                    "states": (sc.assigned_states if sc else None) or [], "districts": (getattr(sc, "assigned_districts", None) if sc else None) or [],
                    "market_ids": (sc.assigned_market_ids if sc else None) or []})
    return sorted(out, key=lambda x: (x["role"], x["name"] or ""))


def set_scope(db: Session, *, user_id: str, states: List[str], districts: List[str], market_ids: List[str], actor_id: str, actor_role: str) -> Dict[str, Any]:
    _require_super(actor_role, "limit staff to certain markets")
    if not db.query(AdminUser).filter(AdminUser.user_id == user_id).first():
        raise ValueError("That user is not an admin or staff account.")
    bad = [i for i in market_ids if not db.query(MandiMarket.id).filter(MandiMarket.id == i).first()]
    if bad:
        raise ValueError("Unknown market in the list.")
    row = _scope_row(db, user_id) or MandiAdminScope(id=str(uuid.uuid4()), user_id=user_id)
    before = {"states": row.assigned_states or [], "districts": row.assigned_districts or [], "market_ids": row.assigned_market_ids or []}
    row.assigned_states, row.assigned_districts, row.assigned_market_ids = list(states), list(districts), list(market_ids)
    row.updated_by = actor_id
    db.add(row)
    _write_audit(db, actor_id=actor_id, actor_role=actor_role, action="mandi_staff_scope_changed", target_id=user_id,
                 details={"before": before, "after": {"states": states, "districts": districts, "market_ids": market_ids}})
    db.commit()
    return {"user_id": user_id, "limited": bool(states or districts or market_ids)}


# ── versions, restore, delete ───────────────────────────────────────────────

def price_versions(db: Session, *, price_id: str, actor_id: str, actor_role: str) -> Dict[str, Any]:
    rec = db.query(MandiPriceRecord).filter(MandiPriceRecord.id == price_id).first()
    if not rec:
        raise ValueError("Price not found.")
    hist = db.query(MandiPriceHistory).filter(MandiPriceHistory.price_id == price_id).order_by(MandiPriceHistory.changed_at, MandiPriceHistory.id).all()
    if actor_role not in ("super_admin", "admin", "supervisor", "mandi_supervisor") and not any(h.changed_by == actor_id for h in hist):
        raise PermissionError("You can see the history of prices you entered.")
    versions = []
    for n, h in enumerate(hist, start=1):
        nv = h.new_values or {}
        versions.append({"version_no": h.version_no or n, "action": h.action, "by": h.changed_by, "at": h.changed_at.isoformat() if h.changed_at else None,
                         "screen": h.source_screen, "reason": h.reason, "old": h.old_values, "new": nv})
    return {"price": {"id": rec.id, "market": rec.market, "commodity": rec.commodity, "date": rec.reporting_date or rec.market_date,
                      "status": rec.verification_status, **_price_view(rec)}, "versions": versions}


def restore_version(db: Session, *, price_id: str, version_no: int, reason: str, actor_id: str, actor_role: str) -> Dict[str, Any]:
    _require_super(actor_role, "restore an old price")
    if len((reason or "").strip()) < 3:
        raise ValueError("A reason is required.")
    rec = db.query(MandiPriceRecord).filter(MandiPriceRecord.id == price_id).first()
    if not rec:
        raise ValueError("Price not found.")
    hist = db.query(MandiPriceHistory).filter(MandiPriceHistory.price_id == price_id).order_by(MandiPriceHistory.changed_at, MandiPriceHistory.id).all()
    target = next((h for n, h in enumerate(hist, start=1) if (h.version_no or n) == version_no), None)
    nv = (target.new_values if target else None) or {}
    if not target or not all(_num(nv.get(k)) for k in ("min_price", "max_price", "modal_price")):
        raise ValueError("That version has no prices to restore.")
    before = {"min_price": rec.min_price, "max_price": rec.max_price, "modal_price": rec.modal_price, "verification_status": rec.verification_status}
    unit = rec.unit_original or rec.unit
    mn, mx, md = float(nv["min_price"]), float(nv["max_price"]), float(nv["modal_price"])
    _, n_mn, n_mx, n_md = normalise_price_units(unit, mn, mx, md)
    rec.min_price = rec.min_price_original = mn
    rec.max_price = rec.max_price_original = mx
    rec.modal_price = rec.modal_price_original = md
    rec.min_price_normalised, rec.max_price_normalised, rec.modal_price_normalised = n_mn, n_mx, n_md
    rec.verification_status, rec.direct_publish, rec.hold_reason = "verified", True, None
    rec.retrieved_at = datetime.now(timezone.utc)
    db.flush()
    after = {"min_price": mn, "max_price": mx, "modal_price": md, "verification_status": "verified", "restored_version": version_no}
    _write_history(db, rec.id, "price_restored", actor_id, before, after, reason=reason.strip(), source_screen="restore")
    _write_audit(db, actor_id=actor_id, actor_role=actor_role, action="mandi_price_restored", target_id=rec.id,
                 details={"version_no": version_no, "before": before, "after": after, "reason": reason.strip()})
    db.commit()
    return {"id": rec.id, "restored_version": version_no, "modal_price": md}


def delete_price(db: Session, *, price_id: str, reason: str, actor_id: str, actor_role: str) -> Dict[str, Any]:
    """A wrong entry is withdrawn from farmers, never erased: its history stays."""
    _require_super(actor_role, "delete a wrong price")
    if len((reason or "").strip()) < 3:
        raise ValueError("A reason is required.")
    rec = db.query(MandiPriceRecord).filter(MandiPriceRecord.id == price_id).first()
    if not rec:
        raise ValueError("Price not found.")
    before = {"modal_price": rec.modal_price, "verification_status": rec.verification_status}
    rec.verification_status, rec.direct_publish = "withdrawn", False
    db.flush()
    _write_history(db, rec.id, "price_deleted", actor_id, before, {"verification_status": "withdrawn"}, reason=reason.strip(), source_screen="delete")
    _write_audit(db, actor_id=actor_id, actor_role=actor_role, action="mandi_price_deleted", target_id=rec.id, details={"before": before, "reason": reason.strip()})
    db.commit()
    return {"id": rec.id, "status": "withdrawn"}


# ── commodity requests (Admin/staff ask, Super Admin decides) ───────────────

def request_commodity(db: Session, *, name_en: str, name_kn: Optional[str], category: Optional[str], default_unit: str, note: Optional[str],
                      actor_id: str, actor_role: str) -> Dict[str, Any]:
    name_en = (name_en or "").strip()
    if len(name_en) < 2:
        raise ValueError("Enter the commodity name.")
    if category and category not in CATEGORIES:
        raise ValueError("Choose a category from the list.")
    if default_unit not in UNITS:
        raise ValueError("Unit must be kg or quintal.")
    if resolve_canonical_commodity(db, name_en):
        raise ValueError("This commodity already exists.")
    if db.query(MandiCommodityRequest).filter(func.lower(MandiCommodityRequest.name_en) == name_en.lower(), MandiCommodityRequest.status == "pending").first():
        raise ValueError("A request for this commodity is already waiting.")
    req = MandiCommodityRequest(id=str(uuid.uuid4()), name_en=name_en[:100], name_kn=(name_kn or "").strip()[:150] or None, category=category,
                                default_unit=default_unit, note=(note or "").strip()[:500] or None, requested_by=actor_id, requested_role=actor_role)
    db.add(req)
    _write_audit(db, actor_id=actor_id, actor_role=actor_role, action="mandi_commodity_requested", target_id=req.id, details={"name": name_en})
    db.commit()
    return {"id": req.id, "status": "pending"}


def list_requests(db: Session, *, actor_id: str, actor_role: str) -> List[Dict[str, Any]]:
    q = db.query(MandiCommodityRequest).order_by(desc(MandiCommodityRequest.created_at))
    if actor_role != "super_admin":
        q = q.filter(MandiCommodityRequest.requested_by == actor_id)
    return [{"id": r.id, "name_en": r.name_en, "name_kn": r.name_kn, "category": r.category, "default_unit": r.default_unit, "note": r.note,
             "status": r.status, "requested_by": r.requested_by, "decision_note": r.decision_note,
             "created_at": r.created_at.isoformat() if r.created_at else None} for r in q.limit(200).all()]


def decide_request(db: Session, *, request_id: str, approve: bool, note: Optional[str], name_kn: Optional[str], actor_id: str, actor_role: str) -> Dict[str, Any]:
    _require_super(actor_role, "decide a commodity request")
    req = db.query(MandiCommodityRequest).filter(MandiCommodityRequest.id == request_id).first()
    if not req or req.status != "pending":
        raise ValueError("Request not found or already decided.")
    if approve:
        if resolve_canonical_commodity(db, req.name_en):
            raise ValueError("This commodity already exists.")
        c = create_commodity(db, name=req.name_en, name_kn=name_kn or req.name_kn, category=req.category, default_unit=req.default_unit,
                             actor_id=actor_id, actor_role=actor_role, commit=False)
        req.commodity_id = c["id"]
    req.status = "approved" if approve else "rejected"
    req.decided_by, req.decided_at, req.decision_note = actor_id, datetime.now(timezone.utc), (note or "").strip()[:500] or None
    _write_audit(db, actor_id=actor_id, actor_role=actor_role, action="mandi_commodity_request_decided", target_id=req.id,
                 details={"approved": approve, "name": req.name_en, "note": req.decision_note})
    db.commit()
    return {"id": req.id, "status": req.status, "commodity_id": req.commodity_id}


# ── structure (Super Admin only) ────────────────────────────────────────────

def create_commodity(db: Session, *, name: str, name_kn: Optional[str], category: Optional[str], default_unit: str, actor_id: str, actor_role: str,
                     commit: bool = True) -> Dict[str, Any]:
    _require_super(actor_role, "add a commodity")
    name = (name or "").strip()
    if len(name) < 2:
        raise ValueError("Enter the commodity name.")
    if category and category not in CATEGORIES:
        raise ValueError("Choose a category from the list.")
    if default_unit not in UNITS:
        raise ValueError("Unit must be kg or quintal.")
    if resolve_canonical_commodity(db, name):
        raise ValueError("This commodity already exists.")
    c = MandiCommodity(id=str(uuid.uuid4()), canonical_name=name[:100], name_kn=(name_kn or "").strip()[:150] or None, category=category,
                       default_unit=default_unit, is_active=True)
    db.add(c)
    db.flush()
    _write_audit(db, actor_id=actor_id, actor_role=actor_role, action="mandi_commodity_created", target_id=c.id, details={"name": name})
    if commit:
        db.commit()
    return {"id": c.id, "name": c.canonical_name}


def update_commodity(db: Session, *, commodity_id: str, changes: Dict[str, Any], actor_id: str, actor_role: str) -> Dict[str, Any]:
    _require_super(actor_role, "change a commodity")
    c = db.query(MandiCommodity).filter(MandiCommodity.id == commodity_id).first()
    if not c:
        raise ValueError("Commodity not found.")
    before = {"name": c.canonical_name, "name_kn": c.name_kn, "category": c.category, "default_unit": c.default_unit, "is_active": c.is_active}
    if changes.get("category") and changes["category"] not in CATEGORIES:
        raise ValueError("Choose a category from the list.")
    if changes.get("default_unit") and changes["default_unit"] not in UNITS:
        raise ValueError("Unit must be kg or quintal.")
    new_name = (changes.get("name") or "").strip()
    if new_name and new_name != c.canonical_name:
        other = db.query(MandiCommodity).filter(func.lower(MandiCommodity.canonical_name) == new_name.lower(), MandiCommodity.id != c.id).first()
        if other:
            raise ValueError("Another commodity already has that name.")
        # Prices keep the commodity name as text, so rename them with it.
        db.query(MandiPriceRecord).filter(MandiPriceRecord.commodity == c.canonical_name).update({"commodity": new_name}, synchronize_session=False)
        c.canonical_name = new_name[:100]
    for f in ("name_kn", "category", "default_unit", "is_active"):
        if f in changes and changes[f] is not None:
            setattr(c, f, (changes[f].strip() or None) if f == "name_kn" else changes[f])
    _write_audit(db, actor_id=actor_id, actor_role=actor_role, action="mandi_commodity_changed", target_id=c.id, details={"before": before, "changes": changes})
    db.commit()
    return {"id": c.id, "name": c.canonical_name}


def create_market(db: Session, *, state: str, district: str, name: str, name_kn: Optional[str], taluk: Optional[str], actor_id: str, actor_role: str) -> Dict[str, Any]:
    _require_super(actor_role, "add a district or market")
    state, district, name = (state or "").strip(), (district or "").strip(), (name or "").strip()
    if not (state and district and len(name) >= 2):
        raise ValueError("State, district and market name are required.")
    if db.query(MandiMarket).filter(MandiMarket.state == state, MandiMarket.district == district, func.lower(MandiMarket.market_name) == name.lower()).first():
        raise ValueError("This market already exists in that district.")
    m = MandiMarket(id=str(uuid.uuid4()), state=state[:100], district=district[:100], market_name=name[:150],
                    name_kn=(name_kn or "").strip()[:150] or None, taluk=(taluk or "").strip()[:100] or None, is_active=True)
    db.add(m)
    _write_audit(db, actor_id=actor_id, actor_role=actor_role, action="mandi_market_created", target_id=m.id, details={"name": name, "district": district})
    db.commit()
    return {"id": m.id, "name": m.market_name}


def update_market(db: Session, *, market_id: str, changes: Dict[str, Any], actor_id: str, actor_role: str) -> Dict[str, Any]:
    _require_super(actor_role, "change a market")
    m = db.query(MandiMarket).filter(MandiMarket.id == market_id).first()
    if not m:
        raise ValueError("Market not found.")
    before = {"name": m.market_name, "name_kn": m.name_kn, "district": m.district, "is_active": m.is_active}
    new_name = (changes.get("name") or "").strip()
    new_district = (changes.get("district") or "").strip()
    if new_name and new_name != m.market_name:
        if db.query(MandiMarket).filter(MandiMarket.state == m.state, MandiMarket.district == (new_district or m.district),
                                        func.lower(MandiMarket.market_name) == new_name.lower(), MandiMarket.id != m.id).first():
            raise ValueError("Another market in that district has this name.")
        db.query(MandiPriceRecord).filter(MandiPriceRecord.market == m.market_name).update({"market": new_name}, synchronize_session=False)
        m.market_name = new_name[:150]
    if new_district and new_district != m.district:
        db.query(MandiPriceRecord).filter(MandiPriceRecord.market_id == m.id).update({"district": new_district}, synchronize_session=False)
        m.district = new_district[:100]
    for f in ("name_kn", "taluk", "is_active"):
        if f in changes and changes[f] is not None:
            setattr(m, f, (changes[f].strip() or None) if isinstance(changes[f], str) else changes[f])
    _write_audit(db, actor_id=actor_id, actor_role=actor_role, action="mandi_market_changed", target_id=m.id, details={"before": before, "changes": changes})
    db.commit()
    return {"id": m.id, "name": m.market_name}


# ── farmer side (read only): catalogue, one market's prices, change token ───────────────────────

HISTORY_DAYS = 30
SERIES_POINTS = 14


def farmer_catalogue(db: Session, *, state: Optional[str] = None) -> Dict[str, Any]:
    """Active states, districts, markets and commodities with Kannada names. Reads only."""
    ensure_mandi_manual_schema(db)
    q = db.query(MandiMarket).filter(MandiMarket.is_active == True)  # noqa: E712
    states = sorted({r[0] for r in q.with_entities(MandiMarket.state).distinct().all() if r[0]})
    if state:
        q = q.filter(func.lower(MandiMarket.state) == state.strip().lower())
    markets = [{"id": m.id, "name": m.market_name, "name_kn": m.name_kn, "district": m.district, "state": m.state, "taluk": m.taluk}
               for m in q.order_by(MandiMarket.district, MandiMarket.market_name).all()]
    commodities = [{"name": c.canonical_name, "name_kn": c.name_kn, "category": category_label(c.category), "default_unit": c.default_unit}
                   for c in db.query(MandiCommodity).filter(MandiCommodity.is_active == True).order_by(MandiCommodity.canonical_name).all()]  # noqa: E712
    return {"states": states, "markets": markets, "commodities": commodities, "categories": list(CATEGORIES)}


def _market_rows(db: Session, market: MandiMarket, days: int = HISTORY_DAYS):
    since = date.fromordinal(date.today().toordinal() - days).isoformat()
    day = func.coalesce(MandiPriceRecord.reporting_date, MandiPriceRecord.market_date)
    q = db.query(MandiPriceRecord).filter(
        farmer_visible_filter(), or_(MandiPriceRecord.market_id == market.id, MandiPriceRecord.market == market.market_name), day >= since)
    return best_rows(q.order_by(desc(day)).limit(6000).all())


def farmer_market_prices(db: Session, *, market_id: str) -> Dict[str, Any]:
    """Latest published price for every commodity in one market. A commodity with no price is returned with
    price=null so the screen says "Not updated yet" (never a guess). Trend and the small chart come only from
    real saved days: with fewer than two days they are absent."""
    ensure_mandi_manual_schema(db)
    market = db.query(MandiMarket).filter(MandiMarket.id == market_id, MandiMarket.is_active == True).first()  # noqa: E712
    if not market:
        raise ValueError("Market not found.")
    old_days = int(getattr(get_publish_settings(db), "old_price_days", 2) or 2)
    by_comm: Dict[str, List[MandiPriceRecord]] = defaultdict(list)
    for r in _market_rows(db, market):
        by_comm[r.commodity].append(r)
    info = {c.canonical_name: c for c in db.query(MandiCommodity).filter(MandiCommodity.is_active == True).all()}  # noqa: E712
    items = []
    for name in sorted(set(info) | set(by_comm)):
        c = info.get(name)
        rows = sorted(by_comm.get(name, []), key=lambda r: (r.reporting_date or r.market_date), reverse=True)
        item: Dict[str, Any] = {"name": name, "name_kn": c.name_kn if c else None, "category": category_label(c.category) if c else None,
                                "default_unit": c.default_unit if c else None, "price": None, "age_days": None, "old": False,
                                "trend": None, "series": []}
        if rows:
            latest = rows[0]
            rep = latest.reporting_date or latest.market_date
            unit = latest.unit_original or latest.unit
            at = latest.retrieved_at or latest.fetched_at
            try:
                age = (date.today() - datetime.strptime(rep[:10], "%Y-%m-%d").date()).days
            except ValueError:
                age = None
            item.update({
                "price": {"min": latest.min_price_original if latest.min_price_original is not None else latest.min_price,
                          "modal": latest.modal_price_original if latest.modal_price_original is not None else latest.modal_price,
                          "max": latest.max_price_original if latest.max_price_original is not None else latest.max_price,
                          "unit": unit, "date": rep, "updated_at": at.isoformat() if at else None,
                          "variety": latest.variety or "", "arrival_quantity": latest.arrival_quantity, "source": display_label(latest),
                          "official": bool(not latest.is_manual and latest.origin_class == "official"), "id": latest.id},
                "age_days": age, "old": age is None or age > old_days,
            })
            # One point per day in the latest unit, oldest first.
            per_day: Dict[str, float] = {}
            for r in rows:
                if (r.unit_original or r.unit) == unit:
                    d = r.reporting_date or r.market_date
                    per_day.setdefault(d, r.modal_price_original if r.modal_price_original is not None else r.modal_price)
            series = [{"date": d, "modal": v} for d, v in sorted(per_day.items())][-SERIES_POINTS:]
            if len(series) >= 2:
                item["series"] = series
                prev, cur = series[-2]["modal"], series[-1]["modal"]
                pct = (cur - prev) / prev * 100.0 if prev else 0.0
                item["trend"] = "flat" if abs(pct) < 1 else ("up" if pct > 0 else "down")
                item["trend_pct"] = round(pct, 1)
        items.append(item)
    items.sort(key=lambda i: (i["price"] is None, i["name"]))
    return {"market": {"id": market.id, "name": market.market_name, "name_kn": market.name_kn, "district": market.district, "state": market.state},
            "items": items, "old_price_days": old_days, "generated_at": datetime.now(timezone.utc).isoformat(),
            "version": market_version(db, market_id=market.id)["version"]}


def market_version(db: Session, *, market_id: Optional[str] = None) -> Dict[str, Any]:
    """A cheap change token: it changes when any price for the market is saved, restored or withdrawn, so
    the app and website can poll this and reload only when something changed."""
    q = db.query(func.max(MandiPriceRecord.updated_at), func.count(MandiPriceRecord.id)).filter(farmer_visible_filter())
    if market_id:
        m = db.query(MandiMarket).filter(MandiMarket.id == market_id).first()
        if not m:
            raise ValueError("Market not found.")
        q = q.filter(or_(MandiPriceRecord.market_id == m.id, MandiPriceRecord.market == m.market_name))
    last, n = q.one()
    return {"version": f"{last.isoformat() if last else '0'}|{n}"}
