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
"""
import datetime
import logging
import re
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
    from backend.modules.curriculum.page_ocr import has_usable_text, transcribe_page_image
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    image = page_image(page.book_edition_id, page.pdf_page)
    if image is None:
        outcome = "no_image"
    else:
        text = transcribe_page_image(image, page_label=f"{page.book_edition_id} p{page.pdf_page}")
        old = page.ocr_text_ar or ""
        if not text or not has_usable_text(text):
            # Nothing readable came back; a page with little or no text keeps what it had.
            outcome = "failed" if has_usable_text(old) else "kept"
        elif _letters(old) and _letters(text) < MIN_SHARE_OF_OLD * _letters(old):
            outcome = "kept"
        else:
            if page.ocr_text_original is None:
                page.ocr_text_original = old
            page.ocr_text_ar = text
            page.review_status = "ai_reread"
            page.confidence = 0.9
            outcome = "replaced"
    page.reread_status = outcome
    page.reread_at = now
    db.commit()
    return outcome


def pending(db: Session):
    from backend.models import ScannedPage
    return db.query(ScannedPage).filter(
        ScannedPage.reread_at.is_(None),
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
            page.reread_status, page.reread_at = "failed", datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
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
