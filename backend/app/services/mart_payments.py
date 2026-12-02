"""Agro AI Mart Phase 2 — payment gateway adapter (Razorpay, documented test mode).

Rules:
* Keys come ONLY from server environment variables and are never logged, returned or printed:
    MART_PAYMENT_PROVIDER=razorpay, RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, RAZORPAY_WEBHOOK_SECRET
  The key *id* is public by design (Razorpay Checkout needs it in the browser); the secrets never leave the server.
* Live keys are refused unless MART_PAYMENTS_ALLOW_LIVE=true is set deliberately (MANUAL STEP after legal/CA sign-off).
* A payment is trusted only after (a) the checkout signature verifies AND the server fetches the payment from the
  gateway, or (b) a webhook whose HMAC signature over the raw body verifies. Frontend "success" alone is never trusted.
* Split settlement: when enabled, the gateway order carries a Route transfer to the seller's linked account for
  the seller payout (held until delivery), so Agro AI never holds the seller's money. Without a linked account,
  online payment is unavailable for that seller.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from typing import Any, Dict, List, Optional

import httpx

API_BASE = "https://api.razorpay.com/v1"
TIMEOUT = 15.0


class GatewayError(Exception):
    """Gateway call failed. The message is safe to show (no secrets, no raw gateway payload)."""


def provider() -> str:
    return (os.getenv("MART_PAYMENT_PROVIDER") or "").strip().lower()


def _key_id() -> str:
    return (os.getenv("RAZORPAY_KEY_ID") or "").strip()


def _key_secret() -> str:
    return (os.getenv("RAZORPAY_KEY_SECRET") or "").strip()


def _webhook_secret() -> str:
    return (os.getenv("RAZORPAY_WEBHOOK_SECRET") or "").strip()


def live_allowed() -> bool:
    return (os.getenv("MART_PAYMENTS_ALLOW_LIVE") or "").strip().lower() == "true"


def mode() -> Optional[str]:
    kid = _key_id()
    if not kid:
        return None
    return "test" if kid.startswith("rzp_test_") else "live"


def configured() -> bool:
    """True only when every key is present and (unless explicitly allowed) the keys are test-mode keys."""
    if provider() != "razorpay" or not (_key_id() and _key_secret() and _webhook_secret()):
        return False
    return mode() == "test" or live_allowed()


def status() -> Dict[str, Any]:
    """Safe status for the admin console — never includes key values."""
    return {"provider": provider() or None, "configured": configured(), "mode": mode(),
            "key_id_present": bool(_key_id()), "key_secret_present": bool(_key_secret()),
            "webhook_secret_present": bool(_webhook_secret()), "live_allowed": live_allowed()}


def public_checkout_key() -> Optional[str]:
    return _key_id() if configured() else None


def _client() -> httpx.Client:
    return httpx.Client(base_url=API_BASE, auth=(_key_id(), _key_secret()), timeout=TIMEOUT)


def _call(method: str, path: str, json: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if not configured():
        raise GatewayError("Online payment is not configured.")
    try:
        with _client() as c:
            r = c.request(method, path, json=json)
    except httpx.HTTPError:
        raise GatewayError("The payment gateway could not be reached. Please try again.")
    if r.status_code >= 400:
        try:
            desc = (r.json().get("error") or {}).get("description") or ""
        except Exception:
            desc = ""
        raise GatewayError(f"The payment gateway refused the request ({r.status_code}). {desc[:160]}".strip())
    return r.json()


def create_order(amount_paise: int, receipt: str, notes: Dict[str, str],
                 transfers: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    body: Dict[str, Any] = {"amount": int(amount_paise), "currency": "INR", "receipt": receipt[:40],
                            "notes": {k: str(v)[:250] for k, v in notes.items()}, "payment_capture": 1}
    if transfers:
        body["transfers"] = transfers
    return _call("POST", "/orders", body)


def fetch_payment(payment_id: str) -> Dict[str, Any]:
    return _call("GET", f"/payments/{payment_id}")


def refund(payment_id: str, amount_paise: int, notes: Dict[str, str], reverse_transfers: bool) -> Dict[str, Any]:
    body: Dict[str, Any] = {"amount": int(amount_paise), "speed": "normal",
                            "notes": {k: str(v)[:250] for k, v in notes.items()}}
    if reverse_transfers:
        body["reverse_all"] = 1   # pull the seller's share back from the linked account for the refund
    return _call("POST", f"/payments/{payment_id}/refund", body)


def _hmac_hex(secret: str, message: bytes) -> str:
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def verify_checkout_signature(gateway_order_id: str, gateway_payment_id: str, signature: str) -> bool:
    secret = _key_secret()
    if not (secret and gateway_order_id and gateway_payment_id and signature):
        return False
    expected = _hmac_hex(secret, f"{gateway_order_id}|{gateway_payment_id}".encode())
    return hmac.compare_digest(expected, signature.strip())


def verify_webhook_signature(raw_body: bytes, signature: Optional[str]) -> bool:
    secret = _webhook_secret()
    if not (secret and signature):
        return False
    return hmac.compare_digest(_hmac_hex(secret, raw_body), signature.strip())


def route_transfer(linked_account_id: str, amount_paise: int, order_number: str) -> Dict[str, Any]:
    """Razorpay Route transfer created with the order; held until the order is delivered (released manually/by ops)."""
    return {"account": linked_account_id, "amount": int(amount_paise), "currency": "INR",
            "notes": {"order_number": order_number}, "linked_account_notes": ["order_number"], "on_hold": 1}
