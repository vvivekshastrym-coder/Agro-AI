"""Contact Us public submissions and administrative management API."""
import logging
import re
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import func, or_, desc

from ..database.connection import get_db
from ..database.models import ContactSubmission, AdminUserRole, AdminUser
from .admin import require_admin
from ..services.contact_service import (
    OFFICIAL_COMPANY_EMAIL,
    CEO_EMAIL,
    ALLOWED_CATEGORIES,
    _clean_text,
    generate_submission_reference,
    check_rate_limit,
    send_contact_email_notification,
)

logger = logging.getLogger(__name__)

router = APIRouter()


# ── SCHEMAS ──────────────────────────────────────────────────────────

class ContactSubmitRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=150)
    email: str = Field(..., pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=255)
    phone: Optional[str] = Field(None, max_length=30)
    organization: Optional[str] = Field(None, max_length=150)
    enquiry_category: str = Field(...)
    subject: str = Field(..., min_length=2, max_length=255)
    message: str = Field(..., min_length=10, max_length=5000)
    privacy_consent: bool = Field(..., description="User consent to process enquiry data under privacy policy.")
    company_fax: Optional[str] = Field(None, description="Honeypot field for bot detection.")


class ContactUpdateRequest(BaseModel):
    status: Optional[str] = Field(None, pattern=r"^(new|open|in_progress|responded|resolved|spam)$")
    priority: Optional[str] = Field(None, pattern=r"^(low|medium|high|urgent)$")
    assigned_admin_id: Optional[str] = None


class AddInternalNoteRequest(BaseModel):
    note: str = Field(..., min_length=2, max_length=2000)


class RecordResponseRequest(BaseModel):
    channel: str = Field("email", max_length=50)  # email | phone | meeting
    summary: str = Field(..., min_length=5, max_length=2000)


def _serialize_submission(s: ContactSubmission, include_internal: bool = False) -> Dict[str, Any]:
    out = {
        "id": s.id,
        "submission_reference": s.submission_reference,
        "full_name": s.full_name,
        "email": s.email,
        "phone": s.phone,
        "organization": s.organization,
        "enquiry_category": s.enquiry_category,
        "subject": s.subject,
        "message": s.message,
        "privacy_consent": s.privacy_consent,
        "status": s.status,
        "priority": s.priority,
        "assigned_admin_id": s.assigned_admin_id,
        "source": s.source,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "updated_at": s.updated_at.isoformat() if s.updated_at else None,
        "email_delivery_status": s.email_delivery_status,
    }
    if include_internal:
        out["internal_notes"] = s.internal_notes or []
        out["response_history"] = s.response_history or []
        out["client_ip"] = s.client_ip
        out["user_agent"] = s.user_agent
    return out


# ── PUBLIC SUBMISSION ENDPOINT ───────────────────────────────────────

