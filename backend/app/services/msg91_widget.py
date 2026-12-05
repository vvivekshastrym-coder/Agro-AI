"""Server-side checks for the MSG91 OTP widget.

The widget is used only when MSG91_AUTH_KEY, MSG91_WIDGET_ID and MSG91_WIDGET_TOKEN are all set.
The widget ID and token are public (the browser needs them); the auth key never leaves the server.
"""
import logging
import os
import re
from typing import Dict, Optional

import httpx

logger = logging.getLogger(__name__)

VERIFY_URL = "https://control.msg91.com/api/v5/widget/verifyAccessToken"


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def public_widget_config() -> Optional[Dict[str, str]]:
    widget_id, token_auth = _env("MSG91_WIDGET_ID"), _env("MSG91_WIDGET_TOKEN")
    if not (_env("MSG91_AUTH_KEY") and widget_id and token_auth):
        return None
    return {"widget_id": widget_id, "token_auth": token_auth}


async def verified_phone(access_token: str) -> Optional[str]:
    """Returns the 10-digit Indian mobile MSG91 confirms for this token, otherwise None (fail closed)."""
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                VERIFY_URL,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                json={"authkey": _env("MSG91_AUTH_KEY"), "access-token": access_token},
            )
        data = resp.json()
    except Exception as exc:
        logger.warning("MSG91 widget verification unavailable: %s", type(exc).__name__)
        return None
    if resp.status_code != 200 or not isinstance(data, dict) or data.get("type") != "success":
        logger.warning("MSG91 widget token rejected: http_status=%d", resp.status_code)
        return None
    match = re.fullmatch(r"\+?91([6-9]\d{9})", str(data.get("message") or "").strip())
    if not match:
        logger.warning("MSG91 widget success reply did not contain an Indian mobile number")
        return None
    return match.group(1)
