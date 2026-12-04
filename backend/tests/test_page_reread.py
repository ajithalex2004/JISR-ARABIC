"""Re-reading scanned pages from their images: safe replacement, teacher pages untouched."""
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.ai.errors import AIUnavailable
from backend.database import Base
from backend.models import ScannedPage
from backend.modules.curriculum import page_reread

OLD = "لوزارة التربية والتعليم لا يسمح بإعادة\nأَكْتُبُ عمري أول يوم في المدرسة الجديدة"
NEW = "قاموسي الْمُصَوَّر\nأَكْتُبُ\nعُمْرِي\nأَوَّلُ يَوْمٍ\nأَلْبَسُ الزِّيَّ الْمَدْرَسِيَّ\nأَسْمَعُ وَأَقْرَأُ"


class RereadTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        for page, status in ((9, "automatic_extracted"), (8, "automatic_extracted"), (10, "reviewed")):
            self.db.add(ScannedPage(book_edition_id="moe_gr3_vol1_2023", pdf_page=page, printed_page=page - 1,
                                    ocr_text_ar=OLD, review_status=status))
        self.db.commit()
        self.image = patch.object(page_reread, "page_image", return_value=b"PNG")
        self.image.start()

    def tearDown(self):
        self.image.stop()
        self.db.close()
        self.engine.dispose()

    def page(self, n):
        return self.db.query(ScannedPage).filter_by(pdf_page=n).one()

    def test_pages_are_replaced_in_page_order_and_teacher_pages_are_left_alone(self):
        seen = []

        def read(image, page_label=""):
            seen.append(page_label)
            return NEW
        with patch("backend.modules.curriculum.page_ocr.transcribe_page_image", side_effect=read):
            result = page_reread.batch(self.db)
        self.assertEqual(seen, ["moe_gr3_vol1_2023 p8", "moe_gr3_vol1_2023 p9"])
        self.assertEqual(result, {"replaced": 2, "remaining": 0})
        page = self.page(8)
        self.assertEqual((page.ocr_text_ar, page.ocr_text_original, page.review_status, page.reread_status),
                         (NEW, OLD, "ai_reread", "replaced"))
        self.assertEqual(self.page(10).ocr_text_ar, OLD)   # a teacher-checked page is never re-read

    def test_a_much_shorter_reading_is_not_used(self):
        with patch("backend.modules.curriculum.page_ocr.transcribe_page_image", return_value="أَكْتُبُ عُمْرِي اليوم"):
            page_reread.batch(self.db, max_pages=1)
        page = self.page(8)
        self.assertEqual((page.ocr_text_ar, page.reread_status, page.ocr_text_original), (OLD, "kept", None))

    def test_the_batch_pauses_when_the_ai_is_unavailable(self):
        with patch("backend.modules.curriculum.page_ocr.transcribe_page_image", side_effect=AIUnavailable("quota")):
            result = page_reread.batch(self.db)
        self.assertIn("paused", result)
        self.assertEqual(result["remaining"], 2)    # nothing marked: tried again on the next run
        self.assertIsNone(self.page(8).reread_at)

    def test_a_page_without_an_image_is_skipped(self):
        with patch.object(page_reread, "page_image", return_value=None):
            page_reread.batch(self.db, max_pages=1)
        self.assertEqual((self.page(8).reread_status, self.page(8).ocr_text_ar), ("no_image", OLD))

    def test_the_original_text_can_be_restored(self):
        with patch("backend.modules.curriculum.page_ocr.transcribe_page_image", return_value=NEW):
            page_reread.batch(self.db, max_pages=1)
        self.assertTrue(page_reread.restore_original(self.db, "moe_gr3_vol1_2023", 8))
        page = self.page(8)
        self.assertEqual((page.ocr_text_ar, page.reread_status), (OLD, "restored"))
        self.assertFalse(page_reread.restore_original(self.db, "moe_gr3_vol1_2023", 8))
        # A restored page is not re-read again.
        self.assertEqual(page_reread.pending(self.db).count(), 1)

    def test_the_copyright_notice_does_not_count_against_a_new_reading(self):
        notice = ("جميع الحقوق محفوظة لوزارة التربية والتعليم لا\nيسمح بإعادة إصدار هذه الصفحة أو جزء منها أو\n"
                  "خزينها في نطاق استعادة المعلومات أو نقلها بأي\nشكل من الأشكال من دون إذن مسبق من الناشر.\n")
        page = self.page(8)
        page.ocr_text_ar = notice + "قاموسي المصور\nأكتب\nعمري"
        self.db.commit()
        with patch("backend.modules.curriculum.page_ocr.transcribe_page_image", return_value="قاموسي الْمُصَوَّر\nأَكْتُبُ\nعُمْرِي"):
            page_reread.batch(self.db, max_pages=1)
        self.assertEqual(self.page(8).reread_status, "replaced")

    def test_a_teacher_checked_page_is_re_read_when_asked_and_loses_its_sign_off(self):
        with patch("backend.modules.curriculum.page_ocr.transcribe_page_image", return_value=NEW):
            self.assertEqual(page_reread.reread_now(self.db, "moe_gr3_vol1_2023", 10), "replaced")
        self.assertEqual((self.page(10).ocr_text_ar, self.page(10).review_status), (NEW, "ai_reread"))

    def test_a_run_re_reads_the_listed_pages_in_the_background(self):
        factory = sessionmaker(bind=self.engine)
        with patch("backend.modules.curriculum.page_ocr.transcribe_page_image", return_value=NEW), \
                patch.object(page_reread.threading, "Thread") as thread:
            self.assertTrue(page_reread.start_run([("moe_gr3_vol1_2023", 8), ("moe_gr3_vol1_2023", 10)], factory))
            self.assertFalse(page_reread.start_run([], factory))   # one run at a time
            page_reread._run(*thread.call_args.kwargs["args"])
        state = page_reread.run_state()
        self.assertEqual((state["running"], state["done"], state["counts"]), (False, 2, {"replaced": 2}))
        self.db.expire_all()
        self.assertEqual(self.page(10).ocr_text_ar, NEW)

    def test_an_early_grade_page_with_tracing_letters_is_read(self):
        # Class 1 pages print rows of single letters to trace; each comes back on its own line.
        reading = ("أُحَدِّدُ الْكَلِماتِ الَّتي تَبْدَأُ بِصَوْتِ (ح)، وَأُلَوِّنُ رُسوماتِها.\n"
                   "أَتَتَبَّعُ النِّقاطَ لِأُكْمِلَ الرَّقْمَ (5).\nأَحُوطُ (5) خِرافٍ وَأُلَوِّنُها.\n"
                   "أَتَتَبَّعُ الْحُروفَ، ثُمَّ أَكْتُبُها بِنَفْسي.\n" + "حَ\n" * 6)
        page = self.page(8)
        page.ocr_text_ar = "أحدد الكلمات التي تبدأ بصوت ح وألون رسوماتها أتتبع النقاط"
        self.db.commit()
        with patch("backend.modules.curriculum.page_ocr.transcribe_page_image", return_value=reading):
            self.assertEqual(page_reread.reread_now(self.db, "moe_gr3_vol1_2023", 8), "replaced")
        self.assertEqual(self.page(8).ocr_text_ar, reading)

    def test_failed_and_kept_pages_are_retried_once(self):
        with patch("backend.modules.curriculum.page_ocr.transcribe_page_image", return_value=None):
            page_reread.batch(self.db)                     # both pages come out Failed
        self.assertEqual({self.page(8).reread_status, self.page(9).reread_status}, {"failed"})
        self.assertEqual(page_reread.pending(self.db).count(), 2)   # due for their one retry
        with patch("backend.modules.curriculum.page_ocr.transcribe_page_image", return_value=NEW):
            page_reread.batch(self.db, max_pages=1)        # page 8 succeeds on its retry
        self.assertEqual((self.page(8).reread_status, self.page(8).ocr_text_ar), ("replaced", NEW))
        with patch("backend.modules.curriculum.page_ocr.transcribe_page_image", return_value=None):
            result = page_reread.batch(self.db)            # page 9 fails again ...
        self.assertEqual((self.page(9).reread_status, result["remaining"]), ("failed", 0))   # ... and is left alone
        self.assertIsNotNone(self.page(9).reread_retried_at)

    def test_a_crash_on_the_retry_still_counts_as_the_retry(self):
        with patch("backend.modules.curriculum.page_ocr.transcribe_page_image", return_value=None):
            page_reread.batch(self.db, max_pages=1)
        with patch("backend.modules.curriculum.page_ocr.transcribe_page_image", side_effect=RuntimeError("boom")):
            page_reread.batch(self.db, max_pages=1)
        page = self.page(8)
        self.assertEqual(page.reread_status, "failed")
        self.assertIsNotNone(page.reread_retried_at)       # not retried on every run
        self.assertEqual([p.pdf_page for p in page_reread.pending(self.db)], [9])

    def test_admin_screen_endpoints(self):
        from fastapi.testclient import TestClient
        from backend.api.dependencies import get_current_user
        from backend.database import get_db
        from backend.main import app
        from backend.modules.identity.access import Principal
        app.dependency_overrides[get_db] = lambda: self.db
        app.dependency_overrides[get_current_user] = lambda: Principal(id="a1", email="a@test.local", role="admin", is_verified=True)
        try:
            with TestClient(app) as client, \
                    patch("backend.modules.curriculum.page_ocr.transcribe_page_image", return_value=NEW), \
                    patch("backend.modules.curriculum.access.free_chapter_pages", lambda edition_id, db: {8, 9}):
                books = client.get("/api/admin/page-reread/books").json()["books"]
                self.assertEqual(books, [{"edition_id": "moe_gr3_vol1_2023", "pages": 3,
                                          "outcomes": {"not_yet": 2, "teacher_checked": 1}}])
                free = client.get("/api/admin/page-reread/pages", params={"free_only": "true"}).json()["pages"]
                self.assertEqual([p["pdf_page"] for p in free], [8, 9])
                run = client.post("/api/admin/page-reread/moe_gr3_vol1_2023/8/run").json()
                self.assertEqual((run["outcome"], run["page"]["text"], run["page"]["original_text"]), ("replaced", NEW, OLD))
                self.assertEqual(client.get("/api/admin/page-reread/pages", params={"outcome": "replaced"}).json()["pages"][0]["pdf_page"], 8)
                # A teacher-checked page is not re-read from the screen either.
                self.assertEqual(client.post("/api/admin/page-reread/moe_gr3_vol1_2023/10/run").status_code, 409)
                with patch("backend.modules.curriculum.page_reread.start_run", return_value=True) as start:
                    listed = client.post("/api/admin/page-reread/run-listed", json={"free_only": True}).json()
                    self.assertEqual(listed["pages"], 2)
                    client.post("/api/admin/page-reread/run-listed", json={"include_checked": True})
                    self.assertEqual([p for _, p in start.call_args.args[0]], [8, 9, 10])
                    client.post("/api/admin/page-reread/run-listed", json={"pages": [
                        {"edition_id": "moe_gr3_vol1_2023", "pdf_page": 10}, {"edition_id": "moe_gr3_vol1_2023", "pdf_page": 8}]})
                    self.assertEqual(start.call_args.args[0], [("moe_gr3_vol1_2023", 10), ("moe_gr3_vol1_2023", 8)])
                self.assertEqual(client.get("/api/admin/page-reread/moe_gr3_vol1_2023/99").status_code, 404)
                bulk = client.post("/api/admin/pages/teacher-review", json={"pages": [
                    {"edition_id": "moe_gr3_vol1_2023", "pdf_page": 9}, {"edition_id": "moe_gr3_vol1_2023", "pdf_page": 99}],
                    "note": "Checked against the scan"}).json()
                self.assertEqual((bulk["approved"], bulk["missing"]), (1, [{"edition_id": "moe_gr3_vol1_2023", "pdf_page": 99}]))
                self.assertEqual(self.page(9).review_status, "reviewed")
                self.assertEqual(client.post("/api/admin/pages/teacher-review", json={"pages": []}).status_code, 400)
                self.assertTrue(client.post("/api/admin/page-reread/moe_gr3_vol1_2023/8/restore").json()["success"])
                self.assertEqual(client.get("/api/admin/page-reread/moe_gr3_vol1_2023/8").json()["text"], OLD)
                app.dependency_overrides[get_current_user] = lambda: Principal(id="p1", email="p@test.local", role="parent", is_verified=True)
                self.assertEqual(client.get("/api/admin/page-reread/books").status_code, 403)
        finally:
            app.dependency_overrides.clear()


if __name__ == "__main__":
    unittest.main()
