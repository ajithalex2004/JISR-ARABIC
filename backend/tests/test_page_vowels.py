"""Vowel marks for scanned lines: the AI may only add marks, results are stored once."""
import json
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import Base
from backend.models import VowelledLine
from backend.modules.curriculum import vowels

PLAIN = "لوزارة التربية والتعليم"
GOOD = "لِوِزَارَةِ التَّرْبِيَةِ وَالتَّعْلِيمِ"
CHANGED = "لِوِزَارَةِ التَّرْبِيَةِ وَالتَّعَلُّمِ"   # a letter added: must be refused


class FakeReply:
    def __init__(self, lines):
        self.text = json.dumps({"lines": lines}, ensure_ascii=False)


class VowelTests(unittest.TestCase):
    def setUp(self):
        vowels._MEMORY.clear()
        vowels._FAILED.clear()
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def ai(self, replies):
        calls = []

        def generate(request):
            calls.append(json.loads(request.prompt)["lines"])
            return FakeReply(replies(calls[-1]))
        return calls, patch("backend.ai.gateway.generate", side_effect=generate), \
            patch("backend.ai.gateway.available", return_value=True)

    def test_which_lines_need_marks(self):
        self.assertTrue(vowels.needs_marks(PLAIN))
        self.assertFalse(vowels.needs_marks(GOOD))
        self.assertFalse(vowels.needs_marks("Page 7 · 12"))
        self.assertFalse(vowels.needs_marks("في"[:1]))  # a single letter is left alone

    def test_marks_are_added_and_stored_once(self):
        calls, gen, avail = self.ai(lambda lines: [GOOD for _ in lines])
        with gen, avail:
            self.assertEqual(vowels.vowel_lines(self.db, [PLAIN, GOOD]), {PLAIN: GOOD})
            vowels._MEMORY.clear()  # a new server process: read back from the table, no AI call
            self.assertEqual(vowels.vowel_lines(self.db, [PLAIN]), {PLAIN: GOOD})
        self.assertEqual(calls, [[PLAIN]])
        self.assertEqual(self.db.query(VowelledLine).count(), 1)

    def test_a_reply_that_changes_letters_is_refused(self):
        calls, gen, avail = self.ai(lambda lines: [CHANGED for _ in lines])
        with gen, avail:
            self.assertEqual(vowels.vowel_lines(self.db, [PLAIN]), {})
            # Not retried on every page view.
            self.assertEqual(vowels.vowel_lines(self.db, [PLAIN]), {})
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.db.query(VowelledLine).count(), 0)

    def test_a_page_keeps_its_line_layout_and_english(self):
        calls, gen, avail = self.ai(lambda lines: [GOOD if l == PLAIN else l for l in lines])
        page = {"paragraphs": [f"{PLAIN}\nكُرَةٌ"], "paragraphs_en": ["Ministry\nA ball"]}
        with gen, avail:
            out = vowels.vowel_page(page, self.db)
        self.assertEqual(out["paragraphs"], [f"{GOOD}\nكُرَةٌ"])
        self.assertEqual(out["paragraphs_en"], page["paragraphs_en"])

    def test_without_ai_the_page_is_unchanged(self):
        with patch("backend.ai.gateway.available", return_value=False):
            page = {"paragraphs": [PLAIN]}
            self.assertEqual(vowels.vowel_page(page, self.db), page)


class BackfillTests(VowelTests):
    def test_every_scanned_page_is_prepared_then_the_job_rests(self):
        from backend.models import ScannedPage
        from backend.redis_client import cache_clear
        cache_clear()
        for page in (8, 9, 10):
            self.db.add(ScannedPage(book_edition_id="moe_gr3_vol2_2023", pdf_page=page, printed_page=page - 1,
                                    ocr_text_ar=PLAIN if page != 9 else "كُرَةٌ"))
        self.db.commit()
        calls, gen, avail = self.ai(lambda lines: [GOOD if l == PLAIN else l for l in lines])
        with gen, avail:
            first = vowels.backfill(self.db, max_pages=2)
            second = vowels.backfill(self.db, max_pages=2)
            self.assertTrue(vowels.backfill_due())
            last = vowels.backfill(self.db, max_pages=2)
        self.assertEqual((first["pages"], second["pages"], last["pages"]), (2, 1, 0))
        self.assertTrue(last["finished_round"])
        self.assertFalse(vowels.backfill_due())   # rests for a day
        self.assertEqual(self.db.query(VowelledLine).count(), 1)  # the same line on two pages: one AI answer
        self.assertEqual(len(calls), 1)
        cache_clear()


if __name__ == "__main__":
    unittest.main()
