"""Agro AI Mart Phase 2 — payment gateway adapter (Cashfree Payments, sandbox by default).

Rules:
* Keys come ONLY from server environment variables and are never logged, returned or printed:
    MART_PAYMENT_PROVIDER=cashfree, CASHFREE_APP_ID, CASHFREE_SECRET_KEY, CASHFREE_ENV=sandbox|production
  The app id is public by design; the secret key never leaves the server. Cashfree signs webhooks with the
  same secret key, so there is no separate webhook secret.
* Production is refused unless MART_PAYMENTS_ALLOW_LIVE=true is set deliberately (MANUAL STEP after legal/CA sign-off).
* A payment is trusted only after (a) the server fetches the order's payments from Cashfree and sees SUCCESS, or
  (b) a webhook whose HMAC signature over timestamp+raw body verifies. Frontend "success" alone is never trusted.
* Cashfree amounts are in RUPEES (decimal); the rest of Agro AI uses paise. Conversion happens only in this module.
* Split settlement: when enabled, the Cashfree order carries an Easy Split instruction to the seller's vendor id
  (``gateway_linked_account_id``). Without a vendor id, online payment is unavailable for that seller.
"""
from __future__ import annotations

import re
import base64
import hashlib
import hmac
import os
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional

import httpx

API_VERSION_DEFAULT = "2025-01-01"
TIMEOUT = 15.0
_BASES = {"sandbox": "https://sandbox.cashfree.com/pg", "production": "https://api.cashfree.com/pg"}


class GatewayError(Exception):
    """Gateway call failed. The message is safe to show (no secrets, no raw gateway payload)."""


def provider() -> str:
    return (os.getenv("MART_PAYMENT_PROVIDER") or "").strip().lower()


def _app_id() -> str:
    return (os.getenv("CASHFREE_APP_ID") or "").strip()


def _secret() -> str:
    return (os.getenv("CASHFREE_SECRET_KEY") or "").strip()


def _env() -> str:
    return "production" if (os.getenv("CASHFREE_ENV") or "sandbox").strip().lower() in ("production", "prod", "live") else "sandbox"


def _api_version() -> str:
    return (os.getenv("CASHFREE_API_VERSION") or API_VERSION_DEFAULT).strip()


def live_allowed() -> bool:
    return (os.getenv("MART_PAYMENTS_ALLOW_LIVE") or "").strip().lower() == "true"


def mode() -> Optional[str]:
    if not _app_id():
        return None
    return "test" if _env() == "sandbox" else "live"


def configured() -> bool:
    """True only when both keys are present and (unless explicitly allowed) the environment is sandbox."""
    if provider() != "cashfree" or not (_app_id() and _secret()):
        return False
    return mode() == "test" or live_allowed()


def status() -> Dict[str, Any]:
    """Safe status for the admin console — never includes key values."""
    return {"provider": provider() or None, "configured": configured(), "mode": mode(),
            "key_id_present": bool(_app_id()), "key_secret_present": bool(_secret()),
            "webhook_secret_present": bool(_secret()), "live_allowed": live_allowed()}


def checkout_mode() -> Optional[str]:
    """Value for the browser SDK's ``load({mode})`` — 'sandbox' or 'production'. None when not configured."""
    return _env() if configured() else None


# ─── rupees <-> paise ─────────────────────────────────────────────────────────
def paise_to_rupees(paise: int) -> float:
    return float((Decimal(int(paise)) / Decimal(100)).quantize(Decimal("0.01")))


def rupees_to_paise(value: Any) -> int:
    try:
        return int((Decimal(str(value)) * 100).quantize(Decimal("1")))
    except (InvalidOperation, ValueError, TypeError):
        return -1


# ─── HTTP ─────────────────────────────────────────────────────────────────────
def _headers() -> Dict[str, str]:
    return {"x-client-id": _app_id(), "x-client-secret": _secret(), "x-api-version": _api_version(),
            "Content-Type": "application/json", "Accept": "application/json"}


def _call(method: str, path: str, json: Optional[Dict[str, Any]] = None, headers: Optional[Dict[str, str]] = None) -> Any:
    if not configured():
        raise GatewayError("Online payment is not configured.")
    try:
        with httpx.Client(base_url=_BASES[_env()], headers={**_headers(), **(headers or {})}, timeout=TIMEOUT) as c:
            r = c.request(method, path, json=json)
    except httpx.HTTPError:
        raise GatewayError("The payment gateway could not be reached. Please try again.")
    if r.status_code >= 400:
        try:
            desc = str(r.json().get("message") or "")
        except Exception:
            desc = ""
        raise GatewayError(f"The payment gateway refused the request ({r.status_code}). {desc[:160]}".strip())
    return r.json()


