"""A page read from its scan is shown as read, even where hand-written page text exists.

Classes 5-8, Term 1, Chapter 1 have hand-written page text in the code. For Class 7 printed page
12 it was a made-up summary (Burj Khalifa, sea turtles) instead of the Ministry's passage.
"""
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import Base
from backend.models import ScannedPage
from backend.modules.curriculum import authoring

SCAN = "الإِجَازَةُ رَاحَةٌ لِلنَّفْسِ\nالإِجَازَةُ فُرْصَةٌ جَيِّدَةٌ لِلْقِيَامِ بِعَادَاتٍ صِحِّيَّةٍ"
EDITION = "moe_gr7_vol1_2023"


class ScanReadingWinsTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.translate = patch.object(authoring, "translate_paragraphs", lambda paras: ["" for _ in paras])
        self.translate.start()

    def tearDown(self):
        self.translate.stop()
        self.db.close()
        self.engine.dispose()

    def page_text(self):
        return "\n".join(authoring._get_ocr_page(13, edition_id=EDITION, db=self.db)["paragraphs"])

    def store(self, **fields):
        self.db.add(ScannedPage(book_edition_id=EDITION, pdf_page=13, printed_page=12, ocr_text_ar=SCAN, **fields))
        self.db.commit()

    def test_the_hand_written_page_is_used_while_the_page_was_never_read_from_its_scan(self):
        self.assertIn("خَلِيفَة", self.page_text())                  # the hand-written page
        self.store(review_status="automatic_extracted")              # a PDF text layer only
        self.assertIn("خَلِيفَة", self.page_text())

    def test_a_page_re_read_from_its_scan_is_shown_as_read(self):
        self.store(review_status="ai_reread", reread_status="replaced")
        text = self.page_text()
        self.assertIn("رَاحَةٌ لِلنَّفْسِ", text)
        self.assertNotIn("خَلِيفَة", text)

    def test_a_page_read_at_upload_or_checked_by_a_teacher_is_shown_too(self):
        self.store(review_status="ai_ocr", reread_status="at_upload")
        self.assertIn("رَاحَةٌ لِلنَّفْسِ", self.page_text())
        page = self.db.query(ScannedPage).one()
        page.review_status, page.reread_status, page.reviewed_by = "reviewed", None, "teacher-1"
        self.db.commit()
        self.assertIn("رَاحَةٌ لِلنَّفْسِ", self.page_text())


if __name__ == "__main__":
    unittest.main()
