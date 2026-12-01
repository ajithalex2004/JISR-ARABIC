from typing import Optional
from sqlalchemy.orm import Session
from backend.database import get_db
from backend.api.dependencies import get_current_user, get_optional_user
from backend.modules.identity.access import Principal, require_child, optional_child, FAMILY_ROLES
"""HTTP adapter: request parsing, dependency injection, and service delegation."""
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from typing import List
from backend.schemas import CapsuleCompleteRequest, SubmitExamSimulationRequest
from backend.modules.curriculum import learning as service
from backend.modules.assessment import exams
router = APIRouter(prefix='/api/modules', tags=['Core Learning & Tutoring Modules'])

@router.get('/malazim')
def get_malazim_default(
    grade: Optional[int] = Query(None),
    lesson_id: Optional[str] = Query(None),
    child_id: Optional[str] = None,
    is_reviewer: bool = False,
    db: Session = Depends(get_db),
    actor: Optional[Principal] = Depends(get_optional_user)
):
    """
    Retrieve interactive study booklet by grade or lesson.
    Defaults to the requested grade or Grade 5.
    """
    lid = lesson_id or (f"grade_{grade}" if grade else "lesson_01_ball_games")
    return service.get_malazim(lesson_id=lid, child_id=child_id, is_reviewer=is_reviewer, db=db, actor=actor)

@router.get('/malazim/{lesson_id}')
def get_malazim(lesson_id: str, child_id: Optional[str]=None, is_reviewer: bool=False, db: Session=Depends(get_db), actor: Optional[Principal]=Depends(get_optional_user)):
    """
    Retrieve interactive study booklet for a lesson.
    Contains both:
    - Study Mode (وضع المذاكرة الشامل مع التمارين التفاعلية)
    - Notes / Quick Review Mode (وضع الملاحظات المركزة ومراجعة الـ 15 دقيقة)
    """
    return service.get_malazim(lesson_id=lesson_id, child_id=child_id, is_reviewer=is_reviewer, db=db, actor=actor)

@router.get('/capsules')
def list_capsules(
    child_id: Optional[str] = Query(None),
    grade: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    actor: Optional[Principal] = Depends(get_optional_user)
):
    """
    List all 3-to-5 minute bite-sized microlearning capsules.
    Optionally filtered by student grade (Grade 5 or Grade 6).
    """
    optional_child(db, actor, child_id)
    return service.list_capsules(child_id=child_id, grade=grade, db=db)

@router.get('/foundation')
def foundation_course(db: Session = Depends(get_db), actor: Optional[Principal] = Depends(get_optional_user)):
    """Foundation to Basic Arabic: stages A-E. Stage A is free for everyone (signed-out visitors too);
    the other stages' lessons come with a paid plan, and are listed by title only without one."""
    from backend.foundation_data import foundation_course as course
    from backend.modules.curriculum.entitlements import has_paid_plan
    return {"success": True, **course(paid=has_paid_plan(db, actor))}

@router.get('/foundation/textbook-links')
def foundation_textbook_links(grade: int = Query(5, ge=1, le=12), db: Session = Depends(get_db),
                              actor: Optional[Principal] = Depends(get_optional_user)):
    """For each Foundation lesson, the chapters of this class that teach the same rule."""
    from backend.modules.curriculum.foundation import textbook_links
    return {"success": True, "grade": grade, "links": textbook_links(db, grade)}

@router.get('/foundation/lessons/{lesson_id}/explain')
def foundation_parent_explanation(lesson_id: str, lang: str = Query(..., max_length=5), db: Session = Depends(get_db),
                                  actor: Optional[Principal] = Depends(get_optional_user)):
    """A Foundation lesson explained in a parent's language (hi, ml, ur): AI-translated once, then saved.

    Free for Stage A lessons (like the lessons themselves); the paid stages' lessons need a paid plan.
    The AI is used at most once per lesson and language, after which the saved translation is served."""
    from backend.foundation_data import is_free_lesson
    from backend.modules.curriculum.foundation import parent_explanation
    if not is_free_lesson(lesson_id):
        from backend.errors import ApplicationError
        from backend.modules.curriculum.entitlements import has_paid_plan
        if actor is None:
            raise ApplicationError(401, "Sign in to open this Foundation stage.")
        if not has_paid_plan(db, actor):
            raise ApplicationError(402, "This Foundation stage is part of the paid plan. Stage A is free.")
    return {"success": True, **parent_explanation(db, lesson_id, lang)}

class FoundationProgressRequest(BaseModel):
    child_id: str = Field(..., max_length=36)
    lesson_ids: List[str] = Field(default_factory=list, max_length=200)


@router.get('/foundation/progress')
def foundation_progress(child_id: str = Query(..., max_length=36), db: Session = Depends(get_db),
                        actor: Principal = Depends(get_current_user)):
    """The Foundation lessons this learner has finished (kept on the account, on every device)."""
    require_child(db, actor, child_id, FAMILY_ROLES)
    from backend.modules.curriculum.foundation import completion_items
    items = completion_items(db, child_id)
    return {"success": True, "child_id": child_id, "completed": [i["lesson_id"] for i in items], "items": items}

