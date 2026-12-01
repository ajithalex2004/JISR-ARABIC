"""Read & Decode: the free first chapter is open to everyone; other pages need the term unlocked."""
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import Base
from backend.models import ChildProfile, TermAccess, User
from backend.modules.identity.access import Principal

FREE = {8, 9, 10}
PARENT = Principal(id="parent_1", email="p@test.local", role="parent", is_verified=True)
OTHER_PARENT = Principal(id="parent_2", email="q@test.local", role="parent", is_verified=True)
TUTOR = Principal(id="tutor_1", email="t@test.local", role="tutor", is_verified=True)


class ReaderAccessTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        for uid, email in (("parent_1", "p@test.local"), ("parent_2", "q@test.local")):
            self.db.add(User(id=uid, email=email, password_hash="x", role="parent", is_verified=True))
        self.db.add(ChildProfile(id="child_1", parent_id="parent_1", name="Ann", default_grade=5))
        self.db.commit()
        self.free = patch("backend.modules.curriculum.access.free_chapter_pages", lambda edition_id, db: set(FREE))
        self.free.start()

    def tearDown(self):
        self.free.stop()
        self.db.close()
        self.engine.dispose()

    def allowed(self, actor, page, edition="moe_gr5_vol1_2023", child_id=None):
        from backend.modules.curriculum.access import reader_page_allowed
        return reader_page_allowed(self.db, actor, edition, page, child_id)

    def unlock(self, term=1):
        self.db.add(TermAccess(child_id="child_1", grade=5, term=term, is_unlocked=True))
        self.db.commit()

    def test_the_free_chapter_is_open_to_everyone(self):
        for actor in (None, PARENT, OTHER_PARENT):
            self.assertTrue(self.allowed(actor, 9))

    def test_other_pages_need_the_term_unlocked(self):
        self.assertFalse(self.allowed(None, 30))
        self.assertFalse(self.allowed(PARENT, 30))
        self.assertFalse(self.allowed(PARENT, 30, child_id="child_1"))
        self.unlock()
        self.assertTrue(self.allowed(PARENT, 30))
        self.assertTrue(self.allowed(PARENT, 30, child_id="child_1"))
        # Term 1 bought, not Term 2.
        self.assertFalse(self.allowed(PARENT, 30, edition="moe_gr5_vol2_2023"))
        # Another family's purchase doesn't open the book.
        self.assertFalse(self.allowed(OTHER_PARENT, 30))

    def test_staff_read_every_page(self):
        self.assertTrue(self.allowed(TUTOR, 30))

    def test_routes(self):
        from fastapi.testclient import TestClient
        from backend.api.dependencies import get_current_user, get_optional_user
        from backend.database import get_db
        from backend.main import app
        app.dependency_overrides[get_db] = lambda: self.db
        try:
            with TestClient(app) as client:
                free = client.get("/api/curriculum/reader/free-pages", params={"edition_id": "moe_gr5_vol1_2023"})
                self.assertEqual(free.json()["pages"], sorted(FREE))
                self.assertEqual(client.get("/api/admin/ocr-page/30", params={"edition_id": "moe_gr5_vol1_2023"}).status_code, 402)
                self.assertEqual(client.get("/api/curriculum/page-alignments/30", params={"edition_id": "moe_gr5_vol1_2023"}).status_code, 402)
                self.assertEqual(client.get("/api/curriculum/page-alignments/9", params={"edition_id": "moe_gr5_vol1_2023"}).status_code, 200)

                app.dependency_overrides[get_optional_user] = lambda: OTHER_PARENT
                app.dependency_overrides[get_current_user] = lambda: OTHER_PARENT
                # Someone else's learner can't be used to open the book.
                self.assertEqual(client.get("/api/admin/ocr-page/30", params={"edition_id": "moe_gr5_vol1_2023",
                                                                                "child_id": "child_1"}).status_code, 403)
        finally:
            app.dependency_overrides.clear()


if __name__ == "__main__":
    unittest.main()
