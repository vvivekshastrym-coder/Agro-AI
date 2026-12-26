"""Logistics notification templates (English and Kannada; Hindi later).

KANNADA TEXT NEEDS NATIVE-SPEAKER REVIEW before launch (build plan, section H). Templates never contain PINs,
full phone numbers or exact home locations, because notifications can show on a locked screen.
"""
from __future__ import annotations

from typing import Dict, Tuple

LANGUAGES = ("en", "kn")
NATIVE_REVIEW_PENDING = {"kn": True}

# code -> language -> (title, body). Placeholders: {ref} {village} {drop} {amount} {reason}
TEMPLATES: Dict[str, Dict[str, Tuple[str, str]]] = {
    "booking_received": {
        "en": ("Booking {ref} received", "Your transport request from {village} to {drop} is saved. It is confirmed once the pre-booking fee of Rs {amount} is paid."),
        "kn": ("ಬುಕಿಂಗ್ {ref} ಸ್ವೀಕರಿಸಲಾಗಿದೆ", "{village} ಇಂದ {drop} ಗೆ ನಿಮ್ಮ ಸಾರಿಗೆ ವಿನಂತಿ ಉಳಿಸಲಾಗಿದೆ. ರೂ {amount} ಮುಂಗಡ ಬುಕಿಂಗ್ ಶುಲ್ಕ ಪಾವತಿಸಿದ ನಂತರ ಖಚಿತವಾಗುತ್ತದೆ."),
    },
    "booking_confirmed": {
        "en": ("Booking {ref} confirmed", "We are finding a driver for your trip from {village} to {drop}."),
        "kn": ("ಬುಕಿಂಗ್ {ref} ಖಚಿತವಾಗಿದೆ", "{village} ಇಂದ {drop} ಗೆ ನಿಮ್ಮ ಪ್ರಯಾಣಕ್ಕೆ ಚಾಲಕರನ್ನು ಹುಡುಕುತ್ತಿದ್ದೇವೆ."),
    },
    "driver_assigned": {
        "en": ("Driver assigned for {ref}", "A verified driver has accepted your trip. Keep your pickup PIN ready and share it only with the driver at your field."),
        "kn": ("{ref} ಗೆ ಚಾಲಕರು ನಿಗದಿಯಾಗಿದ್ದಾರೆ", "ಪರಿಶೀಲಿಸಿದ ಚಾಲಕರು ನಿಮ್ಮ ಪ್ರಯಾಣವನ್ನು ಒಪ್ಪಿಕೊಂಡಿದ್ದಾರೆ. ಪಿಕಪ್ ಪಿನ್ ಸಿದ್ಧವಾಗಿಡಿ ಮತ್ತು ಹೊಲದಲ್ಲಿ ಚಾಲಕರಿಗೆ ಮಾತ್ರ ತಿಳಿಸಿ."),
    },
    "driver_arrived": {
        "en": ("Driver has arrived ({ref})", "Your driver is at the pickup point. Check the vehicle, agree the rate, then share your pickup PIN."),
        "kn": ("ಚಾಲಕರು ಬಂದಿದ್ದಾರೆ ({ref})", "ನಿಮ್ಮ ಚಾಲಕರು ಪಿಕಪ್ ಸ್ಥಳದಲ್ಲಿದ್ದಾರೆ. ವಾಹನ ಪರಿಶೀಲಿಸಿ, ದರ ಒಪ್ಪಿ, ನಂತರ ಪಿಕಪ್ ಪಿನ್ ತಿಳಿಸಿ."),
    },
    "rate_to_confirm": {
        "en": ("Confirm the rate for {ref}", "The driver proposed Rs {amount}. Confirm it in the app before loading starts."),
        "kn": ("{ref} ದರವನ್ನು ಖಚಿತಪಡಿಸಿ", "ಚಾಲಕರು ರೂ {amount} ಸೂಚಿಸಿದ್ದಾರೆ. ಲೋಡಿಂಗ್ ಮೊದಲು ಆ್ಯಪ್‌ನಲ್ಲಿ ಖಚಿತಪಡಿಸಿ."),
    },
    "trip_started": {
        "en": ("Trip {ref} started", "Your goods are on the way to {drop}. The rate of Rs {amount} is locked."),
        "kn": ("ಪ್ರಯಾಣ {ref} ಆರಂಭವಾಗಿದೆ", "ನಿಮ್ಮ ಸರಕು {drop} ಕಡೆಗೆ ಹೊರಟಿದೆ. ರೂ {amount} ದರ ನಿಗದಿಯಾಗಿದೆ."),
    },
    "delivered": {
        "en": ("Delivered ({ref})", "Your goods reached {drop}. Pay the driver the agreed fare and confirm it in the app."),
        "kn": ("ತಲುಪಿಸಲಾಗಿದೆ ({ref})", "ನಿಮ್ಮ ಸರಕು {drop} ತಲುಪಿದೆ. ಒಪ್ಪಿದ ದರವನ್ನು ಚಾಲಕರಿಗೆ ಪಾವತಿಸಿ ಆ್ಯಪ್‌ನಲ್ಲಿ ಖಚಿತಪಡಿಸಿ."),
    },
    "payment_received": {
        "en": ("Fare recorded for {ref}", "The driver recorded Rs {amount} as received. If this is wrong, report a problem in the app."),
        "kn": ("{ref} ದರ ದಾಖಲಾಗಿದೆ", "ಚಾಲಕರು ರೂ {amount} ಸ್ವೀಕರಿಸಿದ್ದಾಗಿ ದಾಖಲಿಸಿದ್ದಾರೆ. ತಪ್ಪಾಗಿದ್ದರೆ ಆ್ಯಪ್‌ನಲ್ಲಿ ದೂರು ನೀಡಿ."),
    },
    "cancelled": {
        "en": ("Booking {ref} cancelled", "Your booking was cancelled. Reason: {reason}."),
        "kn": ("ಬುಕಿಂಗ್ {ref} ರದ್ದಾಗಿದೆ", "ನಿಮ್ಮ ಬುಕಿಂಗ್ ರದ್ದಾಗಿದೆ. ಕಾರಣ: {reason}."),
    },
    "refund_status": {
        "en": ("Pre-booking fee for {ref}", "Your pre-booking fee of Rs {amount} will be refunded. Our team will contact you."),
        "kn": ("{ref} ಮುಂಗಡ ಶುಲ್ಕ", "ನಿಮ್ಮ ರೂ {amount} ಮುಂಗಡ ಶುಲ್ಕ ಮರುಪಾವತಿಯಾಗಲಿದೆ. ನಮ್ಮ ತಂಡ ನಿಮ್ಮನ್ನು ಸಂಪರ್ಕಿಸುತ್ತದೆ."),
    },
    "no_driver_found": {
        "en": ("Still looking for a driver ({ref})", "No driver accepted yet. Our team is arranging one and will contact you."),
        "kn": ("ಚಾಲಕರನ್ನು ಹುಡುಕುತ್ತಿದ್ದೇವೆ ({ref})", "ಇನ್ನೂ ಯಾವ ಚಾಲಕರೂ ಒಪ್ಪಿಲ್ಲ. ನಮ್ಮ ತಂಡ ವ್ಯವಸ್ಥೆ ಮಾಡಿ ನಿಮ್ಮನ್ನು ಸಂಪರ್ಕಿಸುತ್ತದೆ."),
    },
    "new_offer": {
        "en": ("New trip request ({ref})", "Pickup in {village}, drop at {drop}. Open the app to accept before it expires."),
        "kn": ("ಹೊಸ ಪ್ರಯಾಣ ವಿನಂತಿ ({ref})", "{village} ನಲ್ಲಿ ಪಿಕಪ್, {drop} ನಲ್ಲಿ ಇಳಿಸುವುದು. ಅವಧಿ ಮುಗಿಯುವ ಮೊದಲು ಆ್ಯಪ್‌ನಲ್ಲಿ ಒಪ್ಪಿಕೊಳ್ಳಿ."),
    },
    "confirm_payment": {
        "en": ("Did you pay the driver? ({ref})", "The driver recorded Rs {amount}. Open the app and confirm, or report a problem."),
        "kn": ("ಚಾಲಕರಿಗೆ ಪಾವತಿಸಿದಿರಾ? ({ref})", "ಚಾಲಕರು ರೂ {amount} ದಾಖಲಿಸಿದ್ದಾರೆ. ಆ್ಯಪ್ ತೆರೆದು ಖಚಿತಪಡಿಸಿ, ಅಥವಾ ಸಮಸ್ಯೆ ವರದಿ ಮಾಡಿ."),
    },
    "trip_assigned_driver": {
        "en": ("Trip {ref} is yours", "Go to {village}. Ask the farmer for the pickup PIN only after you arrive."),
        "kn": ("ಪ್ರಯಾಣ {ref} ನಿಮಗೆ ನಿಗದಿಯಾಗಿದೆ", "{village} ಗೆ ಹೋಗಿ. ತಲುಪಿದ ನಂತರವೇ ರೈತರಿಂದ ಪಿಕಪ್ ಪಿನ್ ಕೇಳಿ."),
    },
}


class _Safe(dict):
    def __missing__(self, key):  # a missing value never crashes rendering
        return "-"


def render(code: str, language: str, **values) -> Tuple[str, str]:
    lang = language if language in LANGUAGES else "en"
    title, body = TEMPLATES[code].get(lang) or TEMPLATES[code]["en"]
    safe = _Safe({k: ("-" if v is None else v) for k, v in values.items()})
    return title.format_map(safe), body.format_map(safe)
