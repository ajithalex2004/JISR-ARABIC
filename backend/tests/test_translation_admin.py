"""Admin > Translations: teachers search the saved English of textbook lines and correct it."""
import unittest
import unittest.mock

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.api.dependencies import get_current_user
from backend.database import Base, get_db
from backend.main import app
from backend.models import LineTranslation
from backend.modules.curriculum import authoring
from backend.modules.identity.access import Principal

TUTOR = Principal(id="t1", email="teacher@test.local", role="tutor", is_verified=True)
PARENT = Principal(id="p1", email="parent@test.local", role="parent", is_verified=True)
LINE = "أَنْظُرُ إِلَى الصُّوَرِ فِي الأَسْفَلِ"


class TranslationAdminTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.key = authoring._translation_key(LINE)
        self.db.add(LineTranslation(key=self.key, arabic=LINE, english="Look at the pictures below", source="ai",
                                    rule=authoring.TRANSLATION_RULE))
        self.db.add(LineTranslation(key=authoring._translation_key("أَنْفٌ"), arabic="أَنْفٌ", english="Nose", source="web",
                                    rule=authoring.TRANSLATION_RULE))
        self.db.commit()
        app.dependency_overrides[get_db] = lambda: self.db
        app.dependency_overrides[get_current_user] = lambda: TUTOR
        self.client = TestClient(app)
        authoring._TRANSLATION_CACHE.clear()

    def tearDown(self):
        app.dependency_overrides.clear()
        authoring._TRANSLATION_CACHE.clear()
        self.db.close()
        self.engine.dispose()

    def test_search_ignores_vowel_marks_and_finds_english_too(self):
        by_arabic = self.client.get("/api/admin/translations", params={"q": "انظر الى الصور"}).json()
        self.assertEqual([i["english"] for i in by_arabic["items"]], ["Look at the pictures below"])
        self.assertEqual(self.client.get("/api/admin/translations", params={"q": "nose"}).json()["total"], 1)
        self.assertEqual(self.client.get("/api/admin/translations").json()["total"], 2)

    def test_a_teacher_corrects_a_line_and_the_reader_shows_it(self):
        authoring._TRANSLATION_CACHE[LINE] = "Look at the pictures below"     # an old in-memory copy
        r = self.client.put(f"/api/admin/translations/{self.key}", json={"english": "Look at the pictures at the bottom"})
        self.assertEqual((r.status_code, r.json()["source"], r.json()["machine_english"]),
                         (200, "teacher", "Look at the pictures below"))
        with unittest.mock.patch.object(authoring, "_translation_db", self.Session):
            self.assertEqual(authoring._cached_translation(LINE), "Look at the pictures at the bottom")
        self.assertEqual(self.client.get("/api/admin/translations", params={"source": "teacher"}).json()["total"], 1)

    def test_undo_puts_the_machine_english_back(self):
        self.client.put(f"/api/admin/translations/{self.key}", json={"english": "Something else"})
        r = self.client.post(f"/api/admin/translations/{self.key}/undo").json()
        self.assertEqual((r["english"], r["source"]), ("Look at the pictures below", "ai"))
        self.assertEqual(self.client.post(f"/api/admin/translations/{self.key}/undo").status_code, 409)

    def test_empty_or_unknown_lines_and_other_roles_are_refused(self):
        self.assertEqual(self.client.put(f"/api/admin/translations/{self.key}", json={"english": "  "}).status_code, 400)
        self.assertEqual(self.client.put("/api/admin/translations/nope", json={"english": "x"}).status_code, 404)
        app.dependency_overrides[get_current_user] = lambda: PARENT
        self.assertEqual(self.client.get("/api/admin/translations").status_code, 403)


if __name__ == "__main__":
    unittest.main()
