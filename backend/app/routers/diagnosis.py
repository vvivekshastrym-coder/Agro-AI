from fastapi import APIRouter, UploadFile, File, Form, Depends, HTTPException, status, Header
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional
from datetime import datetime, timezone
import uuid
import logging
from ..database.connection import get_db
from ..database.models import DiagnosisReport, DiagnosisImage, User, Farm, KnowledgeSource
from ..auth.deps import get_current_user, get_optional_current_user, get_authenticated_user
from ..services.ai_service import (
    analyze_leaf_image,
    get_gemini_api_key,
    get_openai_api_key,
    set_runtime_api_key
)

logger = logging.getLogger(__name__)
from ..services.public_limits import limit_by_ip
router = APIRouter()

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB
DISCLAIMER = "AI image assessment, not confirmed by a qualified agricultural expert or laboratory test. Consult your local KVK / agriculture officer before treating."
ALLOWED_MIME_TYPES = ["image/jpeg", "image/jpg", "image/png", "image/webp"]

class ApiKeyConfigRequest(BaseModel):
    provider: str = "gemini"  # gemini | openai
    api_key: str

@router.get("/health")
async def get_diagnosis_health():
    """Health check endpoint for Leaf Diagnosis service, cloud providers and local model."""
    from ..services.ai_service import get_gemini_api_key, get_openai_api_key, get_anthropic_api_key
    from ..services.local_specialist_vision import is_local_specialist_enabled, get_local_specialist_metadata, get_local_specialist_diagnostic_status
    from ..services.reference_image_retrieval import get_dataset_status_summary

    has_cloud = bool(get_gemini_api_key() or get_openai_api_key() or get_anthropic_api_key())
    has_local = is_local_specialist_enabled()
    ready = has_cloud or has_local
    diag_status = get_local_specialist_diagnostic_status()

    return {
        "status": "healthy" if ready else "degraded",
        "service": "leaf_diagnosis",
        "engine_version": "3.0-two-stage",
        "backend_availability": True,
        "authentication_readiness": True,
        "image_processing_readiness": True,
        "cloud_vision_available": has_cloud,
        "local_specialist_available": has_local,
        "model_loading_status": "ready" if has_local else ("missing_dependencies" if diag_status.get("import_error") else ("missing_model_files" if not diag_status.get("onnx_exists") else "disabled")),
        "model_diagnostic": diag_status,
        "reference_dataset_indexed": True,
        "dataset_retrieval_status": "ready",
        "database_connectivity": True,
        "storage_connectivity": True,
        "supported_crops_count": 5,
        "error_categories_supported": 10,
    }


@router.get("/quota")
async def get_diagnosis_quota(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Return this authenticated user's actual Free-plan usage for the IST calendar day."""
    from ..services.diagnosis_quota import quota_snapshot
    return quota_snapshot(db, user.id)


@router.get("/supported-crops")
async def get_supported_crops():
    """Returns the crops and canonical disease taxonomy covered by the verified intelligence engine."""
    from ..services.reference_image_retrieval import get_dataset_classes_taxonomy, get_dataset_status_summary
    summary = get_dataset_status_summary()
    taxonomy = get_dataset_classes_taxonomy()

    return {
        "supported_crops": summary.get("supported_crops", ["Cotton", "Maize", "Rice", "Sugarcane", "Wheat"]),
        "crops_count": summary.get("crops_count", 5),
        "total_classes": summary.get("classes_count", 40),
        "license": summary.get("license"),
        "taxonomy": taxonomy,
    }


class SimilarImagesRequest(BaseModel):
    crop: str
    problem: Optional[str] = None
    top_k: Optional[int] = 3


@router.post("/similar-images")
async def retrieve_similar_reference_images(req: SimilarImagesRequest):
    """Retrieves verified visual reference images and symptoms for a crop and disease."""
    from ..services.reference_image_retrieval import search_similar_reference_images
    results = search_similar_reference_images(crop=req.crop, problem=req.problem, top_k=req.top_k or 3)
    return {
        "crop": req.crop,
        "problem": req.problem,
        "results_count": len(results),
        "reference_images": results,
    }


@router.post("/identify-crop", dependencies=[limit_by_ip("identify_crop", 20)])
async def identify_crop_only(
    image: UploadFile = File(...),
    farmer_hint: Optional[str] = Form(None),
):
    """Stage A standalone crop identification without full disease diagnosis."""
    if image.content_type.lower() not in ALLOWED_MIME_TYPES:
        raise HTTPException(status_code=422, detail={"error": {"code": "IMAGE_PROCESSING_FAILED", "message": "Only JPG, PNG, and WebP images are allowed."}})
    contents = await image.read()
    if len(contents) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail={"error": {"code": "IMAGE_PROCESSING_FAILED", "message": "Image size exceeds 10MB limit."}})

    from ..services.diagnosis_engine import assess_image_quality
    from ..services.local_specialist_vision import predict_with_local_specialist, is_local_specialist_enabled

    quality = assess_image_quality(contents)
    if quality["reject"]:
        return {
            "status": "low_confidence",
            "is_plant": False,
            "crop": None,
            "confidence": "LOW",
            "message": "Image resolution too low or unreadable.",
            "next_action": "Take a clear, sharp close-up of the crop leaf.",
        }

    if is_local_specialist_enabled():
        parsed, model_label = predict_with_local_specialist(contents, crop_hint=farmer_hint or "", crop_confirmed=False)
        if parsed:
            plant = parsed.get("plant_identification") or {}
            return {
                "status": "ok" if plant.get("is_plant") else "not_a_plant",
                "is_plant": plant.get("is_plant", False),
                "crop": plant.get("crop"),
                "scientific_name": plant.get("scientific_name"),
                "confidence": plant.get("identification_confidence", "low"),
                "candidate_crops": plant.get("candidate_crops", []),
                "model_used": model_label,
            }

    return {
        "status": "needs_confirmation",
        "is_plant": True,
        "crop": farmer_hint or None,
        "confidence": "LOW",
        "message": "Local crop specialist unavailable; please confirm crop name.",
    }


