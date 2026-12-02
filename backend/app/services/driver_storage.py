"""Private document storage for driver KYC files.

- Production: Supabase Storage, PRIVATE bucket `driver-docs` (server-side key; never in browser code).
- Dev/tests: a local directory OUTSIDE every publicly served folder.
Files are only ever reachable through short-lived signed URLs. Images are re-encoded to drop
all metadata (EXIF incl. GPS); PDFs with active content are rejected.
"""
from __future__ import annotations

import io
import logging
import os
import time
import uuid
from dataclasses import dataclass
from typing import Optional, Tuple

import httpx
import jwt

logger = logging.getLogger(__name__)

BUCKET = os.getenv("DRIVER_DOCS_BUCKET", "driver-docs")
MAX_BYTES = 5 * 1024 * 1024
SIGNED_URL_TTL_SECONDS = 300
_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
_LOCAL_DIR = os.getenv("DRIVER_DOCS_DIR") or os.path.join(_PROJECT_ROOT, "private_uploads", "driver-docs")
# Long PDF name tokens only: short ones (/JS, /AA) occur by chance inside binary image streams.
# A JavaScript action always carries /S /JavaScript, and /AA actions resolve to /JavaScript or /Launch.
# /OpenAction is deliberately absent: benign scanners use it ("open at page 1"); a harmful one
# must still resolve to /JavaScript or /Launch, which are caught.
_PDF_ACTIVE_MARKERS = (b"/JavaScript", b"/Launch", b"/EmbeddedFile", b"/RichMedia")


class StorageError(Exception):
    """Raised with a client-safe message; details are logged server-side."""


class UploadRejected(Exception):
    """Raised with a client-safe message describing why a file was refused."""


@dataclass
class CleanFile:
    data: bytes
    content_type: str
    ext: str


def sniff_and_clean(raw: bytes) -> CleanFile:
    """Verify magic bytes, enforce size, strip image metadata, reject active PDFs."""
    if not raw:
        raise UploadRejected("The file is empty.")
    if len(raw) > MAX_BYTES:
        raise UploadRejected("Files must be 5 MB or smaller.")

    if raw.startswith(b"%PDF-"):
        tail = raw[-2048:]
        if b"%%EOF" not in tail:
            raise UploadRejected("This PDF looks incomplete or damaged. Please upload it again.")
        if any(m in raw for m in _PDF_ACTIVE_MARKERS):
            raise UploadRejected("PDFs with scripts, attachments or auto-actions are not allowed. Please upload a plain scan or photo.")
        return CleanFile(raw, "application/pdf", "pdf")

    kind = None
    if raw.startswith(b"\xff\xd8\xff"):
        kind = ("JPEG", "image/jpeg", "jpg")
    elif raw.startswith(b"\x89PNG\r\n\x1a\n"):
        kind = ("PNG", "image/png", "png")
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        kind = ("WEBP", "image/webp", "webp")
    if not kind:
        raise UploadRejected("Only JPG, PNG, WebP or PDF files are allowed.")

    from PIL import Image, ImageOps  # Pillow is a backend dependency

    try:
        with Image.open(io.BytesIO(raw)) as img:
            if img.format != kind[0]:
                raise UploadRejected("The file contents do not match its type.")
            img.load()
            img = ImageOps.exif_transpose(img)  # keep orientation, then drop all metadata
            if kind[0] == "JPEG" and img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            out = io.BytesIO()
            save_kwargs = {"format": kind[0]}
            if kind[0] == "JPEG":
                save_kwargs.update(quality=90, optimize=True)
            # No exif=/pnginfo= passed → EXIF (incl. GPS), XMP and text chunks are not written.
            img.save(out, **save_kwargs)
    except UploadRejected:
        raise
    except Exception as exc:  # includes DecompressionBombError
        logger.info("Rejected unreadable image upload: %s", type(exc).__name__)
        raise UploadRejected("This image could not be read. Please upload a clear JPG, PNG or WebP photo.")
    data = out.getvalue()
    if len(data) > MAX_BYTES:
        raise UploadRejected("Files must be 5 MB or smaller.")
    return CleanFile(data, kind[1], kind[2])


