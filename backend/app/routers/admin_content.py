"""Phase 2: content the website and the app share.

- Government schemes: the team checks each scheme against its official page, records the link and the date,
  and works the farmers' "looks out of date" reports. Farmers see the same fields on the website and in the app.
- About Us (and any later text page): drafted by content staff, published by Admin or Super Admin. Nothing is
  shown to farmers until someone publishes it, so no business details are ever made up.

Mounted at /api/admin/content (admin) and /api/content (public read).
"""
from __future__ import annotations

import datetime as dt
from typing import Literal, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import AdminUser, AdminUserRole, GovernmentScheme, SchemeOutdatedReport, SiteContent
from .admin import log_admin_action, require_admin
from .schemes import ensure_schemes_seeded, scheme_trust_fields

router = APIRouter()
public_router = APIRouter()

R = AdminUserRole
_EDITORS = (R.super_admin, R.admin, R.content_manager, R.supervisor, R.staff)
_PUBLISHERS = (R.super_admin, R.admin)
can_read = require_admin(*_EDITORS, R.analyst)
can_edit = require_admin(*_EDITORS)
can_publish = require_admin(*_PUBLISHERS)

PAGE_KEYS = ("about",)
LOCALES = ("en", "kn", "hi")


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _iso(v: Optional[dt.datetime]) -> Optional[str]:
    return v.isoformat() if v else None


def _https(url: str) -> str:
    u = (url or "").strip()
    p = urlparse(u)
    if p.scheme != "https" or not p.netloc:
        raise HTTPException(400, detail="The official link must be a full https:// address.")
    return u


# ── schemes ─────────────────────────────────────────────────────────────────

@router.get("/schemes")
def list_schemes(db: Session = Depends(get_db), _a: AdminUser = Depends(can_read)):
    ensure_schemes_seeded(db)
    open_counts = dict(
        db.query(SchemeOutdatedReport.scheme_id, func.count(SchemeOutdatedReport.id))
        .filter(SchemeOutdatedReport.status == "open")
        .group_by(SchemeOutdatedReport.scheme_id)
        .all()
    )
    rows = db.query(GovernmentScheme).order_by(GovernmentScheme.title).all()
    items = [
        {
            "id": s.id, "slug": s.slug, "title": s.title, "level": s.level, "state": s.state,
            "is_active": bool(s.is_active), "application_portal": s.application_portal,
            "last_verified_by": s.last_verified_by, "open_reports": int(open_counts.get(s.id, 0)),
            **scheme_trust_fields(s),
        }
        for s in rows
    ]
    return {"items": items, "due_for_recheck": sum(1 for i in items if i["needs_recheck"] and i["is_active"])}


class VerifyIn(BaseModel):
    official_source_url: str = Field(..., min_length=10, max_length=500)
    note: str = Field("", max_length=500)


@router.post("/schemes/{scheme_id}/verify")
def verify_scheme(scheme_id: str, body: VerifyIn, request: Request, db: Session = Depends(get_db),
                  admin: AdminUser = Depends(can_edit)):
    """Records that a person checked this scheme against its official page today."""
    s = db.query(GovernmentScheme).filter(GovernmentScheme.id == scheme_id).first()
    if not s:
        raise HTTPException(404, detail="Scheme not found.")
    before = {"official_source_url": s.official_source_url, "last_verified_at": _iso(s.last_verified_at)}
    s.official_source_url = _https(body.official_source_url)
    s.last_verified_at = _now()
    s.last_verified_by = admin.user_id
    db.commit()
    log_admin_action(db, admin, "scheme_verified", "government_schemes", s.id,
                     {"before": before, "official_source_url": s.official_source_url, "note": body.note}, request)
    return {"ok": True, **scheme_trust_fields(s)}


class ActiveIn(BaseModel):
    is_active: bool
    reason: str = Field(..., min_length=5, max_length=500)


@router.post("/schemes/{scheme_id}/active")
def set_scheme_active(scheme_id: str, body: ActiveIn, request: Request, db: Session = Depends(get_db),
                      admin: AdminUser = Depends(can_publish)):
    """Hide a scheme that has ended (or show it again). Admin or Super Admin only."""
    s = db.query(GovernmentScheme).filter(GovernmentScheme.id == scheme_id).first()
    if not s:
        raise HTTPException(404, detail="Scheme not found.")
    s.is_active = body.is_active
    db.commit()
    log_admin_action(db, admin, "scheme_shown" if body.is_active else "scheme_hidden", "government_schemes", s.id,
                     {"reason": body.reason}, request)
    return {"ok": True, "is_active": s.is_active}


@router.get("/scheme-reports")
def list_scheme_reports(status: Literal["open", "resolved", "dismissed"] = Query("open"),
                        db: Session = Depends(get_db), _a: AdminUser = Depends(can_read)):
    rows = (
        db.query(SchemeOutdatedReport, GovernmentScheme)
        .join(GovernmentScheme, GovernmentScheme.id == SchemeOutdatedReport.scheme_id)
        .filter(SchemeOutdatedReport.status == status)
        .order_by(SchemeOutdatedReport.created_at.desc())
        .limit(200)
        .all()
    )
    return {"items": [
        {"id": r.id, "scheme_id": s.id, "scheme_title": s.title, "note": r.note, "status": r.status,
         "from_signed_in_user": bool(r.reporter_user_id), "created_at": _iso(r.created_at),
         "resolution_note": r.resolution_note, "resolved_at": _iso(r.resolved_at)}
        for r, s in rows
    ]}