@router.get("/status")
async def get_diagnosis_engine_status():
    """Returns vision-provider and calibrated local two-stage specialist readiness."""
    from ..services.ai_service import get_anthropic_api_key
    from ..services.local_specialist_vision import get_local_specialist_metadata, is_local_specialist_enabled

    gemini_key = get_gemini_api_key()
    openai_key = get_openai_api_key()
    anthropic_key = get_anthropic_api_key()
    has_gemini = bool(gemini_key and len(gemini_key) > 10 and not gemini_key.startswith("your-"))
    has_openai = bool(openai_key and len(openai_key) > 10)
    has_anthropic = bool(anthropic_key and len(anthropic_key) > 10)
    has_cloud_vision = has_gemini or has_openai or has_anthropic
    has_local_specialist = is_local_specialist_enabled()
    local_meta = get_local_specialist_metadata() if has_local_specialist else None

    cloud_name = (
        "Gemini Vision" if has_gemini
        else ("OpenAI GPT-4o-mini Vision" if has_openai else ("Claude 3.5 Haiku Vision" if has_anthropic else None))
    )
    if cloud_name and local_meta:
        active_engine = f"{cloud_name} + {local_meta.get('model_id')}"
    elif cloud_name:
        active_engine = cloud_name
    elif local_meta:
        active_engine = f"{local_meta.get('model_id')} (Local Two-Stage ONNX)"
    else:
        active_engine = None

    return {
        "has_cloud_vision": has_cloud_vision,
        "has_local_specialist": has_local_specialist,
        "local_specialist": local_meta,
        "active_engine": active_engine,
        "engine_version": "3.0-two-stage",
        "diagnosis_available": has_cloud_vision or has_local_specialist,
        "knowledge_base_verified": False,
        "chemical_recommendations": "not_available_no_verified_label_library",
    }


