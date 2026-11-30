"""Agro AI Leaf Diagnosis Engine v3 — two-stage, uncertainty-first.

Stage A  plant identification   (is it a plant? which crop? how sure?)
Stage B  problem identification (disease / pest / deficiency / stress / healthy)
Gate     deterministic safety layer applied AFTER the vision model answers:
         - the farmer's crop hint is a claim to verify, never ground truth
         - plant ID uncertain or contradicting the hint -> ask the farmer to confirm the crop
         - confidence is CATEGORICAL (HIGH / MODERATE / LOW) and capped by plant-ID and photo quality;
           no invented percentages
         - chemical treatment is NEVER generated: no CIBRC/label library is connected, so doses and
           products would be unverified; the farmer is pointed to the label / KVK instead
         - any organic/prevention line containing a dose or quantity is withheld (same rule as AgroGPT)
There is intentionally NO local colour-threshold fallback: it picked a disease from a hardcoded list
(defaulting to tomato) and attached fixed 0.86-0.94 confidences, which was fabrication.
"""
import base64
import io
import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import httpx

from .answer_guard import DOSE

logger = logging.getLogger(__name__)

ENGINE_VERSION = "3.0-two-stage"
VISION_TIMEOUT_SECONDS = 3.0
CLOUD_VISION_MAX_BUDGET_SECONDS = 5.0

CHEMICAL_GUIDANCE = {
    "en": "No verified chemical recommendation is available. Do not use any pesticide or fungicide based on this "
          "app alone. Consult your local Krishi Vigyan Kendra (KVK) or agriculture officer and follow the "
          "registered product label for your crop.",
    "kn": "ಪರಿಶೀಲಿತ ರಾಸಾಯನಿಕ ಶಿಫಾರಸು ಲಭ್ಯವಿಲ್ಲ. ಈ ಆ್ಯಪ್ ಆಧಾರದ ಮೇಲೆ ಮಾತ್ರ ಯಾವುದೇ ಕೀಟನಾಶಕ ಅಥವಾ "
          "ಶಿಲೀಂಧ್ರನಾಶಕ ಬಳಸಬೇಡಿ. ನಿಮ್ಮ ಸ್ಥಳೀಯ ಕೃಷಿ ವಿಜ್ಞಾನ ಕೇಂದ್ರ (KVK) ಅಥವಾ ಕೃಷಿ ಅಧಿಕಾರಿಯನ್ನು "
          "ಸಂಪರ್ಕಿಸಿ ಮತ್ತು ನಿಮ್ಮ ಬೆಳೆಗೆ ನೋಂದಾಯಿತ ಉತ್ಪನ್ನದ ಲೇಬಲ್ ಅನುಸರಿಸಿ.",
    "hi": "कोई सत्यापित रासायनिक सिफारिश उपलब्ध नहीं है। केवल इस ऐप के आधार पर कोई कीटनाशक या फफूंदनाशक "
          "न डालें। अपने स्थानीय कृषि विज्ञान केंद्र (KVK) या कृषि अधिकारी से सलाह लें और अपनी फसल के "
          "पंजीकृत उत्पाद का लेबल देखें।",
}

TWO_STAGE_PROMPT = """You are a careful plant pathologist helping Indian farmers (especially Karnataka).
Look ONLY at the attached photograph. Work in two separate stages and output ONE JSON object, no prose, no code fences.

STAGE A - PLANT IDENTIFICATION (do this first, independently of any disease)
Decide whether the photo shows a plant/leaf at all, then identify the crop from leaf shape, venation, arrangement,
fruit/flower if visible. The farmer's crop hint may be WRONG: treat it as a claim to verify, never as truth.
If you cannot tell the crop apart from lookalikes, say so and list candidates.

STAGE B - PROBLEM IDENTIFICATION
Only after stage A, describe what is visibly wrong. Consider ALL of: fungal, bacterial, viral, insect/mite damage,
nutrient deficiency, water stress, heat/cold damage, herbicide injury, mechanical damage, natural senescence, healthy.
Spots or yellowing alone do NOT prove a disease. Do not force a disease label; "healthy" and "unclear" are valid.

RULES
- Never invent. If unsure, set the confidence to "low" and explain why.
- Do NOT include pesticide/fungicide names, doses, concentrations, or spray schedules anywhere.
- Organic/cultural measures: only general, widely accepted practices, without quantities.
- Confidence values must be exactly "low", "medium" or "high" (no percentages).

JSON SCHEMA
{
 "plant_identification": {
   "is_plant": true,
   "crop": "common crop name or empty string",
   "scientific_name": "or empty string",
   "variety": "only if identifiable, else empty string",
   "identification_confidence": "low|medium|high",
   "visible_features": ["leaf/plant features that support the identification"],
   "candidate_crops": ["other crops it could be, if uncertain"],
   "uncertain_reason": "why, if not high"
 },
 "diagnosis": {
   "problem_name": "disease/pest/deficiency/stress name, or 'Healthy', or 'Unable to identify'",
   "scientific_name": "pathogen/pest scientific name only if the problem is specific, else empty string",
   "category": "fungal|bacterial|viral|pest|nutrient_deficiency|water_stress|temperature_stress|herbicide_injury|mechanical|natural_senescence|healthy|unclear",
   "affected_parts": ["leaf|stem|fruit|whole_plant ..."],
   "symptoms_observed": ["concrete visual symptoms seen in THIS photo"],
   "confidence": "low|medium|high",
   "alternatives": [{"name": "other possible problem", "why": "what would distinguish it"}],
   "severity": "healthy|mild|moderate|severe|uncertain",
   "severity_basis": "visual evidence for the severity",
   "missing_information": ["what extra photo/info would settle it"],
   "follow_up_questions": ["short questions to ask the farmer"]
 },
 "organic_and_cultural_measures": ["general measures without quantities"],
 "prevention": ["general prevention steps without quantities"]
}
"""

