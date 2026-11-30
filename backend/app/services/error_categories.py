"""Structured Agricultural AI Error Categories, Logging & Safe Farmer Messaging.

Standardizes failure responses for Leaf Diagnosis and AgroGPT so that internal failures
are securely logged and returned as structured error categories rather than a generic
'temporarily unavailable' string.
"""
import logging
from typing import Any, Dict, Optional
from fastapi import HTTPException, status

logger = logging.getLogger(__name__)

# Standardized Error Categories specified in Agricultural AI Architecture
ERROR_CATEGORIES = {
    "MODEL_PROVIDER_UNAVAILABLE": {
        "status_code": status.HTTP_503_SERVICE_UNAVAILABLE,
        "message": "AI model providers are currently unreachable. Please retry in a few moments.",
        "message_kn": "AI ಮಾದರಿ ಸೇವೆಗಳು ಸದ್ಯಕ್ಕೆ ಸಂಪರ್ಕದಲ್ಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಕೆಲವು ಕ್ಷಣಗಳ ನಂತರ ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.",
        "message_hi": "एआई मॉडल सेवा वर्तमान में उपलब्ध नहीं है। कृपया कुछ क्षण बाद पुनः प्रयास करें।",
        "retryable": True,
    },
    "MODEL_AUTHENTICATION_ERROR": {
        "status_code": status.HTTP_502_BAD_GATEWAY,
        "message": "AI model authentication could not be completed. The operations team has been alerted.",
        "message_kn": "AI ಸೇವಾ ದೃಢೀಕರಣ ಪೂರ್ಣಗೊಂಡಿಲ್ಲ. ತಾಂತ್ರಿಕ ತಂಡಕ್ಕೆ ಮಾಹಿತಿ ರವಾನಿಸಲಾಗಿದೆ.",
        "message_hi": "एआई सेवा प्रमाणीकरण विफल रहा। तकनीकी टीम को सूचित कर दिया गया है।",
        "retryable": False,
    },
    "MODEL_RATE_LIMITED": {
        "status_code": status.HTTP_429_TOO_MANY_REQUESTS,
        "message": "High request volume on AI diagnostic engines. Please wait a moment before sending another query.",
        "message_kn": "ಹೆಚ್ಚಿನ ಸಂಖ್ಯೆಯ ವಿನಂತಿಗಳು ಬರುತ್ತಿವೆ. ದಯವಿಟ್ಟು ಸ್ವಲ್ಪ ಸಮಯ ಕಾದು ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.",
        "message_hi": "सर्वर पर अधिक अनुरोध हैं। कृपया कुछ देर प्रतीक्षा करके पुनः प्रयास करें।",
        "retryable": True,
    },
    "MODEL_TIMEOUT": {
        "status_code": status.HTTP_504_GATEWAY_TIMEOUT,
        "message": "The AI analysis timed out. Please retry with a clear, single-leaf photo.",
        "message_kn": "AI ವಿಶ್ಲೇಷಣೆ ಸಮಯ ಮೀರಿದೆ. ದಯವಿಟ್ಟು ಸ್ಪಷ್ಟವಾದ ಎಲೆಯ ಫೋಟೋದೊಂದಿಗೆ ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.",
        "message_hi": "विश्लेषण समय समाप्त हो गया। कृपया एक स्पष्ट पत्ती के फोटो के साथ पुनः प्रयास करें।",
        "retryable": True,
    },
    "IMAGE_PROCESSING_FAILED": {
        "status_code": status.HTTP_422_UNPROCESSABLE_ENTITY,
        "message": "Uploaded photo could not be decoded. Ensure it is a valid JPG, PNG, or WebP image under 10MB.",
        "message_kn": "ಅಪ್‌ಲೋಡ್ ಮಾಡಿದ ಫೋಟೋ ಓದಲಾಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಮಾನ್ಯವಾದ JPG, PNG ಅಥವಾ WebP ಫೋಟೋ ಬಳಸಿ.",
        "message_hi": "अपलोड किया गया फोटो अमान्य है। कृपया वैध JPG, PNG या WebP प्रारूप का उपयोग करें।",
        "retryable": True,
    },
    "DATASET_RETRIEVAL_FAILED": {
        "status_code": status.HTTP_503_SERVICE_UNAVAILABLE,
        "message": "Could not retrieve visual reference records from the crop disease dataset.",
        "message_kn": "ಬೆಳೆ ರೋಗ ಉಲ್ಲೇಖ ಚಿತ್ರಗಳ ಡೇಟಾಸೆಟ್ ದಾಖಲೆಗಳನ್ನು ಪಡೆಯಲು ಸಾಧ್ಯವಾಗಲಿಲ್ಲ.",
        "message_hi": "फसल रोग संदर्भ डेटासेट से रिकॉर्ड प्राप्त नहीं किए जा सके।",
        "retryable": True,
    },
    "KNOWLEDGE_BASE_UNAVAILABLE": {
        "status_code": status.HTTP_503_SERVICE_UNAVAILABLE,
        "message": "Agricultural knowledge base (ICAR/KVK records) is temporarily offline.",
        "message_kn": "ಕೃಷಿ ಜ್ಞಾನ ಭಂಡಾರ (ICAR/KVK ದಾಖಲೆಗಳು) ಸದ್ಯಕ್ಕೆ ಆಫ್‌ಲೈನ್‌ನಲ್ಲಿದೆ.",
        "message_hi": "कृषि ज्ञान भंडार (ICAR/KVK रिकॉर्ड) वर्तमान में उपलब्ध नहीं है।",
        "retryable": True,
    },
    "DATABASE_UNAVAILABLE": {
        "status_code": status.HTTP_503_SERVICE_UNAVAILABLE,
        "message": "Database connectivity issue encountered. No farmer records were modified.",
        "message_kn": "ಡೇಟಾಬೇಸ್ ಸಂಪರ್ಕ ದೋಷ ಎದುರಾಗಿದೆ. ಯಾವುದೇ ದಾಖಲೆ ಬದಲಾಗಿಲ್ಲ.",
        "message_hi": "डेटाबेस कनेक्टिविटी समस्या। कोई रिकॉर्ड संशोधित नहीं किया गया।",
        "retryable": True,
    },
    "INVALID_REQUEST": {
        "status_code": status.HTTP_400_BAD_REQUEST,
        "message": "Invalid request parameters provided.",
        "message_kn": "ಅಮಾನ್ಯವಾದ ವಿನಂತಿ ನಿಯತಾಂಕಗಳನ್ನು ನೀಡಲಾಗಿದೆ.",
        "message_hi": "अमान्य अनुरोध पैरामीटर दिए गए हैं।",
        "retryable": False,
    },
    "INTERNAL_SERVER_ERROR": {
        "status_code": status.HTTP_500_INTERNAL_SERVER_ERROR,
        "message": "An unexpected server error occurred while processing agricultural data.",
        "message_kn": "ಕೃಷಿ ಡೇಟಾ ಪ್ರಕ್ರಿಯೆಗೊಳಿಸುವಾಗ ಅನಿರೀಕ್ಷಿತ ದೋಷ ಸಂಭವಿಸಿದೆ.",
        "message_hi": "डेटा संसाधित करते समय एक अप्रत्याशित त्रुटಿ उत्पन्न हुई।",
        "retryable": True,
    },
    "IMAGE_UPLOAD_FAILED": {
        "status_code": status.HTTP_400_BAD_REQUEST,
        "message": "Image upload could not be completed. Please reselect the photo and retry.",
        "message_kn": "ಚಿತ್ರ ಅಪ್‌ಲೋಡ್ ಪೂರ್ಣಗೊಳ್ಳಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಫೋಟೋವನ್ನು ಮತ್ತೆ ಆಯ್ಕೆಮಾಡಿ ಪ್ರಯತ್ನಿಸಿ.",
        "message_hi": "छवि अपलोड पूरा नहीं हो सका। कृपया फ़ोटो को पुनः चुनें और प्रयास करें।",
        "retryable": True,
    },
    "INVALID_IMAGE": {
        "status_code": status.HTTP_422_UNPROCESSABLE_ENTITY,
        "message": "Unsupported or unreadable image file. Please upload a clear JPG, PNG, or WebP photo.",
        "message_kn": "ಅಮಾನ್ಯ ಅಥವಾ ಓದಲಾಗದ ಚಿತ್ರ ಕಡತ. ದಯವಿಟ್ಟು ಸ್ಪಷ್ಟವಾದ JPG, PNG ಅಥವಾ WebP ಫೋಟೋ ಅಪ್‌ಲೋಡ್ ಮಾಡಿ.",
        "message_hi": "अमान्य या अपठनीय छवि फ़ाइल। कृपया एक स्पष्ट JPG, PNG या WebP फ़ोटो अपलोड करें।",
        "retryable": False,
    },
    "IMAGE_TOO_LARGE": {
        "status_code": status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        "message": "Photo size exceeds the 10MB limit. Please choose a smaller or compressed photo.",
        "message_kn": "ಫೋಟೋ ಗಾತ್ರವು 10MB ಮಿತಿಯನ್ನು ಮೀರಿದೆ. ದಯವಿಟ್ಟು ಸಣ್ಣ ಅಥವಾ ಸಂಕುಚಿತ ಫೋಟೋ ಆಯ್ಕೆಮಾಡಿ.",
        "message_hi": "फ़ोटो का आकार 10MB की सीमा से अधिक है। कृपया एक छोटा फ़ोटो चुनें।",
        "retryable": False,
    },
    "AUTHENTICATION_REQUIRED": {
        "status_code": status.HTTP_401_UNAUTHORIZED,
        "message": "Authentication is required to perform leaf diagnosis. Please sign in to continue.",
        "message_kn": "ಎಲೆ ರೋಗನಿರ್ಣಯಕ್ಕಾಗಿ ದೃಢೀಕರಣ ಅಗತ್ಯವಿದೆ. ದಯವಿಟ್ಟು ಮುಂದುವರಿಯಲು ಸೈನ್ ಇನ್ ಮಾಡಿ.",
        "message_hi": "पत्ती रोग निदान के लिए प्रमाणीकरण आवश्यक है। कृपया जारी रखने के लिए साइन इन करें।",
        "retryable": False,
    },
    "DIAGNOSIS_SERVICE_UNAVAILABLE": {
        "status_code": status.HTTP_503_SERVICE_UNAVAILABLE,
        "message": "The plant diagnosis service is temporarily unavailable. No diagnosis was generated.",
        "message_kn": "ಸಸ್ಯ ರೋಗನಿರ್ಣಯ ಸೇವೆ ಸದ್ಯಕ್ಕೆ ಲಭ್ಯವಿಲ್ಲ. ಯಾವುದೇ ರೋಗನಿರ್ಣಯ ರಚಿಸಲಾಗಿಲ್ಲ.",
        "message_hi": "पादप निदान सेवा अस्थायी रूप से अनुपलब्ध है। कोई निदान उत्पन्न नहीं हुआ।",
        "retryable": True,
    },
    "VISION_PROVIDER_ERROR": {
        "status_code": status.HTTP_502_BAD_GATEWAY,
        "message": "The vision AI model provider encountered an upstream error. Please retry shortly.",
        "message_kn": "ದೃಷ್ಟಿ AI ಮಾದರಿ ಪೂರೈಕೆದಾರರು ದೋಷ ಎದುರಿಸಿದ್ದಾರೆ. ದಯವಿಟ್ಟು ಸ್ವಲ್ಪ ಸಮಯದ ನಂತರ ಪ್ರಯತ್ನಿಸಿ.",
        "message_hi": "विज़न एआई मॉडल प्रदाता ने एक त्रुटि का सामना किया। कृपया थोड़ी देर बाद पुनः प्रयास करें।",
        "retryable": True,
    },
    "MODEL_NOT_READY": {
        "status_code": status.HTTP_503_SERVICE_UNAVAILABLE,
        "message": "The specialized crop disease model is initializing. Please retry in a few moments.",
        "message_kn": "ವಿಶೇಷ ಬೆಳೆ ರೋಗ ಮಾದರಿ ಆರಂಭಗೊಳ್ಳುತ್ತಿದೆ. ದಯವಿಟ್ಟು ಕೆಲವು ಕ್ಷಣಗಳ ನಂತರ ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.",
        "message_hi": "विशेष फसल रोग मॉडल प्रारंभ हो रहा है। कृपया कुछ क्षणों में पुनः प्रयास करें।",
        "retryable": True,
    },
    "REQUEST_TIMEOUT": {
        "status_code": status.HTTP_504_GATEWAY_TIMEOUT,
        "message": "The diagnosis request timed out. Please retry with a clear, single-leaf photo.",
        "message_kn": "ರೋಗನಿರ್ಣಯದ ವಿನಂತಿಯ ಸಮಯ ಮೀರಿದೆ. ದಯವಿಟ್ಟು ಸ್ಪಷ್ಟವಾದ ಎಲೆಯ ಫೋಟೋದೊಂದಿಗೆ ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.",
        "message_hi": "निदान अनुरोध का समय समाप्त हो गया। कृपया एक स्पष्ट पत्ती के फोटो के साथ पुनः प्रयास करें।",
        "retryable": True,
    },
}