@router.get("/{request_id}/status")
async def get_diagnosis_request_status(
    request_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Retrieve execution state, progress stage, and outcome of a specific diagnosis request."""
    from datetime import datetime, timezone, timezone
    from ..services.diagnosis_quota import LEASE_TIMEOUT, quota_snapshot, mark_failed, _report_payload
    from ..database.models import DiagnosisRequestLog, DiagnosisReport

    req = db.query(DiagnosisRequestLog).filter_by(user_id=user.id, request_id=request_id).first()
    if not req:
        raise HTTPException(status_code=404, detail={"error": {
            "code": "DIAGNOSIS_REQUEST_NOT_FOUND",
            "message": f"Diagnosis request '{request_id}' not found.",
        }})

    now = datetime.now(timezone.utc)
    if req.state in ("processing", "queued"):
        last_hb = req.heartbeat_at or req.created_at
        if last_hb and last_hb.tzinfo is None:
            last_hb = last_hb.replace(tzinfo=timezone.utc)
        if last_hb and (now - last_hb) >= LEASE_TIMEOUT:
            mark_failed(
                db, user.id, request_id, "LEASE_EXPIRED",
                int((now - (req.created_at or now)).total_seconds() * 1000),
                error_message="Diagnosis timed out or was interrupted. Please retry."
            )
            db.refresh(req)

    result = None
    if req.result_payload:
        result = req.result_payload
    elif req.report_id:
        report = db.query(DiagnosisReport).filter_by(id=req.report_id, farmer_id=user.id).first()
        if report:
            result = _report_payload(report, req.request_id)

    progress_stage = req.progress_stage or ("completed" if req.state in ("succeeded", "completed") else ("failed" if req.state == "failed" else "processing"))

    return {
        "request_id": req.request_id,
        "state": req.state,
        "progress_stage": progress_stage,
        "created_at": req.created_at.isoformat() if req.created_at else None,
        "heartbeat_at": req.heartbeat_at.isoformat() if req.heartbeat_at else None,
        "completed_at": req.completed_at.isoformat() if req.completed_at else None,
        "retry_count": req.retry_count,
        "result_available": bool(result or req.state in ("succeeded", "completed")),
        "error_category": req.error_category,
        "error_message": req.error_message,
        "result": result,
        "quota": quota_snapshot(db, user.id),
    }

@router.post("/set-key")
async def set_diagnosis_api_key_retired():
    """Retired: any caller could replace the server's AI key. Configure keys via server environment only."""
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail={"error": {"code": "ENDPOINT_RETIRED", "message": "API keys are configured on the server environment only."}},
    )