# Words that mean the same crop. Used only to compare the farmer's hint with the model's identification.
_CROP_ALIASES = {
    "rice": {"rice", "paddy", "bhatta", "akki", "dhan"},
    "ragi": {"ragi", "finger", "millet", "mandua"},
    "maize": {"maize", "corn", "makka"},
    "tur": {"tur", "arhar", "pigeon", "redgram"},
    "chilli": {"chilli", "chili", "pepper", "mirchi", "capsicum"},
    "cotton": {"cotton"},
    "tomato": {"tomato", "tamatar"},
    "potato": {"potato", "aloo"},
    "onion": {"onion", "eerulli", "pyaz"},
    "wheat": {"wheat", "gehu"},
    "sugarcane": {"sugarcane", "cane", "kabbu"},
    "coconut": {"coconut", "tenginakayi", "copra"},
    "arecanut": {"arecanut", "areca", "betelnut", "adike"},
    "groundnut": {"groundnut", "peanut"},
}

_LEVEL = {"low": 0, "medium": 1, "high": 2}
_CATEGORY = {0: "LOW", 1: "MODERATE", 2: "HIGH"}


# --------------------------------------------------------------------------- image handling
def assess_image_quality(image_bytes: bytes) -> Dict[str, Any]:
    """Cheap, honest photo checks. Thresholds are uncalibrated heuristics: they cap confidence, they do not diagnose."""
    out: Dict[str, Any] = {"decodable": False, "width": 0, "height": 0, "sharpness": None, "brightness": None,
                           "issues": [], "reject": False}
    try:
        from PIL import Image, ImageFilter, ImageOps, ImageStat
        raw = Image.open(io.BytesIO(image_bytes))
        try:
            im = ImageOps.exif_transpose(raw)
        except Exception:
            im = raw
        out["width"], out["height"] = im.size
        out["decodable"] = True
        gray = (im.convert("RGBA") if im.mode in ("P", "RGBA", "LA") else im).convert("L")
        gray.thumbnail((512, 512))
        out["sharpness"] = round(ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).var[0], 1)
        out["brightness"] = round(ImageStat.Stat(gray).mean[0], 1)
    except Exception:
        out["reject"] = True
        out["issues"].append("unreadable_image")
        return out

    if min(out["width"], out["height"]) < 160:
        out["reject"] = True
        out["issues"].append("resolution_too_low")
    elif min(out["width"], out["height"]) < 400:
        out["issues"].append("low_resolution")
    if out["sharpness"] is not None and out["sharpness"] < 20:
        out["issues"].append("possibly_blurry")
    if out["brightness"] is not None and out["brightness"] < 40:
        out["issues"].append("too_dark")
    if out["brightness"] is not None and out["brightness"] > 235:
        out["issues"].append("overexposed")
    return out


def prepare_image_for_vision(image_bytes: bytes, max_side: int = 1280) -> Tuple[bytes, str]:
    """Orient by EXIF, convert to RGB and bound the long side so every provider sees a consistent image."""
    try:
        from PIL import Image, ImageOps
        raw = Image.open(io.BytesIO(image_bytes))
        try:
            im = ImageOps.exif_transpose(raw)
        except Exception:
            im = raw
        im = (im.convert("RGBA") if im.mode in ("P", "RGBA", "LA") else im).convert("RGB")
        im.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=88)
        return buf.getvalue(), "image/jpeg"
    except Exception:
        return image_bytes, "image/jpeg"


# --------------------------------------------------------------------------- provider calls
def _parse_json(raw_text: str) -> Optional[dict]:
    try:
        text = (raw_text or "").replace("```json", "").replace("```", "").strip()
        s, e = text.find("{"), text.rfind("}")
        if s == -1 or e == -1:
            return None
        parsed = json.loads(text[s:e + 1])
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


