"""Re-read every scanned textbook page from its image, so Read & Decode matches the scan.

Pages whose PDF had a text layer were stored from that layer. It comes out in the PDF's
internal order, not reading order: blocks are shuffled, text in speech bubbles and picture
labels is often missing, the copyright notice printed sideways in the margin comes first, and
the vowel marks are lost. Here the AI reads each page image instead (page_ocr.py, in a child's
reading order, without the margin notice, keeping the printed vowel marks).

  * Pages a teacher has checked (review_status "reviewed") are never touched.
  * The text a page had is kept in ocr_text_original, so it can be put back.
  * A reading much shorter than the stored text is not used (the AI may have stopped early):
    the page keeps its text and is marked "kept".
  * The scheduler runs batch() every few minutes, earliest pages of every book first (so each
    book's first chapter, the free one, is done first), until every page has been read once.
  * A page that came out "failed" or "kept" is read once more automatically (fixes since may
    let it through); after that retry it is left for an admin.
"""
import datetime
import logging
import re
import threading
import time
from typing import Optional

from sqlalchemy.orm import Session

from backend.ai.errors import AIUnavailable

logger = logging.getLogger("fahim")

_LETTER = re.compile(r"[ء-ي]")
MIN_SHARE_OF_OLD = 0.6   # a new reading with fewer than 60% of the old text's letters is not used


def _letters(text: str) -> int:
    return len(_LETTER.findall(text or ""))


def page_image(edition_id: str, pdf_page: int) -> Optional[bytes]:
    from backend.config import content_root
    if not re.fullmatch(r"[A-Za-z0-9_-]+", edition_id or ""):
        return None
    path = content_root() / "pdf_pages_sample" / edition_id / f"page_{pdf_page}.png"
    try:
        return path.read_bytes() if path.is_file() else None
    except OSError:
        return None


def reread_page(db: Session, page) -> str:
    """Read one page again from its image; returns the outcome stored in reread_status.

    Raises AIUnavailable when no AI provider can answer (the batch stops and tries later)."""
    from backend.modules.curriculum.page_ocr import (drop_copyright_notice, has_readable_reading, has_usable_text,
                                                     transcribe_page_image)
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    if page.reread_at is not None and page.reread_status in RETRY_OUTCOMES:
        page.reread_retried_at = now          # this is its retry (automatic or from the admin screen)
    image = page_image(page.book_edition_id, page.pdf_page)
    if image is None:
        outcome = "no_image"
    else:
        text = transcribe_page_image(image, page_label=f"{page.book_edition_id} p{page.pdf_page}")
        old = page.ocr_text_ar or ""
        # The old text is compared without the margin copyright notice the new reading leaves out.
        old_lesson = drop_copyright_notice(old)
        if not text or not has_readable_reading(text):
            # Nothing readable came back; a page with little or no text keeps what it had.
            outcome = "failed" if has_usable_text(old_lesson) else "kept"
        elif _letters(old_lesson) and _letters(text) < MIN_SHARE_OF_OLD * _letters(old_lesson):
            outcome = "kept"
        else:
            if page.ocr_text_original is None:
                page.ocr_text_original = old
            page.ocr_text_ar = text
            page.review_status = "ai_reread"   # a teacher's earlier sign-off was for the old text
            page.confidence = 0.9
            outcome = "replaced"
    page.reread_status = outcome
    page.reread_at = now
    db.commit()
    return outcome


RETRY_OUTCOMES = ("failed", "kept")


def pending(db: Session):
    """Pages still to read: never read yet, or Failed / Kept and not yet retried once."""
    from backend.models import ScannedPage
    never_read = ScannedPage.reread_at.is_(None)
    retry_due = ScannedPage.reread_status.in_(RETRY_OUTCOMES) & ScannedPage.reread_retried_at.is_(None)
    return db.query(ScannedPage).filter(
        never_read | retry_due,
        (ScannedPage.review_status.is_(None)) | (ScannedPage.review_status != "reviewed"),
    )


def batch(db: Session, *, max_pages: int = 15, budget_s: float = 240.0) -> dict:
    """Re-read the next pages (earliest page numbers of every book first)."""
    from backend.models import ScannedPage
    started = time.monotonic()
    counts: dict = {}
    pages = pending(db).order_by(ScannedPage.pdf_page, ScannedPage.book_edition_id).limit(max_pages).all()
    for page in pages:
        if time.monotonic() - started > budget_s:
            break
        try:
            outcome = reread_page(db, page)
        except AIUnavailable as exc:
            db.rollback()
            logger.warning("page re-read paused: %s", exc)
            counts["paused"] = str(exc)[:200]
            break
        except Exception as exc:  # one bad page must not stop the rest
            db.rollback()
            logger.warning("page re-read failed for %s p%s: %s", page.book_edition_id, page.pdf_page, exc)
            now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
            if page.reread_at is not None:    # it was already read once: this was its retry
                page.reread_retried_at = now
            page.reread_status, page.reread_at = "failed", now
            db.commit()
            outcome = "failed"
        counts[outcome] = counts.get(outcome, 0) + 1
    counts["remaining"] = pending(db).count()
    return counts


