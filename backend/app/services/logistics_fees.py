"""Booking confirmation fee: distance slabs, optional village override, locked quote.

The slab table is NOT in code. The Super Admin publishes it (through governance) as a new version.
Tolls are never part of this fee. GST is added only when the Super Admin switches it on in the settings.
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from ..database.models import LgFeeSlab, LgVillageFee
from . import logistics_core as L


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _aware(v: Optional[dt.datetime]) -> Optional[dt.datetime]:
    if v is None:
        return None
    return v if v.tzinfo else v.replace(tzinfo=dt.timezone.utc)


# ───────────────────────────── slab table ─────────────────────────────

def active_slabs(db: Session, at: Optional[dt.datetime] = None) -> List[LgFeeSlab]:
    """Rows of the newest published version that is switched on and already in effect. [] = none published."""
    at = at or _now()
    rows = db.query(LgFeeSlab).filter(LgFeeSlab.active.is_(True)).order_by(LgFeeSlab.version.desc()).all()
    chosen = None
    for r in rows:
        if _aware(r.effective_from) <= at:
            chosen = r.version
            break
    if chosen is None:
        return []
    return sorted([r for r in rows if r.version == chosen], key=lambda r: r.from_km)


def slab_table_published(db: Session) -> bool:
    return bool(active_slabs(db))


def whole_km(distance_km: float) -> int:
    """Distance rounds UP to the next whole km before a slab is chosen."""
    return max(1, int(math.ceil(float(distance_km) - 1e-9)))


def slab_fee(rows: List[LgFeeSlab], km: int) -> Tuple[int, LgFeeSlab]:
    for r in rows:
        if r.from_km <= km and (r.to_km is None or km <= r.to_km):
            return int(r.fee_paise), r
    last = rows[-1]                     # beyond a bounded last slab: its fee plus the step per further 10 km
    step = int(last.step_paise or 0)
    extra = int(math.ceil((km - last.to_km) / 10.0)) * step
    return int(last.fee_paise) + extra, last


def validate_slab_rows(rows: Any) -> List[Dict[str, int]]:
    """Rows come in rupees: {from_km, to_km|None, fee_rupees, step_rupees|None}. Returns the same rows in paise."""
    err = lambda m: L._err(422, "INVALID_SLABS", m)
    if not isinstance(rows, list) or not 1 <= len(rows) <= 30:
        raise err("Send 1 to 30 slab rows.")
    out: List[Dict[str, int]] = []
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            raise err("Each slab needs from_km, to_km and fee_rupees.")
        fk, tk, fee, step = r.get("from_km"), r.get("to_km"), r.get("fee_rupees"), r.get("step_rupees")
        for name, v in (("from_km", fk), ("fee_rupees", fee)):
            if isinstance(v, bool) or not isinstance(v, int):
                raise err(f"{name} must be a whole number.")
        if tk is not None and (isinstance(tk, bool) or not isinstance(tk, int)):
            raise err("to_km must be a whole number, or empty on the last slab.")
        if step is not None and (isinstance(step, bool) or not isinstance(step, int) or step <= 0):
            raise err("step_rupees must be a positive whole number.")
        if fee <= 0:
            raise err("Every fee must be a positive whole rupee amount.")
        if fee > 100000:
            raise err("A fee above Rs 1,00,000 is not accepted.")
        if tk is not None and tk < fk:
            raise err(f"Slab {i + 1}: 'to' is below 'from'.")
        out.append({"from_km": fk, "to_km": tk, "fee_paise": fee * 100, "step_paise": step * 100 if step else None})
    out.sort(key=lambda r: r["from_km"])
    if out[0]["from_km"] != 0:
        raise err("The first slab must start at 0 km.")
    for a, b in zip(out, out[1:]):
        if a["to_km"] is None:
            raise err("Only the last slab can be open-ended; the slabs overlap.")
        if b["from_km"] <= a["to_km"]:
            raise err(f"Slabs overlap around {b['from_km']} km.")
        if b["from_km"] != a["to_km"] + 1:
            raise err(f"There is a gap between {a['to_km']} km and {b['from_km']} km.")
    last = out[-1]
    if last["to_km"] is not None and not last["step_paise"]:
        raise err("The last slab must be open-ended, or have an amount added per further 10 km.")
    for r in out[:-1]:
        if r["step_paise"]:
            raise err("Only the last slab can add an amount per further 10 km.")
    if last["to_km"] is None and last["step_paise"]:
        raise err("An open-ended last slab cannot also add an amount per 10 km.")
    return out


# ───────────────────────────── village list and override ─────────────────────────────

def listed_village(db: Session, state: str, district: str, village: str) -> Optional[LgVillageFee]:
    """The active pilot-list row for this pickup village (the '*' default rows are not part of the list)."""
    s, d, v = L._norm(state), L._norm(district), L._norm(village)
    now = _now()
    for r in db.query(LgVillageFee).all():
        if r.village == "*" or not (r.active is None or r.active):
            continue
        if (L._norm(r.state), L._norm(r.district), L._norm(r.village)) != (s, d, v):
            continue
        if r.effective_from is not None and _aware(r.effective_from) > now:
            continue
        return r
    return None


def open_villages(db: Session) -> List[Dict[str, str]]:
    """Listed, switched-on and already effective villages: what the app offers in the pickup village picker."""
    now = _now()
    rows = db.query(LgVillageFee).filter(LgVillageFee.village != "*").order_by(LgVillageFee.village).all()
    return [{"state": r.state, "district": r.district, "village": r.village, "taluk": r.taluk or ""}
            for r in rows if (r.active is None or r.active)
            and (r.effective_from is None or _aware(r.effective_from) <= now)]


def village_allowed(db: Session, cfg: Dict[str, Any], state: str, district: str, village: str) -> bool:
    """Listed villages always may book. With the any-village setting on, so may every other village of the
    district, except one the Super Admin has listed and switched off."""
    if listed_village(db, state, district, village) is not None:
        return True
    if not cfg.get("any_village_in_open_district"):
        return False
    want = (L._norm(state), L._norm(district), L._norm(village))
    return not any((L._norm(r.state), L._norm(r.district), L._norm(r.village)) == want and r.active is False
                   for r in db.query(LgVillageFee).all())


# ───────────────────────────── the fee ─────────────────────────────

def fee_cap_km(cfg: Dict[str, Any]) -> int:
    return int(cfg.get("fee_cap_km") or 50)


def compute_booking_fee(db: Session, cfg: Dict[str, Any], state: str, district: str, village: str,
                        distance_km: float) -> Dict[str, Any]:
    """Result: needs_staff_review (trip longer than the cap, no fee quoted), else fee_paise with the rule that made it."""
    km = whole_km(distance_km)
    base = {"distance_km_used": km, "cap_km": fee_cap_km(cfg)}
    if km > fee_cap_km(cfg):
        return {**base, "needs_staff_review": True, "fee_paise": None, "gst_paise": 0, "rule_type": None, "rule_id": None}
    row = listed_village(db, state, district, village)
    if row is not None and row.fee_paise is not None:
        fee, rule_type, rule_id = int(row.fee_paise), "village", row.id
    else:
        slabs = active_slabs(db)
        if not slabs:
            raise L._err(503, "BOOKING_NOT_OPEN", "Transport booking has not opened yet.")
        fee, slab = slab_fee(slabs, km)
        rule_type, rule_id = "slab", slab.id
    gst = 0
    if cfg.get("gst_enabled") and int(cfg.get("gst_percent") or 0) > 0:
        gst = int(round(fee * int(cfg["gst_percent"]) / 100.0))
    return {**base, "needs_staff_review": False, "fee_paise": fee + gst, "base_fee_paise": fee, "gst_paise": gst,
            "rule_type": rule_type, "rule_id": rule_id}