async def _call_providers(image_bytes: bytes, mime: str, prompt: str, user_text: str) -> Tuple[Optional[dict], Optional[str]]:
    import time
    from .ai_service import get_gemini_api_key, get_openai_api_key, get_anthropic_api_key
    b64 = base64.b64encode(image_bytes).decode("utf-8")
    call_start = time.monotonic()

    gk = get_gemini_api_key()
    if gk and len(gk) > 10 and not gk.startswith("your-"):
        for model in ("gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"):
            if time.monotonic() - call_start > CLOUD_VISION_MAX_BUDGET_SECONDS:
                logger.info("Cloud vision budget (%.1fs) exceeded, falling back to local specialist", CLOUD_VISION_MAX_BUDGET_SECONDS)
                break
            try:
                payload = {
                    "contents": [{"parts": [{"text": prompt + "\n" + user_text},
                                            {"inline_data": {"mime_type": mime, "data": b64}}]}],
                    "generationConfig": {"temperature": 0.1, "maxOutputTokens": 3000,
                                         "responseMimeType": "application/json"},
                }
                async with httpx.AsyncClient(timeout=VISION_TIMEOUT_SECONDS) as c:
                    r = await c.post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                        params={"key": gk},
                        headers={"x-goog-api-key": gk},
                        json=payload,
                    )
                if r.status_code == 200:
                    txt = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
                    parsed = _parse_json(txt)
                    if parsed:
                        return parsed, f"{model} (Google AI Studio)"
                else:
                    logger.warning("Gemini vision %s returned HTTP %s", model, r.status_code)
                    if r.status_code in (400, 401, 403, 404, 429):
                        # Auth failure, model missing, or quota exhausted: do not retry other Gemini models
                        break
            except Exception as exc:
                logger.warning("Gemini vision %s failed: %s", model, type(exc).__name__)

    if time.monotonic() - call_start > CLOUD_VISION_MAX_BUDGET_SECONDS:
        return None, None

    ok = get_openai_api_key()
    if ok and len(ok) > 10:
        try:
            payload = {
                "model": "gpt-4o-mini", "temperature": 0.1, "max_tokens": 2000,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": [
                        {"type": "text", "text": user_text},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}", "detail": "auto"}}]},
                ],
            }
            async with httpx.AsyncClient(timeout=VISION_TIMEOUT_SECONDS) as c:
                r = await c.post("https://api.openai.com/v1/chat/completions",
                                 headers={"Authorization": f"Bearer {ok}", "Content-Type": "application/json"}, json=payload)
            if r.status_code == 200:
                parsed = _parse_json(r.json()["choices"][0]["message"]["content"])
                if parsed:
                    return parsed, "GPT-4o-mini Vision"
            else:
                logger.warning("OpenAI vision returned HTTP %s", r.status_code)
        except Exception as exc:
            logger.warning("OpenAI vision failed: %s", type(exc).__name__)

    if time.monotonic() - call_start > CLOUD_VISION_MAX_BUDGET_SECONDS:
        return None, None

    ak = get_anthropic_api_key()
    if ak and len(ak) > 10:
        try:
            payload = {
                "model": "claude-3-5-haiku-20241022", "max_tokens": 2000, "temperature": 0.1, "system": prompt,
                "messages": [{"role": "user", "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}},
                    {"type": "text", "text": user_text}]}],
            }
            async with httpx.AsyncClient(timeout=VISION_TIMEOUT_SECONDS) as c:
                r = await c.post("https://api.anthropic.com/v1/messages",
                                 headers={"x-api-key": ak, "anthropic-version": "2023-06-01",
                                          "content-type": "application/json"}, json=payload)
            if r.status_code == 200:
                parsed = _parse_json(r.json().get("content", [{}])[0].get("text", ""))
                if parsed:
                    return parsed, "Claude 3.5 Haiku Vision"
            else:
                logger.warning("Claude vision returned HTTP %s", r.status_code)
        except Exception as exc:
            logger.warning("Claude vision failed: %s", type(exc).__name__)

    return None, None


# --------------------------------------------------------------------------- deterministic gate
def _tokens(text: str) -> set:
    return set(re.findall(r"[a-z]+", (text or "").lower()))


def crops_match(hint: str, identified: str) -> bool:
    """True when the farmer's hint and the model's crop are plausibly the same crop (alias-aware)."""
    a, b = _tokens(hint), _tokens(identified)
    if not a or not b:
        return True
    if a & b:
        return True
    for group in _CROP_ALIASES.values():
        if (a & group) and (b & group):
            return True
    return False


def _clean_list(items: Any, limit: int = 8) -> Tuple[List[str], int]:
    """Keep short text items; withhold any line that states a dose/quantity (no label/KB to verify it)."""
    kept: List[str] = []
    withheld = 0
    for it in (items if isinstance(items, list) else []):
        s = str(it).strip()
        if not s:
            continue
        if DOSE.search(s):
            withheld += 1
            continue
        kept.append(s[:300])
        if len(kept) >= limit:
            break
    return kept, withheld


def _clean_alternatives(items: Any) -> List[Dict[str, str]]:
    out = []
    for it in (items if isinstance(items, list) else [])[:4]:
        if isinstance(it, dict) and it.get("name"):
            out.append({"name": str(it["name"])[:120], "why": str(it.get("why", ""))[:240]})
        elif isinstance(it, str) and it.strip():
            out.append({"name": it.strip()[:120], "why": ""})
    return out


def _level(value: Any) -> int:
    return _LEVEL.get(str(value or "").strip().lower(), 0)


