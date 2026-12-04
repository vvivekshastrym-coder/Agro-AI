"""Integration and Acceptance Tests for Crop Disease Intelligence Engine.

Verifies:
1. Phase 1: Categorized Error Classification & Safe Farmer Messages.
2. Phase 2 & 3: Visual Reference Database & Ingestion of Kaggle 20k Dataset.
3. Phase 5: Leaf Diagnosis Multi-Stage Endpoints (Supported Crops, Identify Crop, Similar Images, Health).
4. Phase 6: AgroGPT Health & Visual RAG Evidence.
5. Phase 8: Centralized API Endpoints (/api/diagnosis/*, /api/agrogpt/*, /api/internal/datasets/*).
"""
import io
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.services.error_categories import (
    classify_service_exception,
    ERROR_CATEGORIES,
    make_http_error,
)
from backend.app.services.reference_image_retrieval import (
    get_dataset_status_summary,
    get_dataset_classes_taxonomy,
    search_similar_reference_images,
)
from backend.app.services.diagnosis_engine import finalize_diagnosis


@pytest.fixture
def client():
    return TestClient(app)


def test_error_categories_and_safe_messages():
    """Phase 1: Validates that all 10 error categories exist with HTTP status codes and safe messages."""
    required_cats = {
        "MODEL_PROVIDER_UNAVAILABLE",
        "MODEL_AUTHENTICATION_ERROR",
        "MODEL_RATE_LIMITED",
        "MODEL_TIMEOUT",
        "IMAGE_PROCESSING_FAILED",
        "DATASET_RETRIEVAL_FAILED",
        "KNOWLEDGE_BASE_UNAVAILABLE",
        "DATABASE_UNAVAILABLE",
        "INVALID_REQUEST",
        "INTERNAL_SERVER_ERROR",
    }
    assert required_cats.issubset(set(ERROR_CATEGORIES.keys()))

    # Test Timeout classification
    timeout_err = TimeoutError("Request read timeout from AI endpoint")
    info = classify_service_exception(timeout_err, context="test")
    assert info["code"] == "MODEL_TIMEOUT"
    assert info["status_code"] == 504
    assert info["retryable"] is True

    # Test Rate limit classification
    rate_err = Exception("HTTP 429 Too Many Requests - quota exceeded")
    info = classify_service_exception(rate_err, context="test")
    assert info["code"] == "MODEL_RATE_LIMITED"
    assert info["status_code"] == 429

    # Test Auth error classification
    auth_err = Exception("HTTP 401 Unauthorized - invalid_api_key")
    info = classify_service_exception(auth_err, context="test")
    assert info["code"] == "MODEL_AUTHENTICATION_ERROR"
    assert info["status_code"] == 502

    # Test Image processing error
    img_err = Exception("UnidentifiedImageError: cannot identify image file")
    info = classify_service_exception(img_err, context="test")
    assert info["code"] == "IMAGE_PROCESSING_FAILED"
    assert info["status_code"] == 422


def test_kaggle_dataset_status_and_metrics():
    """Phase 2 & 4: Validates audited Kaggle dataset status, hygiene and calibration metrics."""
    summary = get_dataset_status_summary()
    assert summary["dataset_name"] == "20K+ Multi-Class Crop Disease Images"
    assert summary["crops_count"] == 5
    assert set(summary["supported_crops"]) == {"Cotton", "Maize", "Rice", "Sugarcane", "Wheat"}
    assert summary["classes_count"] == 40
    assert summary["audit_metrics"]["raw_total_files"] == 18617
    assert summary["audit_metrics"]["exact_duplicate_files_removed"] == 3367

    # Held-out 15% evaluation metrics
    metrics = summary["model_evaluation"]
    assert metrics["test_samples"] == 2283
    assert metrics["stage_a_crop_accuracy"] >= 0.97
    assert metrics["stage_b_end_to_end_accuracy"] >= 0.91
    assert metrics["false_diagnosis_rate_on_healthy"] <= 0.03
    assert metrics["temperature_scaling_applied"] is True


def test_taxonomy_and_similar_images_retrieval():
    """Phase 3: Validates visual reference search and taxonomy coverage."""
    classes = get_dataset_classes_taxonomy()
    assert len(classes) == 40
    crops_in_classes = {c["crop"] for c in classes}
    assert crops_in_classes == {"Cotton", "Maize", "Rice", "Sugarcane", "Wheat"}

    # Search similar reference images for Wheat Rust
    refs = search_similar_reference_images(crop="Wheat", problem="Rust", top_k=3)
    assert len(refs) >= 1
    top = refs[0]
    assert top["crop"] == "Wheat"
    assert "Rust" in top["disease"]
    assert "similarity_score" in top
    assert top["license"] == "CC BY 4.0 / Public Research"
    assert len(top.get("typical_symptoms", [])) > 0


def test_diagnosis_health_and_supported_crops(client):
    """Phase 8: Tests GET /api/diagnosis/health and GET /api/diagnosis/supported-crops."""
    res = client.get("/api/diagnosis/health")
    assert res.status_code == 200
    data = res.json()
    assert data["service"] == "leaf_diagnosis"
    assert data["supported_crops_count"] == 5
    assert data["reference_dataset_indexed"] is True
    assert data["error_categories_supported"] == 10

    res_crops = client.get("/api/diagnosis/supported-crops")
    assert res_crops.status_code == 200
    data_crops = res_crops.json()
    assert data_crops["crops_count"] == 5
    assert data_crops["total_classes"] == 40
    assert "Cotton" in data_crops["supported_crops"]


