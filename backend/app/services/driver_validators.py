"""Pure validation/normalisation helpers for the Driver Partner Network (no DB, no I/O).

Every rule here is enforced server-side; the web wizard mirrors them only for convenience.
"""
from __future__ import annotations

import datetime as _dt
import re
from typing import Optional

# ── Vehicle registration (India) ─────────────────────────────────────────────
# Standard series: KA01AB1234, KA05A1234, DL1CAB1234 → state(2) + RTO(1-2 digits) + series(0-3 letters) + number(4)
_REG_STANDARD = re.compile(r"^[A-Z]{2}[0-9]{1,2}[A-Z]{0,3}[0-9]{4}$")
# Bharat series: 22BH1234AA
_REG_BH = re.compile(r"^[0-9]{2}BH[0-9]{4}[A-Z]{1,2}$")


def normalize_vehicle_number(raw: Optional[str]) -> str:
    return re.sub(r"[\s\-./]", "", (raw or "")).upper()


def is_valid_vehicle_number(raw: Optional[str]) -> bool:
    n = normalize_vehicle_number(raw)
    return bool(_REG_STANDARD.match(n) or _REG_BH.match(n))


# ── Driving licence ──────────────────────────────────────────────────────────
# Sarathi format: SS RR YYYY NNNNNNN (15 chars), e.g. KA0120110012345. Older state formats vary
# in the tail, so accept state(2) + RTO(2) + 9–14 alphanumerics after normalisation.
_DL = re.compile(r"^[A-Z]{2}[0-9]{2}[0-9A-Z]{9,14}$")
LICENCE_CLASSES = ("LMV", "HMV", "MCWG", "TRANS")


def normalize_licence_number(raw: Optional[str]) -> str:
    return re.sub(r"[\s\-./]", "", (raw or "")).upper()


def is_valid_licence_number(raw: Optional[str]) -> bool:
    return bool(_DL.match(normalize_licence_number(raw)))


# ── Phone (India, E.164) ─────────────────────────────────────────────────────
def normalize_indian_phone_e164(raw: Optional[str]) -> Optional[str]:
    """Return +91XXXXXXXXXX for a valid Indian mobile number, else None."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return "+91" + digits
    return None


# ── PIN code ─────────────────────────────────────────────────────────────────
_PIN = re.compile(r"^[1-9][0-9]{5}$")


def is_valid_pincode(raw: Optional[str]) -> bool:
    return bool(_PIN.match((raw or "").strip()))


# ── Payout ───────────────────────────────────────────────────────────────────
_IFSC = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
_UPI = re.compile(r"^[a-zA-Z0-9._-]{2,64}@[a-zA-Z][a-zA-Z0-9]{1,63}$")


def is_valid_ifsc(raw: Optional[str]) -> bool:
    return bool(_IFSC.match((raw or "").strip().upper()))


def is_valid_upi(raw: Optional[str]) -> bool:
    return bool(_UPI.match((raw or "").strip()))


def is_valid_last4(raw: Optional[str]) -> bool:
    return bool(re.fullmatch(r"[0-9]{4}", (raw or "").strip()))


# ── Dates ────────────────────────────────────────────────────────────────────
def parse_date(raw) -> Optional[_dt.date]:
    if raw is None or raw == "":
        return None
    if isinstance(raw, _dt.datetime):
        return raw.date()
    if isinstance(raw, _dt.date):
        return raw
    try:
        return _dt.date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def today_ist() -> _dt.date:
    return (_dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(hours=5, minutes=30)).date()


def is_not_expired(expiry, on: Optional[_dt.date] = None) -> bool:
    d = parse_date(expiry)
    return bool(d and d >= (on or today_ist()))


def age_on(dob, on: Optional[_dt.date] = None) -> Optional[int]:
    d = parse_date(dob)
    if not d:
        return None
    ref = on or today_ist()
    return ref.year - d.year - ((ref.month, ref.day) < (d.month, d.day))


def is_valid_vehicle_year(year: Optional[int], on: Optional[_dt.date] = None) -> bool:
    ref = on or today_ist()
    return year is not None and 1990 <= int(year) <= ref.year + 1


MIN_DRIVER_AGE = 18
MAX_CAPACITY_KG = 60000


def is_valid_capacity_kg(kg: Optional[int]) -> bool:
    return kg is not None and 0 < int(kg) <= MAX_CAPACITY_KG


# ── Company identifiers (transport partners) ─────────────────────────────────
_GSTIN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_PAN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
_B36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def normalize_code(raw: Optional[str]) -> str:
    """Uppercase, strip spaces/hyphens/dots/slashes — used before every comparison."""
    return re.sub(r"[\s\-./]", "", (raw or "")).upper()


def gstin_check_char(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        product = _B36.index(ch) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return _B36[(36 - total % 36) % 36]


def is_valid_gstin(raw: Optional[str]) -> bool:
    g = normalize_code(raw)
    return bool(_GSTIN.match(g)) and gstin_check_char(g[:14]) == g[14]


def is_valid_pan(raw: Optional[str]) -> bool:
    return bool(_PAN.match(normalize_code(raw)))


def mask_pan(raw: Optional[str]) -> Optional[str]:
    p = normalize_code(raw)
    return ("XXXXXX" + p[6:]) if _PAN.match(p) else None


def pii_fingerprint(value: str, key: str) -> str:
    """Keyed hash so duplicates can be detected without storing the full identifier."""
    import hashlib
    import hmac as _hmac
    return _hmac.new(key.encode("utf-8"), normalize_code(value).encode("utf-8"), hashlib.sha256).hexdigest()


# ── Application reference ────────────────────────────────────────────────────
_REF_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"  # no 0/1/I/L/O/U: easy to read out on a phone call
_REF = re.compile(r"^AGL-[0-9]{4}-[23456789ABCDEFGHJKMNPQRSTVWXYZ]{8}$")


def new_application_ref(on: Optional[_dt.date] = None) -> str:
    """AGL-2026-7K3M9Q2X: human-readable, random (30^8 ≈ 6.6e11), never sequential."""
    import secrets
    return f"AGL-{(on or today_ist()).year}-" + "".join(secrets.choice(_REF_ALPHABET) for _ in range(8))


def is_application_ref(raw: Optional[str]) -> bool:
    return bool(_REF.match((raw or "").strip().upper()))


def is_valid_website(raw: Optional[str]) -> bool:
    return bool(re.fullmatch(r"https?://[A-Za-z0-9.-]+\.[A-Za-z]{2,}(/[^\s]*)?", (raw or "").strip())) and len(raw.strip()) <= 200


def is_valid_email(raw: Optional[str]) -> bool:
    return bool(re.fullmatch(r"[^@\s]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", (raw or "").strip())) and len(raw.strip()) <= 150
