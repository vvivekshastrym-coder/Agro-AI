"""Agro AI Mart file storage: seller documents and product photos.

Everything lives in ONE PRIVATE bucket (`mart-media`, env MART_MEDIA_BUCKET) — nothing is ever
publicly listable. Customers only receive approved photo copies through the backend media endpoint,
which re-checks on every request that the photo is approved and the product is still visible, so a
suspended product or seller disappears immediately (no stale public URLs).

Reuses driver_storage.sniff_and_clean (magic bytes, 5 MB, EXIF/GPS strip, active-PDF rejection).
Dev/tests: local directory outside every publicly served folder.
"""
from __future__ import annotations

import hashlib
import io
import logging
import os
import time
import uuid
from typing import Optional, Tuple

import httpx
import jwt

from . import driver_storage as _ds

logger = logging.getLogger(__name__)

BUCKET = os.getenv("MART_MEDIA_BUCKET", "mart-media")
MAX_BYTES = 5 * 1024 * 1024
MAX_PHOTOS_PER_PRODUCT = 8
WEBP_MAX_EDGE = 1600
SIGNED_URL_TTL_SECONDS = 300
_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
_LOCAL_DIR = os.getenv("MART_MEDIA_DIR") or os.path.join(_PROJECT_ROOT, "private_uploads", "mart-media")

