"""Manual Mandi Price Management Service — single source of truth for Web, App, and Admin Console."""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import logging
import os
import statistics
import time
import weakref
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, desc, func, inspect, or_, text
from sqlalchemy.orm import Session

from ...auth.deps import GUEST_SESSION_SECRET
from ...database.models import (
    AdminAuditLog,
    MandiAdminScope,
    MandiCommodity,
    MandiCommodityAlias,
    MandiConflict,
    MandiDataQualityIssue,
    MandiEvidence,
    MandiForecast,
    MandiFreshnessRule,
    MandiMarket,
    MandiPriceHistory,
    MandiPriceRecord,
    MandiPublishSettings,
    MandiSyncRun,
)

logger = logging.getLogger(__name__)

# Source priority (lower number wins when reporting dates are equal)
ORIGIN_PRIORITY_MAP: Dict[str, int] = {
    "official_feed": 1,
    "authorised_feed": 2,
    "verified_apmc_report": 3,
    "admin_entered_with_evidence": 4,
    "admin_entered_unverified": 5,
    "third_party": 6,
}

ORIGIN_CLASS_MAP: Dict[str, str] = {
    "official_feed": "official",
    "authorised_feed": "official",
    "verified_apmc_report": "official",
    "admin_entered_with_evidence": "manual",
    "admin_entered_unverified": "manual",
    "third_party": "third_party",
}

ALLOWED_EVIDENCE_MIMES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
}
MAX_EVIDENCE_BYTES = 5 * 1024 * 1024  # 5 MB


def _content_matches_mime(data: bytes, mime: str) -> bool:
    """The declared type comes from the browser; check the file's own magic bytes too."""
    if mime == "image/jpeg":
        return data[:3] == b"\xff\xd8\xff"
    if mime == "image/png":
        return data[:8] == b"\x89PNG\r\n\x1a\n"
    if mime == "image/webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if mime == "application/pdf":
        return data[:5] == b"%PDF-"
    return False

CANONICAL_COMMODITIES: List[Tuple[str, str, List[str]]] = [
    ("Tomato", "Vegetables", []),
    ("Onion", "Vegetables", []),
    ("Potato", "Vegetables", []),
    ("Paddy (Dhan)", "Cereals", ["Paddy"]),
    ("Wheat", "Cereals", []),
    ("Maize", "Cereals", []),
    ("Ragi (Finger Millet)", "Millets", ["Ragi"]),
    ("Cotton", "Commercial", []),
    ("Chilli (Red)", "Spices", ["Red Chilli", "Chilli"]),
    ("Bengal Gram (Chana)", "Pulses", ["Gram (Chana)", "Chana"]),
    ("Green Gram (Moong)", "Pulses", ["Moong"]),
    ("Tur / Arhar (Red Gram)", "Pulses", ["Tur", "Arhar"]),
    ("Groundnut", "Oilseeds", []),
    ("Soybean", "Oilseeds", ["Soyabean"]),
    ("Mustard", "Oilseeds", []),
    ("Garlic", "Spices", []),
    ("Ginger", "Spices", []),
    ("Turmeric", "Spices", []),
    ("Banana", "Fruits", []),
    ("Mango", "Fruits", []),
    ("Arecanut", "Plantation", []),
    ("Copra / Coconut", "Plantation", ["Coconut", "Copra"]),
]

_SCHEMA_INITIALIZED = False
# Engines already prepared in this process. The check below used to run on EVERY mandi request:
# ~13 table checks, column reflection and one query per commodity/alias, i.e. hundreds of round trips to
# Postgres, which made /api/markets/* take 40-50 s in production. Once per process is enough.
_PREPARED_ENGINES: "weakref.WeakSet" = weakref.WeakSet()


