"""Vowel marks (tashkeel) for textbook lines that lost them.

Many scanned pages came out of OCR without the book's vowel marks. The reader spells the
Arab-English (Arabizi) line only from vowelled words (without marks the vowels would be
guesses), so those pages had no Arabizi. Here the AI adds the marks, line by line:

  * only lines with an Arabic word that has no marks are sent;
  * a reply line is kept only if, with its marks removed, it is letter-for-letter the original
    line with its marks removed, so the AI can add marks but never change a word;
  * kept lines are stored (table vowelled_lines), so each line is vowelled once.
"""
import hashlib
import json
import logging
import re
import time
from typing import Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger("fahim")

_MARKS = re.compile(r"[ً-ٰٟ]")
_WORD = re.compile(r"[ء-يٱ-ۓً-ٰٟ]+")
_BATCH = 40
_RETRY_AFTER_S = 6 * 3600      # a line the AI could not vowel is tried again after this
_MEMORY: Dict[str, str] = {}   # original -> vowelled
_FAILED: Dict[str, float] = {}  # original -> time of the failed attempt

SYSTEM = (
    "You add the full Arabic vowel marks (tashkeel: fatha, damma, kasra, sukun, shadda and tanween) "
    "to lines of a UAE school Arabic textbook for children learning Modern Standard Arabic. "
    "Vowel every word fully and correctly, including the grammatical case endings. "
    "Keep every letter, word, space, digit and punctuation mark exactly as given, in the same order: "
    "add marks only, never add, remove, replace or reorder letters or words, and keep marks already there. "
    "Return exactly one line for each input line, in the same order."
)


def strip_marks(text: str) -> str:
    return _MARKS.sub("", text or "")


def needs_marks(line: str) -> bool:
    """True when some Arabic word of two or more letters has no vowel mark at all."""
    for word in _WORD.findall(line or ""):
        if len(strip_marks(word)) >= 2 and not _MARKS.search(word):
            return True
    return False


def _key(line: str) -> str:
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


def _same_letters(original: str, vowelled: str) -> bool:
    squash = lambda s: re.sub(r"\s+", " ", strip_marks(s)).strip()  # noqa: E731
    return bool(vowelled) and squash(original) == squash(vowelled)


def _ask_ai(lines: List[str]) -> Dict[str, str]:
    from backend.ai import gateway
    if not lines or not gateway.available():
        return {}
    from backend.modules.curriculum.drafting import parse_model_json
    schema = {"type": "OBJECT", "properties": {"lines": {"type": "ARRAY", "items": {"type": "STRING"}}},
              "required": ["lines"]}
    out: Dict[str, str] = {}
    for start in range(0, len(lines), _BATCH):
        chunk = lines[start:start + _BATCH]
        try:
            reply = gateway.generate(gateway.AIRequest(
                feature="page_vowels", system=SYSTEM, json=True, schema=schema,
                prompt=json.dumps({"lines": chunk}, ensure_ascii=False), temperature=0.0, max_tokens=8192))
            vowelled = parse_model_json(reply.text).get("lines")
        except Exception as exc:  # AI unavailable: the lines keep their own text for now
            logger.warning("page vowels: AI call failed: %s", exc)
            break
        if not isinstance(vowelled, list) or len(vowelled) != len(chunk):
            continue
        for original, candidate in zip(chunk, vowelled):
            if isinstance(candidate, str) and _same_letters(original, candidate.strip()):
                out[original] = candidate.strip()
    return out


def vowel_lines(db: Optional[Session], lines: Iterable[str], *, ask_ai: bool = True) -> Dict[str, str]:
    """{original line: vowelled line} for the lines that need marks and have them (stored or new).

    With ask_ai=False only stored results are used (no AI call)."""
    from backend.models import VowelledLine
    wanted = [l for l in dict.fromkeys(lines) if l and needs_marks(l)]
    found = {l: _MEMORY[l] for l in wanted if l in _MEMORY}
    missing = [l for l in wanted if l not in found]
    if missing and db is not None:
        try:
            rows = db.query(VowelledLine).filter(VowelledLine.key.in_([_key(l) for l in missing])).all()
        except Exception:
            rows = []
        by_key = {r.key: r.vowelled for r in rows}
        for line in missing:
            if _key(line) in by_key:
                found[line] = _MEMORY[line] = by_key[_key(line)]
        missing = [l for l in missing if l not in found]
    now = time.time()
    missing = [l for l in missing if now - _FAILED.get(l, 0) > _RETRY_AFTER_S]
    if not (ask_ai and missing):
        return found
    new = _ask_ai(missing)
    for line in missing:
        if line not in new:
            _FAILED[line] = now
    if new and db is not None:
        from backend.models import VowelledLine as Row
        try:
            for original, vowelled in new.items():
                if db.get(Row, _key(original)) is None:
                    db.add(Row(key=_key(original), original=original, vowelled=vowelled, provider="ai"))
            db.commit()
        except Exception:
            db.rollback()
    for original, vowelled in new.items():
        _MEMORY[original] = vowelled
    found.update(new)
    return found


def vowel_page(page: dict, db: Optional[Session], *, ask_ai: bool = True) -> dict:
    """The page with its Arabic lines vowelled where marks were missing (English untouched)."""
    paragraphs = page.get("paragraphs") if isinstance(page, dict) else None
    if not isinstance(paragraphs, list):
        return page
    lines = [line for p in paragraphs if isinstance(p, str) for line in p.split("\n")]
    found = vowel_lines(db, lines, ask_ai=ask_ai)
    if not found:
        return page
    vowelled = [("\n".join(found.get(line, line) for line in p.split("\n")) if isinstance(p, str) else p)
                for p in paragraphs]
    return {**page, "paragraphs": vowelled}