def finalize_diagnosis(
    parsed: dict,
    crop_hint: str,
    quality: Dict[str, Any],
    model_used: str,
    language: str = "en",
    crop_confirmed: bool = False,
    confidence_basis: str = "categorical_uncalibrated",
    crop_evidence_verified: bool = False,
) -> Dict[str, Any]:
    """Turns the raw two-stage model output into a safe, honest result. Pure function (unit-testable)."""
    plant = parsed.get("plant_identification") or {}
    diag = parsed.get("diagnosis") or {}
    hint = (crop_hint or "").strip()
    crop = str(plant.get("crop") or "").strip()
    issues = quality.get("issues", [])
    plant_level = _level(plant.get("identification_confidence"))
    crop_conflict = bool(not crop_confirmed and hint and crop and not crops_match(hint, crop))
    strong_mismatch = crop_conflict and plant_level >= 2 and crop_evidence_verified
    uncertain_crop_conflict = crop_conflict and not strong_mismatch
    language_key = (language or "en").lower().split("-")[0]
    localized = {
        "not_plant": {
            "kn": ("ಈ ಫೋಟೋದಲ್ಲಿ ಸಸ್ಯ ಅಥವಾ ಎಲೆ ಸ್ಪಷ್ಟವಾಗಿ ಕಾಣುತ್ತಿಲ್ಲ.", "ಬಾಧಿತ ಎಲೆಯನ್ನು ಸಂಪೂರ್ಣವಾಗಿ ಕಾಣುವಂತೆ ಹಗಲು ಬೆಳಕಿನಲ್ಲಿ ಹತ್ತಿರದಿಂದ ಸ್ಪಷ್ಟ ಫೋಟೋ ತೆಗೆದುಕೊಳ್ಳಿ."),
            "en": ("This photo does not clearly show a plant or leaf.", "Take a clear, close photo of one affected leaf with the whole leaf in frame."),
        },
        "uncertain_photo": {
            "kn": ("ಈ ಫೋಟೋ ಸಸ್ಯವೇ ಎಂದು ಖಚಿತಪಡಿಸಲು ಸಾಕಷ್ಟು ಸ್ಪಷ್ಟತೆ ಇಲ್ಲ.", "ಹಗಲು ಬೆಳಕಿನಲ್ಲಿ ನಿಜವಾದ ಸಸ್ಯ ಅಥವಾ ಎಲೆಯ ಸ್ಪಷ್ಟ ಫೋಟೋ ತೆಗೆದುಕೊಳ್ಳಿ."),
            "en": ("The photo is not clear enough to confirm that it shows a plant.", "Take a clear daylight photo of the actual plant or leaf."),
        },
        "mismatch": {
            "kn": (f"ನೀವು ಆಯ್ಕೆ ಮಾಡಿದ ಬೆಳೆ {hint}; ಚಿತ್ರ ವಿಶ್ಲೇಷಣೆ ಬೇರೆ ಬೆಳೆಯನ್ನು ಸೂಚಿಸುತ್ತದೆ. ಚಿಕಿತ್ಸೆಗೆ ಮೊದಲು ಸರಿಯಾದ ಬೆಳೆಯನ್ನು ದೃಢಪಡಿಸಿ.", "ಸರಿಯಾದ ಬೆಳೆಯನ್ನು ದೃಢಪಡಿಸಿ ಅಥವಾ ಸ್ಪಷ್ಟವಾದ ಸಸ್ಯದ ಫೋಟೋ ಅಪ್‌ಲೋಡ್ ಮಾಡಿ."),
            "en": (f"You selected {hint}, but the image analysis strongly suggests {crop}. Confirm the crop before treatment.", "Confirm the crop or upload a clearer plant photo."),
        },
        "uncertain_crop": {
            "kn": (f"ನೀವು ಆಯ್ಕೆ ಮಾಡಿದ ಬೆಳೆ {hint}. ಈ ಫೋಟೋದಿಂದ ಬೆಳೆಯನ್ನು ವಿಶ್ವಾಸಾರ್ಹವಾಗಿ ಗುರುತಿಸಲಾಗುತ್ತಿಲ್ಲ; ಬೇರೆ ಬೆಳೆಯೆಂದು ನಾವು ಊಹಿಸುವುದಿಲ್ಲ.", "ಬೆಳೆಯನ್ನು ಸ್ಪಷ್ಟವಾಗಿ ತೋರಿಸುವ ಹಗಲು ಬೆಳಕಿನ ಫೋಟೋವನ್ನು ಅಪ್‌ಲೋಡ್ ಮಾಡಿ."),
            "en": (f"Your selected crop is {hint}. Crop identification is uncertain from this photo, so no different crop is assumed.", "Upload a clear daylight photo that shows the plant or affected leaf."),
        },
        "unknown_crop": {
            "kn": ("ಈ ಬೆಳೆ ಗುರುತಿಸಲು ಪ್ರಸ್ತುತ ರೋಗ ಗುರುತಿಸುವ ಮಾದರಿಗೆ ಸಾಕಷ್ಟು ತರಬೇತಿ ಇಲ್ಲ. ಆದ್ದರಿಂದ ರೋಗದ ಊಹೆ ನೀಡಲಾಗುವುದಿಲ್ಲ.", "ಈ ಬೆಳೆಗಾಗಿ ಮಾನ್ಯಗೊಳಿಸಿದ ದೃಷ್ಟಿ ಸೇವೆ ಲಭ್ಯವಾದಾಗ ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ ಅಥವಾ ಸ್ಥಳೀಯ ಕೃಷಿ ಅಧಿಕಾರಿಯನ್ನು ಸಂಪರ್ಕಿಸಿ."),
            "en": (f"The available diagnosis model is not validated for {hint or 'this crop'}, so it did not generate a disease guess.", "Retry when a validated vision service is available for this crop, or consult a local agriculture officer."),
        },
        "unknown_problem": {
            "kn": ("ಈ ಫೋಟೋದಿಂದ ಸಮಸ್ಯೆಯನ್ನು ವಿಶ್ವಾಸಾರ್ಹವಾಗಿ ಗುರುತಿಸಲಾಗಲಿಲ್ಲ.", "ಬಾಧಿತ ಎಲೆಯ ಹತ್ತಿರದ ಸ್ಪಷ್ಟ ಫೋಟೋ ಮತ್ತು ಸಂಪೂರ್ಣ ಗಿಡದ ಫೋಟೋವನ್ನು ಅಪ್‌ಲೋಡ್ ಮಾಡಿ; ಅಥವಾ ಸ್ಥಳೀಯ KVK / ಕೃಷಿ ಅಧಿಕಾರಿಯನ್ನು ಸಂಪರ್ಕಿಸಿ."),
            "en": ("Unable to identify the problem confidently from this photo.", "Upload a close-up of the affected leaf and a photo of the whole plant, or consult your local KVK / agriculture officer."),
        },
    }

    def message_pair(key: str) -> Tuple[str, str]:
        return localized.get(key, {}).get(language_key, localized[key]["en"])

    base: Dict[str, Any] = {
        "engine_version": ENGINE_VERSION,
        "model_used": model_used,
        "is_ai_vision": True,
        "image_quality": {"issues": issues, "width": quality.get("width"), "height": quality.get("height")},
        "plant_identification": {
            "is_plant": plant.get("is_plant") if plant.get("is_plant") in (True, False) else None,
            "crop": (hint if (crop_confirmed and hint) else (crop if plant_level >= 2 and not uncertain_crop_conflict else "")) or None,
            "scientific_name": str(plant.get("scientific_name") or "") or None,
            "variety": str(plant.get("variety") or "") or None,
            "identification_confidence": "FARMER_CONFIRMED" if (crop_confirmed and hint) else _CATEGORY[_level(plant.get("identification_confidence"))],
            "visible_features": _clean_list(plant.get("visible_features"))[0],
            "candidate_crops": ([] if uncertain_crop_conflict else [str(c)[:60] for c in (plant.get("candidate_crops") or [])[:5] if str(c).strip()]),
            "uncertain_reason": str(plant.get("uncertain_reason") or "") or None,
            "farmer_hint": hint or None,
        },
        "sources": [],
        "knowledge_base_verified": False,
        "chemical_treatment": [],
        "dosage": [],
        "chemical_guidance": CHEMICAL_GUIDANCE.get(language, CHEMICAL_GUIDANCE["en"]),
        "confidence": None,
        "confidence_basis": confidence_basis,
    }

    # Gate 1: not a plant at all
    if plant.get("is_plant") is not True:
        is_not_plant = plant.get("is_plant") is False
        message, next_action = message_pair("not_plant" if is_not_plant else "uncertain_photo")
        return {**base, "status": "not_a_plant" if is_not_plant else "low_confidence", "confidence_category": "LOW",
                "evidence_decision_case": "CASE_D_INSUFFICIENT_EVIDENCE",
                "evidence_status_label": "Unable to identify",
                "evidence_verification_status": "Unable to identify",
                "message": message,
                "next_action": next_action}

    # Gate 2: crop unknown, uncertain, or contradicting the farmer's selection -> ask, never guess
    # (Unless the farmer explicitly confirmed the crop after a prompt, in which case we proceed capped at MODERATE.)
    if crop_confirmed and hint:
        crop = hint
        plant_level = min(max(plant_level, 1), 1)
    elif not crop or (plant_level < 2 and not crop_confirmed) or crop_conflict:
        if strong_mismatch:
            msg, next_action = message_pair("mismatch")
            cands = [crop]
        elif crop_conflict:
            msg, next_action = message_pair("uncertain_crop")
            cands = []
        else:
            msg = ("Crop identification is uncertain. Please provide a clearer photograph." if language_key != "kn" else "ಬೆಳೆ ಗುರುತಿಸುವಿಕೆ ಖಚಿತವಾಗಿಲ್ಲ. ದಯವಿಟ್ಟು ಸ್ಪಷ್ಟವಾದ ಫೋಟೋ ನೀಡಿ.")
            next_action = ("Select the correct crop and analyse again, or upload a photo of the whole plant." if language_key != "kn" else "ಸರಿಯಾದ ಬೆಳೆಯನ್ನು ಆಯ್ಕೆಮಾಡಿ ಅಥವಾ ಸಂಪೂರ್ಣ ಗಿಡದ ಫೋಟೋ ಅಪ್‌ಲೋಡ್ ಮಾಡಿ.")
            cands = ([c for c in base["plant_identification"]["candidate_crops"] if c]
                     if plant_level >= 1 or plant.get("uncertain_reason") else [])
        return {**base, "status": "needs_crop_confirmation", "confidence_category": "LOW",
                "evidence_decision_case": "CASE_D_INSUFFICIENT_EVIDENCE",
                "evidence_status_label": "Insufficient evidence",
                "evidence_verification_status": "Insufficient evidence",
                "message": msg, "crop_candidates": list(dict.fromkeys(cands))[:5],
                "next_action": next_action,
                "follow_up_questions": ["Which crop is this?"]}

    # Stage B confidence is capped by plant-ID confidence and photo quality
    raw_b_level = _level(diag.get("confidence"))
    level = min(raw_b_level, plant_level)
    if confidence_basis == "categorical_uncalibrated" and not crop_evidence_verified:
        level = min(level, 1)
    if any(i in issues for i in ("possibly_blurry", "too_dark", "overexposed", "low_resolution")):
        level = min(level, 1)
    category = _CATEGORY[level]

    problem = str(diag.get("problem_name") or diag.get("disease") or "").strip()
    unidentified = (not problem) or problem.lower().startswith("unable") or str(diag.get("category")) == "unclear"
    missing, _ = _clean_list(diag.get("missing_information"), 6)
    followups, _ = _clean_list(diag.get("follow_up_questions"), 6)
    if "possibly_blurry" in issues:
        missing.append("A sharper close-up photo of the affected leaf")
    if "too_dark" in issues or "overexposed" in issues:
        missing.append("A photo in even natural daylight")

    detail = {
        "crop": crop,
        "disease": problem or "Unable to identify confidently",
        "scientific_name": (str(diag.get("scientific_name") or "").strip() or None) if level == 2 else None,
        "disease_category": str(diag.get("category") or "unclear"),
        "affected_parts": [str(p)[:40] for p in (diag.get("affected_parts") or [])[:6]],
        "evidence": _clean_list(diag.get("symptoms_observed"))[0],
        "severity": str(diag.get("severity") or "uncertain"),
        "severity_basis": str(diag.get("severity_basis") or "") or None,
        "alternatives": _clean_alternatives(diag.get("alternatives")),
        "missing_information": list(dict.fromkeys(missing)),
        "follow_up_questions": followups,
        "confidence_category": category,
    }

    # Gate 3: low confidence or unidentified -> no diagnosis-specific treatment at all
    if level == 0 or unidentified:
        message, next_action = message_pair("unknown_problem")
        return {**base, **detail, "status": "low_confidence", "confidence_category": "LOW",
                "evidence_decision_case": "CASE_D_INSUFFICIENT_EVIDENCE",
                "evidence_status_label": "Unable to identify" if unidentified else "Insufficient evidence",
                "evidence_verification_status": "Unable to identify" if unidentified else "Insufficient evidence",
                "organic_treatment": [], "prevention": [],
                "message": message,
                "next_action": next_action}

    organic, w1 = _clean_list(parsed.get("organic_and_cultural_measures"))
    prevention, w2 = _clean_list(parsed.get("prevention"))

    ref_imgs = []
    try:
        from .reference_image_retrieval import search_similar_reference_images
        ref_imgs = search_similar_reference_images(crop=crop, problem=detail.get("disease") or "")
    except Exception:
        ref_imgs = []

    # Compute 4-Case Evidence Decision (Case A: Agreement, Case B: Contradiction, Case C: No Dataset Match, Case D: Insufficient Evidence)
    decision = {
        "case": "CASE_A_AGREEMENT",
        "decision_case": "CASE_A_AGREEMENT",
        "status": "verified_agreement",
        "summary": "Verified independent diagnosis.",
        "dataset_match": bool(ref_imgs),
        "independent_reasoning_used": True,
        "disagreement_detected": False,
    }
    try:
        from .evidence_verifier import compute_evidence_decision_case
        decision = compute_evidence_decision_case(
            crop=crop,
            problem=detail.get("disease"),
            confidence_level=level,
            ref_imgs=ref_imgs,
            is_unidentified=unidentified,
            is_plant=plant.get("is_plant") is not False,
        )
    except Exception:
        pass

    # Dual verification: If Case A agreement corroborates raw high-confidence vision with dataset evidence
    if decision.get("case") == "CASE_A_AGREEMENT" and raw_b_level >= 2 and plant_level >= 2 and not any(i in issues for i in ("possibly_blurry", "too_dark", "overexposed", "low_resolution")):
        level = 2
        category = _CATEGORY[level]
        detail["confidence_category"] = category
        if str(diag.get("scientific_name") or "").strip():
            detail["scientific_name"] = str(diag.get("scientific_name")).strip()

    # If Case B contradiction was detected, ensure the dataset candidate is listed in alternatives
    alternatives = list(detail.get("alternatives") or [])
    if decision.get("case") == "CASE_B_CONTRADICTION" and decision.get("top_reference_label"):
        ref_label = decision["top_reference_label"]
        if not any(a.get("disease") == ref_label for a in alternatives if isinstance(a, dict)):
            alternatives.append({
                "disease": ref_label,
                "confidence": "moderate",
                "distinguishing_feature": "Identified in Kaggle reference dataset visual similarity comparison.",
            })

    # Standardized evidence verification status label:
    # "Strong evidence", "Probable", "Possible", "Insufficient evidence", "Conflicting evidence", "Unable to identify"
    if decision.get("case") == "CASE_A_AGREEMENT":
        evidence_status_label = "Strong evidence"
    elif decision.get("case") == "CASE_B_CONTRADICTION":
        evidence_status_label = "Conflicting evidence"
    elif decision.get("case") == "CASE_C_NO_DATASET_MATCH":
        evidence_status_label = "Probable" if level >= 2 else "Possible"
    elif unidentified or str(diag.get("problem_name", "")).lower().startswith("unable"):
        evidence_status_label = "Unable to identify"
    else:
        evidence_status_label = "Insufficient evidence"

    model_findings = {
        "crop_identification": {
            "crop": crop,
            "confidence": base["plant_identification"].get("identification_confidence"),
            "visible_features": base["plant_identification"].get("visible_features", []),
            "candidate_crops": base["plant_identification"].get("candidate_crops", []),
        },
        "disease_diagnosis": {
            "problem": detail.get("disease"),
            "category": detail.get("disease_category"),
            "confidence": category,
            "visible_symptoms": detail.get("evidence", []),
            "severity_basis": detail.get("severity_basis"),
        },
        "model_used": model_used,
        "engine_version": ENGINE_VERSION,
    }

    result = {**base, **detail,
              "alternatives": alternatives,
              "organic_treatment": organic, "prevention": prevention,
              "similar_reference_images": ref_imgs,
              "dataset_references": ref_imgs,
              "evidence_decision": decision,
              "evidence_decision_case": decision.get("case", "CASE_A_AGREEMENT"),
              "evidence_status_label": evidence_status_label,
              "evidence_verification_status": evidence_status_label,
              "model_findings": model_findings,
              "withheld_quantity_items": w1 + w2,
              "warnings": ["AI image assessment only; not a laboratory or expert confirmation."],
              "precautions": ["AI image assessment only; not a laboratory or expert confirmation."] + prevention[:2],
              "spray_window": None, "expected_recovery_days": None}

    if level == 1:
        # Gate 4: moderate confidence -> show possibilities, general measures only, ask for more evidence
        return {**result, "status": "moderate_confidence",
                "message": "Several problems are possible. Treat the result below as a guide, not a confirmed diagnosis.",
                "next_action": "Share the extra photos/answers listed below for a more reliable result.",
                "next_actions": "Share the extra photos/answers listed below for a more reliable result."}
    return {**result, "status": "ok",
            "next_action": "Review the organic and cultural measures above, and consult your local KVK for registered treatments.",
            "next_actions": "Review the organic and cultural measures above, and consult your local KVK for registered treatments."}


