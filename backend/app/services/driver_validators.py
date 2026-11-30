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