@router.post('/foundation/progress')
def save_foundation_progress(req: FoundationProgressRequest, db: Session = Depends(get_db),
                             actor: Principal = Depends(get_current_user)):
    """Record finished Foundation lessons (also used to move progress saved on a device to the account)."""
    require_child(db, actor, req.child_id, FAMILY_ROLES)
    from backend.models import ChildProfile
    if db.get(ChildProfile, req.child_id) is None:
        from backend.errors import ApplicationError
        raise ApplicationError(404, "Learner not found")
    from backend.modules.curriculum.foundation import mark_completed
    return {"success": True, "child_id": req.child_id, "completed": mark_completed(db, req.child_id, req.lesson_ids)}

@router.get('/foundation/certificates')
def foundation_certificates(child_id: str = Query(..., max_length=36), db: Session = Depends(get_db),
                            actor: Principal = Depends(get_current_user)):
    """The learner's Foundation certificates (Stage A, whole course) and progress towards them."""
    require_child(db, actor, child_id, FAMILY_ROLES)
    from backend.modules.curriculum.certificates import certificates
    return {"success": True, **certificates(db, child_id)}

@router.get('/foundation/certificates/verify/{code}')
def verify_foundation_certificate(code: str, db: Session = Depends(get_db)):
    """A certificate's public page: first name only. Public, so anyone can check a shared certificate."""
    from backend.errors import ApplicationError
    from backend.modules.curriculum.certificates import verify
    found = verify(db, code)
    if found is None:
        raise ApplicationError(404, "No certificate has this code.")
    return {"success": True, "valid": True, **found}

@router.get('/mindmaps')
def list_mindmaps(grade: int = Query(5, ge=1, le=12), term: int = Query(1, ge=1, le=3)):
    """Concept-map chapters for the requested grade/term, built from the official syllabus."""
    from backend.generated_study_content import generate_mindmap_chapters, grade_grammar_rules
    return {"success": True, "grade": grade, "term": term,
            "chapters": generate_mindmap_chapters(grade, term),
            "grammar_rules": grade_grammar_rules(grade)}

@router.get('/mindmaps/grammar/{lesson_id}')
def chapter_grammar(lesson_id: str, child_id: Optional[str] = None, db: Session = Depends(get_db),
                    actor: Optional[Principal] = Depends(get_optional_user)):
    """One chapter's grammar rules (flowchart and rules tree), from its published lesson."""
    return service.get_chapter_grammar(lesson_id, child_id, db=db, actor=actor)

@router.get('/capsules/{capsule_id}')
def get_capsule(capsule_id: str):
    """Retrieve full content, audio script, and checkpoint quiz for a capsule."""
    return service.get_capsule(capsule_id=capsule_id)

@router.post('/capsules/{capsule_id}/complete')
def complete_capsule(capsule_id: str, payload: CapsuleCompleteRequest, db: Session=Depends(get_db), actor: Principal=Depends(get_current_user)):
    """
    Record that a student successfully completed a microlearning capsule,
    recording score, duration, and awarding progress.
    """
    require_child(db, actor, payload.child_id, FAMILY_ROLES)
    return service.complete_capsule(capsule_id=capsule_id, payload=payload, db=db)

@router.get('/assessments/adaptive/{lesson_id}')
def get_adaptive_assessment(lesson_id: str, child_id: Optional[str]=None, is_reviewer: bool=False, db: Session=Depends(get_db), actor: Optional[Principal]=Depends(get_optional_user)):
    """
    Retrieve adaptive flow-state questions categorized by Bloom's Taxonomy
    and progressive difficulty tiers (easy, medium, hard, challenge).
    """
    return exams.get_adaptive_assessment(lesson_id=lesson_id, child_id=child_id, is_reviewer=is_reviewer, db=db, actor=actor)

@router.get('/assessments/exam-simulation/{grade}/{term}')
def get_exam_simulation(grade: int=5, term: int=1, child_id: Optional[str]=None, db: Session=Depends(get_db), actor: Optional[Principal]=Depends(get_optional_user)):
    """
    Retrieve full-length official CBSE Curriculum practice exam.
    Includes 20-minute countdown limit, Bloom-tagged items, and marks weighting.
    """
    return exams.get_exam_simulation(grade=grade, term=term, child_id=child_id, db=db, actor=actor)

@router.post('/assessments/submit-exam')
def submit_exam_simulation(payload: SubmitExamSimulationRequest, db: Session=Depends(get_db), actor: Principal=Depends(get_current_user)):
    """
    Submit timed exam simulation. Evaluates answers server-side against pinned keys.
    Computes Bloom's Taxonomy mastery radar, generates detailed solution walkthroughs,
    and records results in student portfolio.
    """
    require_child(db, actor, payload.child_id, FAMILY_ROLES)
    return exams.submit_exam_simulation(payload=payload, db=db, actor=actor)


from pydantic import BaseModel, StrictInt

class BookletAnswer(BaseModel):
    section_id: str
    answer: StrictInt
    child_id: Optional[str] = None

@router.post('/malazim/{lesson_id}/check')
def check_booklet_answer(lesson_id: str, payload: BookletAnswer, db: Session=Depends(get_db), actor: Optional[Principal]=Depends(get_optional_user)):
    return service.check_booklet_answer(lesson_id, payload, db=db, actor=actor)


class SentenceAnswer(BaseModel):
    activity_id: str
    answer: str
    child_id: Optional[str] = None

@router.post('/sentences/{lesson_id}/check')
def check_sentence(lesson_id: str, payload: SentenceAnswer, db: Session=Depends(get_db), actor: Optional[Principal]=Depends(get_optional_user)):
    return service.check_sentence(lesson_id, payload, db=db, actor=actor)