def ensure_mandi_manual_schema(db: Session) -> None:
    """Safely creates new Mandi tables and adds any missing columns on existing tables (zero seed prices)."""
    global _SCHEMA_INITIALIZED
    bind = db.get_bind()
    engine = getattr(bind, "engine", bind)
    if engine in _PREPARED_ENGINES:
        return

    # Create new tables if absent
    for tbl in (
        MandiCommodity.__table__,
        MandiCommodityAlias.__table__,
        MandiSyncRun.__table__,
        MandiPriceHistory.__table__,
        MandiEvidence.__table__,
        MandiConflict.__table__,
        MandiFreshnessRule.__table__,
        MandiDataQualityIssue.__table__,
        MandiAdminScope.__table__,
        MandiForecast.__table__,
        MandiMarket.__table__,
        MandiPriceRecord.__table__,
        MandiPublishSettings.__table__,
        AdminAuditLog.__table__,
    ):
        tbl.create(bind=bind, checkfirst=True)

    # Safely add missing columns to existing mandi_prices / mandi_markets
    inspector = inspect(bind)
    if inspector.has_table("mandi_markets"):
        existing_mkt_cols = {c["name"] for c in inspector.get_columns("mandi_markets")}
        if "taluk" not in existing_mkt_cols:
            db.execute(text("ALTER TABLE mandi_markets ADD COLUMN taluk VARCHAR(100)"))

    if inspector.has_table("mandi_prices"):
        existing_cols = {c["name"] for c in inspector.get_columns("mandi_prices")}
        is_pg = bind.dialect.name == "postgresql"
        # Column types written for SQLite (DATETIME, BOOLEAN DEFAULT 0) are invalid on Postgres,
        # which has no DATETIME type and rejects integer defaults for BOOLEAN columns.
        add_cols = [
            ("market_id", "VARCHAR"),
            ("commodity_id", "VARCHAR"),
            ("variety", "VARCHAR(100) NOT NULL DEFAULT ''"),
            ("grade", "VARCHAR(60) NOT NULL DEFAULT ''"),
            ("taluk", "VARCHAR(100)"),
            ("origin", "VARCHAR(40) NOT NULL DEFAULT 'official_feed'"),
            ("origin_class", "VARCHAR(20) NOT NULL DEFAULT 'official'"),
            ("source_priority", "INTEGER NOT NULL DEFAULT 1"),
            ("source_ref", "VARCHAR(500)"),
            ("source_record_id", "VARCHAR(150)"),
            ("entered_by", "VARCHAR"),
            ("entered_at", "DATETIME"),
            ("reporting_date", "VARCHAR(10)"),
            ("retrieved_at", "DATETIME"),
            ("verified_by", "VARCHAR"),
            ("verified_at", "DATETIME"),
            ("reject_reason", "TEXT"),
            ("is_manual", "BOOLEAN NOT NULL DEFAULT 0"),
            ("is_test", "BOOLEAN NOT NULL DEFAULT 0"),
            ("explicit_unverified_publish", "BOOLEAN NOT NULL DEFAULT 0"),
            ("unit_original", "VARCHAR(30) NOT NULL DEFAULT 'quintal'"),
            ("min_price_original", "FLOAT"),
            ("max_price_original", "FLOAT"),
            ("modal_price_original", "FLOAT"),
            ("unit_normalised", "VARCHAR(30) NOT NULL DEFAULT 'Rs/quintal'"),
            ("min_price_normalised", "FLOAT"),
            ("max_price_normalised", "FLOAT"),
            ("modal_price_normalised", "FLOAT"),
            ("remarks", "TEXT"),
            ("supersedes_id", "VARCHAR"),
            ("conflict_flag", "BOOLEAN NOT NULL DEFAULT 0"),
            ("conflict_with_id", "VARCHAR"),
            ("hold_reason", "TEXT"),
            ("direct_publish", "BOOLEAN NOT NULL DEFAULT 0"),
            ("bulk_batch_id", "VARCHAR(40)"),
        ]
        for col_name, col_def in add_cols:
            if col_name not in existing_cols:
                if is_pg:
                    if col_name == "retrieved_at":
                        # Matches the model's NOT NULL server_default=now(); backfills existing rows.
                        col_def = "TIMESTAMPTZ NOT NULL DEFAULT NOW()"
                    else:
                        col_def = col_def.replace("DATETIME", "TIMESTAMPTZ")
                        col_def = col_def.replace("DEFAULT 0", "DEFAULT FALSE")
                    db.execute(text(f"ALTER TABLE mandi_prices ADD COLUMN IF NOT EXISTS {col_name} {col_def}"))
                else:
                    db.execute(text(f"ALTER TABLE mandi_prices ADD COLUMN {col_name} {col_def}"))

    # Seed canonical commodity names & aliases (NO prices!). Two queries total instead of one per item.
    existing_comms = {c.canonical_name: c for c in db.query(MandiCommodity).all()}
    existing_aliases = {(a or "").lower() for (a,) in db.query(MandiCommodityAlias.alias_name).all()}
    for canonical, category, aliases in CANONICAL_COMMODITIES:
        comm = existing_comms.get(canonical)
        if not comm:
            comm = MandiCommodity(id=str(uuid.uuid4()), canonical_name=canonical, category=category)
            db.add(comm)
            db.flush()
            existing_comms[canonical] = comm
        for alias in aliases:
            if alias.lower() not in existing_aliases:
                db.add(MandiCommodityAlias(id=str(uuid.uuid4()), commodity_id=comm.id, alias_name=alias))
                existing_aliases.add(alias.lower())

    # Ensure default global freshness rule
    if not db.query(MandiFreshnessRule).filter(MandiFreshnessRule.scope == "global").first():
        db.add(
            MandiFreshnessRule(
                id="default-global",
                scope="global",
                scope_value=None,
                fresh_hours=24,
                delayed_hours=72,
                stale_hours=168,
                suspicious_change_pct=40.0,
            )
        )

    db.commit()
    _SCHEMA_INITIALIZED = True
    _PREPARED_ENGINES.add(engine)


def resolve_canonical_commodity(db: Session, name: str) -> Optional[MandiCommodity]:
    """Resolves a commodity name or alias (e.g. 'Paddy', 'Soyabean') to its canonical MandiCommodity."""
    clean = (name or "").strip()
    if not clean:
        return None
    comm = db.query(MandiCommodity).filter(func.lower(MandiCommodity.canonical_name) == clean.lower()).first()
    if comm:
        return comm
    alias = db.query(MandiCommodityAlias).filter(func.lower(MandiCommodityAlias.alias_name) == clean.lower()).first()
    if alias:
        return db.query(MandiCommodity).filter(MandiCommodity.id == alias.commodity_id).first()
    return None


def normalise_price_units(
    unit_original: str, min_p: float, max_p: float, modal_p: float
) -> Tuple[str, Optional[float], Optional[float], Optional[float]]:
    """
    Converts supported units (quintal, kg, tonne) to Rs/quintal.
    For 'other' or unsupported units, preserves original values and returns None for normalised values (never guesses).
    """
    u = (unit_original or "").strip().lower()
    if u in ("quintal", "rs/quintal", "qtl"):
        return "Rs/quintal", round(min_p, 2), round(max_p, 2), round(modal_p, 2)
    if u in ("kg", "rs/kg", "kilogram"):
        return "Rs/quintal", round(min_p * 100.0, 2), round(max_p * 100.0, 2), round(modal_p * 100.0, 2)
    if u in ("tonne", "metric tonne", "mt", "ton"):
        return "Rs/quintal", round(min_p / 10.0, 2), round(max_p / 10.0, 2), round(modal_p / 10.0, 2)
    return "Rs/quintal", None, None, None


def get_effective_freshness_rule(
    db: Session, state: Optional[str] = None, market: Optional[str] = None, commodity: Optional[str] = None
) -> MandiFreshnessRule:
    """Returns the most specific freshness rule (commodity > market > state > global)."""
    for scope, val in (("commodity", commodity), ("market", market), ("state", state)):
        if val:
            rule = (
                db.query(MandiFreshnessRule)
                .filter(MandiFreshnessRule.scope == scope, func.lower(MandiFreshnessRule.scope_value) == val.lower())
                .first()
            )
            if rule:
                return rule
    rule = db.query(MandiFreshnessRule).filter(MandiFreshnessRule.scope == "global").first()
    if rule:
        return rule
    return MandiFreshnessRule(
        id="fallback-global", scope="global", fresh_hours=24, delayed_hours=72, stale_hours=168, suspicious_change_pct=40.0
    )


