"""Chemical (inorganic) options in leaf diagnosis: active ingredients only, no doses, no banned pesticides."""
from app.services import diagnosis_engine as de

SHARP = {"issues": [], "width": 800, "height": 800}


def _raw(category="fungal", chemical=None):
    return {
        "plant_identification": {"is_plant": True, "crop": "Tomato", "identification_confidence": "high",
                                 "visible_features": ["compound serrated leaves"]},
        "diagnosis": {"problem_name": "Early Blight", "scientific_name": "Alternaria solani", "category": category,
                      "symptoms_observed": ["concentric brown rings on older leaves"], "confidence": "high",
                      "severity": "moderate"},
        "organic_and_cultural_measures": ["Remove and destroy infected lower leaves"],
        "prevention": ["Avoid overhead irrigation"],
        "chemical_options": chemical if chemical is not None else [
            {"active_ingredient": "Mancozeb", "type": "fungicide", "use_note": "protective spray at first symptoms"},
            {"active_ingredient": "Azoxystrobin", "type": "fungicide", "use_note": "systemic option if spreading"},
        ],
    }


def test_chemical_options_returned_with_label_guidance():
    res = de.finalize_diagnosis(_raw(), "Tomato", SHARP, "test-model", "en")
    assert res["status"] in ("ok", "moderate_confidence")
    assert res["chemical_treatment"][0].startswith("Mancozeb (fungicide)")
    assert len(res["chemical_treatment"]) == 2
    assert "label" in res["chemical_guidance"] and "KVK" in res["chemical_guidance"]
    assert res["organic_treatment"] == ["Remove and destroy infected lower leaves"]
    assert res["dosage"] == []


def test_banned_and_dosed_chemicals_are_withheld():
    res = de.finalize_diagnosis(_raw(chemical=[
        {"active_ingredient": "Monocrotophos", "type": "insecticide"},
        {"active_ingredient": "Endosulfan 35% EC", "type": "insecticide"},
        {"active_ingredient": "Copper oxychloride", "type": "fungicide", "use_note": "mix 3 g per litre"},
        {"active_ingredient": "Chlorothalonil", "type": "fungicide"},
    ]), "Tomato", SHARP, "test-model", "en")
    assert res["chemical_treatment"] == ["Chlorothalonil (fungicide)"]
    assert res["withheld_quantity_items"] >= 3


def test_no_chemicals_for_abiotic_or_healthy():
    for category in ("water_stress", "healthy", "natural_senescence"):
        res = de.finalize_diagnosis(_raw(category=category), "Tomato", SHARP, "test-model", "en")
        assert res.get("chemical_treatment", []) == []


def test_kannada_guidance_when_chemicals_present():
    res = de.finalize_diagnosis(_raw(), "Tomato", SHARP, "test-model", "kn")
    assert res["chemical_guidance"] == de.CHEMICAL_OPTIONS_GUIDANCE["kn"]


def test_cloud_timeouts_are_realistic():
    assert de.VISION_TIMEOUT_SECONDS >= 15
    assert de.CLOUD_VISION_MAX_BUDGET_SECONDS >= de.VISION_TIMEOUT_SECONDS
    assert "gemini-2.0-flash" not in de.GEMINI_VISION_MODELS


def _jpeg():
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (640, 480), (70, 140, 60)).save(b, "JPEG")
    return b.getvalue()


def test_busy_cloud_without_crop_does_not_guess(monkeypatch):
    """No crop selected + cloud busy: the 5-crop classifier's crop guess is ignored; farmer is asked for the crop."""
    import asyncio
    import random
    from PIL import Image
    import io

    async def cloud_busy(*a, **k):
        return None, None

    cotton_guess = {"plant_identification": {"is_plant": True, "crop": "Cotton", "identification_confidence": "high"},
                    "diagnosis": {"problem_name": "Cotton Aphid", "category": "pest", "confidence": "high"}}
    import app.services.local_specialist_vision as lsv
    monkeypatch.setattr(de, "_call_providers", cloud_busy)
    monkeypatch.delenv("AGRO_ENABLE_HEURISTIC_VISION", raising=False)
    monkeypatch.setattr(lsv, "is_local_specialist_enabled", lambda: True)
    monkeypatch.setattr(lsv, "get_local_specialist_metadata", lambda: {"supported_crops": ["Cotton", "Rice"]})
    monkeypatch.setattr(lsv, "predict_with_local_specialist", lambda *a, **k: (cotton_guess, "local-onnx"))

    rnd = random.Random(1)
    im = Image.new("RGB", (640, 480))
    im.putdata([(60 + rnd.randint(-30, 30), 140 + rnd.randint(-40, 40), 50 + rnd.randint(-20, 20)) for _ in range(640 * 480)])
    b = io.BytesIO(); im.save(b, "JPEG")
    res = asyncio.run(de.analyze_leaf_image_v3(b.getvalue(), "image/jpeg", crop_hint="", language="en"))
    assert res["status"] in ("needs_crop_confirmation", "low_confidence")
    assert res.get("disease") in (None, "")
    assert "Cotton" not in str(res.get("plant_identification", {}).get("crop"))


def test_busy_cloud_and_no_offline_answer_asks_to_retry(monkeypatch):
    import asyncio

    async def cloud_busy(*a, **k):
        return None, None

    import app.services.local_specialist_vision as lsv
    monkeypatch.setattr(de, "_call_providers", cloud_busy)
    monkeypatch.setattr(lsv, "is_local_specialist_enabled", lambda: False)
    monkeypatch.setattr(de, "analyze_with_general_agronomic_vision", lambda *a, **k: (
        {"plant_identification": {"is_plant": True, "crop": "Tomato"}, "diagnosis": {"problem_name": "Early Blight"}}, "heuristic"))
    monkeypatch.delenv("AGRO_ENABLE_HEURISTIC_VISION", raising=False)
    res = asyncio.run(de.analyze_leaf_image_v3(_jpeg(), "image/jpeg", crop_hint="Potato", language="en"))
    assert res["status"] == "unavailable"
    assert "Retry" in res["next_action"]


def test_gemini_models_are_current():
    assert all(m not in de.GEMINI_VISION_MODELS for m in ("gemini-2.0-flash", "gemini-2.5-flash", "gemini-1.5-flash"))
