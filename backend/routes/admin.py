from sqlalchemy.orm import Session
from backend.database import get_db
from backend.api.dependencies import get_current_user, get_optional_user
from backend.modules.identity.access import Principal, require_roles
"""HTTP adapter: request parsing, dependency injection, and service delegation."""
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from pydantic import BaseModel
from typing import List, Optional
from pathlib import Path
import shutil
from backend.models import Lesson, LessonVersion, ScannedPage
from backend.schemas import AdminAddTermRequest, AdminAddClassRequest, AdminAddLessonRequest, AdminUpdateEditionRequest
from fastapi.responses import FileResponse
from backend.modules.curriculum import authoring as service
from backend.modules.tutoring import assignments
from backend.modules.identity import admin_students, admin_parents
from backend.modules.billing import admin_payments
from backend.modules import school
from backend.schemas import ClassCreateRequest, ClassMembershipRequest, TutorClassRequest
from backend.redis_client import invalidate_lesson_cache, invalidate_school_cache
router = APIRouter(prefix='/api/admin', tags=['Content Administration & Scaling'])

@router.post('/schools/classes')
def create_school_class(payload: ClassCreateRequest, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin', 'school_admin'))
    return school.create_class(payload, db=db, actor=actor)

@router.get('/schools/classes')
def list_school_classes(school_id: str | None = None, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin', 'school_admin', 'tutor'))
    return school.list_classes(school_id=school_id, db=db, actor=actor)

@router.put('/schools/classes/{class_id}/active')
def set_school_class_active(class_id: str, active: bool, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin', 'school_admin'))
    return school.set_class_active(class_id, active, db=db, actor=actor)

@router.post('/schools/classes/{class_id}/learners')
def enroll_learner(class_id: str, payload: ClassMembershipRequest, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin', 'school_admin'))
    return school.enroll(class_id, payload.child_id, db=db, actor=actor)

@router.post('/schools/classes/{class_id}/bulk-enroll')
def bulk_enroll_learners(
    class_id: str,
    payload: dict,
    db: Session = Depends(get_db),
    actor: Principal = Depends(get_current_user)
):
    """
    Asynchronously enroll a batch of students into a class via background worker.
    Prevents long database transaction locks when onboarding school grade cohorts.
    """
    require_roles(actor, ('admin', 'school_admin'))
    from backend.modules.identity.access import require_class_scope
    school_class = require_class_scope(db, actor, class_id)
    learner_ids = payload.get("learner_ids", [])
    if not learner_ids:
        raise HTTPException(status_code=400, detail="learner_ids list cannot be empty")
    from backend.tasks.queue import enqueue_task
    task = enqueue_task(
        task_type="bulk_enroll_learners",
        params={
            "class_id": class_id,
            "learner_ids": learner_ids,
            "actor_id": actor.id,
            "actor_school_id": actor.school_id,
            "actor_role": actor.role
        },
        actor_id=actor.id,
        school_id=school_class.school_id
    )
    return {
        "task_id": task.id,
        "status": task.status,
        "class_id": class_id,
        "total_learners": len(learner_ids),
        "poll_url": f"/api/tasks/{task.id}"
    }

@router.delete('/schools/classes/{class_id}/learners/{child_id}')
def remove_learner(class_id: str, child_id: str, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin', 'school_admin'))
    return school.remove(class_id, child_id, db=db, actor=actor)

@router.get('/schools/classes/{class_id}/roster')
def class_roster(class_id: str, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin', 'school_admin', 'tutor'))
    return school.roster(class_id, db=db, actor=actor)

@router.post('/schools/classes/{class_id}/tutors')
def assign_class_tutor(class_id: str, payload: TutorClassRequest, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin', 'school_admin'))
    return school.assign_tutor(class_id, payload.tutor_id, db=db, actor=actor)

@router.delete('/schools/classes/{class_id}/tutors/{tutor_id}')
def unassign_class_tutor(class_id: str, tutor_id: str, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin', 'school_admin'))
    return school.unassign_tutor(class_id, tutor_id, db=db, actor=actor)

@router.get('/schools/classes/{class_id}/audit-log')
def class_audit_log(class_id: str, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin', 'school_admin'))
    return school.get_audit_events(class_id=class_id, db=db, actor=actor)

@router.get('/tutors/{tutor_id}/classes')
def tutor_classes(tutor_id: str, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin', 'school_admin', 'tutor'))
    if actor.role == 'tutor' and actor.id != tutor_id:
        raise HTTPException(status_code=403, detail='Mentors may view only their own classes')
    return school.tutor_classes(tutor_id, db=db, actor=actor)

@router.post('/curriculum-upload')
def upload_curriculum_pdf(
    file: UploadFile = File(...),
    grade: Optional[int] = Form(None),
    term: Optional[int] = Form(None),
    start_page: int = Form(1),
    page_count: Optional[int] = Form(None),
    actor: Principal = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Stage a textbook PDF for OCR and enqueue background OCR processing; restricted to Super Admins."""
    require_roles(actor, ('admin',))
    filename = Path(file.filename or '').name
    if not filename.lower().endswith('.pdf'):
        raise HTTPException(status_code=400, detail='Only PDF files are accepted')
    # Auto-detect grade and term from filename if not explicitly supplied
    import re
    if grade is None:
        g_match = re.search(r'(?:grade|gr|g|class|cls)[\s_-]?(\d+)', filename, re.IGNORECASE)
        grade = int(g_match.group(1)) if g_match else 5
    if term is None:
        t_match = re.search(r'(?:term|vol|t)[\s_-]?(\d+)', filename, re.IGNORECASE)
        term = int(t_match.group(1)) if t_match else 1

    book_edition_id = f"moe_gr{grade}_vol{term}_2023"

    # Keep the PDF in the content folder (the persistent volume in production), one file per
    # edition, so it survives redeploys and can be processed again.
    from backend.config import content_root
    upload_dir = content_root() / 'uploads'
    upload_dir.mkdir(parents=True, exist_ok=True)
    target = upload_dir / f'{book_edition_id}.pdf'
    with target.open('wb') as output:
        shutil.copyfileobj(file.file, output)

    # Auto-detect total page count from PDF if not provided
    if not page_count:
        try:
            import pypdf
            reader = pypdf.PdfReader(target)
            page_count = len(reader.pages)
        except Exception:
            page_count = 10

    from backend.models import BookEdition
    edition = db.query(BookEdition).filter(BookEdition.id == book_edition_id).first()
    if not edition:
        edition = BookEdition(
            id=book_edition_id,
            title=f"اللغة العربية - الصف {grade} - الجزء {term}",
            series_name="العربية تجمعنا",
            volume=term,
            academic_year="2023-2024",
            total_pages=page_count or 120
        )
        db.add(edition)
        db.commit()

    from backend.tasks.queue import enqueue_task
    task = enqueue_task(
        task_type="process_textbook_ocr",
        params={
            "pdf_path": str(target),
            "book_edition_id": book_edition_id,
            "grade": grade,
            "term": term,
            "start_page": start_page,
            "page_count": page_count
        },
        actor_id=actor.id
    )
    return {
        "filename": filename,
        "path": str(target),
        "status": "processing_ocr",
        "book_edition_id": book_edition_id,
        "grade": grade,
        "term": term,
        "page_count": page_count,
        "task_id": task.id,
        "poll_url": f"/api/tasks/{task.id}"
    }

@router.post('/textbooks/read-pages')
def read_all_textbook_pages(db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Queue page reading for every uploaded textbook with pages failed or not yet read."""
    require_roles(actor, ('admin',))
    from backend.modules.curriculum.content_progress import content_progress
    from backend.modules.curriculum.page_reading import queue_all_book_reads
    cells = [cell for row in content_progress(db)["grades"] for cell in row["terms"]]
    return queue_all_book_reads(cells, actor.id)

class DraftFromBookRequest(BaseModel):
    grade: Optional[int] = None
    term: Optional[int] = None

@router.post('/textbooks/draft-from-book')
def draft_from_book(req: DraftFromBookRequest, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """AI-draft from the read textbook pages every lesson not yet drafted from them (one term, or all).
    Drafts wait for teacher review; the lessons learners see stay live until a draft is published."""
    require_roles(actor, ('admin',))
    import os
    if not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")):
        raise HTTPException(status_code=503, detail='GEMINI_API_KEY is not configured')
    from backend.modules.curriculum.content_progress import content_progress
    from backend.modules.curriculum.page_reading import queue_drafts
    cells = [cell for row in content_progress(db)["grades"] for cell in row["terms"]]
    if req.grade is not None or req.term is not None:
        cells = [cell for cell in cells if (cell["grade"], cell["term"]) == (req.grade, req.term)]
        if not cells:
            raise HTTPException(status_code=400, detail='grade must be 1-12 and term 1-3')
        if not cells[0]["draft_lesson_ids"] and not cells[0]["drafting_queued"]:
            raise HTTPException(status_code=409, detail='Nothing to draft: read the book pages first, or every lesson is already drafted from the book')
        if cells[0]["drafting_queued"]:
            raise HTTPException(status_code=409, detail='This term is already being drafted')
    return queue_drafts(cells, actor.id)

@router.post('/textbooks/{edition_id}/read-pages')
def read_textbook_pages(edition_id: str, actor: Principal = Depends(get_current_user)):
    """Read the unread and failed pages of one uploaded textbook, from the PDF already stored."""
    require_roles(actor, ('admin',))
    from backend.modules.curriculum.page_reading import books_being_read, queue_book_read
    if edition_id in books_being_read():
        raise HTTPException(status_code=409, detail='This book is already being read')
    try:
        return queue_book_read(edition_id, actor.id)
    except LookupError:
        raise HTTPException(status_code=404, detail='No uploaded PDF for this book: upload it in Upload & OCR first')

@router.get('/curriculum-review')
def curriculum_review(term: int | None = None, grade: int | None = None, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin',))
    query = db.query(Lesson)
    if grade is not None:
        query = query.filter(Lesson.grade == grade)
    if term in (1, 2, 3):
        query = query.filter(Lesson.term == term)
    lessons = query.order_by(Lesson.grade, Lesson.term, Lesson.lesson_order).all()
    from backend.modules.curriculum.book_restructure import STAGED, promote_ready_terms, staged_progress, version_states
    # A term whose new chapters are all published but didn't switch (e.g. published by a rollback): switch it now.
    switched = []
    for g, t in {(l.grade, l.term) for l in lessons if l.status == STAGED}:
        switched += promote_ready_terms(db.connection(), grade=g, term=t)
    if switched:
        db.commit()
        for l in lessons:
            if (l.grade, l.term) in switched:
                invalidate_lesson_cache(l.id, grade=l.grade, term=l.term)
        db.expire_all()
        lessons = query.order_by(Lesson.grade, Lesson.term, Lesson.lesson_order).all()
    states = version_states(db, [l.id for l in lessons])
    progress = {key: staged_progress(db, *key) for key in {(l.grade, l.term) for l in lessons if l.status == STAGED}}
    return [{"id": l.id, "grade": l.grade, "term": l.term, "title_ar": l.title_ar, "title_en": l.title_en,
             "start_page": l.start_page, "status": l.status,
             # The chapter's best version: published, approved (needs Publish), content_pending (needs approval) or none.
             "version_state": states.get(l.id, "none"),
             # For a staged chapter: how many of its term's new chapters have a published version.
             "term_switch": progress.get((l.grade, l.term)) if l.status == STAGED else None,
             "pages": [{"pdf_page": p.pdf_page, "ocr_text_ar": p.ocr_text_ar, "review_status": p.review_status}
                       for p in db.query(ScannedPage).filter(ScannedPage.book_edition_id.in_([f"moe_gr{l.grade}_vol{l.term}_2023", f"moe_gr{l.grade}_vol{l.term}"]), ScannedPage.pdf_page >= l.start_page, ScannedPage.pdf_page < l.start_page + 10).order_by(ScannedPage.pdf_page).all()]}
            for l in lessons]

@router.put('/curriculum-review/{lesson_id}/status')
def update_curriculum_status(lesson_id: str, status: str, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin',))
    if status not in ('content_pending', 'published'):
        raise HTTPException(status_code=400, detail='status must be content_pending or published')
    lesson = db.get(Lesson, lesson_id)
    if not lesson:
        raise HTTPException(status_code=404, detail='lesson not found')
    from backend.modules.curriculum.book_restructure import is_hidden
    if is_hidden(lesson):
        raise HTTPException(status_code=409, detail='This chapter is part of a term being re-cut to match the book; '
                                                    'it goes live when every new chapter of the term is published')
    if status == 'published':
        active = db.query(LessonVersion).filter(LessonVersion.lesson_id == lesson_id, LessonVersion.is_active == True, LessonVersion.status == 'published').first()
        if active is None:
            raise HTTPException(status_code=409, detail='Approve and publish a lesson version before publishing this lesson')
    lesson.status = status
    db.commit()
    invalidate_lesson_cache(lesson_id, grade=lesson.grade, term=lesson.term)
    return {"id": lesson.id, "status": lesson.status}

@router.post('/lessons/{lesson_id}/versions/{version_id}/approve')
def approve_lesson_version(lesson_id: str, version_id: str, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin',))
    return service.approve_lesson_version(lesson_id, version_id, db=db, actor=actor)

@router.post('/lessons/{lesson_id}/versions/{version_id}/publish')
def publish_lesson_version(lesson_id: str, version_id: str, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin',))
    result = service.publish_lesson_version(lesson_id, version_id, db=db, actor=actor)
    lesson = db.get(Lesson, lesson_id)
    from backend.modules.curriculum.book_restructure import is_hidden
    if lesson and not is_hidden(lesson):
        lesson.status = 'published'
        db.commit()
        invalidate_lesson_cache(lesson_id, grade=lesson.grade, term=lesson.term)
    return result


@router.get('/tutor-assignments')
def list_tutor_assignments(actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    return assignments.list_assignments(actor=actor, db=db)


@router.get('/tutor-assignment-options')
def tutor_assignment_options(actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    return assignments.assignment_options(actor=actor, db=db)


@router.put('/tutor-assignments/{tutor_id}/{child_id}')
def assign_tutor(tutor_id: str, child_id: str, actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    return assignments.set_assignment(tutor_id, child_id, actor=actor, db=db)


@router.delete('/tutor-assignments/{tutor_id}/{child_id}')
def unassign_tutor(tutor_id: str, child_id: str, actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    return assignments.revoke_assignment(tutor_id, child_id, actor=actor, db=db)

class AdminStudentGradeRequest(BaseModel):
    grade: int


class AdminStudentCreateRequest(BaseModel):
    parent_email: str
    name: str
    grade: int
    school_name: Optional[str] = None
    gender: Optional[str] = None
    age: Optional[int] = None
    access_pin: Optional[str] = None


class AdminStudentUpdateRequest(BaseModel):
    name: Optional[str] = None
    grade: Optional[int] = None
    school_name: Optional[str] = None
    gender: Optional[str] = None
    age: Optional[int] = None
    access_pin: Optional[str] = None


@router.get('/students')
def search_students(q: Optional[str] = None, actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    return admin_students.search_students(q, actor=actor, db=db)


@router.post('/students')
def create_student(payload: AdminStudentCreateRequest, actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    return admin_students.create_student(payload, actor=actor, db=db)


@router.patch('/students/{child_id}')
def update_student(child_id: str, payload: AdminStudentUpdateRequest, actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    return admin_students.update_student(child_id, payload, actor=actor, db=db)


@router.delete('/students/{child_id}')
def delete_student(child_id: str, actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    return admin_students.delete_student(child_id, actor=actor, db=db)


class AdminGrantTermsRequest(BaseModel):
    grade: int
    terms: List[int]
    note: str


@router.post('/students/{child_id}/grant-terms')
def grant_student_terms(child_id: str, payload: AdminGrantTermsRequest, actor: Principal = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    """Unlock terms for a learner without payment (school deals, staff, store-review demo); logged."""
    return admin_students.grant_terms(child_id, payload.grade, payload.terms, payload.note, actor=actor, db=db)


@router.put('/students/{child_id}/grade')
def set_student_grade(child_id: str, payload: AdminStudentGradeRequest, actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    return admin_students.set_student_grade(child_id, payload.grade, actor=actor, db=db)

class AdminParentCreateRequest(BaseModel):
    email: str
    password: str
    full_name: Optional[str] = None
    phone_number: Optional[str] = None


class AdminParentUpdateRequest(BaseModel):
    email: Optional[str] = None
    full_name: Optional[str] = None
    phone_number: Optional[str] = None
    password: Optional[str] = None
    weekly_report_email: Optional[bool] = None


@router.get('/parents')
def list_parents(
    q: Optional[str] = None, students: Optional[str] = None, offset: int = 0, limit: int = 100,
    actor: Principal = Depends(get_current_user), db: Session = Depends(get_db),
):
    return admin_parents.list_parents(q, actor=actor, db=db, students=students, offset=offset, limit=limit)


@router.post('/parents')
def create_parent(payload: AdminParentCreateRequest, actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    return admin_parents.create_parent(payload, actor=actor, db=db)


@router.get('/parents/{parent_id}')
def get_parent(parent_id: str, actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    return admin_parents.get_parent(parent_id, actor=actor, db=db)


@router.patch('/parents/{parent_id}')
def update_parent(parent_id: str, payload: AdminParentUpdateRequest, actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    return admin_parents.update_parent(parent_id, payload, actor=actor, db=db)


@router.delete('/parents/{parent_id}')
def delete_parent(parent_id: str, actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    return admin_parents.delete_parent(parent_id, actor=actor, db=db)


@router.get('/payments')
def list_payments(
    q: Optional[str] = None, method: Optional[str] = None, status: Optional[str] = None,
    parent_id: Optional[str] = None, days: Optional[int] = None,
    actor: Principal = Depends(get_current_user), db: Session = Depends(get_db),
):
    return admin_payments.list_payments(actor=actor, db=db, q=q, method=method, status=status, parent_id=parent_id, days=days)


@router.get('/promo-codes')
def list_promo_codes(actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    from backend.modules.billing import admin_promos
    return admin_promos.list_promos(actor=actor, db=db)


@router.post('/promo-codes')
def create_promo_code(payload: dict, actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    from backend.modules.billing import admin_promos
    return admin_promos.create_promo(payload, actor=actor, db=db)


@router.patch('/promo-codes/{promo_id}')
def update_promo_code(promo_id: str, payload: dict, actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    from backend.modules.billing import admin_promos
    return admin_promos.update_promo(promo_id, payload, actor=actor, db=db)


@router.get('/stored-answers')
def list_stored_answers(actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    """Question papers whose answers are stored and reused for identical uploads (no AI cost)."""
    require_roles(actor, ('admin',))
    from backend.modules.tutoring import caching
    return caching.list_cached_papers(db)


@router.get('/stored-answers/{paper_id}')
def get_stored_answers(paper_id: int, actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    """One stored paper's questions and answers, to check them before clearing."""
    require_roles(actor, ('admin',))
    from backend.modules.tutoring import caching
    detail = caching.get_cached_paper_detail(db, paper_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Stored answers not found (they may already have been cleared)")
    return detail


@router.delete('/stored-answers/{paper_id}')
def clear_stored_answers(paper_id: int, actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    """Clear one paper's stored answers: its next upload is read again by the AI."""
    require_roles(actor, ('admin',))
    from backend.modules.tutoring import caching
    from backend.observability import audit_event
    deleted = caching.clear_cached_papers(db, paper_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Stored answers not found (they may already have been cleared)")
    audit_event("admin.stored_answers_cleared", user_id=actor.id, paper_id=paper_id, deleted=deleted)
    return {"deleted": deleted}


@router.delete('/stored-answers')
def clear_all_stored_answers(confirm: str = "", actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    """Clear every stored paper answer; requires ?confirm=all so it can't happen by accident."""
    require_roles(actor, ('admin',))
    if confirm != "all":
        raise HTTPException(status_code=400, detail="Add ?confirm=all to clear every stored answer")
    from backend.modules.tutoring import caching
    from backend.observability import audit_event
    deleted = caching.clear_cached_papers(db)
    audit_event("admin.stored_answers_cleared", user_id=actor.id, paper_id="all", deleted=deleted)
    return {"deleted": deleted}


@router.get('/subscriptions')
def list_subscriptions(actor: Principal = Depends(get_current_user), db: Session = Depends(get_db)):
    """Every auto-renewing subscription with its family, plan, status and next renewal."""
    require_roles(actor, ('admin',))
    from backend.modules.billing import subscriptions
    return subscriptions.list_all(db)


@router.get('/export/{kind}')
def export_table(
    kind: str, q: Optional[str] = None, students: Optional[str] = None, method: Optional[str] = None,
    status: Optional[str] = None, parent_id: Optional[str] = None, days: Optional[int] = None,
    actor: Principal = Depends(get_current_user), db: Session = Depends(get_db),
):
    """All students / parents / payments matching the filters, as columns + rows for Excel or PDF export."""
    from backend.modules import admin_export
    filters = {"q": q, "students": students, "method": method, "status": status, "parent_id": parent_id, "days": days}
    return admin_export.export_table(kind, filters, actor=actor, db=db)


def _ai_models() -> dict:
    import os
    from backend.modules.tutoring.assistant import GEMINI_MODEL
    return {"assistant": GEMINI_MODEL, "drafting": os.getenv("FAHIM_DRAFT_MODEL") or GEMINI_MODEL}


@router.get('/upgrade-report')
def upgrade_report(days: int = 30, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Which upgrade prompts are shown, clicked and lead to payments (last `days` days)."""
    require_roles(actor, ('admin',))
    from backend.modules.billing import upgrade_tracking
    return upgrade_tracking.report(db, days=max(1, min(int(days), 365)))


@router.get('/system-health')
def system_health(actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin',))
    from backend import alerts
    from backend.redis_client import cache_get
    from backend.database import engine
    from backend.migrations import missing_columns, stricter_columns
    try:
        with engine.connect() as conn:
            schema = {"missing_columns": [f"{table}.{column.name}" for table, column in missing_columns(conn)],
                      "stricter_columns": [f"{table}.{column.name}" for table, column in stricter_columns(conn)]}
    except Exception as exc:
        schema = {"missing_columns": [], "error": f"{type(exc).__name__}: {exc}"[:300]}
    return {
        **alerts.status_report(),
        "schema": schema,
        "models": _ai_models(),
        "last_gemini_check": cache_get("scheduler:last:gemini_probe"),
        "last_ai_feature_check": cache_get("scheduler:last:ai_feature_check"),
        "last_weekly_reports": cache_get("scheduler:last:weekly_reports"),
        "last_demo_cleanup": cache_get("scheduler:last:demo_cleanup"),
        "ai": _ai_section(),
    }


def _ai_section():
    from backend.ai import gateway, usage
    try:
        return {"providers": gateway.status(), "usage": usage.report()}
    except Exception as exc:
        return {"providers": [], "usage": None, "error": f"{type(exc).__name__}: {exc}"[:300]}


@router.post('/system-health/check-gemini')
def check_gemini(actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin',))
    from backend import scheduler
    return scheduler.run_gemini_probe()


@router.post('/system-health/check-ai-features')
def check_ai_features(actor: Principal = Depends(get_current_user)):
    """Run the daily AI feature check now (no alert email: the admin sees the result on screen)."""
    require_roles(actor, ('admin',))
    from backend.ai.feature_check import run_feature_check
    return run_feature_check(alert=False)


@router.post('/system-health/test-alert')
def send_test_alert(actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin',))
    from backend import alerts
    return alerts.send_alert(
        "server",
        "[JISR alert] Test alert",
        "This is a test alert from Admin > System health. If you received it, failure alerts will reach you.",
    )


@router.post('/system-health/send-weekly-reports')
def send_weekly_reports_now(actor: Principal = Depends(get_current_user)):
    """Send this week's progress email now to every opted-in parent who hasn't had it yet."""
    require_roles(actor, ('admin',))
    from backend import scheduler
    return scheduler.run_weekly_reports()


@router.post('/system-health/remove-demo-accounts')
def remove_demo_accounts_now(actor: Principal = Depends(get_current_user)):
    """Delete the demo and sign-up test accounts now (admins are never removed)."""
    require_roles(actor, ('admin',))
    from backend import scheduler
    return scheduler.run_demo_cleanup()


@router.get('/content-progress')
def get_content_progress(db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Per grade and term: book uploaded, pages read, lessons drafted and published."""
    require_roles(actor, ('admin',))
    from backend.modules.curriculum.content_progress import content_progress
    return content_progress(db)


@router.get('/coverage-report')
def get_coverage_report():
    """Coverage report for whole-book content and pronunciation targets (Section 11)."""
    return service.get_coverage_report()

@router.get('/quality-report')
def get_quality_report(db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Run pre-publication OCR, translation, duplication, and boundary checks."""
    require_roles(actor, ('admin',))
    return service.get_quality_report(db=db)

@router.get('/page-reread/status')
def page_reread_status(db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Progress of re-reading the scanned pages from their images (counts by outcome)."""
    require_roles(actor, ('admin',))
    from sqlalchemy import func
    from backend.models import ScannedPage
    from backend.modules.curriculum.page_reread import pending
    rows = db.query(ScannedPage.reread_status, func.count(ScannedPage.id)).group_by(ScannedPage.reread_status).all()
    return {"by_outcome": {(status or "not_yet"): count for status, count in rows}, "remaining": pending(db).count()}

@router.get('/page-reread/books')
def page_reread_books(db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Every scanned book with its pages per re-read outcome."""
    require_roles(actor, ('admin', 'tutor'))
    from backend.modules.curriculum.page_reread import books_summary
    return {"books": books_summary(db)}

@router.get('/page-reread/pages')
def page_reread_pages(edition_id: Optional[str] = None, outcome: Optional[str] = None, free_only: bool = False,
                      limit: int = 200, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Scanned pages with their re-read outcome (filter by book, outcome, free first chapter)."""
    require_roles(actor, ('admin', 'tutor'))
    from backend.modules.curriculum.page_reread import list_pages
    return {"pages": list_pages(db, edition_id=edition_id, outcome=outcome, free_only=free_only, limit=limit)}

@router.get('/page-reread/{edition_id}/{pdf_page}')
def page_reread_page(edition_id: str, pdf_page: int, db: Session = Depends(get_db),
                     actor: Principal = Depends(get_current_user)):
    """One page: its current text, the text it had before it was re-read, and its outcome."""
    require_roles(actor, ('admin', 'tutor'))
    from backend.modules.curriculum.page_reread import page_detail
    found = page_detail(db, edition_id, pdf_page)
    if found is None:
        raise HTTPException(status_code=404, detail='This page has no stored text')
    return found

@router.post('/page-reread/{edition_id}/{pdf_page}/run')
def page_reread_run(edition_id: str, pdf_page: int, force: bool = False, db: Session = Depends(get_db),
                    actor: Principal = Depends(get_current_user)):
    """Re-read one page from its image now."""
    require_roles(actor, ('admin',))
    from backend.ai.errors import AIUnavailable
    from backend.modules.curriculum.page_reread import page_detail, reread_now
    current = page_detail(db, edition_id, pdf_page)
    if current is None:
        raise HTTPException(status_code=404, detail='This page has no stored text')
    if current["outcome"] == "teacher_checked" and not force:
        raise HTTPException(status_code=409, detail='A teacher has checked this page; re-read it only if you are sure (force)')
    try:
        outcome = reread_now(db, edition_id, pdf_page)
    except AIUnavailable as exc:
        raise HTTPException(status_code=503, detail=f'The AI is not available right now: {exc}')
    return {"success": True, "outcome": outcome, "page": page_detail(db, edition_id, pdf_page)}

class PageRereadBulk(BaseModel):
    edition_id: Optional[str] = None
    outcome: Optional[str] = None
    free_only: bool = False
    include_checked: bool = False
    # Exactly these pages (ticked on the screen) instead of the filters; ticked teacher-checked
    # pages are included, the admin chose them.
    pages: Optional[List[dict]] = None


@router.post('/page-reread/run-listed')
def page_reread_run_listed(req: PageRereadBulk, db: Session = Depends(get_db),
                           actor: Principal = Depends(get_current_user)):
    """Re-read every page the screen lists (same filters) now, in the background.

    Teacher-checked pages are included only when include_checked is set."""
    require_roles(actor, ('admin',))
    from backend.database import SessionLocal
    from backend.modules.curriculum.page_reread import list_pages, start_run
    if req.pages is not None:
        if len(req.pages) > 1000:
            raise HTTPException(status_code=400, detail='Re-read at most 1000 pages at a time')
        try:
            pages = [(str(p["edition_id"]), int(p["pdf_page"])) for p in req.pages]
        except (KeyError, TypeError, ValueError):
            raise HTTPException(status_code=400, detail='Each page needs edition_id and pdf_page')
    else:
        rows = list_pages(db, edition_id=req.edition_id, outcome=req.outcome, free_only=req.free_only, limit=1000)
        pages = [(p["edition_id"], p["pdf_page"]) for p in rows
                 if req.include_checked or p["outcome"] != "teacher_checked"]
    if not pages:
        return {"success": True, "started": False, "pages": 0}
    if not start_run(pages, SessionLocal):
        raise HTTPException(status_code=409, detail='A re-reading run is already going; wait for it to finish')
    return {"success": True, "started": True, "pages": len(pages)}


@router.get('/page-reread/run-listed')
def page_reread_run_state(actor: Principal = Depends(get_current_user)):
    """Progress of the current (or last) re-read-now run."""
    require_roles(actor, ('admin', 'tutor'))
    from backend.modules.curriculum.page_reread import run_state
    return run_state()


@router.post('/page-reread/{edition_id}/{pdf_page}/restore')
def page_reread_restore(edition_id: str, pdf_page: int, db: Session = Depends(get_db),
                        actor: Principal = Depends(get_current_user)):
    """Put back a page's text from before it was re-read."""
    require_roles(actor, ('admin',))
    from backend.modules.curriculum.page_reread import restore_original
    if not restore_original(db, edition_id, pdf_page):
        raise HTTPException(status_code=404, detail='This page has no earlier text to restore')
    return {"success": True, "edition_id": edition_id, "pdf_page": pdf_page}

@router.get('/ocr-page/{pdf_page}')
def get_ocr_page(pdf_page: int, edition_id: str | None = None, child_id: Optional[str] = None,
                 db: Session = Depends(get_db), actor: Optional[Principal] = Depends(get_optional_user)):
    """Fetch OCR transcription, image reference, and confidence for a book page.

    Read & Decode: each book's free first chapter (Term 1) is open to everyone, visitors
    included; the rest of a book opens with that term unlocked (402 otherwise). Page images
    stay public (scans of the published Ministry books)."""
    from backend.modules.curriculum.access import reader_page_allowed
    if not reader_page_allowed(db, actor, edition_id, pdf_page, child_id):
        raise HTTPException(status_code=402, detail='This page is in a locked chapter. Chapter 1 is free; unlock the term to read the rest.')
    return service.get_ocr_page(pdf_page=pdf_page, edition_id=edition_id, db=db)

class SolveQuestionPayload(BaseModel):
    question_ar: str
    context_ar: str | None = None
    grade: int | None = 6

@router.post('/solve-question')
def solve_curriculum_question(payload: SolveQuestionPayload, actor: Principal = Depends(get_current_user)):
    """Generate or retrieve a verified model answer with Arabic (vowels), Arabzi, and English."""
    require_roles(actor, ('admin', 'school_admin', 'tutor'))
    return service.solve_curriculum_question(
        question_ar=payload.question_ar,
        context_ar=payload.context_ar,
        grade=payload.grade
    )

@router.get('/page-image/{pdf_page}')
def get_page_image(pdf_page: int, edition_id: str | None = None):
    """Serve authentic scanned book page image from sample cache or edition subfolder."""
    return FileResponse(service.get_page_image(pdf_page=pdf_page, edition_id=edition_id), media_type='image/png')

class PageReviewRequest(BaseModel):
    note: Optional[str] = None
    corrected_text: Optional[str] = None


@router.post('/pages/{edition_id}/{pdf_page}/teacher-review')
def teacher_review_page(edition_id: str, pdf_page: int, req: PageReviewRequest, db: Session = Depends(get_db),
                        actor: Principal = Depends(get_current_user)):
    """Record that a teacher checked a textbook page's text against the scan, with any correction."""
    require_roles(actor, ('admin', 'tutor'))
    from backend.modules.curriculum.page_review import mark_page_reviewed
    return mark_page_reviewed(db, edition_id, pdf_page, actor_id=actor.id, note=req.note or "",
                              corrected_text=req.corrected_text)


class PageRef(BaseModel):
    edition_id: str
    pdf_page: int


class BulkPageReviewRequest(BaseModel):
    pages: List[PageRef]
    note: Optional[str] = None


@router.post('/pages/teacher-review')
def teacher_review_pages(req: BulkPageReviewRequest, db: Session = Depends(get_db),
                         actor: Principal = Depends(get_current_user)):
    """Approve several pages at once (each checked against its scan), as one teacher sign-off each."""
    require_roles(actor, ('admin', 'tutor'))
    from backend.errors import ApplicationError
    from backend.modules.curriculum.page_review import mark_page_reviewed
    if not req.pages:
        raise HTTPException(status_code=400, detail='Choose at least one page')
    if len(req.pages) > 500:
        raise HTTPException(status_code=400, detail='Approve at most 500 pages at a time')
    approved, missing = 0, []
    for ref in req.pages:
        try:
            mark_page_reviewed(db, ref.edition_id, ref.pdf_page, actor_id=actor.id, note=req.note or "")
            approved += 1
        except ApplicationError:
            missing.append({"edition_id": ref.edition_id, "pdf_page": ref.pdf_page})
    return {"success": True, "approved": approved, "missing": missing}


class TranslationCorrection(BaseModel):
    english: str


@router.get('/translations')
def list_translations(q: str = '', source: str = '', limit: int = 50, offset: int = 0,
                      db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Saved English of textbook lines, searchable by Arabic (marks ignored) or English."""
    require_roles(actor, ('admin', 'tutor'))
    from backend.modules.curriculum.translation_admin import search
    return search(db, q=q, source=source, limit=limit, offset=offset)


@router.put('/translations/{key}')
def correct_translation(key: str, req: TranslationCorrection, db: Session = Depends(get_db),
                        actor: Principal = Depends(get_current_user)):
    """A teacher's English for a line: shown from now on, never overwritten by the machine."""
    require_roles(actor, ('admin', 'tutor'))
    from backend.modules.curriculum.translation_admin import correct
    return correct(db, key, req.english, actor.id)


@router.post('/translations/{key}/undo')
def undo_translation(key: str, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Put the machine's English back for a corrected line."""
    require_roles(actor, ('admin', 'tutor'))
    from backend.modules.curriculum.translation_admin import undo
    return undo(db, key, actor.id)


@router.get('/word-glosses')
def word_gloss_queue(status: str = 'pending', q: str = '', limit: int = 50, offset: int = 0,
                     db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Word meanings waiting for (or done with) a teacher's review."""
    require_roles(actor, ('admin', 'tutor'))
    from backend.modules.curriculum.word_review import list_queue
    return list_queue(db, status=status, q=q, limit=limit, offset=offset)


class WordReviewRequest(BaseModel):
    word: str
    action: str
    translation: Optional[str] = None
    part_of_speech: Optional[str] = None
    note: Optional[str] = None
    current: Optional[str] = None
    source: Optional[str] = None


@router.post('/word-glosses/review')
def review_word_gloss(req: WordReviewRequest, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """A teacher approves, corrects or rejects a word's English meaning (built-in or AI)."""
    require_roles(actor, ('admin', 'tutor'))
    from backend.modules.curriculum.word_review import review_word
    return review_word(db, word=req.word, action=req.action, actor_id=actor.id, translation=req.translation or "",
                       part_of_speech=req.part_of_speech or "", note=req.note or "", current=req.current or "",
                       source=req.source or "")


@router.get('/textbook-library')
def get_textbook_library(db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """List all 30 CBSE Curriculum textbook volumes with indexing, page counts, and rendering telemetry."""
    require_roles(actor, ('admin', 'school_admin', 'tutor'))
    return service.get_textbook_library(db=db)

@router.get('/textbook-pages/{edition_id}')
def get_textbook_pages(edition_id: str, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """List all scanned pages with OCR text preview and high-res image references for an edition."""
    require_roles(actor, ('admin', 'school_admin', 'tutor'))
    return service.get_textbook_pages(edition_id=edition_id, db=db)

@router.post('/add-term')
def add_term(req: AdminAddTermRequest, db: Session=Depends(get_db), actor: Principal=Depends(get_current_user)):
    """
    ADD_TERM mode:
    Configures a new term container with price (e.g. USD 33).
    """
    require_roles(actor, ('admin',))
    return service.add_term(req=req, db=db)

@router.post('/add-class')
def add_class(req: AdminAddClassRequest, db: Session=Depends(get_db), actor: Principal=Depends(get_current_user)):
    """
    ADD_CLASS mode:
    Creates a new Grade/Class container (e.g. Class 6) without editing application code.
    """
    require_roles(actor, ('admin',))
    return service.add_class(req=req, db=db)

@router.post('/add-lesson')
def add_lesson(req: AdminAddLessonRequest, db: Session=Depends(get_db), actor: Principal=Depends(get_current_user)):
    """
    ADD_LESSON mode:
    Imports and validates a 12-feature lesson JSON package.
    Ensures idempotency (reimporting identical hash does not duplicate).
    """
    require_roles(actor, ('admin',))
    return service.add_lesson(req=req, db=db, actor=actor)

@router.post('/update-edition')
def update_edition(req: AdminUpdateEditionRequest, db: Session=Depends(get_db), actor: Principal=Depends(get_current_user)):
    """
    UPDATE_EDITION mode:
    Registers a new textbook edition without altering old student results or in-progress assessments.
    """
    require_roles(actor, ('admin',))
    return service.update_edition(req=req, db=db)

@router.post('/lessons/{lesson_id}/rollback/{version_id}')
def rollback_lesson(lesson_id: str, version_id: str, db: Session=Depends(get_db), actor: Principal=Depends(get_current_user)):
    require_roles(actor, ('admin',))
    return service.rollback_lesson(lesson_id, version_id, db=db, actor=actor)

@router.post('/bulk-ingest')
def bulk_ingest_curriculum(payload: list[dict] | dict, db: Session=Depends(get_db), actor: Principal=Depends(get_current_user)):
    """
    BULK_INGEST:
    Imports and validates an array of lesson packages (or single package) for Grades 1 to 10 across all 3 terms.
    """
    require_roles(actor, ('admin',))
    from backend.scripts.bulk_ingest_curriculum import ingest_single_package
    items = payload if isinstance(payload, list) else [payload]
    results = []
    for pkg in items:
        res = ingest_single_package(pkg, db)
        results.append(res)
    return {
        "total": len(items),
        "successful": sum(1 for r in results if r.get("success")),
        "details": results
    }



@router.post('/content-archive')
def upload_content_archive(root: str, file: UploadFile = File(...), actor: Principal = Depends(get_current_user)):
    """Unpack a .tar.gz of textbook page images or OCR output onto the content volume (admin only)."""
    require_roles(actor, ('admin',))
    from backend.modules.curriculum.content_archive import install_content_archive
    return install_content_archive(root, file.file)


class ContentDraftRequest(BaseModel):
    grade: int
    term: int
    lesson_ids: Optional[list[str]] = None
    overwrite: bool = False


@router.post('/content-drafts')
def start_content_drafts(req: ContentDraftRequest, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Queue AI drafting of a grade/term's lessons from the textbook scans (admin only)."""
    require_roles(actor, ('admin',))
    import os
    if not (1 <= req.grade <= 12 and req.term in (1, 2, 3)):
        raise HTTPException(status_code=400, detail='grade must be 1-12 and term 1-3')
    if not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")):
        raise HTTPException(status_code=503, detail='GEMINI_API_KEY is not configured')
    if not db.query(Lesson).filter(Lesson.grade == req.grade, Lesson.term == req.term).first():
        raise HTTPException(status_code=404, detail=f'No lessons found for Grade {req.grade} Term {req.term}')
    from backend.tasks.queue import enqueue_task
    task = enqueue_task(
        task_type="draft_lessons",
        params={"grade": req.grade, "term": req.term, "lesson_ids": req.lesson_ids,
                "overwrite": req.overwrite, "actor_id": actor.id},
        actor_id=actor.id,
    )
    return {"task_id": task.id, "poll_url": f"/api/tasks/{task.id}", "status": "queued"}


@router.get('/lessons/{lesson_id}/versions')
def list_lesson_versions(lesson_id: str, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """All versions of a lesson for review, newest first, with AI-draft provenance."""
    require_roles(actor, ('admin',))
    import json as _json
    versions = db.query(LessonVersion).filter(LessonVersion.lesson_id == lesson_id).order_by(LessonVersion.created_at.desc()).all()
    out = []
    for v in versions:
        try:
            provenance = _json.loads(v.content_json).get("provenance")
        except (TypeError, ValueError):
            provenance = None
        out.append({"id": v.id, "version_tag": v.version_tag, "status": v.status, "is_active": v.is_active,
                    "created_by": v.created_by,
                    # Teacher sign-off, separate from the approve and publish clicks below.
                    "teacher_reviewed": bool(v.reviewed_by and v.reviewed_at),
                    "reviewed_by": v.reviewed_by, "reviewed_at": v.reviewed_at.isoformat() if v.reviewed_at else None,
                    "review_note": v.review_note, "approved_by": v.approved_by, "published_by": v.published_by,
                    "created_at": v.created_at.isoformat() if v.created_at else None,
                    "ai_draft": v.created_by == "ai-drafter", "provenance": provenance})
    return out


class TeacherReviewRequest(BaseModel):
    note: Optional[str] = None


@router.post('/lessons/{lesson_id}/versions/{version_id}/teacher-review')
def teacher_review_lesson_version(lesson_id: str, version_id: str, req: TeacherReviewRequest, db: Session = Depends(get_db),
                                  actor: Principal = Depends(get_current_user)):
    """Record that a teacher checked this version's Arabic, meanings and examples (admins and tutors)."""
    require_roles(actor, ('admin', 'tutor'))
    from backend.modules.curriculum.authoring import mark_teacher_reviewed
    return mark_teacher_reviewed(lesson_id, version_id, req.note or "", db=db, actor=actor)


@router.get('/lessons/{lesson_id}/versions/{version_id}')
def get_lesson_version(lesson_id: str, version_id: str, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Full content of one lesson version, for preview before approval."""
    require_roles(actor, ('admin',))
    import json as _json
    v = db.query(LessonVersion).filter(LessonVersion.id == version_id, LessonVersion.lesson_id == lesson_id).first()
    if not v:
        raise HTTPException(status_code=404, detail='Lesson version not found')
    return {"id": v.id, "version_tag": v.version_tag, "status": v.status, "content": _json.loads(v.content_json)}


class AlignmentReviewRequest(BaseModel):
    action: str
    chunks: Optional[list] = None


@router.get('/alignments')
def list_sentence_alignments(status: str = 'ai', q: str = '', limit: int = 20, offset: int = 0,
                             db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Arabic-English word matches for teacher review (admins and tutors)."""
    require_roles(actor, ('admin', 'tutor'))
    from backend.modules.curriculum import alignment
    if status not in alignment.REVIEW_STATUSES:
        raise HTTPException(status_code=422, detail="Unknown status")
    return alignment.list_for_review(db, status=status, query=q[:100], limit=max(1, min(limit, 50)),
                                     offset=max(0, offset))


@router.post('/alignments/{alignment_id}/review')
def review_sentence_alignment(alignment_id: str, payload: AlignmentReviewRequest, db: Session = Depends(get_db),
                              actor: Principal = Depends(get_current_user)):
    """Approve (optionally with edited matches), reject, or ask the AI to match a sentence again."""
    require_roles(actor, ('admin', 'tutor'))
    from backend.modules.curriculum import alignment
    try:
        return alignment.review_alignment(db, alignment_id, payload.action, getattr(actor, "id", None),
                                          chunks=payload.chunks)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


# ---------------------------------------------------------------------------------------------
# Smart Study Booklets written by AI from each chapter's published lesson (admin review required)
# ---------------------------------------------------------------------------------------------

class BookletWriteRequest(BaseModel):
    grade: int
    term: int
    lesson_ids: Optional[list[str]] = None
    overwrite: bool = False


class BookletReviewRequest(BaseModel):
    note: str = ""


@router.get('/booklets')
def list_booklets(grade: int, term: int, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Each chapter of a grade/term: where its booklet comes from and its latest AI draft."""
    require_roles(actor, ('admin',))
    from backend.modules.curriculum.booklet_writer import booklet_overview
    return {"grade": grade, "term": term, "chapters": booklet_overview(db, grade, term)}


@router.post('/booklets/write')
def write_booklets(req: BookletWriteRequest, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Queue AI writing of a grade/term's booklets (or some chapters of it)."""
    require_roles(actor, ('admin',))
    import os
    if not (1 <= req.grade <= 12 and req.term in (1, 2, 3)):
        raise HTTPException(status_code=400, detail='grade must be 1-12 and term 1-3')
    if not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or os.getenv("ANTHROPIC_API_KEY")):
        raise HTTPException(status_code=503, detail='No AI provider is configured (GEMINI_API_KEY or ANTHROPIC_API_KEY)')
    if not db.query(Lesson).filter(Lesson.grade == req.grade, Lesson.term == req.term).first():
        raise HTTPException(status_code=404, detail=f'No chapters found for Grade {req.grade} Term {req.term}')
    from backend.tasks.queue import enqueue_task
    task = enqueue_task(
        task_type="write_booklets",
        params={"grade": req.grade, "term": req.term, "lesson_ids": req.lesson_ids,
                "overwrite": req.overwrite, "actor_id": actor.id},
        actor_id=actor.id,
    )
    return {"task_id": task.id, "poll_url": f"/api/tasks/{task.id}", "status": "queued"}


@router.get('/booklets/drafts/{draft_id}')
def get_booklet_draft(draft_id: str, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin',))
    from backend.modules.curriculum.booklet_writer import draft_detail
    return draft_detail(db, draft_id)


@router.post('/booklets/drafts/{draft_id}/{action}')
def review_booklet_draft(draft_id: str, action: str, req: BookletReviewRequest | None = None,
                         db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """publish (learners see it), unpublish (back to draft) or reject."""
    require_roles(actor, ('admin',))
    from backend.modules.curriculum.booklet_writer import review_draft, draft_detail
    from backend.observability import audit_event
    draft = review_draft(db, draft_id, action, actor_id=actor.id, note=(req.note if req else ""))
    audit_event(f"admin.booklet_{action}", user_id=actor.id, lesson_id=draft.lesson_id, draft_id=draft.id)
    return draft_detail(db, draft_id)


# ---------------------------------------------------------------------------------------------
# Native-speaker audio: record or upload clips for the Foundation recording script
# ---------------------------------------------------------------------------------------------

@router.get('/audio-recordings')
def list_audio_recordings(db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """The Foundation recording script with what is recorded so far."""
    require_roles(actor, ('admin',))
    from backend.modules.curriculum.recordings import script_status
    return script_status(db)


@router.post('/audio-recordings')
async def save_audio_recording(text: str = Form(...), speaker: str = Form(""), file: UploadFile = File(...),
                               db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    """Save (or replace) the native recording of one exact text."""
    require_roles(actor, ('admin',))
    from backend.modules.curriculum.recordings import MAX_BYTES, recording_url, save_recording
    data = await file.read(MAX_BYTES + 1)
    row = save_recording(db, text, data, file.content_type or "", speaker=speaker, actor_id=actor.id)
    from backend.observability import audit_event
    audit_event("admin.audio_recorded", user_id=actor.id, recording_id=row.id)
    return {"success": True, "recording_id": row.id, "text": row.text, "url": recording_url(row)}


@router.delete('/audio-recordings/{recording_id}')
def delete_audio_recording(recording_id: str, db: Session = Depends(get_db), actor: Principal = Depends(get_current_user)):
    require_roles(actor, ('admin',))
    from backend.modules.curriculum.recordings import delete_recording
    delete_recording(db, recording_id)
    return {"success": True}