StorageError = _ds.StorageError
UploadRejected = _ds.UploadRejected
CONTENT_TYPES = {"pdf": "application/pdf", "jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


def clean_photo(raw: bytes) -> _ds.CleanFile:
    """Product photos: JPG/PNG/WebP only, ≤5 MB, magic-byte checked, all metadata (incl. GPS) removed."""
    if raw and len(raw) > MAX_BYTES:
        raise UploadRejected("Photos must be 5 MB or smaller.")
    if raw.startswith(b"%PDF-"):
        raise UploadRejected("Only JPG, PNG or WebP photos are allowed.")
    clean = _ds.sniff_and_clean(raw)
    if clean.ext not in ("jpg", "png", "webp"):
        raise UploadRejected("Only JPG, PNG or WebP photos are allowed.")
    return clean


def clean_document(raw: bytes) -> _ds.CleanFile:
    """Seller documents: JPG/PNG/WebP/PDF (no active PDF content), ≤5 MB."""
    if raw and len(raw) > MAX_BYTES:
        raise UploadRejected("Files must be 5 MB or smaller.")
    return _ds.sniff_and_clean(raw)


def image_size(data: bytes) -> Tuple[Optional[int], Optional[int]]:
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as img:
            return img.width, img.height
    except Exception:
        return None, None


def webp_variant(data: bytes) -> bytes:
    """Customer-facing WebP copy (no metadata), longest edge ≤ WEBP_MAX_EDGE."""
    from PIL import Image
    with Image.open(io.BytesIO(data)) as img:
        img.load()
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
        img.thumbnail((WEBP_MAX_EDGE, WEBP_MAX_EDGE))
        out = io.BytesIO()
        img.save(out, format="WEBP", quality=82, method=4)
    return out.getvalue()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe(part: str, allowed: str = "-_") -> str:
    return "".join(c for c in (part or "") if c.isalnum() or c in allowed)[:80] or "x"


def private_key(owner_user_id: str, kind: str, ext: str, ref: Optional[str] = None) -> str:
    """private/{owner_user_id}/{kind}/[{ref}/]{uuid}.{ext} — owner folder first, like driver docs."""
    base = f"private/{_safe(owner_user_id)}/{_safe(kind)}"
    if ref:
        base += f"/{_safe(ref)}"
    return f"{base}/{uuid.uuid4().hex}.{_safe(ext)}"


def approved_key(product_id: str, photo_id: str, ext: str) -> str:
    return f"approved/{_safe(product_id)}/{_safe(photo_id)}.{_safe(ext)}"


# ── Backends ─────────────────────────────────────────────────────────────────
def _supabase_cfg():
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = (os.getenv("SUPABASE_SECRET_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    return (url, key) if url and key else None


def _use_local() -> bool:
    if os.getenv("MART_MEDIA_STORAGE", "").lower() == "local":
        return True
    return _supabase_cfg() is None


def _local_path(key: str) -> str:
    root = os.path.abspath(_LOCAL_DIR)
    full = os.path.abspath(os.path.join(root, key))
    if not full.startswith(root + os.sep):
        raise StorageError("Invalid file path.")
    return full


def put(key: str, data: bytes, content_type: str) -> None:
    if _use_local():
        if os.getenv("VERCEL"):
            logger.error("Mart media storage not configured: set SUPABASE_URL and SUPABASE_SECRET_KEY")
            raise StorageError("Upload is temporarily unavailable. Please try again later.")
        path = _local_path(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
        return
    url, secret = _supabase_cfg()
    try:
        r = httpx.post(f"{url}/storage/v1/object/{BUCKET}/{key}", content=data, timeout=20,
                       headers={"Authorization": f"Bearer {secret}", "apikey": secret, "Content-Type": content_type,
                                "x-upsert": "true", "cache-control": "no-store"})
    except httpx.HTTPError as exc:
        logger.error("Mart storage upload failed: %s", type(exc).__name__)
        raise StorageError("Upload failed. Please try again.")
    if r.status_code >= 300:
        logger.error("Mart storage upload rejected: HTTP %s", r.status_code)
        raise StorageError("Upload failed. Please try again.")


def get(key: str) -> bytes:
    if _use_local():
        try:
            with open(_local_path(key), "rb") as fh:
                return fh.read()
        except OSError:
            raise StorageError("File not found.")
    url, secret = _supabase_cfg()
    try:
        r = httpx.get(f"{url}/storage/v1/object/{BUCKET}/{key}", timeout=20,
                      headers={"Authorization": f"Bearer {secret}", "apikey": secret})
    except httpx.HTTPError as exc:
        logger.error("Mart storage read failed: %s", type(exc).__name__)
        raise StorageError("File not available.")
    if r.status_code >= 300:
        raise StorageError("File not available.")
    return r.content


def delete(key: Optional[str]) -> None:
    if not key:
        return
    try:
        if _use_local():
            path = _local_path(key)
            if os.path.isfile(path):
                os.remove(path)
            return
        url, secret = _supabase_cfg()
        httpx.request("DELETE", f"{url}/storage/v1/object/{BUCKET}", json={"prefixes": [key]},
                      headers={"Authorization": f"Bearer {secret}", "apikey": secret}, timeout=15)
    except Exception as exc:  # best-effort
        logger.warning("Mart media delete failed: %s", type(exc).__name__)


def _token_secret() -> str:
    from ..auth.deps import GUEST_SESSION_SECRET
    return GUEST_SESSION_SECRET


def signed_url(key: str, ttl: int = SIGNED_URL_TTL_SECONDS) -> str:
    """Short-lived URL for one PRIVATE file (admin review / owner preview). Never cached."""
    if _use_local():
        token = jwt.encode({"k": key, "exp": int(time.time()) + ttl, "aud": "mart-file"}, _token_secret(), algorithm="HS256")
        return f"/api/mart/v1/files/{token}"
    url, secret = _supabase_cfg()
    try:
        r = httpx.post(f"{url}/storage/v1/object/sign/{BUCKET}/{key}", json={"expiresIn": ttl},
                       headers={"Authorization": f"Bearer {secret}", "apikey": secret}, timeout=15)
        r.raise_for_status()
        path = r.json().get("signedURL") or r.json().get("signedUrl")
    except Exception as exc:
        logger.error("Mart signed URL failed: %s", type(exc).__name__)
        raise StorageError("Could not open the file right now. Please try again.")
    return f"{url}/storage/v1{path}"


def read_local_token(token: str) -> Tuple[bytes, str]:
    try:
        claims = jwt.decode(token, _token_secret(), algorithms=["HS256"], audience="mart-file")
        key = claims["k"]
        data = get(key)
    except Exception:
        raise StorageError("This link has expired or is invalid.")
    ctype = CONTENT_TYPES.get(key.rsplit(".", 1)[-1].lower())
    if not ctype:
        raise StorageError("This link has expired or is invalid.")
    return data, ctype