class ResolveIn(BaseModel):
    status: Literal["resolved", "dismissed"]
    note: str = Field(..., min_length=3, max_length=500)


@router.post("/scheme-reports/{report_id}/resolve")
def resolve_scheme_report(report_id: str, body: ResolveIn, request: Request, db: Session = Depends(get_db),
                          admin: AdminUser = Depends(can_edit)):
    r = db.query(SchemeOutdatedReport).filter(SchemeOutdatedReport.id == report_id).first()
    if not r:
        raise HTTPException(404, detail="Report not found.")
    if r.status != "open":
        raise HTTPException(409, detail="This report is already closed.")
    r.status = body.status
    r.resolution_note = body.note
    r.resolved_by = admin.user_id
    r.resolved_at = _now()
    db.commit()
    log_admin_action(db, admin, f"scheme_report_{body.status}", "scheme_outdated_reports", r.id, {"note": body.note}, request)
    return {"ok": True}


# ── text pages (About Us) ───────────────────────────────────────────────────

def _page(db: Session, key: str, locale: str, create: bool = False) -> Optional[SiteContent]:
    if key not in PAGE_KEYS:
        raise HTTPException(404, detail="Unknown page.")
    if locale not in LOCALES:
        raise HTTPException(400, detail="Unknown language.")
    row = db.query(SiteContent).filter(SiteContent.key == key, SiteContent.locale == locale).first()
    if not row and create:
        row = SiteContent(key=key, locale=locale)
        db.add(row)
        db.flush()
    return row


def _page_admin_view(row: Optional[SiteContent], key: str, locale: str) -> dict:
    return {
        "key": key, "locale": locale,
        "draft_title": row.draft_title if row else None, "draft_body": row.draft_body if row else None,
        "draft_updated_by": row.draft_updated_by if row else None, "draft_updated_at": _iso(row.draft_updated_at) if row else None,
        "published_title": row.published_title if row else None, "published_body": row.published_body if row else None,
        "published_by": row.published_by if row else None, "published_at": _iso(row.published_at) if row else None,
        "has_unpublished_changes": bool(row and (row.draft_title != row.published_title or row.draft_body != row.published_body)),
    }


@router.get("/pages/{key}")
def get_page_admin(key: str, db: Session = Depends(get_db), _a: AdminUser = Depends(can_read)):
    return {"locales": [_page_admin_view(_page(db, key, loc), key, loc) for loc in LOCALES]}


class DraftIn(BaseModel):
    title: str = Field(..., min_length=2, max_length=200)
    body: str = Field(..., min_length=10, max_length=20000)


@router.put("/pages/{key}/{locale}")
def save_page_draft(key: str, locale: str, body: DraftIn, request: Request, db: Session = Depends(get_db),
                    admin: AdminUser = Depends(can_edit)):
    row = _page(db, key, locale, create=True)
    row.draft_title = body.title.strip()
    row.draft_body = body.body.strip()
    row.draft_updated_by = admin.user_id
    row.draft_updated_at = _now()
    db.commit()
    log_admin_action(db, admin, "content_draft_saved", "site_content", row.id, {"key": key, "locale": locale}, request)
    return _page_admin_view(row, key, locale)


@router.post("/pages/{key}/{locale}/publish")
def publish_page(key: str, locale: str, request: Request, db: Session = Depends(get_db),
                 admin: AdminUser = Depends(can_publish)):
    row = _page(db, key, locale)
    if not row or not row.draft_body:
        raise HTTPException(400, detail="Save a draft first.")
    row.published_title = row.draft_title
    row.published_body = row.draft_body
    row.published_by = admin.user_id
    row.published_at = _now()
    db.commit()
    log_admin_action(db, admin, "content_published", "site_content", row.id, {"key": key, "locale": locale}, request)
    return _page_admin_view(row, key, locale)


@router.post("/pages/{key}/{locale}/unpublish")
def unpublish_page(key: str, locale: str, request: Request, db: Session = Depends(get_db),
                   admin: AdminUser = Depends(can_publish)):
    row = _page(db, key, locale)
    if not row or not row.published_body:
        raise HTTPException(400, detail="Nothing is published.")
    row.published_title = None
    row.published_body = None
    row.published_at = None
    row.published_by = None
    db.commit()
    log_admin_action(db, admin, "content_unpublished", "site_content", row.id, {"key": key, "locale": locale}, request)
    return _page_admin_view(row, key, locale)


# ── public read ─────────────────────────────────────────────────────────────

@public_router.get("/{key}")
def get_public_page(key: str, locale: str = Query("en"), db: Session = Depends(get_db)):
    """Published text only. Falls back to English when the language has no published version."""
    if key not in PAGE_KEYS:
        raise HTTPException(404, detail="Unknown page.")
    loc = locale.lower().split("-")[0]
    for candidate in ([loc] if loc == "en" else [loc, "en"]):
        if candidate not in LOCALES:
            continue
        row = db.query(SiteContent).filter(SiteContent.key == key, SiteContent.locale == candidate).first()
        if row and row.published_body:
            return {"available": True, "key": key, "locale": candidate, "title": row.published_title,
                    "body": row.published_body, "updated_at": _iso(row.published_at)}
    return {"available": False, "key": key, "message": "This page has not been published yet."}