def create_order(amount_paise: int, order_id: str, notes: Dict[str, str], *, customer_id: str, customer_phone: str,
                 customer_name: Optional[str] = None, customer_email: Optional[str] = None,
                 splits: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Create a Cashfree order. ``order_id`` is our own unique reference (we use the Mart order number).
    Returns a normalised dict: id, amount (paise), currency, payment_session_id."""
    cust: Dict[str, Any] = {"customer_id": customer_id[:50], "customer_phone": customer_phone}
    if customer_name:
        cust["customer_name"] = customer_name[:100]
    if customer_email:
        cust["customer_email"] = customer_email
    body: Dict[str, Any] = {"order_id": order_id[:50], "order_amount": paise_to_rupees(amount_paise), "order_currency": "INR",
                            "customer_details": cust, "order_note": "Agro AI order",
                            "order_tags": {k: str(v)[:255] for k, v in list(notes.items())[:10]}}
    if splits:
        body["order_splits"] = splits
    r = _call("POST", "/orders", body)
    return {"id": r.get("order_id"), "amount": rupees_to_paise(r.get("order_amount")),
            "currency": r.get("order_currency"), "payment_session_id": r.get("payment_session_id"),
            "status": r.get("order_status")}


def fetch_order_payments(order_id: str) -> List[Dict[str, Any]]:
    """Every payment attempt on the order, normalised: id, status (SUCCESS|FAILED|PENDING|…), amount (paise), currency."""
    rows = _call("GET", f"/orders/{order_id}/payments")
    out: List[Dict[str, Any]] = []
    for p in rows if isinstance(rows, list) else []:
        out.append({"id": str(p.get("cf_payment_id") or ""), "status": str(p.get("payment_status") or "").upper(),
                    "amount": rupees_to_paise(p.get("payment_amount")), "currency": str(p.get("payment_currency") or "INR"),
                    "error": str((p.get("error_details") or {}).get("error_description") or "")})
    return out


def refund(order_id: str, refund_id: str, amount_paise: int, note: str) -> Dict[str, Any]:
    """Refund against the Cashfree order. Returns a normalised dict: id, status (processed|pending)."""
    body = {"refund_amount": paise_to_rupees(amount_paise), "refund_id": refund_id[:40],
            "refund_note": note[:100], "refund_speed": "STANDARD"}
    # Cashfree: the same key on a retry returns the first refund instead of making another.
    key = str(uuid.uuid5(uuid.NAMESPACE_URL, f"cashfree-refund/{order_id}/{body['refund_id']}"))
    r = _call("POST", f"/orders/{order_id}/refunds", body, headers={"x-idempotency-key": key})
    return {"id": r.get("refund_id") or refund_id,
            "status": "processed" if str(r.get("refund_status") or "").upper() == "SUCCESS" else "pending"}


def fetch_order_refunds(order_id: str) -> List[Dict[str, Any]]:
    """Refunds already on the Cashfree order (made through our API OR the Cashfree dashboard), normalised:
    id, status (SUCCESS|PENDING|ONHOLD|CANCELLED|FAILED), amount (paise)."""
    rows = _call("GET", f"/orders/{order_id}/refunds")
    out: List[Dict[str, Any]] = []
    for x in rows if isinstance(rows, list) else []:
        out.append({"id": str(x.get("refund_id") or x.get("cf_refund_id") or ""),
                    "status": str(x.get("refund_status") or "").upper(),
                    "amount": rupees_to_paise(x.get("refund_amount"))})
    return out


# ─── webhook ──────────────────────────────────────────────────────────────────
def webhook_signature(timestamp: str, raw_body: bytes, secret: Optional[str] = None) -> str:
    """base64( HMAC-SHA256(secret, timestamp + raw body) ) — Cashfree's documented scheme."""
    key = (secret if secret is not None else _secret()).encode()
    return base64.b64encode(hmac.new(key, timestamp.encode() + raw_body, hashlib.sha256).digest()).decode()


def verify_webhook_signature(raw_body: bytes, signature: Optional[str], timestamp: Optional[str]) -> bool:
    if not (_secret() and signature and timestamp):
        return False
    return hmac.compare_digest(webhook_signature(timestamp.strip(), raw_body), signature.strip())


def split_instruction(vendor_id: str, amount_paise: int, order_number: str) -> Dict[str, Any]:
    """Easy Split instruction created with the order: the seller's share goes to their Cashfree vendor."""
    return {"vendor_id": vendor_id, "amount": paise_to_rupees(amount_paise),
            "tags": {"order_number": order_number}}