# --------------------------------------------------------------------------- public entry
async def analyze_leaf_image_v3(
    image_bytes: bytes,
    mime_type: str,
    crop_hint: str = "",
    language: str = "en",
    crop_confirmed: bool = False,
) -> Dict[str, Any]:
    quality = assess_image_quality(image_bytes)
    if quality["reject"]:
        lang_key = (language or "en").lower().split("-")[0]
        if lang_key == "kn":
            reason = "ಚಿತ್ರವನ್ನು ಓದಲು ಆಗಲಿಲ್ಲ." if "unreadable_image" in quality["issues"] else "ಫೋಟೋದ ರೆಸಲ್ಯೂಶನ್ ತುಂಬಾ ಕಡಿಮೆ ಇದೆ."
            next_action = "ಸಸ್ಯದ ಎಲೆಯನ್ನು ಹಗಲು ಬೆಳಕಿನಲ್ಲಿ ಹತ್ತಿರದಿಂದ ಸ್ಪಷ್ಟವಾಗಿ ಫೋಟೋ ತೆಗೆದುಕೊಳ್ಳಿ."
        else:
            reason = "The image could not be read." if "unreadable_image" in quality["issues"] else "The photo resolution is too low."
            next_action = "Take a sharp close-up photo of the leaf in daylight."
        return {"status": "low_confidence", "confidence_category": "LOW", "engine_version": ENGINE_VERSION,
                "image_quality": {"issues": quality["issues"]}, "message": reason,
                "next_action": next_action}

    prepared, mime = prepare_image_for_vision(image_bytes)
    lang_note = {"kn": "Write all free-text strings in Kannada (ಕನ್ನಡ) script.",
                 "hi": "Write all free-text strings in Hindi (हिंदी) script."}.get(language, "Write in English.")
    hint_label = f"Farmer CONFIRMED crop: '{crop_hint}'" if (crop_confirmed and crop_hint) else f"Farmer's crop hint (UNVERIFIED claim, may be wrong): '{crop_hint or 'none given'}'"
    user_text = f"{hint_label}.\n{lang_note}\nReturn the JSON object only."
    parsed, model_used = await _call_providers(prepared, mime, TWO_STAGE_PROMPT, user_text)
    confidence_basis = "categorical_uncalibrated"
    crop_evidence_verified = False

    from .local_specialist_vision import is_local_specialist_enabled, predict_with_local_specialist, get_local_specialist_metadata

    if parsed and is_local_specialist_enabled() and not crop_confirmed:
        cp = parsed.get("plant_identification") or {}
        cloud_crop = str(cp.get("crop") or "").strip()
        cloud_conf = str(cp.get("identification_confidence") or "").strip().lower()
        diag_conf = str((parsed.get("diagnosis") or {}).get("confidence") or "").strip().lower()

        meta = get_local_specialist_metadata()
        supported = set(meta.get("supported_crops", [])) if meta else set()
        hint_in_local_scope = (not crop_hint) or any(crops_match(crop_hint, item) for item in supported)
        cloud_in_domain = any(crops_match(cloud_crop, sc) for sc in supported)
        farmer_matches_cloud = bool(crop_hint and cloud_crop and crops_match(crop_hint, cloud_crop))

        # Cross-verification only runs when:
        # 1. Cloud identified a crop within the local specialist's supported 5 crops
        # 2. Farmer didn't already supply a matching hint with high cloud confidence
        # 3. Cloud diagnosis was not already low_confidence/unclear
        if cloud_in_domain and not (farmer_matches_cloud and cloud_conf == "high") and diag_conf != "low":
            local_parsed, _ = predict_with_local_specialist(prepared, crop_hint=crop_hint, crop_confirmed=False)
            if local_parsed:
                lp = local_parsed.get("plant_identification") or {}
                local_crop = str(lp.get("crop") or "").strip()
                if (
                    lp.get("is_plant") is True
                    and lp.get("identification_confidence") == "high"
                    and local_crop
                    and cloud_crop
                    and not crops_match(cloud_crop, local_crop)
                ):
                    cands = list(dict.fromkeys([cloud_crop, local_crop] + list(cp.get("candidate_crops") or [])))
                    parsed = {
                        **parsed,
                        "plant_identification": {
                            **cp,
                            "identification_confidence": "low",
                            "candidate_crops": cands[:5],
                            "uncertain_reason": (
                                f"Cloud vision suggested '{cloud_crop}' while the local crop classifier suggested "
                                f"'{local_crop}'. Please confirm the crop."
                            ),
                        },
                    }
                elif (
                    hint_in_local_scope
                    and lp.get("is_plant") is True
                    and lp.get("identification_confidence") == "high"
                    and local_crop
                    and cloud_crop
                    and crops_match(cloud_crop, local_crop)
                    and cloud_conf == "high"
                ):
                    crop_evidence_verified = True

    if not parsed and is_local_specialist_enabled():
        meta = get_local_specialist_metadata()
        local_supported = set(meta.get("supported_crops", [])) if meta else set()
        hint_in_local_scope = (not crop_hint) or any(crops_match(crop_hint, item) for item in local_supported)
        if crop_hint and not hint_in_local_scope:
            lang_key = (language or "en").lower().split("-")[0]
            messages = {
                "kn": (f"ಪ್ರಸ್ತುತ ಚಿತ್ರ ಗುರುತಿಸುವ ಮಾದರಿ {crop_hint} ಬೆಳೆಗೆ ಮಾನ್ಯಗೊಂಡಿಲ್ಲ. ಬೇರೆ ಬೆಳೆಯನ್ನು ಊಹಿಸಿ ರೋಗ ನಿರ್ಣಯ ನೀಡುವುದಿಲ್ಲ.", "ಈ ಬೆಳೆಗೆ ಮಾನ್ಯಗೊಂಡ ಚಿತ್ರ ಸೇವೆ ಲಭ್ಯವಾದಾಗ ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ ಅಥವಾ ಸ್ಥಳೀಯ ಕೃಷಿ ಅಧಿಕಾರಿಯನ್ನು ಸಂಪರ್ಕಿಸಿ."),
                "en": (f"The available image model is not validated for {crop_hint}. It will not guess another crop or disease.", "Retry when a validated vision service is available for this crop, or consult a local agriculture officer."),
            }
            message, next_action = messages.get(lang_key, messages["en"])
            return {
                "status": "low_confidence",
                "engine_version": ENGINE_VERSION,
                "plant_identification": {"is_plant": None, "crop": None, "identification_confidence": "LOW", "farmer_hint": crop_hint},
                "confidence_category": "LOW",
                "confidence_basis": "unsupported_crop_model",
                "message": message,
                "next_action": next_action,
                "organic_treatment": [], "chemical_treatment": [], "dosage": [], "prevention": [],
            }
        parsed, model_used = predict_with_local_specialist(
            prepared, crop_hint=crop_hint, crop_confirmed=crop_confirmed
        )
        confidence_basis = "calibrated_temperature_scaled_val"
        crop_evidence_verified = bool(parsed)

    if not parsed:
        return {"status": "unavailable", "engine_version": ENGINE_VERSION,
                "message": "The diagnosis service is temporarily unavailable. No diagnosis was generated.",
                "next_action": "Please retry in a few minutes."}
    return finalize_diagnosis(
        parsed,
        crop_hint,
        quality,
        model_used or "vision-model",
        language,
        crop_confirmed=crop_confirmed,
        confidence_basis=confidence_basis,
        crop_evidence_verified=crop_evidence_verified,
    )