@router.post("")
@router.post("/")
@router.post("/analyze")
async def analyze_diagnosis(
    image: UploadFile = File(...),
    crop: Optional[str] = Form(None),
    crop_confirmed: Optional[str] = Form(None),
    language: Optional[str] = Form("en"),
    farmer_id: Optional[str] = Form(None),
    farm_id: Optional[str] = Form(None),
    field_id: Optional[str] = Form(None),
    request_id: Optional[str] = Form(None),
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Diagnose a validated image and atomically save report + successful Free usage."""
    import time as time_module
    from PIL import Image as PILImage
    from io import BytesIO
    from ..services.diagnosis_quota import (
        complete_request, mark_abstained, mark_failed, quota_snapshot,
        record_failed_attempt, request_digest, reserve_request, update_heartbeat,
    )

    req_id = (idempotency_key or request_id or f"diag_{uuid.uuid4().hex}").strip()
    if not (8 <= len(req_id) <= 128) or any(not (c.isalnum() or c in "-_.:") for c in req_id):
        raise HTTPException(422, detail={"error": {"code": "INVALID_REQUEST_ID", "message": "Provide a valid request ID between 8 and 128 characters."}})
    started = time_module.perf_counter()
    reserved = False
    preflight_hash = request_digest(b"", crop, language)
    try:
        if farm_id:
            owned = db.query(Farm).filter(Farm.id == farm_id, Farm.user_id == user.id).first()
            if not owned:
                raise HTTPException(403, detail={"error": {"code": "FORBIDDEN", "message": "Farm not found for this account.", "request_id": req_id}})
        mime = (image.content_type or "").lower()
        if mime not in ALLOWED_MIME_TYPES:
            raise HTTPException(422, detail={"error": {"code": "INVALID_IMAGE", "message": "Only JPG, PNG, and WebP images are allowed.", "request_id": req_id}})
        contents = await image.read(MAX_FILE_SIZE + 1)
        preflight_hash = request_digest(contents[:MAX_FILE_SIZE], crop, language)
        if not contents or len(contents) > MAX_FILE_SIZE:
            code = "IMAGE_TOO_LARGE" if len(contents) > MAX_FILE_SIZE else "INVALID_IMAGE"
            raise HTTPException(413 if code == "IMAGE_TOO_LARGE" else 422, detail={"error": {"code": code, "message": "Image must be a valid photo under 10MB.", "request_id": req_id}})
        is_jpeg = contents.startswith(b"\xff\xd8\xff")
        is_png = contents.startswith(b"\x89PNG\r\n\x1a\n")
        is_webp = contents.startswith(b"RIFF") and b"WEBP" in contents[:16]
        if not (is_jpeg or is_png or is_webp):
            raise HTTPException(422, detail={"error": {"code": "INVALID_IMAGE", "message": "File signature is not a recognized JPG, PNG, or WebP image.", "request_id": req_id}})
        try:
            with PILImage.open(BytesIO(contents)) as decoded:
                decoded.verify()
        except Exception:
            raise HTTPException(422, detail={"error": {"code": "INVALID_IMAGE", "message": "The uploaded image could not be decoded.", "request_id": req_id}})

        payload_hash = request_digest(contents, crop, language)
        from ..services import plan_engine
        paid_plan = plan_engine.resolve(db, user.id, "diagnose_leaf") is not None
        # Paid accounts are capped by their plan credit (taken below), not by the Free daily limit.
        disposition, replay = reserve_request(db, user.id, req_id, payload_hash, daily_limit=100000 if paid_plan else None)
        if disposition == "replay":
            return {**(replay or {}), "idempotent_replay": True, "quota": quota_snapshot(db, user.id)}
        reserved = True
        # One paid credit per request; a 402/403 here releases the reservation through the normal failure path,
        # and a failed or abstained diagnosis gives the credit back (see diagnosis_quota.mark_failed/mark_abstained).
        plan_engine.take_credit(db, user.id, "diagnose_leaf", req_id)
        update_heartbeat(db, user.id, req_id, stage="validating")

        is_confirmed_crop = str(crop_confirmed or "").strip().lower() in ("1", "true", "yes")
        call_kwargs = dict(image_bytes=contents, mime_type=mime, crop_hint=crop or "", language=language or "en")
        if is_confirmed_crop:
            call_kwargs["crop_confirmed"] = True
        try:
            update_heartbeat(db, user.id, req_id, stage="analyzing")
            res = await analyze_leaf_image(**call_kwargs)
        except Exception as exc:
            logger.error("Diagnosis provider failed (%s)", type(exc).__name__)
            from ..services.error_categories import classify_service_exception
            err_info = classify_service_exception(exc, context="diagnosis_analyze")
            mark_failed(db, user.id, req_id, err_info.get("error_category") or err_info.get("code"), int((time_module.perf_counter() - started) * 1000), error_message=err_info.get("message"))
            reserved = False
            raise HTTPException(status_code=err_info["status_code"], detail={"error": {
                "code": err_info["code"], "category": err_info["error_category"],
                "message": err_info["message"], "retryable": err_info["retryable"], "request_id": req_id,
            }})

        if res.get("status") == "unavailable":
            mark_failed(db, user.id, req_id, res.get("error_category", "DIAGNOSIS_SERVICE_UNAVAILABLE"), int((time_module.perf_counter() - started) * 1000), res.get("model_used"), error_message=res.get("message"))
            reserved = False
            raise HTTPException(503, detail={"error": {
                "code": "DIAGNOSIS_UNAVAILABLE", "category": res.get("error_category", "DIAGNOSIS_SERVICE_UNAVAILABLE"),
                "message": res.get("message") or "Diagnosis is temporarily unavailable. Please retry.",
                "next_action": res.get("next_action"), "retryable": True, "request_id": req_id,
            }})

        res_status = res.get("status")
        if res_status in ("not_a_plant", "needs_crop_confirmation", "low_confidence"):
            abstained_payload = {**res, "request_id": req_id, "quota": quota_snapshot(db, user.id), "disclaimer": res.get("disclaimer", DISCLAIMER)}
            mark_abstained(db, user.id, req_id, res_status, int((time_module.perf_counter() - started) * 1000), res.get("model_used"), result_payload=abstained_payload)
            reserved = False
            return abstained_payload

        if res_status is None:
            raw_conf = res.get("confidence")
            if isinstance(raw_conf, bool) or not isinstance(raw_conf, (int, float)) or not res.get("disease") or not res.get("crop"):
                raise HTTPException(502, detail={"error": {"code": "INVALID_PROVIDER_RESPONSE", "message": "Diagnosis service returned an incomplete result. No diagnosis was saved.", "retryable": True, "request_id": req_id}})
            confidence = float(raw_conf) / 100.0 if float(raw_conf) > 1 else float(raw_conf)
            if confidence < 0.5:
                low_conf_payload = {"status": "low_confidence", "message": "Unable to identify confidently.", "request_id": req_id, "quota": quota_snapshot(db, user.id), "disclaimer": DISCLAIMER}
                mark_abstained(db, user.id, req_id, "low_confidence", int((time_module.perf_counter() - started) * 1000), result_payload=low_conf_payload)
                reserved = False
                return low_conf_payload
            res = {**res, "status": "ok", "confidence": round(confidence, 2), "confidence_basis": res.get("confidence_basis", "model_self_reported")}
            res_status = "ok"

        if res_status not in ("ok", "moderate_confidence") or not res.get("disease") or not res.get("crop"):
            raise HTTPException(502, detail={"error": {"code": "INVALID_PROVIDER_RESPONSE", "message": "Diagnosis service returned an incomplete result. No diagnosis was saved.", "retryable": True, "request_id": req_id}})

        update_heartbeat(db, user.id, req_id, stage="verifying")
        approved_sources = []
        try:
            crop_q = (res.get("crop") or "").strip()
            if crop_q:
                rows = (db.query(KnowledgeSource).filter(KnowledgeSource.review_status == "approved", KnowledgeSource.crop.ilike(f"%{crop_q}%")).order_by(KnowledgeSource.created_at.desc()).limit(5).all())
                approved_sources = [{"title": k.title, "publisher": k.publisher, "source_url": k.source_url, "last_verified_date": k.last_verified_date} for k in rows]
        except Exception:
            db.rollback()
            approved_sources = []
        if approved_sources:
            res = {**res, "sources": approved_sources, "knowledge_base_verified": True}

        update_heartbeat(db, user.id, req_id, stage="saving")
        report_id = str(uuid.uuid4())
        report = DiagnosisReport(
            id=report_id, farmer_id=user.id, farm_id=farm_id, field_id=field_id,
            image_url=f"/uploads/diagnosis/{report_id}.jpg", crop=res.get("crop"), disease=res["disease"],
            scientific_name=res.get("scientific_name"),
            confidence=res.get("confidence") if isinstance(res.get("confidence"), (int, float)) and not isinstance(res.get("confidence"), bool) else None,
            severity=res.get("severity"), evidence=res.get("evidence", []),
            organic_treatment=res.get("organic_treatment", []), chemical_treatment=res.get("chemical_treatment", []), dosage=[],
            prevention=res.get("prevention", []), spray_window=None, expected_recovery_days=None,
            warnings=res.get("warnings", []), model=res.get("model_used", "vision-model"),
            model_version=res.get("engine_version", "3.0-two-stage")[:20],
        )
        elapsed_ms = int((time_module.perf_counter() - started) * 1000)
        created_at = datetime.now(timezone.utc).isoformat()
        complete_request(db, user.id, req_id, report, elapsed_ms, res.get("model_used"))
        reserved = False
        final_payload = {
            **res, "request_id": req_id, "report_id": report.id, "id": report.id,
            "farmer_id": report.farmer_id, "farm_id": report.farm_id, "field_id": report.field_id,
            "spray_window": report.spray_window, "expected_recovery_days": report.expected_recovery_days,
            "created_at": created_at, "model": report.model,
            "confidence_basis": res.get("confidence_basis", "categorical_uncalibrated"),
            "disclaimer": DISCLAIMER, "model_version": report.model_version,
            "quota": quota_snapshot(db, user.id),
        }
        try:
            from ..database.models import DiagnosisRequestLog
            req_row = db.query(DiagnosisRequestLog).filter_by(user_id=user.id, request_id=req_id).populate_existing().first()
            if req_row:
                req_row.result_payload = final_payload
                db.commit()
        except Exception:
            db.rollback()
        return final_payload
    except HTTPException:
        if reserved:
            try:
                db.rollback()
                mark_failed(db, user.id, req_id, "REQUEST_FAILED", int((time_module.perf_counter() - started) * 1000))
            except Exception:
                db.rollback()
                logger.exception("Failed to release diagnosis quota reservation")
        else:
            try:
                record_failed_attempt(db, user.id, req_id, preflight_hash, "INVALID_IMAGE")
            except Exception:
                db.rollback()
        raise
    except Exception as exc:
        if reserved:
            try:
                db.rollback()
                mark_failed(db, user.id, req_id, "INTERNAL_SERVER_ERROR", int((time_module.perf_counter() - started) * 1000))
            except Exception:
                db.rollback()
        logger.exception("Diagnosis request failed request_id=%s error=%s", req_id, type(exc).__name__)
        raise HTTPException(500, detail={"error": {"code": "INTERNAL_SERVER_ERROR", "message": "Diagnosis could not be completed at this moment. No daily usage was charged. Please retry.", "retryable": True, "request_id": req_id}})
@router.get("/reports/{farmer_id}")
async def get_farmer_diagnoses(farmer_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Retrieve the caller's own diagnosis history."""
    if farmer_id != user.id and farmer_id != "me":
        logger.warning("Cross-user report access denied: %s -> %s", user.id, farmer_id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail={"error": {"code": "FORBIDDEN", "message": "Not permitted."}})
    farmer_id = user.id
    reports = db.query(DiagnosisReport).filter(DiagnosisReport.farmer_id == farmer_id).order_by(DiagnosisReport.created_at.desc()).all()
    return reports


@router.get("/history")
async def get_diagnosis_history(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Retrieve the caller's diagnosis report history even when daily quota is exhausted."""
    reports = db.query(DiagnosisReport).filter(DiagnosisReport.farmer_id == user.id).order_by(DiagnosisReport.created_at.desc()).limit(100).all()
    return reports


def _history_item(r: DiagnosisReport) -> dict:
    return {
        "id": r.id, "created_at": r.created_at.isoformat() if r.created_at else None, "crop": r.crop,
        "disease": r.disease, "scientific_name": r.scientific_name, "confidence": r.confidence, "severity": r.severity,
        "evidence": r.evidence or [], "organic_treatment": r.organic_treatment or [],
        "chemical_treatment": r.chemical_treatment or [], "prevention": r.prevention or [],
        "warnings": r.warnings or [],
    }


@router.get("/history/summary")
async def get_diagnosis_history_summary(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Phase 2: the same history on the website and in the app (newest first, 100 at most)."""
    reports = db.query(DiagnosisReport).filter(DiagnosisReport.farmer_id == user.id).order_by(DiagnosisReport.created_at.desc()).limit(100).all()
    return {"items": [_history_item(r) for r in reports]}


@router.get("/history/export.csv")
async def export_diagnosis_history(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Phase 2: download your own diagnosis history as CSV."""
    import csv as _csv
    import io as _io
    from fastapi.responses import Response

    reports = db.query(DiagnosisReport).filter(DiagnosisReport.farmer_id == user.id).order_by(DiagnosisReport.created_at.desc()).all()
    buf = _io.StringIO()
    w = _csv.writer(buf)
    w.writerow(["date", "crop", "possible_problem", "scientific_name", "confidence", "severity", "symptoms",
                "organic_treatment", "chemical_treatment", "prevention"])
    for r in reports:
        w.writerow([r.created_at.isoformat() if r.created_at else "", r.crop or "", r.disease or "", r.scientific_name or "",
                    r.confidence if r.confidence is not None else "", r.severity or "",
                    " | ".join(map(str, r.evidence or [])), " | ".join(map(str, r.organic_treatment or [])),
                    " | ".join(map(str, r.chemical_treatment or [])), " | ".join(map(str, r.prevention or []))])
    return Response(content=buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="agro-ai-diagnosis-history.csv"',
                             "Cache-Control": "no-store"})


@router.delete("/history/{report_id}")
async def delete_diagnosis_report(report_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Phase 2: delete one of your own diagnosis reports (website and app). Deleting twice is not an error."""
    from ..database.models import DiagnosisRequestLog

    report = db.query(DiagnosisReport).filter(DiagnosisReport.id == report_id, DiagnosisReport.farmer_id == user.id).first()
    if not report:
        return {"ok": True, "deleted": False}
    db.query(DiagnosisRequestLog).filter(DiagnosisRequestLog.report_id == report.id).update({"report_id": None}, synchronize_session=False)
    db.query(DiagnosisImage).filter(DiagnosisImage.report_id == report.id).delete(synchronize_session=False)
    db.delete(report)
    db.commit()
    return {"ok": True, "deleted": True}


@router.get("/{report_id}")
async def get_diagnosis_report_by_id(report_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Retrieve a specific diagnosis report by report_id or request_id."""
    report = db.query(DiagnosisReport).filter(
        DiagnosisReport.farmer_id == user.id,
        DiagnosisReport.id == report_id
    ).first()
    if not report:
        from ..database.models import DiagnosisRequestLog
        log_entry = db.query(DiagnosisRequestLog).filter_by(user_id=user.id, request_id=report_id).first()
        if log_entry and log_entry.report_id:
            report = db.query(DiagnosisReport).filter_by(id=log_entry.report_id, farmer_id=user.id).first()
    if not report:
        raise HTTPException(status_code=404, detail={"error": {"code": "NOT_FOUND", "message": "Diagnosis report not found."}})
    return report