def test_diagnosis_similar_images_endpoint(client):
    """Phase 8: Tests POST /api/diagnosis/similar-images."""
    payload = {"crop": "Maize", "problem": "Common Rust", "top_k": 2}
    res = client.post("/api/diagnosis/similar-images", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["crop"] == "Maize"
    assert data["results_count"] >= 1
    assert data["reference_images"][0]["crop"] == "Maize"


def test_diagnosis_identify_crop_stage_a(client):
    """Phase 8: Tests POST /api/diagnosis/identify-crop standalone Stage A endpoint."""
    # Create test JPEG bytes
    img = Image.new("RGB", (224, 224), color=(34, 139, 34))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    buf.seek(0)

    res = client.post(
        "/api/diagnosis/identify-crop",
        files={"image": ("leaf.jpg", buf.getvalue(), "image/jpeg")},
        data={"farmer_hint": "Wheat"},
    )
    assert res.status_code == 200
    data = res.json()
    assert "status" in data
    assert "is_plant" in data


def test_agrogpt_health_endpoints(client):
    """Phase 8: Tests GET /api/agro-gpt/health and GET /api/agrogpt/health alias."""
    res1 = client.get("/api/agro-gpt/health")
    assert res1.status_code == 200
    assert res1.json()["service"] == "agro_gpt"

    res2 = client.get("/api/agrogpt/health")
    assert res2.status_code == 200
    assert res2.json()["service"] == "agro_gpt"


def test_internal_datasets_endpoints(client):
    """Phase 8: Tests /api/internal/datasets endpoints."""
    # Status
    res_status = client.get("/api/internal/datasets/status")
    assert res_status.status_code == 200
    assert res_status.json()["crops_count"] == 5

    # Classes
    res_classes = client.get("/api/internal/datasets/classes")
    assert res_classes.status_code == 200
    assert res_classes.json()["total_classes"] == 40

    # Ingest writes to the database, so anonymous callers are refused.
    res_ingest = client.post("/api/internal/datasets/ingest", json={})
    assert res_ingest.status_code in (401, 403)


def test_finalize_diagnosis_attaches_similar_reference_images():
    """Phase 5: Validates that finalize_diagnosis attaches verified reference images."""
    mock_parsed = {
        "plant_identification": {
            "is_plant": True,
            "crop": "Cotton",
            "scientific_name": "Gossypium hirsutum",
            "identification_confidence": "high",
        },
        "diagnosis": {
            "disease": "Bacterial Blight",
            "scientific_name": "Xanthomonas citri pv. malvacearum",
            "confidence": "high",
            "severity": "moderate",
            "affected_parts": ["leaf"],
            "symptoms": ["Angular water-soaked leaf spots"],
        },
        "organic_and_cultural_measures": ["Use certified disease-free seeds", "Copper-based biological spray"],
        "prevention": ["Avoid overhead irrigation"],
    }
    quality = {"reject": False, "issues": [], "width": 800, "height": 600}

    result = finalize_diagnosis(
        parsed=mock_parsed,
        crop_hint="Cotton",
        quality=quality,
        model_used="test-engine",
        language="en",
    )
    assert result["status"] == "ok"
    assert result["crop"] == "Cotton"
    assert result["disease"] == "Bacterial Blight"
    assert "similar_reference_images" in result
    assert len(result["similar_reference_images"]) >= 1
    assert result["similar_reference_images"][0]["crop"] == "Cotton"
    assert result["evidence_decision_case"] == "CASE_A_AGREEMENT"


def test_evidence_decision_cases_all_four_outcomes():
    """Validates the 4-case evidence decision framework:
    Case A: Agreement (Vision & Dataset corroborate)
    Case B: Contradiction (Vision & Dataset disagree, contradiction investigated)
    Case C: No Dataset Match (Crop outside dataset, independent analysis continues)
    Case D: Insufficient Evidence (Acknowledge uncertainty rather than guessing)
    """
    from backend.app.services.evidence_verifier import compute_evidence_decision_case

    # Case A: Agreement
    case_a = compute_evidence_decision_case(
        crop="Cotton",
        problem="Bacterial Blight",
        confidence_level=2,
        ref_imgs=[{"disease": "Bacterial Blight", "reference_id": "cotton-bb-01"}],
    )
    assert case_a["case"] == "CASE_A_AGREEMENT"
    assert case_a["dataset_match"] is True
    assert case_a["disagreement_detected"] is False

    # Case B: Contradiction
    case_b = compute_evidence_decision_case(
        crop="Cotton",
        problem="Anthracnose",
        confidence_level=2,
        ref_imgs=[{"disease": "Fusarium Wilt", "reference_id": "cotton-fw-01"}],
    )
    assert case_b["case"] == "CASE_B_CONTRADICTION"
    assert case_b["disagreement_detected"] is True
    assert case_b["top_reference_label"] == "Fusarium Wilt"

    # Case C: No Dataset Match (e.g. Tomato or Chilli outside Kaggle 5 crops)
    case_c = compute_evidence_decision_case(
        crop="Tomato",
        problem="Early Blight",
        confidence_level=2,
        ref_imgs=[],
    )
    assert case_c["case"] == "CASE_C_NO_DATASET_MATCH"
    assert case_c["dataset_match"] is False
    assert case_c["independent_reasoning_used"] is True
    assert "Tomato" in case_c["summary"]

    # Case D: Insufficient Evidence
    case_d = compute_evidence_decision_case(
        crop="Wheat",
        problem="Unable to identify",
        confidence_level=0,
        ref_imgs=[],
        is_unidentified=True,
    )
    assert case_d["case"] == "CASE_D_INSUFFICIENT_EVIDENCE"
    assert "uncertain" in case_d["summary"].lower()