def restore_original(db: Session, edition_id: str, pdf_page: int) -> bool:
    """Put back the text a page had before it was re-read."""
    from backend.models import ScannedPage
    page = db.query(ScannedPage).filter(ScannedPage.book_edition_id == edition_id,
                                        ScannedPage.pdf_page == pdf_page).first()
    if page is None or page.ocr_text_original is None:
        return False
    page.ocr_text_ar = page.ocr_text_original
    page.ocr_text_original = None
    page.review_status = "automatic_extracted"
    page.reread_status = "restored"
    db.commit()
    return True


# --- Admin screen -----------------------------------------------------------------------------

def _outcome(page) -> str:
    if page.review_status == "reviewed":
        return "teacher_checked"
    return page.reread_status or "not_yet"


def books_summary(db: Session) -> list:
    """Each book with its page count and pages per outcome."""
    from backend.models import ScannedPage
    books: dict = {}
    for edition, review, status in db.query(ScannedPage.book_edition_id, ScannedPage.review_status,
                                            ScannedPage.reread_status):
        row = books.setdefault(edition, {"edition_id": edition, "pages": 0, "outcomes": {}})
        row["pages"] += 1
        key = "teacher_checked" if review == "reviewed" else (status or "not_yet")
        row["outcomes"][key] = row["outcomes"].get(key, 0) + 1
    return sorted(books.values(), key=lambda b: _book_order(b["edition_id"]))


def _book_order(edition_id: str):
    m = re.fullmatch(r"moe_gr(\d{1,2})_vol(\d)_\d{4}", edition_id or "")
    return (int(m.group(1)), int(m.group(2)), edition_id) if m else (99, 9, edition_id or "")


def list_pages(db: Session, *, edition_id: Optional[str] = None, outcome: Optional[str] = None,
               free_only: bool = False, limit: int = 200) -> list:
    from backend.models import ScannedPage
    from backend.modules.curriculum.access import free_chapter_pages
    q = db.query(ScannedPage)
    if edition_id:
        q = q.filter(ScannedPage.book_edition_id == edition_id)
    rows = q.order_by(ScannedPage.book_edition_id, ScannedPage.pdf_page).all()
    free: dict = {}
    out = []
    for page in rows:
        if free_only:
            if page.book_edition_id not in free:
                free[page.book_edition_id] = free_chapter_pages(page.book_edition_id, db)
            if page.pdf_page not in free[page.book_edition_id]:
                continue
        if outcome and _outcome(page) != outcome:
            continue
        out.append({"edition_id": page.book_edition_id, "pdf_page": page.pdf_page,
                    "printed_page": page.printed_page, "outcome": _outcome(page),
                    "reread_at": page.reread_at.isoformat() if page.reread_at else None,
                    "has_original": page.ocr_text_original is not None})
    out.sort(key=lambda p: (_book_order(p["edition_id"]), p["pdf_page"]))
    return out[:max(1, min(limit, 1000))]


def page_detail(db: Session, edition_id: str, pdf_page: int) -> Optional[dict]:
    from backend.models import ScannedPage
    page = db.query(ScannedPage).filter(ScannedPage.book_edition_id == edition_id,
                                        ScannedPage.pdf_page == pdf_page).first()
    if page is None:
        return None
    return {"edition_id": edition_id, "pdf_page": pdf_page, "printed_page": page.printed_page,
            "outcome": _outcome(page), "review_status": page.review_status,
            "reread_at": page.reread_at.isoformat() if page.reread_at else None,
            "reviewed_at": page.reviewed_at.isoformat() if page.reviewed_at else None,
            "text": page.ocr_text_ar or "", "original_text": page.ocr_text_original,
            "has_image": page_image(edition_id, pdf_page) is not None}


_run_lock = threading.Lock()
_run_state: dict = {"running": False}


def run_state() -> dict:
    return dict(_run_state)


def start_run(pages: list, session_factory) -> bool:
    """Re-read the given pages (edition_id, pdf_page) now, one after another, in a background
    thread with its own database session. False when a run is already going."""
    with _run_lock:
        if _run_state.get("running"):
            return False
        _run_state.clear()
        _run_state.update({"running": True, "total": len(pages), "done": 0, "counts": {},
                           "started_at": datetime.datetime.now(datetime.UTC).isoformat()})
    threading.Thread(target=_run, args=(list(pages), session_factory), daemon=True).start()
    return True


def _run(pages: list, session_factory) -> None:
    db = session_factory()
    try:
        for edition_id, pdf_page in pages:
            try:
                outcome = reread_now(db, edition_id, pdf_page) or "missing"
            except AIUnavailable as exc:
                db.rollback()
                _run_state["paused"] = str(exc)[:200]
                break
            except Exception as exc:  # one bad page must not stop the rest
                db.rollback()
                logger.warning("page re-read failed for %s p%s: %s", edition_id, pdf_page, exc)
                outcome = "failed"
            counts = _run_state["counts"]
            counts[outcome] = counts.get(outcome, 0) + 1
            _run_state["done"] += 1
    finally:
        db.close()
        _run_state["running"] = False
        _run_state["finished_at"] = datetime.datetime.now(datetime.UTC).isoformat()


def reread_now(db: Session, edition_id: str, pdf_page: int) -> Optional[str]:
    """Re-read one page at once (admin button). None when the page doesn't exist."""
    from backend.models import ScannedPage
    page = db.query(ScannedPage).filter(ScannedPage.book_edition_id == edition_id,
                                        ScannedPage.pdf_page == pdf_page).first()
    if page is None:
        return None
    return reread_page(db, page)