def classify_service_exception(exc: Exception, context: str = "service") -> Dict[str, Any]:
    """Classifies an exception into one of the 10 agricultural error categories."""
    exc_type = type(exc).__name__
    exc_str = str(exc).lower()

    # Model timeout
    if "timeout" in exc_str or "timeouterror" in exc_type.lower() or "readtimeouterror" in exc_type.lower():
        cat = "MODEL_TIMEOUT"
    # Model rate limit
    elif "429" in exc_str or "rate limit" in exc_str or "quota" in exc_str or "resourceexhausted" in exc_str:
        cat = "MODEL_RATE_LIMITED"
    # Model authentication
    elif "401" in exc_str or "403" in exc_str or "unauthorized" in exc_str or "apikey" in exc_str or "invalid_api_key" in exc_str:
        cat = "MODEL_AUTHENTICATION_ERROR"
    # Image decoding / processing
    elif "unidentifiedimageerror" in exc_type.lower() or "unidentifiedimageerror" in exc_str or "pil" in exc_str or "magic bytes" in exc_str or "corrupt image" in exc_str:
        cat = "IMAGE_PROCESSING_FAILED"
    # Database
    elif "sqlalchemy" in exc_type.lower() or "operationalerror" in exc_type.lower() or "database" in exc_str:
        cat = "DATABASE_UNAVAILABLE"
    # Knowledge RAG
    elif "rag" in exc_str or "knowledge" in exc_str or "embedding" in exc_str:
        cat = "KNOWLEDGE_BASE_UNAVAILABLE"
    # Dataset
    elif "dataset" in exc_str or "manifest" in exc_str:
        cat = "DATASET_RETRIEVAL_FAILED"
    # Model provider unavailable
    elif "connecterror" in exc_type.lower() or "serviceunavailable" in exc_type.lower() or "connection refused" in exc_str:
        cat = "MODEL_PROVIDER_UNAVAILABLE"
    else:
        cat = "INTERNAL_SERVER_ERROR"

    spec = ERROR_CATEGORIES[cat]
    logger.error(f"[{context}] Categorized Error '{cat}' from {exc_type}: {exc}", exc_info=True)

    return {
        "error_category": cat,
        "status_code": spec["status_code"],
        "code": cat,
        "message": spec["message"],
        "message_kn": spec["message_kn"],
        "message_hi": spec["message_hi"],
        "retryable": spec["retryable"],
    }


def make_http_error(
    category: str,
    override_message: Optional[str] = None,
    language: str = "en",
    extra: Optional[Dict[str, Any]] = None,
) -> HTTPException:
    """Creates a consistent FastAPI HTTPException with standardized agricultural error details."""
    spec = ERROR_CATEGORIES.get(category, ERROR_CATEGORIES["INTERNAL_SERVER_ERROR"])
    msg = override_message or (
        spec["message_kn"] if language == "kn" else (spec["message_hi"] if language == "hi" else spec["message"])
    )

    detail = {
        "error": {
            "code": category,
            "category": category,
            "message": msg,
            "retryable": spec["retryable"],
            **(extra or {}),
        }
    }
    return HTTPException(status_code=spec["status_code"], detail=detail)