def compute_freshness_badge(reporting_date_str: Optional[str], rule: MandiFreshnessRule) -> str:
    """Computes freshness badge: 'fresh', 'delayed', 'stale', or 'unavailable'."""
    if not reporting_date_str:
        return "unavailable"
    try:
        rep_dt = datetime.strptime(reporting_date_str[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return "unavailable"
    now = datetime.now(timezone.utc)
    age_hours = max(0.0, (now - rep_dt).total_seconds() / 3600.0)
    if age_hours <= rule.fresh_hours:
        return "fresh"
    if age_hours <= rule.delayed_hours:
        return "delayed"
    # Owner decision (Phase 2): a price only turns "stale" after stale_hours (7 days by default);
    # between delayed_hours and stale_hours it stays "delayed".
    if age_hours <= max(rule.stale_hours, rule.delayed_hours):
        return "delayed"
    return "stale"


def compute_farmer_source_label(record: MandiPriceRecord) -> Tuple[str, str]:
    """
    Returns (origin_label, source_label_wording) for farmer UI.
    Manually entered records are NEVER labelled 'government verified' or 'AGMARKNET Verified'.
    """
    if not record.is_manual and record.origin in ("official_feed", "authorised_feed", "verified_apmc_report"):
        return "Automatically fetched", "Official source"
    if record.origin == "admin_entered_with_evidence":
        return "Manually Updated", "Manually updated by Agro AI team - source supported"
    if record.origin == "admin_entered_unverified":
        return "Manually Updated", "Manually updated - not independently verified"
    if record.is_manual:
        return "Manually Updated", "Manually updated by Agro AI team - source supported"
    return "Automatically fetched", "Approved market source"


def _write_audit(
    db: Session,
    actor_id: Optional[str],
    actor_role: str,
    action: str,
    target_id: Optional[str],
    details: Dict[str, Any],
) -> None:
    db.add(
        AdminAuditLog(
            id=str(uuid.uuid4()),
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            target_entity="mandi_prices",
            target_id=target_id,
            details=details,
        )
    )


def _write_history(
    db: Session,
    price_id: str,
    action: str,
    changed_by: str,
    old_values: Optional[Dict[str, Any]],
    new_values: Dict[str, Any],
    reason: Optional[str] = None,
    source_screen: Optional[str] = None,
) -> None:
    # File 20: every price keeps numbered versions (1, 2, 3 ...). Count what is already written, including
    # rows added earlier in this same transaction.
    db.flush()
    version_no = (db.query(func.count(MandiPriceHistory.id)).filter(MandiPriceHistory.price_id == price_id).scalar() or 0) + 1
    db.add(
        MandiPriceHistory(
            id=str(uuid.uuid4()),
            price_id=price_id,
            action=action,
            changed_by=changed_by,
            old_values=old_values,
            new_values=new_values,
            reason=reason,
            version_no=version_no,
            source_screen=source_screen,
            # Explicit timestamp: the server default has one-second resolution on SQLite, and undo needs
            # the true order of entries written in the same second.
            changed_at=datetime.now(timezone.utc),
        )
    )


def _check_admin_scope(db: Session, actor_id: str, actor_role: str, market: MandiMarket) -> None:
    if actor_role == "super_admin":
        return
    scope = db.query(MandiAdminScope).filter(MandiAdminScope.user_id == actor_id).first()
    if not scope:
        return  # No explicit restriction row configured -> allow unless restricted
    states = scope.assigned_states or []
    market_ids = scope.assigned_market_ids or []
    districts = getattr(scope, "assigned_districts", None) or []
    if states or market_ids or districts:
        if market.state not in states and market.id not in market_ids and market.district not in districts:
            raise PermissionError(f"Market '{market.market_name}' ({market.state}) is outside your assigned Mandi scope.")


class ManualMandiService:
    """Core service for Manual Mandi Price Management, verification, conflict resolution, and farmer queries."""

    @classmethod
    def submit_manual_price(
        cls,
        db: Session,
        *,
        market_id: Optional[str] = None,
        market_name: Optional[str] = None,
        commodity_name: str,
        variety: str = "",
        grade: str = "",
        taluk: Optional[str] = None,
        min_price: float,
        max_price: float,
        modal_price: float,
        unit: str,
        reporting_date: str,
        source_name: str,
        source_ref: Optional[str] = None,
        remarks: Optional[str] = None,
        has_evidence: bool = False,
        save_as_draft: bool = False,
        record_type: str = "actual",
        actor_id: str,
        actor_role: str,
        override_reason: Optional[str] = None,
        is_test: bool = False,
        force_hold_reason: Optional[str] = None,
        bulk_batch_id: Optional[str] = None,
        skip_holds: bool = False,
        commit: bool = True,
        source_screen: Optional[str] = None,
        arrival_quantity: Optional[float] = None,
    ) -> Dict[str, Any]:
        """skip_holds=True is the File 20 rule: staff prices go live at once; unusual prices are handled by the
        confirm-before-save warnings in mandi_live, not by a second person. commit=False lets a batch save
        in one transaction."""
        ensure_mandi_manual_schema(db)
        from .mandi_publish import compute_hold_reasons

        # 1. Validate unit & prices
        clean_unit = (unit or "").strip()
        if not clean_unit:
            raise ValueError("Unit is required (quintal, kg, tonne, or other).")
        if min_price is None or max_price is None or modal_price is None:
            raise ValueError("min_price, max_price, and modal_price are required (never zero for missing).")
        if min_price <= 0 or max_price <= 0 or modal_price <= 0:
            raise ValueError("All prices must be strictly greater than 0.")
        if not (min_price <= modal_price <= max_price):
            raise ValueError("Invalid price range: must satisfy min_price <= modal_price <= max_price.")

        # 2. Validate reporting_date not in future (unless forecast)
        try:
            rep_date = datetime.strptime(reporting_date.strip()[:10], "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("reporting_date must be YYYY-MM-DD.")

        if rep_date > date.today():
            if record_type == "forecast":
                mkt = cls._resolve_market(db, market_id, market_name)
                comm = resolve_canonical_commodity(db, commodity_name)
                if not comm:
                    raise ValueError(f"Unknown commodity '{commodity_name}'.")
                forecast = MandiForecast(
                    id=str(uuid.uuid4()),
                    market_id=mkt.id,
                    commodity_id=comm.id,
                    forecast_date=rep_date.isoformat(),
                    modal_price=modal_price,
                    unit=clean_unit,
                    source_name=source_name.strip() or "Forecast",
                )
                db.add(forecast)
                db.commit()
                return {"id": forecast.id, "record_type": "forecast", "stored_separately": True}
            raise ValueError("reporting_date cannot be in the future for actual mandi prices.")

        # 3. Validate market & commodity exist in catalogue
        market = cls._resolve_market(db, market_id, market_name)
        _check_admin_scope(db, actor_id, actor_role, market)

        commodity = resolve_canonical_commodity(db, commodity_name)
        if not commodity:
            raise ValueError(f"Unknown commodity '{commodity_name}'. Use an existing canonical commodity or alias.")

        # 4. Origin & priority
        origin = "admin_entered_with_evidence" if has_evidence else "admin_entered_unverified"
        priority = ORIGIN_PRIORITY_MAP[origin]
        origin_class = ORIGIN_CLASS_MAP[origin]
        status = "draft"  # final status is decided after the hold checks below

        # 5. Check newer/higher-priority verified official record
        newer_official = (
            db.query(MandiPriceRecord)
            .filter(
                MandiPriceRecord.market == market.market_name,
                MandiPriceRecord.commodity == commodity.canonical_name,
                MandiPriceRecord.verification_status == "verified",
                MandiPriceRecord.origin_class == "official",
                MandiPriceRecord.is_test == False,
                or_(
                    MandiPriceRecord.reporting_date > rep_date.isoformat(),
                    and_(
                        MandiPriceRecord.reporting_date == rep_date.isoformat(),
                        MandiPriceRecord.source_priority < priority,
                    ),
                ),
            )
            .order_by(desc(MandiPriceRecord.reporting_date))
            .first()
        )
        if newer_official and not (actor_role == "super_admin" and (override_reason or "").strip()):
            raise ValueError(
                f"A newer or higher-priority verified official record ({newer_official.source_name}, "
                f"{newer_official.reporting_date or newer_official.market_date}) already exists. "
                "Super Admin override with a written reason is required."
            )

        # 6. Unit normalisation
        unit_norm, min_norm, max_norm, modal_norm = normalise_price_units(clean_unit, min_price, max_price, modal_price)

        # 7. Suspicious change check (> 40% vs market's 7-report median; flag, do not block)
        rule = get_effective_freshness_rule(db, market.state, market.market_name, commodity.canonical_name)
        suspicious_flagged = cls._check_suspicious_change(
            db, market, commodity, modal_price, rule.suspicious_change_pct
        )

        # 7b. Phase 2: publish directly unless an automatic hold applies (owner decision 2026-12-08).
        existing_id_row = (
            db.query(MandiPriceRecord.id)
            .filter(
                MandiPriceRecord.market == market.market_name,
                MandiPriceRecord.commodity == commodity.canonical_name,
                MandiPriceRecord.variety == (variety or "").strip(),
                MandiPriceRecord.grade == (grade or "").strip(),
                MandiPriceRecord.unit_original == clean_unit,
                MandiPriceRecord.reporting_date == rep_date.isoformat(),
                MandiPriceRecord.origin_class == origin_class,
                MandiPriceRecord.is_test == is_test,
            )
            .first()
        )
        hold_reasons: List[str] = []
        if skip_holds and not save_as_draft:
            status = "verified"
        elif not save_as_draft:
            hold_reasons = compute_hold_reasons(
                db, market=market, commodity=commodity, modal_price=modal_price, rep_date=rep_date,
                is_test=is_test, exclude_id=existing_id_row[0] if existing_id_row else None,
            )
            if force_hold_reason and force_hold_reason not in hold_reasons:
                hold_reasons.append(force_hold_reason)
            status = "pending_verification" if hold_reasons else "verified"
        hold_reason = ";".join(hold_reasons) or None
        direct = status == "verified"

        # 8. Upsert or insert manual record for (market, commodity, variety, grade, unit_original, reporting_date, origin_class='manual')
        now = datetime.now(timezone.utc)
        existing = (
            db.query(MandiPriceRecord)
            .filter(
                MandiPriceRecord.market == market.market_name,
                MandiPriceRecord.commodity == commodity.canonical_name,
                MandiPriceRecord.variety == (variety or "").strip(),
                MandiPriceRecord.grade == (grade or "").strip(),
                MandiPriceRecord.unit_original == clean_unit,
                MandiPriceRecord.reporting_date == rep_date.isoformat(),
                MandiPriceRecord.origin_class == origin_class,
                MandiPriceRecord.is_test == is_test,
            )
            .first()
        )

        new_snapshot = {
            "commodity": commodity.canonical_name,
            "market": market.market_name,
            "min_price": min_price,
            "max_price": max_price,
            "modal_price": modal_price,
            "unit_original": clean_unit,
            "reporting_date": rep_date.isoformat(),
            "verification_status": status,
            "origin": origin,
            "source_name": source_name.strip(),
        }

        if existing:
            if not skip_holds and existing.entered_by and existing.entered_by != actor_id and actor_role != "super_admin":
                raise PermissionError("You can only edit your own draft/pending manual entries.")
            # Full snapshot so an undo can restore the row exactly.
            old_snapshot = {
                "min_price": existing.min_price,
                "max_price": existing.max_price,
                "modal_price": existing.modal_price,
                "verification_status": existing.verification_status,
                "origin": existing.origin,
                "source_name": existing.source_name,
                "hold_reason": existing.hold_reason,
                "direct_publish": bool(existing.direct_publish),
                "entered_by": existing.entered_by,
                "verified_by": existing.verified_by,
            }
            existing.min_price = min_price
            existing.max_price = max_price
            existing.modal_price = modal_price
            existing.min_price_original = min_price
            existing.max_price_original = max_price
            existing.modal_price_original = modal_price
            existing.unit_normalised = unit_norm
            existing.min_price_normalised = min_norm
            existing.max_price_normalised = max_norm
            existing.modal_price_normalised = modal_norm
            existing.origin = origin
            existing.source_priority = priority
            existing.source_name = source_name.strip()
            existing.source_ref = source_ref
            existing.remarks = remarks
            existing.taluk = taluk or market.taluk
            existing.verification_status = status
            existing.entered_by = actor_id
            existing.entered_at = now
            existing.verified_by = None
            existing.verified_at = now if direct else None
            existing.reject_reason = None
            existing.retrieved_at = now
            existing.hold_reason = hold_reason
            existing.direct_publish = direct
            existing.bulk_batch_id = bulk_batch_id
            if arrival_quantity is not None:
                existing.arrival_quantity = arrival_quantity
            record = existing
            action = "manual_price_updated"
        else:
            record = MandiPriceRecord(
                id=str(uuid.uuid4()),
                market_id=market.id,
                commodity_id=commodity.id,
                commodity=commodity.canonical_name,
                variety=(variety or "").strip(),
                grade=(grade or "").strip(),
                market=market.market_name,
                district=market.district,
                state=market.state,
                taluk=taluk or market.taluk,
                min_price=min_price,
                max_price=max_price,
                modal_price=modal_price,
                currency="INR",
                unit=clean_unit,
                market_date=rep_date.isoformat(),
                reporting_date=rep_date.isoformat(),
                retrieved_at=now,
                fetched_at=now,
                origin=origin,
                origin_class=origin_class,
                source_priority=priority,
                source_name=source_name.strip(),
                source_ref=source_ref,
                entered_by=actor_id,
                entered_at=now,
                verification_status=status,
                verified_at=now if direct else None,
                hold_reason=hold_reason,
                direct_publish=direct,
                bulk_batch_id=bulk_batch_id,
                arrival_quantity=arrival_quantity,
                is_manual=True,
                is_test=is_test,
                unit_original=clean_unit,
                min_price_original=min_price,
                max_price_original=max_price,
                modal_price_original=modal_price,
                unit_normalised=unit_norm,
                min_price_normalised=min_norm,
                max_price_normalised=max_norm,
                modal_price_normalised=modal_norm,
                remarks=remarks,
            )
            db.add(record)
            old_snapshot = None
            action = "manual_price_created"

        db.flush()
        new_snapshot.update({"unit_original": clean_unit, "arrival_quantity": arrival_quantity})
        _write_history(db, record.id, action, actor_id, old_snapshot, new_snapshot, reason=override_reason or remarks,
                       source_screen=source_screen)
        _write_audit(
            db,
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            target_id=record.id,
            details={
                "record_id": record.id,
                "previous_price": old_snapshot,
                "new_price": new_snapshot,
                "commodity": commodity.canonical_name,
                "market": market.market_name,
                "entry_time": now.isoformat(),
                "reporting_date": rep_date.isoformat(),
                "status": status,
                "source": source_name.strip(),
                "reason": override_reason or remarks,
                "suspicious_flagged": suspicious_flagged,
                "hold_reason": hold_reason,
                "direct_publish": direct,
                "source_screen": source_screen,
            },
        )
        if commit:
            db.commit()
        from .mandi_publish import describe_hold

        return {
            "id": record.id,
            "verification_status": record.verification_status,
            "published": direct,
            "hold_reasons": describe_hold(hold_reason),
            "origin": record.origin,
            "source_priority": record.source_priority,
            "unit_normalised": record.unit_normalised,
            "modal_price_normalised": record.modal_price_normalised,
            "suspicious_flagged": suspicious_flagged,
        }

    @classmethod
    def review_manual_price(
        cls,
        db: Session,
        *,
        price_id: str,
        decision: str,  # 'approve' | 'reject'
        reason: Optional[str] = None,
        explicit_unverified_publish: bool = False,
        actor_id: str,
        actor_role: str,
    ) -> Dict[str, Any]:
        ensure_mandi_manual_schema(db)
        if actor_role not in ("super_admin", "admin", "supervisor", "mandi_supervisor"):
            raise PermissionError("Only Admin, Supervisor or Super Admin can verify or reject mandi prices.")

        record = db.query(MandiPriceRecord).filter(MandiPriceRecord.id == price_id).first()
        if not record:
            raise ValueError("Mandi price record not found.")

        # Maker-checker rule: creator can NEVER verify their own entry
        if record.entered_by and record.entered_by == actor_id:
            raise PermissionError("Maker-checker violation: the person who entered or edited a price cannot verify it.")

        clean_decision = (decision or "").strip().lower()
        if clean_decision not in ("approve", "reject"):
            raise ValueError("decision must be 'approve' or 'reject'.")
        if clean_decision == "reject" and not (reason or "").strip():
            raise ValueError("A written reason is required when rejecting a price.")

        if explicit_unverified_publish and actor_role != "super_admin":
            raise PermissionError("Only Super Admin can explicitly publish an unverified manual entry.")

        now = datetime.now(timezone.utc)
        old_status = record.verification_status
        conflict_id: Optional[str] = None

        if clean_decision == "approve":
            # Upgrade origin if evidence was attached after draft creation
            has_ev = db.query(MandiEvidence).filter(MandiEvidence.price_id == record.id).count() > 0
            if has_ev and record.origin == "admin_entered_unverified":
                record.origin = "admin_entered_with_evidence"
                record.source_priority = ORIGIN_PRIORITY_MAP["admin_entered_with_evidence"]

            record.verification_status = "verified"
            record.verified_by = actor_id
            record.verified_at = now
            record.reject_reason = None
            if record.hold_reason:
                # A released automatic hold publishes the same way a direct staff price does.
                record.direct_publish = True
            if explicit_unverified_publish:
                record.explicit_unverified_publish = True

            # Conflict check against other verified records for same market/commodity/variety/grade/unit/date
            other = (
                db.query(MandiPriceRecord)
                .filter(
                    MandiPriceRecord.id != record.id,
                    MandiPriceRecord.market == record.market,
                    MandiPriceRecord.commodity == record.commodity,
                    MandiPriceRecord.variety == record.variety,
                    MandiPriceRecord.grade == record.grade,
                    MandiPriceRecord.unit_original == record.unit_original,
                    func.coalesce(MandiPriceRecord.reporting_date, MandiPriceRecord.market_date)
                    == (record.reporting_date or record.market_date),
                    MandiPriceRecord.verification_status == "verified",
                    MandiPriceRecord.is_test == record.is_test,
                )
                .first()
            )
            if other and (
                other.modal_price != record.modal_price
                or other.min_price != record.min_price
                or other.max_price != record.max_price
            ):
                record.conflict_flag = True
                record.conflict_with_id = other.id
                other.conflict_flag = True
                other.conflict_with_id = record.id
                conflict = MandiConflict(
                    id=str(uuid.uuid4()),
                    price_a=other.id,
                    price_b=record.id,
                    reason=(
                        f"Differing {record.commodity} price at {record.market} on "
                        f"{record.reporting_date or record.market_date}: "
                        f"{other.source_name} (₹{other.modal_price}) vs {record.source_name} (₹{record.modal_price})"
                    ),
                    status="open",
                )
                db.add(conflict)
                db.flush()
                conflict_id = conflict.id
        else:
            record.verification_status = "rejected"
            record.verified_by = actor_id
            record.verified_at = now
            record.reject_reason = (reason or "").strip()

        _write_history(
            db,
            record.id,
            f"manual_price_{clean_decision}d",
            actor_id,
            {"verification_status": old_status},
            {"verification_status": record.verification_status, "verified_by": actor_id},
            reason=reason,
        )
        _write_audit(
            db,
            actor_id=actor_id,
            actor_role=actor_role,
            action=f"manual_price_{clean_decision}d",
            target_id=record.id,
            details={
                "record_id": record.id,
                "commodity": record.commodity,
                "market": record.market,
                "reporting_date": record.reporting_date or record.market_date,
                "previous_status": old_status,
                "new_status": record.verification_status,
                "approver": actor_id,
                "approval_time": now.isoformat(),
                "reason": reason,
                "conflict_id": conflict_id,
            },
        )
        db.commit()
        return {
            "id": record.id,
            "verification_status": record.verification_status,
            "conflict_flag": record.conflict_flag,
            "conflict_id": conflict_id,
        }

    @classmethod
    def resolve_price_conflict(
        cls,
        db: Session,
        *,
        conflict_id: str,
        resolution: str,  # keep_a, keep_b, keep_both, reject_both
        reason: str,
        actor_id: str,
        actor_role: str,
    ) -> Dict[str, Any]:
        ensure_mandi_manual_schema(db)
        if actor_role not in ("super_admin", "supervisor", "mandi_supervisor"):
            raise PermissionError("Only Super Admin or authorised Supervisor can resolve price conflicts.")
        if not (reason or "").strip():
            raise ValueError("A written reason is required to resolve a price conflict.")
        if resolution not in ("keep_a", "keep_b", "keep_both", "reject_both"):
            raise ValueError("resolution must be one of: keep_a, keep_b, keep_both, reject_both.")

        conflict = db.query(MandiConflict).filter(MandiConflict.id == conflict_id).first()
        if not conflict:
            raise ValueError("Conflict not found.")

        rec_a = db.query(MandiPriceRecord).filter(MandiPriceRecord.id == conflict.price_a).first()
        rec_b = db.query(MandiPriceRecord).filter(MandiPriceRecord.id == conflict.price_b).first()
        now = datetime.now(timezone.utc)

        if resolution == "keep_a" and rec_b:
            rec_b.verification_status = "rejected"
            rec_b.reject_reason = f"Conflict resolved in favour of {conflict.price_a}: {reason}"
        elif resolution == "keep_b" and rec_a:
            rec_a.verification_status = "rejected"
            rec_a.reject_reason = f"Conflict resolved in favour of {conflict.price_b}: {reason}"
        elif resolution == "reject_both":
            for rec in (rec_a, rec_b):
                if rec:
                    rec.verification_status = "rejected"
                    rec.reject_reason = f"Conflict rejected: {reason}"

        for rec in (rec_a, rec_b):
            if rec:
                rec.conflict_flag = False
                rec.conflict_with_id = None

        conflict.status = "resolved"
        conflict.resolution = resolution
        conflict.resolved_by = actor_id
        conflict.resolved_reason = reason.strip()
        conflict.resolved_at = now

        _write_audit(
            db,
            actor_id=actor_id,
            actor_role=actor_role,
            action="mandi_conflict_resolved",
            target_id=conflict.id,
            details={
                "conflict_id": conflict.id,
                "price_a": conflict.price_a,
                "price_b": conflict.price_b,
                "resolution": resolution,
                "reason": reason.strip(),
                "resolved_at": now.isoformat(),
            },
        )
        db.commit()
        return {"id": conflict.id, "status": conflict.status, "resolution": conflict.resolution}

    @classmethod
    def expire_old_records(cls, db: Session, actor_id: str = "system") -> int:
        """Marks verified records older than configured stale_hours as 'expired' (never deletes)."""
        ensure_mandi_manual_schema(db)
        rule = get_effective_freshness_rule(db)
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=rule.stale_hours)).date().isoformat()
        stale_records = (
            db.query(MandiPriceRecord)
            .filter(
                MandiPriceRecord.verification_status == "verified",
                func.coalesce(MandiPriceRecord.reporting_date, MandiPriceRecord.market_date) < cutoff,
            )
            .all()
        )
        count = 0
        for rec in stale_records:
            rec.verification_status = "expired"
            _write_history(
                db,
                rec.id,
                "expired_by_rule",
                actor_id,
                {"verification_status": "verified"},
                {"verification_status": "expired"},
                reason=f"Exceeded stale_hours ({rule.stale_hours}h)",
            )
            count += 1
        db.commit()
        return count

    @classmethod
    def detect_data_quality_issues(cls, db: Session, actor_id: str = "system") -> Dict[str, int]:
        """Scans markets, sync runs, and prices to populate mandi_data_quality_issues."""
        ensure_mandi_manual_schema(db)
        today_str = date.today().isoformat()
        rule = get_effective_freshness_rule(db)
        counts = {"missing_today": 0, "stale": 0, "failed_fetch": 0}

        # 1. Markets with no verified record today
        active_markets = db.query(MandiMarket).filter(MandiMarket.is_active == True).all()
        for m in active_markets:
            has_today = (
                db.query(MandiPriceRecord.id)
                .filter(
                    MandiPriceRecord.market == m.market_name,
                    MandiPriceRecord.verification_status == "verified",
                    MandiPriceRecord.is_test == False,
                    func.coalesce(MandiPriceRecord.reporting_date, MandiPriceRecord.market_date) == today_str,
                )
                .first()
            )
            if not has_today:
                exists_open = (
                    db.query(MandiDataQualityIssue.id)
                    .filter(
                        MandiDataQualityIssue.issue_type == "missing_today",
                        MandiDataQualityIssue.market_name == m.market_name,
                        MandiDataQualityIssue.status == "open",
                    )
                    .first()
                )
                if not exists_open:
                    db.add(
                        MandiDataQualityIssue(
                            id=str(uuid.uuid4()),
                            issue_type="missing_today",
                            market_id=m.id,
                            market_name=m.market_name,
                            details={"state": m.state, "district": m.district, "date": today_str},
                            status="open",
                        )
                    )
                    counts["missing_today"] += 1

        # 2. Failed recent sync runs
        failed_runs = (
            db.query(MandiSyncRun)
            .filter(MandiSyncRun.status == "failed")
            .order_by(desc(MandiSyncRun.started_at))
            .limit(5)
            .all()
        )
        for run in failed_runs:
            exists_open = (
                db.query(MandiDataQualityIssue.id)
                .filter(
                    MandiDataQualityIssue.issue_type == "failed_fetch",
                    MandiDataQualityIssue.status == "open",
                    MandiDataQualityIssue.details["sync_run_id"].as_string() == run.id,
                )
                .first()
            )
            if not exists_open:
                db.add(
                    MandiDataQualityIssue(
                        id=str(uuid.uuid4()),
                        issue_type="failed_fetch",
                        details={"sync_run_id": run.id, "provider": run.provider_name, "error": run.error_message},
                        status="open",
                    )
                )
                counts["failed_fetch"] += 1

        db.commit()
        return counts

    @classmethod
    def upload_evidence(
        cls,
        db: Session,
        *,
        price_id: str,
        filename: str,
        content_bytes: bytes,
        content_type: str,
        actor_id: str,
        actor_role: str,
    ) -> Dict[str, Any]:
        ensure_mandi_manual_schema(db)
        if content_type not in ALLOWED_EVIDENCE_MIMES:
            raise ValueError("Unsupported file type. Allowed: JPG, PNG, WebP, PDF.")
        if not content_bytes or len(content_bytes) > MAX_EVIDENCE_BYTES:
            raise ValueError("Evidence file must be between 1 byte and 5 MB.")
        if not _content_matches_mime(content_bytes, content_type):
            raise ValueError("File contents do not match its type. Allowed: JPG, PNG, WebP, PDF.")

        record = db.query(MandiPriceRecord).filter(MandiPriceRecord.id == price_id).first()
        if not record:
            raise ValueError("Mandi price record not found.")

        cleaned_bytes = content_bytes
        exif_stripped = True
        if content_type.startswith("image/"):
            cleaned_bytes = cls._strip_exif(content_bytes, content_type)

        ext = ALLOWED_EVIDENCE_MIMES[content_type]
        ev_id = str(uuid.uuid4())
        rel_dir = os.path.join("uploads", "mandi_evidence")
        os.makedirs(rel_dir, exist_ok=True)
        storage_path = os.path.join(rel_dir, f"{ev_id}{ext}")
        with open(storage_path, "wb") as f:
            f.write(cleaned_bytes)

        ev = MandiEvidence(
            id=ev_id,
            price_id=price_id,
            storage_path=storage_path,
            mime=content_type,
            size_bytes=len(cleaned_bytes),
            uploaded_by=actor_id,
            exif_stripped=exif_stripped,
        )
        db.add(ev)
        if record.origin == "admin_entered_unverified":
            record.origin = "admin_entered_with_evidence"
            record.source_priority = ORIGIN_PRIORITY_MAP["admin_entered_with_evidence"]

        _write_audit(
            db,
            actor_id=actor_id,
            actor_role=actor_role,
            action="mandi_evidence_uploaded",
            target_id=price_id,
            details={"evidence_id": ev_id, "mime": content_type, "size_bytes": len(cleaned_bytes)},
        )
        db.commit()
        return {"id": ev.id, "mime": ev.mime, "size_bytes": ev.size_bytes, "exif_stripped": ev.exif_stripped}

    @classmethod
    def get_evidence_signed_url(
        cls, db: Session, *, evidence_id: str, actor_id: str, actor_role: str
    ) -> Dict[str, Any]:
        ensure_mandi_manual_schema(db)
        ev = db.query(MandiEvidence).filter(MandiEvidence.id == evidence_id).first()
        if not ev:
            raise ValueError("Evidence not found.")

        exp = int(time.time()) + 300  # 5 minutes max
        payload = f"{ev.id}:{exp}"
        sig = hmac.new(GUEST_SESSION_SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        token = f"{payload}:{sig}"

        _write_audit(
            db,
            actor_id=actor_id,
            actor_role=actor_role,
            action="mandi_evidence_viewed",
            target_id=ev.price_id,
            details={"evidence_id": ev.id, "expires_at": exp},
        )
        db.commit()
        return {"signed_url": f"/api/admin/mandi/evidence/file/{ev.id}?token={token}", "expires_in_seconds": 300}

    @staticmethod
    def verify_evidence_token(evidence_id: str, token: str) -> bool:
        try:
            ev_id, exp_str, sig = token.split(":", 2)
            if ev_id != evidence_id or int(exp_str) < int(time.time()):
                return False
            expected = hmac.new(
                GUEST_SESSION_SECRET.encode("utf-8"), f"{ev_id}:{exp_str}".encode("utf-8"), hashlib.sha256
            ).hexdigest()
            return hmac.compare_digest(expected, sig)
        except Exception:
            return False

    @classmethod
    def get_farmer_prices(
        cls,
        db: Session,
        *,
        commodity: Optional[str] = None,
        state: Optional[str] = None,
        district: Optional[str] = None,
        market: Optional[str] = None,
        reporting_date: Optional[str] = None,
        search: Optional[str] = None,
        page: int = 1,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """
        Single shared query for Farmer Web & Capacitor App.
        Enforces verified-only, non-test, non-unverified-manual visibility and strips all admin-only fields.
        """
        ensure_mandi_manual_schema(db)
        from .mandi_publish import farmer_visible_filter

        q = db.query(MandiPriceRecord).filter(
            farmer_visible_filter(),
        )

        resolved_comm = resolve_canonical_commodity(db, commodity) if commodity else None
        if commodity:
            if resolved_comm:
                q = q.filter(MandiPriceRecord.commodity == resolved_comm.canonical_name)
            else:
                q = q.filter(MandiPriceRecord.commodity.ilike(f"%{commodity.strip()}%"))
        if state:
            q = q.filter(MandiPriceRecord.state.ilike(state.strip()))
        if district:
            q = q.filter(MandiPriceRecord.district.ilike(district.strip()))
        if market:
            q = q.filter(MandiPriceRecord.market.ilike(f"%{market.strip()}%"))
        if reporting_date:
            q = q.filter(
                func.coalesce(MandiPriceRecord.reporting_date, MandiPriceRecord.market_date) == reporting_date.strip()
            )
        if search:
            term = f"%{search.strip()}%"
            q = q.filter(
                or_(
                    MandiPriceRecord.market.ilike(term),
                    MandiPriceRecord.district.ilike(term),
                    MandiPriceRecord.commodity.ilike(term),
                )
            )

        all_rows = q.order_by(
            desc(func.coalesce(MandiPriceRecord.reporting_date, MandiPriceRecord.market_date)),
            MandiPriceRecord.source_priority.asc(),
            desc(MandiPriceRecord.retrieved_at),
        ).all()

        # Deduplicate conflicting/multi-source entries for same (market, commodity, variety, grade, unit, date):
        # keep highest-priority (lowest source_priority) verified row
        best_by_key: Dict[Tuple[str, str, str, str, str, str], MandiPriceRecord] = {}
        for r in all_rows:
            r_date = r.reporting_date or r.market_date
            key = (r.market, r.commodity, r.variety or "", r.grade or "", r.unit_original or r.unit, r_date)
            if key not in best_by_key:
                best_by_key[key] = r

        deduped = list(best_by_key.values())
        total = len(deduped)
        safe_limit = max(1, min(limit, 50))
        safe_page = max(1, page)
        offset = (safe_page - 1) * safe_limit
        page_rows = deduped[offset : offset + safe_limit]

        items = [cls._serialize_farmer_record(db, r) for r in page_rows]

        empty_fallback = None
        if total == 0:
            empty_fallback = cls._get_empty_fallback(
                db, commodity=resolved_comm.canonical_name if resolved_comm else commodity, state=state, market=market
            )

        return {
            "total": total,
            "page": safe_page,
            "limit": safe_limit,
            "has_more": offset + safe_limit < total,
            "records": items,
            "empty_fallback": empty_fallback,
        }

    @classmethod
    def get_farmer_filters(cls, db: Session, *, state: Optional[str] = None) -> Dict[str, Any]:
        """Returns only states, districts, markets, and canonical commodities where verified non-test data exists."""
        ensure_mandi_manual_schema(db)
        from .mandi_publish import farmer_visible_filter

        base = db.query(MandiPriceRecord).filter(
            farmer_visible_filter(),
        )
        states = sorted({r[0] for r in base.with_entities(MandiPriceRecord.state).distinct().all() if r[0]})
        dist_q = base.with_entities(MandiPriceRecord.district).distinct()
        if state:
            dist_q = dist_q.filter(MandiPriceRecord.state.ilike(state.strip()))
        districts = sorted({r[0] for r in dist_q.all() if r[0]})

        commodities_raw = {r[0] for r in base.with_entities(MandiPriceRecord.commodity).distinct().all() if r[0]}
        canonical_set = set()
        for c in commodities_raw:
            resolved = resolve_canonical_commodity(db, c)
            canonical_set.add(resolved.canonical_name if resolved else c)

        return {
            "states": states,
            "districts": districts,
            "commodities": sorted(canonical_set),
        }

    @classmethod
    def _serialize_farmer_record(cls, db: Session, r: MandiPriceRecord) -> Dict[str, Any]:
        rep_date = r.reporting_date or r.market_date
        rule = get_effective_freshness_rule(db, r.state, r.market, r.commodity)
        freshness = compute_freshness_badge(rep_date, rule)
        origin_label, source_wording = compute_farmer_source_label(r)
        from .mandi_publish import display_label, get_publish_settings, is_stale

        stale = is_stale(rep_date, get_publish_settings(db).stale_days)
        return {
            "id": r.id,
            "market": r.market,
            "district": r.district,
            "state": r.state,
            "taluk": r.taluk,
            "commodity": r.commodity,
            "variety": r.variety or "",
            "grade": r.grade or "",
            "min_price": r.min_price_original if r.min_price_original is not None else r.min_price,
            "max_price": r.max_price_original if r.max_price_original is not None else r.max_price,
            "modal_price": r.modal_price_original if r.modal_price_original is not None else r.modal_price,
            "unit": r.unit_original or r.unit,
            "unit_normalised": r.unit_normalised,
            "min_price_normalised": r.min_price_normalised,
            "max_price_normalised": r.max_price_normalised,
            "modal_price_normalised": r.modal_price_normalised,
            "reporting_date": rep_date,
            "last_updated": (r.retrieved_at or r.fetched_at).isoformat() if (r.retrieved_at or r.fetched_at) else None,
            "source_name": r.source_name,
            "origin_label": origin_label,
            "source_label": source_wording,
            "verification_status": r.verification_status,
            "freshness": freshness,
            "stale_warning": stale,
            "stale": stale,
            "display_label": display_label(r),
        }

    @classmethod
    def _get_empty_fallback(
        cls, db: Session, *, commodity: Optional[str], state: Optional[str], market: Optional[str]
    ) -> Dict[str, Any]:
        from .mandi_publish import farmer_visible_filter

        base = db.query(MandiPriceRecord).filter(farmer_visible_filter())
        last_rec = None
        if market or commodity:
            q = base
            if market:
                q = q.filter(MandiPriceRecord.market.ilike(f"%{market.strip()}%"))
            if commodity:
                q = q.filter(MandiPriceRecord.commodity == commodity)
            row = q.order_by(desc(func.coalesce(MandiPriceRecord.reporting_date, MandiPriceRecord.market_date))).first()
            if row:
                last_rec = cls._serialize_farmer_record(db, row)

        nearest = []
        if commodity:
            nq = base.filter(MandiPriceRecord.commodity == commodity)
            if state:
                nq = nq.filter(MandiPriceRecord.state.ilike(state.strip()))
            rows = (
                nq.order_by(desc(func.coalesce(MandiPriceRecord.reporting_date, MandiPriceRecord.market_date)))
                .limit(5)
                .all()
            )
            nearest = [cls._serialize_farmer_record(db, r) for r in rows]

        return {"last_reported_price": last_rec, "nearest_markets": nearest}

    @staticmethod
    def _resolve_market(db: Session, market_id: Optional[str], market_name: Optional[str]) -> MandiMarket:
        m = None
        if market_id:
            m = db.query(MandiMarket).filter(MandiMarket.id == market_id).first()
        if not m and market_name:
            m = db.query(MandiMarket).filter(func.lower(MandiMarket.market_name) == market_name.strip().lower()).first()
        if not m:
            raise ValueError("Market does not exist in the APMC catalogue.")
        return m

    @staticmethod
    def _check_suspicious_change(
        db: Session, market: MandiMarket, commodity: MandiCommodity, modal_price: float, threshold_pct: float
    ) -> bool:
        recent = (
            db.query(MandiPriceRecord.modal_price)
            .filter(
                MandiPriceRecord.market == market.market_name,
                MandiPriceRecord.commodity == commodity.canonical_name,
                MandiPriceRecord.verification_status == "verified",
                MandiPriceRecord.is_test == False,
            )
            .order_by(desc(func.coalesce(MandiPriceRecord.reporting_date, MandiPriceRecord.market_date)))
            .limit(7)
            .all()
        )
        prices = [r[0] for r in recent if r[0] and r[0] > 0]
        if not prices:
            return False
        med = statistics.median(prices)
        if med <= 0:
            return False
        pct_diff = abs(modal_price - med) / med * 100.0
        if pct_diff > threshold_pct:
            db.add(
                MandiDataQualityIssue(
                    id=str(uuid.uuid4()),
                    issue_type="suspicious_change",
                    market_id=market.id,
                    commodity_id=commodity.id,
                    market_name=market.market_name,
                    commodity_name=commodity.canonical_name,
                    details={
                        "entered_modal": modal_price,
                        "median_7_reports": med,
                        "pct_diff": round(pct_diff, 2),
                        "threshold_pct": threshold_pct,
                    },
                    status="open",
                )
            )
            return True
        return False

    @staticmethod
    def _strip_exif(content_bytes: bytes, content_type: str) -> bytes:
        try:
            from PIL import Image

            img = Image.open(io.BytesIO(content_bytes))
            clean = Image.new(img.mode, img.size)
            clean.putdata(list(img.getdata()))
            out = io.BytesIO()
            fmt = "JPEG" if content_type == "image/jpeg" else "PNG" if content_type == "image/png" else "WEBP"
            clean.save(out, format=fmt)
            return out.getvalue()
        except Exception:
            return content_bytes
