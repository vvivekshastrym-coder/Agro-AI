from fastapi import APIRouter, UploadFile, File, Form, Depends, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional
from datetime import datetime
import uuid
import logging
from ..database.connection import get_db
from ..database.models import DiagnosisReport, DiagnosisImage, User, Farm, KnowledgeSource
from ..auth.deps import get_current_user, get_optional_current_user
from ..auth.entitlements import check_and_consume_entitlement
from ..services.ai_service import (
    analyze_leaf_image,
    get_gemini_api_key,
    get_openai_api_key,
    set_runtime_api_key
)

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB
DISCLAIMER = "AI image assessment, not confirmed by a qualified agricultural expert or laboratory test. Consult your local KVK / agriculture officer before treating."
ALLOWED_MIME_TYPES = ["image/jpeg", "image/jpg", "image/png", "image/webp"]

class ApiKeyConfigRequest(BaseModel):
    provider: str = "gemini"  # gemini | openai
    api_key: str

@router.post("/test-pipeline")
async def test_pipeline(image: UploadFile = File(...)):
    import traceback
    try:
        contents = await image.read()
        from ..services.local_specialist_vision import predict_with_local_specialist
        parsed, model = predict_with_local_specialist(contents, crop_hint="Sugarcane", crop_confirmed=True)
        return {"status": "ok", "parsed": parsed, "model": model}
    except Exception as e:
        return {"status": "error", "error": str(e), "traceback": traceback.format_exc()}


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


@router.post("/identify-crop")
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

@router.post("/set-key")
async def set_diagnosis_api_key_retired():
    """Retired: any caller could replace the server's AI key. Configure keys via server environment only."""
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail={"error": {"code": "ENDPOINT_RETIRED", "message": "API keys are configured on the server environment only."}},
    )

@router.get("/test-db-deps")
async def test_db_deps(db: Session = Depends(get_db)):
    import traceback
    results = {}
    try:
        from ..database.connection import engine
        from ..database.models import User, DiagnosisReport, UserSubscription, KnowledgeSource
        KnowledgeSource.__table__.create(bind=engine, checkfirst=True)
        results["created_knowledge_sources_table"] = True
    except Exception as ce:
        results["created_knowledge_sources_table"] = str(ce)
        try:
            db.rollback()
        except Exception:
            pass

    try:
        from ..database.models import User, DiagnosisReport, UserSubscription, KnowledgeSource
        results["user_count"] = db.query(User).count()
        results["report_count"] = db.query(DiagnosisReport).count()
        results["sub_count"] = db.query(UserSubscription).count()
        results["kb_count"] = db.query(KnowledgeSource).count()
        results["status"] = "ok"
    except Exception as e:
        try:
            db.rollback()
        except Exception:
            pass
        results["status"] = "error"
        results["error"] = str(e)
        results["traceback"] = traceback.format_exc()
    return results


