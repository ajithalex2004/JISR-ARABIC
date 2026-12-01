"""Foundation to Basic Arabic certificates.

Earned from the progress kept on the learner's account:
  * stage_a: every Stage A lesson finished (Stage A is free, so every learner can earn it);
  * full:    every lesson of all five stages finished.
Each certificate gets a code (e.g. JISR-7KQ2-M9XD) printed on it. Its public page shows the
learner's first name only, so a parent can share it without sharing the child's full name.
"""
import datetime
import secrets
from typing import Dict, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.errors import ApplicationError
from backend.foundation_data import FREE_STAGES, STAGES, foundation_course
from backend.models import ChildProfile, FoundationCertificate, FoundationProgress

# Letters and digits that can't be mistaken for each other when typed from a printout.
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

KINDS = {
    "stage_a": {
        "title_en": "Stage A: Letters and writing",
        "title_ar": "المَرْحَلَةُ الأُولَى: الحُرُوفُ وَالكِتَابَةُ",
        "summary_en": "the 28 Arabic letters, their shapes, the King letters and the sounds that are easy to confuse",
    },
    "full": {
        "title_en": "Foundation to Basic Arabic",
        "title_ar": "أَسَاسِيَّاتُ اللُّغَةِ العَرَبِيَّةِ",
        "summary_en": "all five stages: letters, reading rules, first grammar, writing and everyday Arabic",
    },
}


def _lessons(kind: str) -> List[str]:
    stages = [s for s in STAGES if s["id"] in FREE_STAGES] if kind == "stage_a" else STAGES
    return [lesson["id"] for stage in stages for lesson in stage["lessons"]]


def _new_code() -> str:
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    return f"JISR-{raw[:4]}-{raw[4:]}"


def _serialize(cert: FoundationCertificate, child: ChildProfile, *, public: bool) -> dict:
    name = (child.name or "").strip()
    meta = KINDS[cert.kind]
    return {
        "code": cert.code,
        "kind": cert.kind,
        "course_en": foundation_course()["title_en"],
        "course_ar": foundation_course()["title_ar"],
        **meta,
        # The public page shows the first name only.
        "name": name.split()[0] if public and name else name,
        "earned_at": cert.earned_at.isoformat(),
    }


def certificates(db: Session, child_id: str) -> Dict:
    """The learner's certificates: earned ones (created the first time they are seen) and progress
    towards the others."""
    child = db.get(ChildProfile, child_id)
    if child is None:
        raise ApplicationError(404, "Learner not found")
    finished = {lesson_id: completed_at for lesson_id, completed_at in
                db.query(FoundationProgress.lesson_id, FoundationProgress.completed_at)
                .filter(FoundationProgress.child_id == child_id)}
    existing = {c.kind: c for c in db.query(FoundationCertificate).filter(FoundationCertificate.child_id == child_id)}
    earned, progress = [], []
    for kind in KINDS:
        needed = _lessons(kind)
        done = [lesson for lesson in needed if lesson in finished]
        if len(done) < len(needed):
            progress.append({"kind": kind, **KINDS[kind], "done": len(done), "total": len(needed)})
            continue
        cert = existing.get(kind) or _create(db, child_id, kind, max(finished[l] or datetime.datetime.utcnow() for l in needed))
        earned.append(_serialize(cert, child, public=False))
    return {"child_id": child_id, "earned": earned, "progress": progress}


def _create(db: Session, child_id: str, kind: str, earned_at: datetime.datetime) -> FoundationCertificate:
    for _ in range(5):
        cert = FoundationCertificate(code=_new_code(), child_id=child_id, kind=kind, earned_at=earned_at)
        db.add(cert)
        try:
            db.commit()
            return cert
        except IntegrityError:  # code taken, or created at the same moment by another request
            db.rollback()
            same = db.query(FoundationCertificate).filter_by(child_id=child_id, kind=kind).first()
            if same:
                return same
    raise ApplicationError(500, "Could not create the certificate; please try again.")


def verify(db: Session, code: str) -> Optional[dict]:
    """A certificate's public details (first name only), or None for an unknown code."""
    clean = (code or "").strip().upper()
    cert = db.get(FoundationCertificate, clean) if len(clean) <= 20 else None
    if cert is None:
        return None
    child = db.get(ChildProfile, cert.child_id)
    if child is None:
        return None
    return _serialize(cert, child, public=True)
