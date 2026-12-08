"""Phase 2: direct publishing of staff-entered mandi prices with automatic holds, undo, bulk CSV upload,
monthly aggregates, farmer labels and wrong-price reports.

Rules (owner decisions, 2026-12-08):
- A staff price goes live at once unless a hold applies. Held prices wait in the verification queue and
  someone other than the author must release them (the table's maker-checker constraint enforces this).
- Holds: the first ever price for a market and commodity; a modal price more than `hold_change_pct`
  (30%) away from the average of the last `average_window_days` (30) days; a reporting date older than
  `max_backdate_days`; and every row of a bulk file in which more than `bulk_outlier_share_pct` of rows
  would be held.
- Prices whose min/modal/max are out of order are refused outright (the table cannot store them).
- Government feed rows beat staff rows for the same market, commodity and date (see get_farmer_prices).
- A price is greyed as stale after `stale_days` (7) days; it is never hidden for being old.
"""
from __future__ import annotations

import csv
import io
import statistics
import uuid
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, desc, func, or_
from sqlalchemy.orm import Session

from ...database.models import (
    MandiCommodity,
    MandiDataQualityIssue,
    MandiMarket,
    MandiPriceHistory,
    MandiPriceRecord,
    MandiPublishSettings,
)

SETTINGS_ID = "global"
SETTING_LIMITS: Dict[str, Tuple[float, float]] = {
    "hold_change_pct": (5.0, 200.0),
    "average_window_days": (7, 120),
    "max_backdate_days": (0, 60),
    "bulk_outlier_share_pct": (1.0, 100.0),
    "undo_window_minutes": (1, 1440),
    "stale_days": (1, 60),
    "anon_reads_per_minute": (5, 600),
}
UNDOABLE_ACTIONS = ("manual_price_created", "manual_price_updated")
BULK_MAX_ROWS = 2000
BULK_MAX_BYTES = 1024 * 1024
BULK_COLUMNS = [
    "market", "commodity", "variety", "grade", "unit", "min_price", "max_price", "modal_price",
    "reporting_date", "source_name", "source_ref", "remarks",
]
MID_ROLES = ("super_admin", "admin", "supervisor", "mandi_supervisor")


# ── settings ────────────────────────────────────────────────────────────────

def get_publish_settings(db: Session) -> MandiPublishSettings:
    row = db.query(MandiPublishSettings).filter(MandiPublishSettings.id == SETTINGS_ID).first()
    if not row:
        row = MandiPublishSettings(
            id=SETTINGS_ID, hold_change_pct=30.0, average_window_days=30, max_backdate_days=7,
            bulk_outlier_share_pct=20.0, undo_window_minutes=30, stale_days=7, anon_reads_per_minute=60,
        )
        db.add(row)
        db.flush()
    return row


