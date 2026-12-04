import uuid
import datetime
from typing import List, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import UserFeedback
from backend.schemas import UserFeedbackCreate, UserFeedbackResponse
from backend.api.dependencies import get_optional_user, get_current_user
from backend.modules.identity.access import Principal, require_roles

router = APIRouter(prefix="/api/feedback", tags=["feedback"])


@router.post("", response_model=UserFeedbackResponse)
def submit_feedback(
    payload: UserFeedbackCreate,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Optional[Principal] = Depends(get_optional_user),
):
    """Submit user feedback, feature suggestions, bug reports, or content reviews."""
    if not payload.comment or not payload.comment.strip():
        raise HTTPException(status_code=400, detail="Feedback comment cannot be empty.")
    if len(payload.comment) > 4000:
        raise HTTPException(status_code=400, detail="Please keep feedback under 4000 characters.")
    # A child is recorded only when the sender is signed in (a visitor cannot name one).
    child_id = payload.child_id if current_user else None

    feedback_id = str(uuid.uuid4())
    feedback = UserFeedback(
        id=feedback_id,
        user_id=current_user.id if current_user else None,
        child_id=child_id,
        rating=max(1, min(5, payload.rating)),
        category=(payload.category or "general")[:50],
        comment=payload.comment.strip(),
        contact_email=((payload.contact_email or "").strip()[:255] or None)
        or (getattr(current_user, 'email', None) if current_user else None),
        grade=payload.grade,
        page=(payload.page or "").strip()[:200] or None,
        created_at=datetime.datetime.utcnow(),
    )
    db.add(feedback)
    db.commit()

    # Email the team after the reply has gone back, so sending never slows the parent down.
    from types import SimpleNamespace
    from backend.modules import feedback_alerts
    background.add_task(feedback_alerts.notify, SimpleNamespace(
        category=feedback.category, comment=feedback.comment, page=feedback.page, grade=feedback.grade,
        contact_email=feedback.contact_email, created_at=feedback.created_at))

    return UserFeedbackResponse(
        success=True,
        message="شكرًا لمشاركتك القيّمة! تم استلام ملاحظاتك بنجاح وسنعمل على تطوير التجربة التعليمية.",
        feedback_id=feedback_id,
    )


@router.get("")
def list_feedbacks(
    category: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    limit: int = Query(50, le=200),
    db: Session = Depends(get_db),
    actor: Principal = Depends(get_current_user),
):
    """Feedback sent from the app, newest first (status: new | fixed)."""
    require_roles(actor, ("admin", "school_admin"))
    query = db.query(UserFeedback).order_by(UserFeedback.created_at.desc())
    if category:
        query = query.filter(UserFeedback.category == category)
    if status == "fixed":
        query = query.filter(UserFeedback.status == "fixed")
    elif status == "new":
        query = query.filter((UserFeedback.status.is_(None)) | (UserFeedback.status != "fixed"))
    items = query.limit(limit).all()

    return [
        {
            "id": f.id,
            "user_id": f.user_id,
            "child_id": f.child_id,
            "rating": f.rating,
            "category": f.category,
            "comment": f.comment,
            "contact_email": f.contact_email,
            "grade": f.grade,
            "page": f.page,
            "status": f.status or "new",
            "resolved_at": f.resolved_at.isoformat() if f.resolved_at else None,
            "created_at": f.created_at.isoformat() if f.created_at else None,
        }
        for f in items
    ]


class FeedbackStatusUpdate(BaseModel):
    status: str


@router.post("/{feedback_id}/status")
def set_feedback_status(feedback_id: str, req: FeedbackStatusUpdate, db: Session = Depends(get_db),
                        actor: Principal = Depends(get_current_user)):
    """Mark a piece of feedback fixed, or back to new."""
    require_roles(actor, ("admin", "school_admin"))
    if req.status not in ("new", "fixed"):
        raise HTTPException(status_code=400, detail="Status must be new or fixed")
    item = db.query(UserFeedback).filter(UserFeedback.id == feedback_id).first()
    if item is None:
        raise HTTPException(status_code=404, detail="Feedback not found")
    item.status = "fixed" if req.status == "fixed" else None
    item.resolved_at = datetime.datetime.utcnow() if req.status == "fixed" else None
    db.commit()
    return {"success": True, "id": item.id, "status": item.status or "new"}
