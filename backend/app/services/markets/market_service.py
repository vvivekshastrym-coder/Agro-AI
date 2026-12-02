"""Business logic service for querying, ingesting, and maintaining Mandi Market prices."""
from datetime import datetime, date
import logging
from typing import List, Optional, Dict, Any

from sqlalchemy.orm import Session
from sqlalchemy import or_, and_, desc

from ...database.models import MandiPriceRecord, MandiMarket
from .market_validator import MandiPriceSchema, detect_and_resolve_conflicts, validate_raw_market_entry
from .market_sources import (
    AgmarknetSource,
    EnamSource,
    KarnatakaApmcSource,
    get_verified_reference_records,
)

logger = logging.getLogger(__name__)

_LAST_SUCCESSFUL_REFRESH: Optional[datetime] = None
_REFRESH_AUDIT_LOGS: List[Dict[str, Any]] = []


class MandiMarketService:
    """Core service for real-time Mandi market operations."""

    @classmethod
    def ensure_seed_data(cls, db: Session) -> int:
        """Ensures schema & canonical commodity catalogue exist without injecting fake/seed prices."""
        from .manual_mandi_service import ensure_mandi_manual_schema

        try:
            ensure_mandi_manual_schema(db)
        except Exception as _e:
            db.rollback()
            logger.error("Failed to ensure mandi schema: %s", _e)
        return 0

    @classmethod
    def save_records(cls, db: Session, records: List[MandiPriceSchema]) -> int:
        """Saves or updates validated Mandi price records without overwriting newer higher-priority verified records."""
        from .manual_mandi_service import (
            ORIGIN_CLASS_MAP,
            ORIGIN_PRIORITY_MAP,
            ensure_mandi_manual_schema,
            normalise_price_units,
            resolve_canonical_commodity,
        )

        ensure_mandi_manual_schema(db)
        resolved = detect_and_resolve_conflicts(records)
        saved_count = 0

        for r in resolved:
            if r.min_price <= 0 or r.max_price <= 0 or r.modal_price <= 0:
                continue
            comm = resolve_canonical_commodity(db, r.commodity)
            canonical_comm = comm.canonical_name if comm else r.commodity
            origin = "official_feed" if r.source_name in ("AGMARKNET", "e-NAM", "Karnataka APMC Portal") else "authorised_feed"
            priority = ORIGIN_PRIORITY_MAP[origin]
            origin_class = ORIGIN_CLASS_MAP[origin]
            unit_norm, min_norm, max_norm, modal_norm = normalise_price_units(r.unit, r.min_price, r.max_price, r.modal_price)

            existing = (
                db.query(MandiPriceRecord)
                .filter(
                    MandiPriceRecord.commodity == canonical_comm,
                    MandiPriceRecord.market == r.market,
                    MandiPriceRecord.market_date == r.market_date,
                    MandiPriceRecord.unit == r.unit,
                    MandiPriceRecord.source_name == r.source_name,
                )
                .first()
            )

            if existing:
                # Never overwrite a newer verified or higher-priority record
                existing_date = existing.reporting_date or existing.market_date
                if existing.verification_status == "verified" and (
                    existing_date > r.market_date or existing.source_priority < priority
                ):
                    continue
                existing.min_price = r.min_price
                existing.max_price = r.max_price
                existing.modal_price = r.modal_price
                existing.min_price_original = r.min_price
                existing.max_price_original = r.max_price
                existing.modal_price_original = r.modal_price
                existing.unit_normalised = unit_norm
                existing.min_price_normalised = min_norm
                existing.max_price_normalised = max_norm
                existing.modal_price_normalised = modal_norm
                existing.arrival_quantity = r.arrival_quantity
                existing.arrival_unit = r.arrival_unit
                existing.source_url = r.source_url
                existing.verification_status = r.verification_status
                existing.reporting_date = r.market_date
                existing.retrieved_at = datetime.now()
                existing.fetched_at = datetime.now()
                existing.updated_at = datetime.now()
            else:
                db_record = MandiPriceRecord(
                    commodity_id=comm.id if comm else None,
                    commodity=canonical_comm,
                    market=r.market,
                    district=r.district,
                    state=r.state,
                    min_price=r.min_price,
                    max_price=r.max_price,
                    modal_price=r.modal_price,
                    currency=r.currency,
                    unit=r.unit,
                    unit_original=r.unit,
                    min_price_original=r.min_price,
                    max_price_original=r.max_price,
                    modal_price_original=r.modal_price,
                    unit_normalised=unit_norm,
                    min_price_normalised=min_norm,
                    max_price_normalised=max_norm,
                    modal_price_normalised=modal_norm,
                    arrival_quantity=r.arrival_quantity,
                    arrival_unit=r.arrival_unit,
                    market_date=r.market_date,
                    reporting_date=r.market_date,
                    source_name=r.source_name,
                    source_url=r.source_url,
                    origin=origin,
                    origin_class=origin_class,
                    source_priority=priority,
                    is_manual=False,
                    is_test=False,
                    fetched_at=datetime.now(),
                    retrieved_at=datetime.now(),
                    verification_status=r.verification_status,
                )
                db.add(db_record)
            saved_count += 1

        try:
            db.commit()
        except Exception as exc:
            db.rollback()
            logger.error("Error committing mandi price records: %s", exc)
            raise

        return saved_count

    @classmethod
    def get_prices(
        cls,
        db: Session,
        commodity: Optional[str] = None,
        state: Optional[str] = None,
        district: Optional[str] = None,
        market: Optional[str] = None,
        market_date: Optional[str] = None,
        min_price: Optional[float] = None,
        max_price: Optional[float] = None,
        search: Optional[str] = None,
        limit: int = 50,
        page: int = 1,
    ) -> Dict[str, Any]:
        """Retrieves verified, non-test commodity prices via the shared ManualMandiService."""
        from .manual_mandi_service import ManualMandiService

        res = ManualMandiService.get_farmer_prices(
            db=db,
            commodity=commodity,
            state=state,
            district=district,
            market=market,
            reporting_date=market_date,
            search=search,
            page=page,
            limit=limit,
        )
        sources_list = [
            s[0]
            for s in db.query(MandiPriceRecord.source_name)
            .filter(MandiPriceRecord.verification_status == "verified", MandiPriceRecord.is_test == False)
            .distinct()
            .all()
            if s[0]
        ]
        res["sources"] = sources_list
        res["last_updated"] = _LAST_SUCCESSFUL_REFRESH.isoformat() if _LAST_SUCCESSFUL_REFRESH else datetime.now().isoformat()
        return res

    @classmethod
    def get_commodity_prices(
        cls,
        db: Session,
        commodity: str,
        state: Optional[str] = None,
        district: Optional[str] = None,
        limit: int = 20,
    ) -> Dict[str, Any]:
        """Retrieves price records for a specific commodity across markets."""
        return cls.get_prices(
            db,
            commodity=commodity,
            state=state,
            district=district,
            limit=limit,
        )

    @classmethod
    def get_districts(cls, db: Session, state: Optional[str] = None) -> List[str]:
        """Lists supported agricultural districts."""
        cls.ensure_seed_data(db)
        query = db.query(MandiPriceRecord.district).distinct()
        if state:
            query = query.filter(MandiPriceRecord.state.ilike(f"%{state.strip()}%"))
        results = [d[0] for d in query.all() if d[0]]

        # Also merge districts from MandiMarket directory
        mkt_query = db.query(MandiMarket.district).distinct()
        if state:
            mkt_query = mkt_query.filter(MandiMarket.state.ilike(f"%{state.strip()}%"))
        results.extend([d[0] for d in mkt_query.all() if d[0]])

        return sorted(list(set(results)))

    @classmethod
    def get_locations(cls, db: Session, state: Optional[str] = None, district: Optional[str] = None) -> List[Dict[str, Any]]:
        """Lists available APMC markets with district and state details."""
        cls.ensure_seed_data(db)
        query = db.query(MandiMarket)
        if state:
            query = query.filter(MandiMarket.state.ilike(f"%{state.strip()}%"))
        if district:
            query = query.filter(MandiMarket.district.ilike(f"%{district.strip()}%"))

        markets = query.order_by(MandiMarket.market_name.asc()).all()
        if not markets:
            # Fallback to distinct markets in mandi_prices
            p_query = db.query(MandiPriceRecord.market, MandiPriceRecord.district, MandiPriceRecord.state).distinct()
            if state:
                p_query = p_query.filter(MandiPriceRecord.state.ilike(f"%{state.strip()}%"))
            if district:
                p_query = p_query.filter(MandiPriceRecord.district.ilike(f"%{district.strip()}%"))
            return [
                {"market_name": m[0], "district": m[1], "state": m[2], "market_type": "Principal Yard"}
                for m in p_query.all()
            ]

        return [
            {
                "id": m.id,
                "market_name": m.market_name,
                "district": m.district,
                "state": m.state,
                "market_type": m.market_type,
            }
            for m in markets
        ]

    @classmethod
    def get_sources_info(cls, db: Session) -> Dict[str, Any]:
        """Provides transparency on data sources, total records per source, and last fetch timestamps."""
        cls.ensure_seed_data(db)
        sources_data = []

        distinct_sources = db.query(MandiPriceRecord.source_name).distinct().all()
        for s_tuple in distinct_sources:
            s_name = s_tuple[0]
            rec_count = db.query(MandiPriceRecord).filter(MandiPriceRecord.source_name == s_name).count()
            latest = (
                db.query(MandiPriceRecord.fetched_at)
                .filter(MandiPriceRecord.source_name == s_name)
                .order_by(desc(MandiPriceRecord.fetched_at))
                .first()
            )
            sources_data.append({
                "source_name": s_name,
                "record_count": rec_count,
                "last_fetched": latest[0].isoformat() if latest and latest[0] else None,
                "type": "official_government" if s_name in ("AGMARKNET", "e-NAM", "Karnataka APMC Portal") else "verified_market_feed"
            })

        return {
            "total_sources": len(sources_data),
            "sources": sources_data,
            "last_successful_refresh": _LAST_SUCCESSFUL_REFRESH.isoformat() if _LAST_SUCCESSFUL_REFRESH else None,
        }

    @classmethod
    async def refresh_market_data(cls, db: Session, actor: Optional[str] = "admin") -> Dict[str, Any]:
        """
        Executes a multi-source automatic data refresh.
        Logs to mandi_sync_runs; on failure, leaves existing records untouched and creates data quality issues.
        """
        global _LAST_SUCCESSFUL_REFRESH
        from ...database.models import MandiSyncRun
        from .manual_mandi_service import ManualMandiService, ensure_mandi_manual_schema
        import uuid

        ensure_mandi_manual_schema(db)
        start_time = datetime.now()
        run = MandiSyncRun(
            id=str(uuid.uuid4()),
            provider_name="AGMARKNET+eNAM+KarnatakaAPMC",
            status="running",
            triggered_by=actor,
        )
        db.add(run)
        db.commit()

        collected_records: List[MandiPriceSchema] = []
        errors: List[str] = []

        for label, fetcher in (
            ("AGMARKNET", lambda: AgmarknetSource.fetch_prices(state="Karnataka")),
            ("e-NAM", lambda: EnamSource.fetch_prices(state="Karnataka")),
            ("Karnataka APMC", lambda: KarnatakaApmcSource.fetch_prices()),
        ):
            try:
                recs = await fetcher()
                collected_records.extend(recs)
            except Exception as exc:
                errors.append(f"{label} error: {exc}")

        saved_count = 0
        if collected_records:
            saved_count = cls.save_records(db, collected_records)
            _LAST_SUCCESSFUL_REFRESH = datetime.now()
            run.status = "partial" if errors else "success"
            dates = [r.market_date for r in collected_records if getattr(r, "market_date", None)]
            run.latest_reporting_date = max(dates) if dates else None
        else:
            run.status = "failed" if errors else "partial"

        run.records_fetched = len(collected_records)
        run.records_saved = saved_count
        run.error_message = "; ".join(errors) if errors else None
        run.completed_at = datetime.now()
        db.commit()

        ManualMandiService.detect_data_quality_issues(db, actor_id=actor or "system")

        audit_entry = {
            "timestamp": datetime.now().isoformat(),
            "actor": actor,
            "sync_run_id": run.id,
            "records_processed": len(collected_records),
            "records_saved": saved_count,
            "errors": errors,
            "duration_secs": (datetime.now() - start_time).total_seconds(),
        }
        _REFRESH_AUDIT_LOGS.append(audit_entry)

        return {
            "status": run.status,
            "sync_run_id": run.id,
            "message": f"Mandi markets data refresh {run.status}. {saved_count} records processed.",
            "records_saved": saved_count,
            "audit": audit_entry,
        }
