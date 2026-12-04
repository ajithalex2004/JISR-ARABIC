"""Teachers check and correct the English shown under textbook lines (Admin > Translations).

Every line's English is saved for good (LineTranslation). A teacher's correction replaces it and is
never overwritten by the machine; "undo" puts the machine's English back.
"""
import datetime
import json
import re
from typing import Optional

from sqlalchemy.orm import Session

from backend.errors import ApplicationError
from backend.models import CurriculumAuditEvent, LineTranslation

_MARKS = re.compile(r"[ً-ٰٟـ]")


def _bare(text: str) -> str:
    """Arabic without vowel marks, with one alef, for searching."""
    return _MARKS.sub("", text or "").replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").lower()


def _row(t: LineTranslation) -> dict:
    return {"key": t.key, "arabic": t.arabic, "english": t.english, "source": t.source,
            "machine_english": t.machine_english,
            "corrected_at": t.corrected_at.isoformat() if t.corrected_at else None,
            "updated_at": t.updated_at.isoformat() if t.updated_at else None}


def search(db: Session, q: str = "", source: str = "", limit: int = 50, offset: int = 0) -> dict:
    """Saved translations whose Arabic (vowel marks ignored) or English contains q, newest first."""
    query = db.query(LineTranslation)
    if source == "teacher":
        query = query.filter(LineTranslation.source == "teacher")
    elif source == "machine":
        query = query.filter(LineTranslation.source != "teacher")
    rows = query.order_by(LineTranslation.updated_at.desc()).all()
    needle = _bare(q.strip())
    if needle:
        rows = [t for t in rows if needle in _bare(t.arabic) or needle in (t.english or "").lower()]
    limit = max(1, min(limit, 200))
    return {"total": len(rows), "items": [_row(t) for t in rows[offset:offset + limit]]}


def correct(db: Session, key: str, english: str, actor_id: str) -> dict:
    from backend.modules.curriculum.authoring import forget_cached_translation
    t = db.get(LineTranslation, key)
    if t is None:
        raise ApplicationError(404, "This line has no saved translation")
    english = (english or "").strip()
    if not english:
        raise ApplicationError(400, "Write the English first")
    if len(english) > 2000:
        raise ApplicationError(400, "Keep the English under 2000 characters")
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    before = t.english
    if t.source != "teacher":
        t.machine_english = t.english            # kept so the correction can be undone
    t.english, t.source, t.corrected_by, t.corrected_at, t.updated_at = english, "teacher", actor_id, now, now
    db.add(CurriculumAuditEvent(actor_id=actor_id, action="translation_correct", lesson_id="translations",
                                version_id=key[:36],
                                details_json=json.dumps({"arabic": t.arabic, "before": before, "after": english},
                                                        ensure_ascii=False)))
    db.commit()
    forget_cached_translation(t.arabic)
    return _row(t)


def undo(db: Session, key: str, actor_id: str) -> dict:
    """Put the machine's English back; it is made again under the current rule when next shown."""
    from backend.modules.curriculum.authoring import forget_cached_translation
    t = db.get(LineTranslation, key)
    if t is None:
        raise ApplicationError(404, "This line has no saved translation")
    if t.source != "teacher":
        raise ApplicationError(409, "This line has no teacher correction to undo")
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    t.english = t.machine_english or t.english
    t.source, t.rule = "ai", None                # re-translated under the current rule when next shown
    t.machine_english, t.corrected_by, t.corrected_at, t.updated_at = None, None, None, now
    db.add(CurriculumAuditEvent(actor_id=actor_id, action="translation_undo", lesson_id="translations",
                                version_id=key[:36], details_json=json.dumps({"arabic": t.arabic}, ensure_ascii=False)))
    db.commit()
    forget_cached_translation(t.arabic)
    return _row(t)