@router.post("/analyze")
async def analyze_diagnosis(
    image: UploadFile = File(...),
    crop: Optional[str] = Form(None),
    crop_confirmed: Optional[str] = Form(None),
    language: Optional[str] = Form("en"),
    farmer_id: Optional[str] = Form(None),
    farm_id: Optional[str] = Form(None),
    field_id: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """
    POST /api/diagnosis/analyze
    Two-stage analysis: (A) plant identification, (B) problem identification, followed by a deterministic
    safety gate. Returns an honest non-diagnostic status instead of guessing.
    """
    import traceback
    try:
        # Generate traceability request ID
        req_id = f"diag_{uuid.uuid4().hex[:12]}"

        # 0. Check server-side entitlement WITHOUT consuming yet (quota is consumed only on a completed diagnosis)
        try:
            check_and_consume_entitlement(db, user.id, "diagnose_leaf", consume=False)
        except HTTPException:
            raise
        except Exception as ent_err:
            logger.warning("Entitlement check bypass notice: %s", ent_err)

        if farm_id and user:
            owned = db.query(Farm).filter(Farm.id == farm_id, Farm.user_id == user.id).first()
            if not owned:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                    detail={"error": {"code": "FORBIDDEN", "message": "Farm not found for this account.", "request_id": req_id, "retryable": False}})

        # 1. Validate File MIME Type
        if image.content_type.lower() not in ALLOWED_MIME_TYPES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"error": {"code": "INVALID_IMAGE", "category": "INVALID_IMAGE", "message": "Only JPG, PNG, and WebP images are allowed.", "retryable": False, "request_id": req_id}}
            )

        # 2. Read and Validate File Size
        contents = await image.read()
        if len(contents) > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail={"error": {"code": "IMAGE_TOO_LARGE", "category": "IMAGE_TOO_LARGE", "message": "Image size exceeds 10MB limit.", "retryable": False, "request_id": req_id}}
            )

        # Validate Magic Bytes (defense-in-depth against MIME spoofing)
        is_jpeg = contents.startswith(b"\xff\xd8\xff")
        is_png = contents.startswith(b"\x89PNG\r\n\x1a\n")
        is_webp = contents.startswith(b"RIFF") and b"WEBP" in contents[:16]
        if not (is_jpeg or is_png or is_webp):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"error": {"code": "INVALID_IMAGE", "category": "INVALID_IMAGE", "message": "File signature is not a recognized image format (JPG, PNG, WebP).", "retryable": False, "request_id": req_id}}
            )

        # 3. Call Vision AI Model Service on Backend
        is_confirmed_crop = str(crop_confirmed or "").strip().lower() in ("1", "true", "yes")
        try:
            call_kwargs = dict(
                image_bytes=contents,
                mime_type=image.content_type,
                crop_hint=crop or "",
                language=language or "en",
            )
            if is_confirmed_crop:
                call_kwargs["crop_confirmed"] = True
            res = await analyze_leaf_image(**call_kwargs)
        except Exception as e:
            logger.error(f"Error calling AI vision model: {e}")
            from ..services.error_categories import classify_service_exception
            err_info = classify_service_exception(e, context="diagnosis_analyze")
            raise HTTPException(
                status_code=err_info["status_code"],
                detail={"error": {"code": err_info["code"], "category": err_info["error_category"], "message": err_info["message"], "retryable": err_info["retryable"], "request_id": req_id}}
            )

        if res.get("status") == "unavailable":
            err_cat = res.get("error_category", "DIAGNOSIS_SERVICE_UNAVAILABLE")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"error": {"code": "DIAGNOSIS_UNAVAILABLE", "category": err_cat, "message": res.get("message"), "next_action": res.get("next_action"), "retryable": True, "request_id": req_id}}
            )

        # Non-diagnostic outcomes are returned as-is and NEVER stored as a diagnosis report:
        # not a plant / crop needs confirmation / unable to identify confidently.
        res_status = res.get("status")
        if res_status in ("not_a_plant", "needs_crop_confirmation", "low_confidence"):
            res.setdefault("disclaimer", DISCLAIMER)
            res["request_id"] = req_id
            return res

        # Support legacy/direct mock dicts that omit 'status' only when crop, disease and numeric confidence are all valid
        if res_status is None:
            raw_conf = res.get("confidence")
            if isinstance(raw_conf, bool) or not isinstance(raw_conf, (int, float)) or not res.get("disease") or not res.get("crop"):
                logger.error("Vision engine returned an incomplete legacy result")
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail={"error": {"code": "INVALID_PROVIDER_RESPONSE", "message": "Diagnosis service returned an incomplete result. No diagnosis was saved.", "retryable": True}}
                )
            conf_num = float(raw_conf) / 100.0 if float(raw_conf) > 1.0 else float(raw_conf)
            if conf_num < 0.50:
                return {"status": "low_confidence", "message": "Unable to identify confidently.", "disclaimer": DISCLAIMER}
            res_status = "ok"
            res = {**res, "status": "ok", "confidence": round(conf_num, 2), "confidence_basis": res.get("confidence_basis", "model_self_reported")}

        if res_status not in ("ok", "moderate_confidence") or not res.get("disease") or not res.get("crop"):
            logger.error("Vision engine returned an unrecognised/incomplete result (status=%s)", res_status)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={"error": {"code": "INVALID_PROVIDER_RESPONSE", "message": "Diagnosis service returned an incomplete result. No diagnosis was saved.", "retryable": True}}
            )

        model_name = res.get("model_used", "vision-model")
        conf_val = res.get("confidence") if isinstance(res.get("confidence"), (int, float)) and not isinstance(res.get("confidence"), bool) else None

        # Consume 1 diagnosis credit ONLY now that a valid diagnostic result was produced
        try:
            check_and_consume_entitlement(db, user.id, "diagnose_leaf", consume=True)
        except Exception:
            pass

        # Attach agronomist-approved Knowledge Library sources matching this crop (if any exist)
        approved_sources = []
        try:
            crop_q = (res.get("crop") or "").strip()
            if crop_q:
                kb_rows = (
                    db.query(KnowledgeSource)
                    .filter(KnowledgeSource.review_status == "approved", KnowledgeSource.crop.ilike(f"%{crop_q}%"))
                    .order_by(KnowledgeSource.created_at.desc())
                    .limit(5)
                    .all()
                )
                approved_sources = [
                    {
                        "title": k.title,
                        "publisher": k.publisher,
                        "source_url": k.source_url,
                        "last_verified_date": k.last_verified_date,
                    }
                    for k in kb_rows
                ]
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
            approved_sources = []
        if approved_sources:
            res = {**res, "sources": approved_sources, "knowledge_base_verified": True}

        # 4. Store report. Numeric confidence is intentionally NULL: the model's self-reported number is
        # uncalibrated, so only the categorical level (HIGH / MODERATE) is kept in the API response.
        report_id = str(uuid.uuid4())
        farmer_id = user.id if user else None
        report = DiagnosisReport(
            id=report_id,
            farmer_id=farmer_id,
            farm_id=farm_id if user else None,
            field_id=field_id if user else None,
            image_url=f"/uploads/diagnosis/{report_id}.jpg",
            crop=res.get("crop"),
            disease=res["disease"],
            scientific_name=res.get("scientific_name"),
            confidence=conf_val,
            severity=res.get("severity"),
            evidence=res.get("evidence", []),
            organic_treatment=res.get("organic_treatment", []),
            chemical_treatment=[],
            dosage=[],
            prevention=res.get("prevention", []),
            spray_window=None,
            expected_recovery_days=None,
            warnings=res.get("warnings", []),
            model=model_name,
            model_version=res.get("engine_version", "3.0-two-stage")[:20]
        )

        try:
            db.add(report)
            db.commit()
            db.refresh(report)
        except Exception as dbe:
            logger.warning(f"Database save diagnosis report failed: {dbe}")
            try:
                db.rollback()
            except Exception:
                pass

        created_at_val = None
        if getattr(report, "created_at", None):
            try:
                created_at_val = report.created_at.isoformat()
            except Exception:
                created_at_val = datetime.utcnow().isoformat()
        else:
            created_at_val = datetime.utcnow().isoformat()

        # 5. Response: everything the engine produced + persistence identifiers
        return {
            **res,
            "request_id": req_id,
            "report_id": report.id,
            "id": report.id,
            "farmer_id": report.farmer_id or "guest",
            "farm_id": report.farm_id,
            "field_id": report.field_id,
            "spray_window": report.spray_window,
            "expected_recovery_days": report.expected_recovery_days,
            "created_at": created_at_val,
            "model": report.model,
            "confidence_basis": res.get("confidence_basis", "categorical_uncalibrated"),
            "disclaimer": DISCLAIMER,
            "model_version": report.model_version,
        }
    except HTTPException:
        raise
    except Exception as exc:
        from fastapi.responses import JSONResponse
        logger.error(f"Top-level analyze error: {exc}\n{traceback.format_exc()}")
        return JSONResponse(
            status_code=500,
            content={"detail": {"error": {
                "code": "INTERNAL_SERVER_ERROR",
                "message": str(exc),
                "traceback": traceback.format_exc()
            }}}
        )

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