def settings_view(row: MandiPublishSettings) -> Dict[str, Any]:
    return {k: getattr(row, k) for k in SETTING_LIMITS} | {
        "updated_by": row.updated_by,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def update_publish_settings(db: Session, changes: Dict[str, Any], *, actor_id: str, actor_role: str) -> Dict[str, Any]:
    if actor_role != "super_admin":
        raise PermissionError("Only Super Admin can change the mandi publishing thresholds.")
    row = get_publish_settings(db)
    before = settings_view(row)
    for key, val in changes.items():
        if key not in SETTING_LIMITS or val is None:
            continue
        lo, hi = SETTING_LIMITS[key]
        num = float(val)
        if not (lo <= num <= hi):
            raise ValueError(f"{key} must be between {lo:g} and {hi:g}.")
        setattr(row, key, int(num) if isinstance(lo, int) else num)
    row.updated_by = actor_id
    db.flush()
    from .manual_mandi_service import _write_audit

    _write_audit(
        db, actor_id=actor_id, actor_role=actor_role, action="mandi_publish_settings_changed",
        target_id=SETTINGS_ID, details={"before": before, "after": settings_view(row)},
    )
    db.commit()
    return settings_view(row)


# ── holds ───────────────────────────────────────────────────────────────────

def _visible_verified(db: Session, market_name: str, commodity_name: str, is_test: bool, exclude_id: Optional[str]):
    q = db.query(MandiPriceRecord).filter(
        MandiPriceRecord.market == market_name,
        MandiPriceRecord.commodity == commodity_name,
        MandiPriceRecord.verification_status == "verified",
        MandiPriceRecord.is_test == is_test,
    )
    if exclude_id:
        q = q.filter(MandiPriceRecord.id != exclude_id)
    return q


def compute_hold_reasons(
    db: Session,
    *,
    market: MandiMarket,
    commodity: MandiCommodity,
    modal_price: float,
    rep_date: date,
    is_test: bool = False,
    exclude_id: Optional[str] = None,
    settings: Optional[MandiPublishSettings] = None,
) -> List[str]:
    """Returns the reasons a staff price must wait for a second person. Empty list → publish now."""
    s = settings or get_publish_settings(db)
    reasons: List[str] = []
    base = _visible_verified(db, market.market_name, commodity.canonical_name, is_test, exclude_id)
    if base.count() == 0:
        reasons.append("first_price_for_market_commodity")
    else:
        since = (rep_date - timedelta(days=int(s.average_window_days))).isoformat()
        rows = (
            base.filter(func.coalesce(MandiPriceRecord.reporting_date, MandiPriceRecord.market_date) >= since)
            .with_entities(MandiPriceRecord.modal_price)
            .all()
        )
        prices = [r[0] for r in rows if r[0] and r[0] > 0]
        if prices:
            avg = statistics.fmean(prices)
            pct = abs(modal_price - avg) / avg * 100.0
            if pct > float(s.hold_change_pct):
                reasons.append(f"change_{round(pct)}pct_vs_{int(s.average_window_days)}day_average")
    if (date.today() - rep_date).days > int(s.max_backdate_days):
        reasons.append(f"reporting_date_older_than_{int(s.max_backdate_days)}_days")
    return reasons


def describe_hold(reason_csv: Optional[str]) -> List[str]:
    out = []
    for r in (reason_csv or "").split(";"):
        r = r.strip()
        if not r:
            continue
        if r == "first_price_for_market_commodity":
            out.append("First price ever entered for this market and crop")
        elif r.startswith("change_"):
            parts = r.split("_")
            out.append(f"Modal price is {parts[1].replace('pct', '')}% away from the {parts[3].replace('day', '')}-day average")
        elif r.startswith("reporting_date_older_than_"):
            out.append(f"Reporting date is older than {r.split('_')[4]} days")
        elif r.startswith("bulk_file_outliers"):
            out.append("Part of a bulk file in which too many rows looked unusual")
        else:
            out.append(r)
    return out


# ── undo ────────────────────────────────────────────────────────────────────

def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def undo_entry(db: Session, *, price_id: str, actor_id: str, actor_role: str, reason: str) -> Dict[str, Any]:
    """Undo the latest staff create/edit of a price. The author may undo within the undo window; Admin,
    Supervisor and Super Admin may undo at any time. A new row is withdrawn; an edited row is restored
    from the history's old values. Every undo is written to history and the audit log."""
    from .manual_mandi_service import _write_audit, _write_history, ensure_mandi_manual_schema

    ensure_mandi_manual_schema(db)
    if not (reason or "").strip() or len(reason.strip()) < 3:
        raise ValueError("A reason is required to undo a price.")
    rec = db.query(MandiPriceRecord).filter(MandiPriceRecord.id == price_id).first()
    if not rec or not rec.is_manual:
        raise ValueError("Staff-entered price not found.")
    last = (
        db.query(MandiPriceHistory)
        .filter(MandiPriceHistory.price_id == rec.id)
        .order_by(desc(MandiPriceHistory.changed_at), desc(MandiPriceHistory.id))
        .all()
    )
    entry = next((h for h in last if h.action in UNDOABLE_ACTIONS), None)
    newest = last[0] if last else None
    if not entry or (newest and newest.action == "manual_price_undone"):
        raise ValueError("Nothing to undo for this price.")
    s = get_publish_settings(db)
    is_mid = actor_role in MID_ROLES
    if not is_mid:
        if rec.entered_by != actor_id:
            raise PermissionError("You can only undo your own entries.")
        changed = _aware(entry.changed_at) or datetime.now(timezone.utc)
        if datetime.now(timezone.utc) - changed > timedelta(minutes=int(s.undo_window_minutes)):
            raise PermissionError(
                f"The undo window ({int(s.undo_window_minutes)} minutes) has passed. Ask an Admin or Supervisor."
            )
    before = {
        "min_price": rec.min_price, "max_price": rec.max_price, "modal_price": rec.modal_price,
        "verification_status": rec.verification_status, "source_name": rec.source_name,
    }
    old = entry.old_values or {}
    if entry.action == "manual_price_created" or not old.get("modal_price"):
        rec.verification_status = "withdrawn"
        rec.direct_publish = False
        outcome = "withdrawn"
    else:
        for f in ("min_price", "max_price", "modal_price"):
            setattr(rec, f, old[f])
            setattr(rec, f + "_original", old[f])
        for f in ("source_name", "origin", "hold_reason"):
            if f in old:
                setattr(rec, f, old[f])
        rec.verification_status = old.get("verification_status") or "pending_verification"
        rec.direct_publish = bool(old.get("direct_publish"))
        if "entered_by" in old:
            rec.entered_by = old["entered_by"]
        rec.verified_by = old.get("verified_by")
        if rec.verified_by and rec.verified_by == rec.entered_by:
            rec.verified_by = None
        outcome = "restored"
    db.flush()
    _write_history(db, rec.id, "manual_price_undone", actor_id, before,
                   {"verification_status": rec.verification_status, "modal_price": rec.modal_price, "outcome": outcome},
                   reason=reason.strip())
    _write_audit(db, actor_id=actor_id, actor_role=actor_role, action="manual_price_undone", target_id=rec.id,
                 details={"outcome": outcome, "before": before, "reason": reason.strip(), "undid_action": entry.action})
    db.commit()
    return {"id": rec.id, "outcome": outcome, "verification_status": rec.verification_status}


# ── bulk CSV ────────────────────────────────────────────────────────────────

def _parse_csv(content: bytes) -> List[Dict[str, str]]:
    if len(content) > BULK_MAX_BYTES:
        raise ValueError("The file is larger than 1 MB. Split it into smaller files.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("The file must be a UTF-8 CSV.")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("The file is empty.")
    cols = [c.strip().lower() for c in reader.fieldnames]
    missing = [c for c in ("market", "commodity", "unit", "min_price", "max_price", "modal_price", "reporting_date", "source_name") if c not in cols]
    if missing:
        raise ValueError("Missing columns: " + ", ".join(missing))
    rows = []
    for raw in reader:
        rows.append({(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()})
        if len(rows) > BULK_MAX_ROWS:
            raise ValueError(f"At most {BULK_MAX_ROWS} rows per file.")
    if not rows:
        raise ValueError("The file has no rows.")
    return rows


def _check_row(db: Session, row: Dict[str, str], settings: MandiPublishSettings) -> Dict[str, Any]:
    from .manual_mandi_service import resolve_canonical_commodity

    out: Dict[str, Any] = {"input": row, "errors": [], "hold_reasons": []}
    market = db.query(MandiMarket).filter(func.lower(MandiMarket.market_name) == row.get("market", "").lower()).first()
    if not market:
        out["errors"].append("Unknown market (not in the APMC catalogue)")
    commodity = resolve_canonical_commodity(db, row.get("commodity", "")) if row.get("commodity") else None
    if not commodity:
        out["errors"].append("Unknown commodity")
    prices = {}
    for f in ("min_price", "max_price", "modal_price"):
        try:
            prices[f] = float(row.get(f, "").replace(",", ""))
            if prices[f] <= 0:
                out["errors"].append(f"{f} must be more than 0")
        except ValueError:
            out["errors"].append(f"{f} is not a number")
    if len(prices) == 3 and not (prices["min_price"] <= prices["modal_price"] <= prices["max_price"]):
        out["errors"].append("min, modal and max are out of order")
    rep = None
    try:
        rep = datetime.strptime(row.get("reporting_date", "")[:10], "%Y-%m-%d").date()
        if rep > date.today():
            out["errors"].append("reporting_date is in the future")
    except ValueError:
        out["errors"].append("reporting_date must be YYYY-MM-DD")
    if not row.get("unit"):
        out["errors"].append("unit is required")
    if not row.get("source_name"):
        out["errors"].append("source_name is required")
    if not out["errors"]:
        out["hold_reasons"] = compute_hold_reasons(
            db, market=market, commodity=commodity, modal_price=prices["modal_price"], rep_date=rep, settings=settings
        )
        out["market"] = market.market_name
        out["commodity"] = commodity.canonical_name
    return out


def bulk_preview(db: Session, content: bytes) -> Dict[str, Any]:
    from .manual_mandi_service import ensure_mandi_manual_schema

    ensure_mandi_manual_schema(db)
    rows = _parse_csv(content)
    s = get_publish_settings(db)
    checked = [_check_row(db, r, s) for r in rows]
    valid = [c for c in checked if not c["errors"]]
    held = [c for c in valid if c["hold_reasons"]]
    share = (len(held) / len(valid) * 100.0) if valid else 0.0
    file_hold = bool(valid) and share > float(s.bulk_outlier_share_pct)
    return {
        "rows": [
            {"line": i + 2, "errors": c["errors"], "hold": describe_hold(";".join(c["hold_reasons"])),
             "market": c.get("market") or c["input"].get("market"), "commodity": c.get("commodity") or c["input"].get("commodity"),
             "modal_price": c["input"].get("modal_price"), "reporting_date": c["input"].get("reporting_date")}
            for i, c in enumerate(checked)
        ],
        "total": len(checked),
        "valid": len(valid),
        "errors": len(checked) - len(valid),
        "would_hold": len(valid) if file_hold else len(held),
        "would_publish": 0 if file_hold else len(valid) - len(held),
        "file_hold": file_hold,
        "file_hold_reason": (
            f"{round(share)}% of rows look unusual (limit {s.bulk_outlier_share_pct:g}%), so every row will be held"
            if file_hold else None
        ),
        "error_csv": _error_csv(checked),
    }


def _error_csv(checked: List[Dict[str, Any]]) -> Optional[str]:
    bad = [(i, c) for i, c in enumerate(checked) if c["errors"]]
    if not bad:
        return None
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["line"] + BULK_COLUMNS + ["errors"])
    for i, c in bad:
        w.writerow([i + 2] + [c["input"].get(k, "") for k in BULK_COLUMNS] + ["; ".join(c["errors"])])
    return buf.getvalue()


def bulk_commit(db: Session, content: bytes, *, actor_id: str, actor_role: str) -> Dict[str, Any]:
    """Saves every valid row; invalid rows are skipped and returned in error_csv for fixing."""
    from .manual_mandi_service import ManualMandiService

    preview = bulk_preview(db, content)
    rows = _parse_csv(content)
    batch_id = "bulk-" + uuid.uuid4().hex[:12]
    force = None
    if preview["file_hold"]:
        force = "bulk_file_outliers"
    results = []
    extra_errors: List[Tuple[int, Dict[str, str], str]] = []
    for i, (row, pr) in enumerate(zip(rows, preview["rows"])):
        if pr["errors"]:
            continue
        try:
            res = ManualMandiService.submit_manual_price(
                db,
                market_name=row["market"],
                commodity_name=row["commodity"],
                variety=row.get("variety", ""),
                grade=row.get("grade", ""),
                min_price=float(row["min_price"].replace(",", "")),
                max_price=float(row["max_price"].replace(",", "")),
                modal_price=float(row["modal_price"].replace(",", "")),
                unit=row["unit"],
                reporting_date=row["reporting_date"][:10],
                source_name=row["source_name"],
                source_ref=row.get("source_ref") or None,
                remarks=row.get("remarks") or None,
                actor_id=actor_id,
                actor_role=actor_role,
                force_hold_reason=force,
                bulk_batch_id=batch_id,
            )
            results.append({"line": i + 2, "id": res["id"], "verification_status": res["verification_status"]})
        except (ValueError, PermissionError) as exc:
            db.rollback()
            extra_errors.append((i + 2, row, str(exc)))
    error_csv = preview["error_csv"]
    if extra_errors:
        buf = io.StringIO()
        if error_csv:
            buf.write(error_csv)
        else:
            csv.writer(buf).writerow(["line"] + BULK_COLUMNS + ["errors"])
        w = csv.writer(buf)
        for line, row, msg in extra_errors:
            w.writerow([line] + [row.get(k, "") for k in BULK_COLUMNS] + [msg])
        error_csv = buf.getvalue()
    return {
        "batch_id": batch_id,
        "saved": len(results),
        "published": sum(1 for r in results if r["verification_status"] == "verified"),
        "held": sum(1 for r in results if r["verification_status"] == "pending_verification"),
        "errors": preview["errors"] + len(extra_errors),
        "file_hold": preview["file_hold"],
        "results": results,
        "error_csv": error_csv,
    }


# ── farmer side ─────────────────────────────────────────────────────────────

def farmer_visible_filter():
    """Same rule the website and the app use: verified, not test, and either an official/evidenced row,
    a row published under the Phase 2 staff rules, or one Super Admin explicitly published."""
    return and_(
        MandiPriceRecord.verification_status == "verified",
        MandiPriceRecord.is_test == False,  # noqa: E712
        or_(
            MandiPriceRecord.origin != "admin_entered_unverified",
            MandiPriceRecord.explicit_unverified_publish == True,  # noqa: E712
            MandiPriceRecord.direct_publish == True,  # noqa: E712
        ),
    )


def _dd_mon(iso: Optional[str]) -> str:
    try:
        return datetime.strptime((iso or "")[:10], "%Y-%m-%d").strftime("%d %b")
    except ValueError:
        return "date unknown"


def display_label(rec: MandiPriceRecord) -> str:
    rep = rec.reporting_date or rec.market_date
    if not rec.is_manual and rec.origin_class == "official":
        src = rec.source_name or ""
        where = "data.gov.in" if (not src or "agmark" in src.lower() or "data.gov" in src.lower()) else src
        return f"Government ({where}), updated {_dd_mon(rep)}"
    return f"Manually updated by Agro AI, {_dd_mon(rep)}"


def is_stale(rep_iso: Optional[str], stale_days: int) -> bool:
    try:
        d = datetime.strptime((rep_iso or "")[:10], "%Y-%m-%d").date()
    except ValueError:
        return True
    return (date.today() - d).days > int(stale_days)


def best_rows(rows: List[MandiPriceRecord]) -> List[MandiPriceRecord]:
    """One row per market/commodity/variety/grade/unit/date: lowest source_priority wins, so a
    government row supersedes a staff row for the same date."""
    best: "OrderedDict[tuple, MandiPriceRecord]" = OrderedDict()
    for r in sorted(rows, key=lambda x: (x.source_priority or 9)):
        key = (r.market, r.commodity, r.variety or "", r.grade or "", r.unit_original or r.unit, r.reporting_date or r.market_date)
        if key not in best:
            best[key] = r
    return list(best.values())


def monthly_aggregates(db: Session, *, market: str, commodity: str, months: int = 12) -> Dict[str, Any]:
    from .manual_mandi_service import ensure_mandi_manual_schema, resolve_canonical_commodity

    ensure_mandi_manual_schema(db)
    comm = resolve_canonical_commodity(db, commodity)
    comm_name = comm.canonical_name if comm else commodity.strip()
    months = max(1, min(int(months), 36))
    start = (date.today().replace(day=1) - timedelta(days=31 * (months - 1))).replace(day=1).isoformat()
    rows = (
        db.query(MandiPriceRecord)
        .filter(
            farmer_visible_filter(),
            func.lower(MandiPriceRecord.market) == market.strip().lower(),
            MandiPriceRecord.commodity == comm_name,
            func.coalesce(MandiPriceRecord.reporting_date, MandiPriceRecord.market_date) >= start,
        )
        .all()
    )
    rows = best_rows(rows)
    by_month: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        d = (r.reporting_date or r.market_date)[:10]
        m = by_month.setdefault(d[:7], {"modal": [], "min": [], "max": [], "days": set(), "units": set()})
        m["modal"].append(r.modal_price_normalised or r.modal_price)
        m["min"].append(r.min_price_normalised or r.min_price)
        m["max"].append(r.max_price_normalised or r.max_price)
        m["days"].add(d)
        m["units"].add(r.unit_normalised or "Rs/quintal")
    out = []
    prev_avg = None
    for month in sorted(by_month):
        m = by_month[month]
        avg = round(statistics.fmean(m["modal"]), 2)
        days = len(m["days"])
        out.append({
            "month": month,
            "average_modal": avg,
            "lowest_min": round(min(m["min"]), 2),
            "highest_max": round(max(m["max"]), 2),
            "days_reported": days,
            "unit": sorted(m["units"])[0],
            "change_from_previous_pct": round((avg - prev_avg) / prev_avg * 100.0, 1) if prev_avg else None,
            "limited_data": days < 5,
        })
        prev_avg = avg
    return {"market": market, "commodity": comm_name, "months": out,
            "note": "Monthly figures use published prices only. Months with fewer than 5 reported days are marked limited data."}


def report_wrong_price(db: Session, *, price_id: str, note: str, reporter: str) -> Dict[str, Any]:
    """A farmer's 'this price looks wrong' report becomes an open item in the staff data-quality queue."""
    rec = db.query(MandiPriceRecord).filter(MandiPriceRecord.id == price_id, farmer_visible_filter()).first()
    if not rec:
        raise ValueError("Price not found.")
    dup = (
        db.query(MandiDataQualityIssue)
        .filter(MandiDataQualityIssue.issue_type == "farmer_report", MandiDataQualityIssue.status == "open",
                MandiDataQualityIssue.market_name == rec.market, MandiDataQualityIssue.commodity_name == rec.commodity)
        .all()
    )
    for d in dup:
        if (d.details or {}).get("price_id") == rec.id:
            details = dict(d.details or {})
            details["reports"] = int(details.get("reports", 1)) + 1
            d.details = details
            db.commit()
            return {"ok": True, "duplicate": True}
    db.add(MandiDataQualityIssue(
        id=str(uuid.uuid4()), issue_type="farmer_report", market_id=rec.market_id, commodity_id=rec.commodity_id,
        market_name=rec.market, commodity_name=rec.commodity,
        details={"price_id": rec.id, "modal_price": rec.modal_price, "reporting_date": rec.reporting_date or rec.market_date,
                 "note": (note or "")[:500], "reporter": reporter, "reports": 1},
        status="open",
    ))
    db.commit()
    return {"ok": True, "duplicate": False}