@router.post("/submit")
async def submit_contact_form(
    body: ContactSubmitRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Public Contact Form Submission.
    - Validates required fields, sanitized text, and valid email.
    - Enforces anti-spam honeypot and rate-limiting.
    - Stores submissions in PostgreSQL with a permanent reference code.
    - Dispatches email notification to official company contact (agroai2050@gmail.com)
      or routes strategic inquiries for CEO correspondence review.
    """
    if not body.privacy_consent:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": {"code": "CONSENT_REQUIRED", "message": "You must agree to the privacy policy to submit an enquiry."}}
        )

    category = body.enquiry_category.strip()
    if category not in ALLOWED_CATEGORIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": {"code": "INVALID_CATEGORY", "message": f"Category must be one of: {', '.join(ALLOWED_CATEGORIES)}"}}
        )

    # Phone number format validation if provided
    cleaned_phone = None
    if body.phone and body.phone.strip():
        raw_phone = body.phone.strip()
        if not re.match(r"^[\d\+\-\s\(\)]{7,25}$", raw_phone):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"error": {"code": "INVALID_PHONE", "message": "Please provide a valid phone number (digits, +, -)."}}
            )
        cleaned_phone = re.sub(r"[^\d\+]", "", raw_phone)

    # Client IP and rate limit
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent", "")[:250]

    allowed, limit_msg = check_rate_limit(client_ip)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"error": {"code": "RATE_LIMIT_EXCEEDED", "message": limit_msg}}
        )

    # Spam Honeypot Check: if company_fax is populated, mark as spam
    is_spam = bool(body.company_fax and body.company_fax.strip())

    cleaned_name = _clean_text(body.full_name)
    cleaned_subject = _clean_text(body.subject)
    cleaned_message = _clean_text(body.message)
    cleaned_org = _clean_text(body.organization) if body.organization else None

    # Check for rapid duplicate submission from same email within 10 minutes
    ten_min_ago = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=10)
    existing_dup = db.query(ContactSubmission).filter(
        ContactSubmission.email == str(body.email).lower(),
        ContactSubmission.subject == cleaned_subject,
        ContactSubmission.created_at >= ten_min_ago,
    ).first()
    if existing_dup:
        return {
            "success": True,
            "submission_reference": existing_dup.submission_reference,
            "message": "We have already received this enquiry and our team is reviewing it. Thank you!",
            "email_notification_status": existing_dup.email_delivery_status,
            "category": existing_dup.enquiry_category,
        }

    ref = generate_submission_reference()
    submission = ContactSubmission(
        submission_reference=ref,
        full_name=cleaned_name,
        email=str(body.email).lower(),
        phone=cleaned_phone,
        organization=cleaned_org,
        enquiry_category=category,
        subject=cleaned_subject,
        message=cleaned_message,
        privacy_consent=True,
        status="spam" if is_spam else "new",
        priority="high" if category in ("Investor Enquiry", "Business Partnership") else "medium",
        source="web_contact_page",
        client_ip=client_ip,
        user_agent=user_agent,
    )
    db.add(submission)
    db.commit()
    db.refresh(submission)

    # Attempt email dispatch
    if not is_spam:
        sent, delivery_status = send_contact_email_notification(submission)
        submission.email_notification_sent = sent
        submission.email_delivery_status = delivery_status
        db.commit()
        db.refresh(submission)

    logger.info("Contact enquiry created: %s (Category: %s, Ref: %s)", submission.email, category, ref)

    return {
        "success": True,
        "submission_reference": submission.submission_reference,
        "message": "Thank you! Your message has been received. Our team will review your enquiry shortly.",
        "category": submission.enquiry_category,
        "email_notification_status": submission.email_delivery_status,
        "company_contact": OFFICIAL_COMPANY_EMAIL,
        "created_at": submission.created_at.isoformat() if submission.created_at else None,
    }


# ── ADMIN MANAGEMENT ENDPOINTS ───────────────────────────────────────

@router.get("/admin/stats")
async def get_contact_stats(
    admin: AdminUser = Depends(require_admin(
        AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.staff,
        AdminUserRole.support_agent, AdminUserRole.analyst
    )),
    db: Session = Depends(get_db),
):
    """Aggregate statistics for contact submissions."""
    total = db.query(ContactSubmission).count()
    new_count = db.query(ContactSubmission).filter(ContactSubmission.status == "new").count()
    in_progress_count = db.query(ContactSubmission).filter(ContactSubmission.status == "in_progress").count()
    responded_count = db.query(ContactSubmission).filter(ContactSubmission.status == "responded").count()
    resolved_count = db.query(ContactSubmission).filter(ContactSubmission.status == "resolved").count()
    spam_count = db.query(ContactSubmission).filter(ContactSubmission.status == "spam").count()

    # Breakdown by category
    categories_raw = (
        db.query(ContactSubmission.enquiry_category, func.count(ContactSubmission.id))
        .group_by(ContactSubmission.enquiry_category)
        .all()
    )
    category_breakdown = {cat: count for cat, count in categories_raw}

    return {
        "total": total,
        "new": new_count,
        "in_progress": in_progress_count,
        "responded": responded_count,
        "resolved": resolved_count,
        "spam": spam_count,
        "by_category": category_breakdown,
        "company_email": OFFICIAL_COMPANY_EMAIL,
        "ceo_email": CEO_EMAIL,
    }


@router.get("/admin/submissions")
async def list_contact_submissions(
    status_filter: Optional[str] = Query(None, alias="status"),
    category_filter: Optional[str] = Query(None, alias="category"),
    search: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
    admin: AdminUser = Depends(require_admin(
        AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.staff,
        AdminUserRole.support_agent, AdminUserRole.analyst
    )),
    db: Session = Depends(get_db),
):
    """List and filter contact submissions with search and pagination."""
    q = db.query(ContactSubmission)

    if status_filter:
        q = q.filter(ContactSubmission.status == status_filter.strip().lower())
    if category_filter:
        q = q.filter(ContactSubmission.enquiry_category == category_filter.strip())

    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(
            or_(
                ContactSubmission.full_name.ilike(term),
                ContactSubmission.email.ilike(term),
                ContactSubmission.subject.ilike(term),
                ContactSubmission.submission_reference.ilike(term),
                ContactSubmission.organization.ilike(term),
            )
        )

    total_count = q.count()
    offset = (page - 1) * limit
    rows = q.order_by(desc(ContactSubmission.created_at)).offset(offset).limit(limit).all()

    return {
        "items": [_serialize_submission(r, include_internal=True) for r in rows],
        "total": total_count,
        "page": page,
        "limit": limit,
        "pages": (total_count + limit - 1) // limit if total_count > 0 else 1,
    }


@router.get("/admin/submissions/{submission_id}")
async def get_contact_submission_detail(
    submission_id: str,
    admin: AdminUser = Depends(require_admin(
        AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.staff,
        AdminUserRole.support_agent, AdminUserRole.analyst
    )),
    db: Session = Depends(get_db),
):
    """Retrieve full submission detail, audit notes, and communication history."""
    sub = db.query(ContactSubmission).filter(
        or_(ContactSubmission.id == submission_id, ContactSubmission.submission_reference == submission_id)
    ).first()
    if not sub:
        raise HTTPException(status_code=404, detail={"error": {"code": "NOT_FOUND", "message": "Submission not found."}})
    return _serialize_submission(sub, include_internal=True)


@router.patch("/admin/submissions/{submission_id}")
async def update_contact_submission(
    submission_id: str,
    body: ContactUpdateRequest,
    admin: AdminUser = Depends(require_admin(
        AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.staff, AdminUserRole.support_agent
    )),
    db: Session = Depends(get_db),
):
    """Update status, priority, or assigned admin."""
    sub = db.query(ContactSubmission).filter(
        or_(ContactSubmission.id == submission_id, ContactSubmission.submission_reference == submission_id)
    ).first()
    if not sub:
        raise HTTPException(status_code=404, detail={"error": {"code": "NOT_FOUND", "message": "Submission not found."}})

    if body.status is not None:
        sub.status = body.status
    if body.priority is not None:
        sub.priority = body.priority
    if body.assigned_admin_id is not None:
        sub.assigned_admin_id = body.assigned_admin_id

    db.commit()
    db.refresh(sub)
    return _serialize_submission(sub, include_internal=True)


@router.post("/admin/submissions/{submission_id}/notes")
async def add_internal_note(
    submission_id: str,
    body: AddInternalNoteRequest,
    admin: AdminUser = Depends(require_admin(
        AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.staff, AdminUserRole.support_agent
    )),
    db: Session = Depends(get_db),
):
    """Append a private internal note visible only to administrators."""
    sub = db.query(ContactSubmission).filter(
        or_(ContactSubmission.id == submission_id, ContactSubmission.submission_reference == submission_id)
    ).first()
    if not sub:
        raise HTTPException(status_code=404, detail={"error": {"code": "NOT_FOUND", "message": "Submission not found."}})

    note_entry = {
        "id": str(datetime.now(timezone.utc).timestamp()),
        "admin_name": getattr(admin, "full_name", getattr(admin, "user_id", "Admin")),
        "admin_id": admin.id,
        "note": _clean_text(body.note),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    existing_notes = list(sub.internal_notes or [])
    existing_notes.append(note_entry)
    sub.internal_notes = existing_notes
    db.commit()
    db.refresh(sub)
    return {"success": True, "notes": sub.internal_notes}


@router.post("/admin/submissions/{submission_id}/respond")
async def record_response(
    submission_id: str,
    body: RecordResponseRequest,
    admin: AdminUser = Depends(require_admin(
        AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.staff, AdminUserRole.support_agent
    )),
    db: Session = Depends(get_db),
):
    """Record an official response sent to the submitter (e.g. via email or phone)."""
    sub = db.query(ContactSubmission).filter(
        or_(ContactSubmission.id == submission_id, ContactSubmission.submission_reference == submission_id)
    ).first()
    if not sub:
        raise HTTPException(status_code=404, detail={"error": {"code": "NOT_FOUND", "message": "Submission not found."}})

    resp_entry = {
        "channel": body.channel,
        "responder": getattr(admin, "full_name", getattr(admin, "user_id", "Admin")),
        "responder_id": admin.id,
        "summary": _clean_text(body.summary),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    existing_history = list(sub.response_history or [])
    existing_history.append(resp_entry)
    sub.response_history = existing_history
    if sub.status in ("new", "open", "in_progress"):
        sub.status = "responded"
    db.commit()
    db.refresh(sub)
    return {"success": True, "status": sub.status, "response_history": sub.response_history}


@router.post("/admin/submissions/{submission_id}/spam")
async def mark_as_spam(
    submission_id: str,
    admin: AdminUser = Depends(require_admin(
        AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.support_agent
    )),
    db: Session = Depends(get_db),
):
    """Mark a submission as spam."""
    sub = db.query(ContactSubmission).filter(
        or_(ContactSubmission.id == submission_id, ContactSubmission.submission_reference == submission_id)
    ).first()
    if not sub:
        raise HTTPException(status_code=404, detail={"error": {"code": "NOT_FOUND", "message": "Submission not found."}})

    sub.status = "spam"
    db.commit()
    db.refresh(sub)
    return {"success": True, "status": sub.status}
