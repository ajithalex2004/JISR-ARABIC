"""Read the Arabic text off a scanned textbook page image with Gemini vision.

Ministry textbook PDFs are scans: their pages are pictures with no text layer, so text
extraction from the PDF itself returns nothing. Each page is rendered to PNG and, when the
PDF has no usable text, Gemini transcribes the picture. Results still go through the
existing teacher review before reaching learners.
"""
import logging
import re
from typing import Optional

from backend.ai.errors import AIUnavailable

logger = logging.getLogger(__name__)

_ARABIC = re.compile(r"[؀-ۿ]")
MIN_ARABIC_CHARS = 20

_PROMPT = (
    "This image is one page of a UAE Ministry of Education Arabic-language school textbook for children. "
    "Transcribe all of the page's Arabic text exactly as printed, in the order a child reads the page: "
    "right to left and top to bottom, finishing each box, panel or column before the next. "
    "Include headings, instructions, exercise items, text in speech bubbles and thought clouds, "
    "word labels under pictures, and the text of tables. Keep every diacritic (tashkeel) exactly as printed. "
    "Leave out the publisher's copyright notice printed sideways in the page margin, and the page number. "
    "Put each heading, paragraph, list item, label or exercise line on its own line. "
    "Do not translate, explain, summarise, correct or add anything, and do not describe pictures. "
    "If the page has no text, reply with nothing."
)


_ARABIC_LETTER = re.compile(r"[ء-ي]")


# Lines of the publisher's copyright notice, printed sideways in every page's margin
# ("جميع الحقوق محفوظة لوزارة التربية والتعليم لا يسمح بإعادة إصدار هذه الصفحة أو جزء منها أو
# تخزينها في نطاق استعادة المعلومات ... من دون إذن مسبق من الناشر"). A PDF's text layer often
# splits it over several lines, so each piece is recognised on its own.
_NOTICE_LINE = re.compile(
    r"الحقوق\s*محفوظة|محفوظة\s*لوزارة|يسمح\s*بإعادة|إصدار\s*هذه\s*الصفحة|استعادة\s*المعلومات"
    r"|ت?خزينها\s*في\s*نطاق|إذن\s*مسبق|مسبق\s*من\s*الناشر|^\s*لوزارة\s*التربية\s*والتعليم\s*(لا)?\s*$"
    r"|^\s*جميع\s*الحقوق\s*$")


def drop_copyright_notice(text: str) -> str:
    """The text without the lines of the margin copyright notice."""
    if not text:
        return text or ""
    return "\n".join(line for line in text.split("\n") if not _NOTICE_LINE.search(line))


def is_fragmented_text(text: str) -> bool:
    """True when a PDF text layer has broken vowelled Arabic into one-or-two-letter lines.

    Some Ministry PDFs carry a text layer in which every letter with its tashkeel is its own
    line ("ت\\nداَ\\nرْ\\nفُ ..."). It has plenty of Arabic characters but no readable words, so
    it must not be stored as the page's text or shown to learners.
    """
    lines = [l for l in (text or "").splitlines() if _ARABIC_LETTER.search(l)]
    if len(lines) < 8:
        return False
    short = sum(1 for l in lines if len(_ARABIC_LETTER.findall(l)) <= 2)
    return short / len(lines) >= 0.4


def has_usable_text(text: str) -> bool:
    """For a PDF's own text layer: enough Arabic, and not broken into one-letter lines."""
    return len(_ARABIC.findall(text or "")) >= MIN_ARABIC_CHARS and not is_fragmented_text(text)


def has_readable_reading(text: str) -> bool:
    """For the AI's reading of a page image: enough Arabic.

    Not judged by is_fragmented_text: early-grade pages print letters on their own (tracing rows
    such as "حَ حَ حَ", single-letter cards), so a correct reading can have many one-letter lines;
    that rule is for PDF text layers, which break whole words into letters."""
    return len(_ARABIC.findall(text or "")) >= MIN_ARABIC_CHARS


def transcribe_page_image(png_bytes: bytes, *, page_label: str = "") -> Optional[str]:
    """Arabic text of a page image, or None when the AI fails on this page.

    Raises AIUnavailable (GeminiQuotaExhausted when out of credits or quota) when no AI provider
    can answer, so the caller pauses the book instead of failing every remaining page.
    """
    from backend.ai import gateway
    from backend.modules.tutoring.assistant import _record_gemini_failure

    if not png_bytes or not gateway.available():
        return None
    try:
        response = gateway.generate(gateway.AIRequest(
            feature="textbook_reading", prompt=_PROMPT, attachments=[(png_bytes, "image/png")],
            temperature=0.0, child_safe=False, tier="strong", retry_on_rate_limit=True,
        ))
        text = (response.text or "").strip()
        # Drop a Markdown code fence if the model wrapped its answer in one.
        text = re.sub(r"^```[a-z]*\s*|\s*```$", "", text).strip()
        return text or None
    except AIUnavailable:
        # Every further page would fail the same way: the caller pauses the book instead.
        # (The gateway has already recorded each provider's failure.)
        raise
    except Exception as exc:
        logger.warning("Gemini page OCR failed for %s: %s", page_label or "page", exc)
        _record_gemini_failure(f"Textbook OCR {page_label}".strip(), exc)
        return None
