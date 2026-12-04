"""Internal Dataset Management, Ingestion & Taxonomy Endpoints (Phase 8)."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
import logging

from ..database.connection import get_db
from ..services.reference_image_retrieval import (
    get_dataset_status_summary,
    get_dataset_classes_taxonomy,
)
from ..services.dataset_ingestion import ensure_builtin_kaggle_dataset_registered

logger = logging.getLogger(__name__)
router = APIRouter()


class IngestRequest(BaseModel):
    dataset_handle: Optional[str] = "jawadali1045/20k-multi-class-crop-disease-images"
    force_reindex: Optional[bool] = False


@router.get("/status")
async def get_internal_dataset_status():
    """GET /api/internal/datasets/status

    Returns the audited dataset status, total images, classes, and model metrics.
    """
    summary = get_dataset_status_summary()
    return summary


@router.get("/classes")
async def get_internal_dataset_classes():
    """GET /api/internal/datasets/classes

    Returns the 40 canonical crop and disease classes with symptoms and sample counts.
    """
    classes = get_dataset_classes_taxonomy()
    return {
        "total_classes": len(classes),
        "crops": ["Cotton", "Maize", "Rice", "Sugarcane", "Wheat"],
        "classes": classes,
    }


def _require_dataset_admin():
    # Imported lazily: routers.admin imports a large dependency tree.
    from .admin import require_admin
    from ..database.models import AdminUserRole
    return require_admin(AdminUserRole.super_admin, AdminUserRole.admin)


@router.post("/ingest")
async def trigger_dataset_ingestion(
    req: IngestRequest,
    db: Session = Depends(get_db),
    _admin=Depends(_require_dataset_admin()),
):
    """POST /api/internal/datasets/ingest

    Ensures the audited Kaggle crop disease dataset is registered in DatasetRegistry
    and indexed for RAG and visual reference evidence.
    """
    try:
        registered = ensure_builtin_kaggle_dataset_registered(db)
        summary = get_dataset_status_summary()
        return {
            "status": "success",
            "message": "Dataset verified and registered successfully.",
            "dataset_id": registered.id if registered else "kaggle-20k-audited",
            "slug": registered.slug if registered else "kaggle-20k-multi-class-crop-disease-images",
            "approval_status": registered.approval_status if registered else "approved",
            "classes_retained": summary.get("classes_count", 40),
            "samples_audited": summary.get("audit_metrics", {}).get("raw_total_files", 18617),
        }
    except Exception as e:
        logger.error(f"Error ingesting dataset: {e}")
        from ..services.error_categories import classify_service_exception
        err_info = classify_service_exception(e, context="dataset_ingest")
        raise HTTPException(
            status_code=err_info["status_code"],
            detail={"error": {"code": err_info["code"], "message": err_info["message"]}}
        )