def build_key(user_id: str, doc_type: str, ext: str, application_ref: Optional[str] = None) -> str:
    """{user_id}/[{application_ref}/]{doc_type}/{uuid}.{ext} — first folder is always the owner's
    user id, which the bucket's owner policies check."""
    safe_user = "".join(c for c in user_id if c.isalnum() or c in "-_")[:80] or "unknown"
    safe_type = "".join(c for c in doc_type if c.isalnum() or c == "_")[:30]
    if application_ref:
        safe_app = "".join(c for c in application_ref if c.isalnum() or c == "-")[:30]
        return f"{safe_user}/{safe_app}/{safe_type}/{uuid.uuid4().hex}.{ext}"
    return f"{safe_user}/{safe_type}/{uuid.uuid4().hex}.{ext}"


# ── Backends ─────────────────────────────────────────────────────────────────
def _supabase_cfg() -> Optional[Tuple[str, str]]:
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = (os.getenv("SUPABASE_SECRET_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    return (url, key) if url and key else None


def _use_local() -> bool:
    if os.getenv("DRIVER_DOCS_STORAGE", "").lower() == "local":
        return True
    return _supabase_cfg() is None


def _local_path(key: str) -> str:
    full = os.path.abspath(os.path.join(_LOCAL_DIR, key))
    if not full.startswith(os.path.abspath(_LOCAL_DIR) + os.sep):
        raise StorageError("Invalid document path.")
    return full


def put(key: str, data: bytes, content_type: str) -> None:
    if _use_local():
        if os.getenv("VERCEL"):
            logger.error("Driver document storage not configured: set SUPABASE_URL and SUPABASE_SECRET_KEY")
            raise StorageError("Document upload is temporarily unavailable. Please try again later.")
        path = _local_path(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
        return
    url, secret = _supabase_cfg()
    try:
        r = httpx.post(
            f"{url}/storage/v1/object/{BUCKET}/{key}",
            content=data,
            headers={"Authorization": f"Bearer {secret}", "apikey": secret,
                     "Content-Type": content_type, "x-upsert": "false", "cache-control": "no-store"},
            timeout=20,
        )
    except httpx.HTTPError as exc:
        logger.error("Supabase storage upload failed: %s", type(exc).__name__)
        raise StorageError("Document upload failed. Please try again.")
    if r.status_code >= 300:
        logger.error("Supabase storage upload rejected: HTTP %s", r.status_code)
        raise StorageError("Document upload failed. Please try again.")


def delete(key: str) -> None:
    try:
        if _use_local():
            path = _local_path(key)
            if os.path.isfile(path):
                os.remove(path)
            return
        url, secret = _supabase_cfg()
        httpx.request("DELETE", f"{url}/storage/v1/object/{BUCKET}",
                      json={"prefixes": [key]},
                      headers={"Authorization": f"Bearer {secret}", "apikey": secret}, timeout=15)
    except Exception as exc:  # deletion is best-effort; never leak details
        logger.warning("Driver document delete failed for a key: %s", type(exc).__name__)


def _local_token_secret() -> str:
    from ..auth.deps import GUEST_SESSION_SECRET
    return GUEST_SESSION_SECRET


def signed_url(key: str, ttl: int = SIGNED_URL_TTL_SECONDS) -> str:
    """Short-lived URL to read one private file. Never cached, never public."""
    if _use_local():
        token = jwt.encode({"k": key, "exp": int(time.time()) + ttl, "aud": "driver-doc"},
                           _local_token_secret(), algorithm="HS256")
        return f"/api/drivers/files/{token}"
    url, secret = _supabase_cfg()
    try:
        r = httpx.post(f"{url}/storage/v1/object/sign/{BUCKET}/{key}", json={"expiresIn": ttl},
                       headers={"Authorization": f"Bearer {secret}", "apikey": secret}, timeout=15)
        r.raise_for_status()
        path = r.json().get("signedURL") or r.json().get("signedUrl")
    except Exception as exc:
        logger.error("Supabase signed URL failed: %s", type(exc).__name__)
        raise StorageError("Could not open the document right now. Please try again.")
    return f"{url}/storage/v1{path}"


def read_local_token(token: str) -> Tuple[bytes, str]:
    """Resolve a local signed token → (bytes, content_type). Raises StorageError on any problem."""
    try:
        claims = jwt.decode(token, _local_token_secret(), algorithms=["HS256"], audience="driver-doc")
        path = _local_path(claims["k"])
        with open(path, "rb") as fh:
            data = fh.read()
    except Exception:
        raise StorageError("This link has expired or is invalid.")
    ext = path.rsplit(".", 1)[-1].lower()
    ctype = {"pdf": "application/pdf", "jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}.get(ext)
    if not ctype:
        raise StorageError("This link has expired or is invalid.")
    return data, ctype
