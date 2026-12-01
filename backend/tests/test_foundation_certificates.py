"""Foundation certificates: earned from account progress, shared by code with the first name only."""
import datetime
import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import Base
from backend.models import ChildProfile, FoundationCertificate, FoundationProgress, User
from backend.modules.curriculum import certificates


class CertificateTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.db.add(User(id="parent_1", email="p@test.local", password_hash="x", role="parent", is_verified=True))
        self.db.add(ChildProfile(id="child_1", parent_id="parent_1", name="Ann Maria Joseph", default_grade=5))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def finish(self, lesson_ids, when=datetime.datetime(2026, 11, 20, 9, 0)):
        for i, lesson_id in enumerate(lesson_ids):
            self.db.add(FoundationProgress(child_id="child_1", lesson_id=lesson_id,
                                           completed_at=when + datetime.timedelta(minutes=i)))
        self.db.commit()

    def test_nothing_is_earned_until_every_lesson_is_finished(self):
        stage_a = certificates._lessons("stage_a")
        self.finish(stage_a[:-1])
        result = certificates.certificates(self.db, "child_1")
        self.assertEqual(result["earned"], [])
        progress = {p["kind"]: p for p in result["progress"]}
        self.assertEqual((progress["stage_a"]["done"], progress["stage_a"]["total"]), (len(stage_a) - 1, len(stage_a)))
        self.assertEqual(self.db.query(FoundationCertificate).count(), 0)

    def test_finishing_stage_a_earns_one_certificate_with_a_stable_code(self):
        stage_a = certificates._lessons("stage_a")
        self.finish(stage_a)
        first = certificates.certificates(self.db, "child_1")
        self.assertEqual([c["kind"] for c in first["earned"]], ["stage_a"])
        cert = first["earned"][0]
        self.assertRegex(cert["code"], r"^JISR-[A-Z2-9]{4}-[A-Z2-9]{4}$")
        self.assertEqual(cert["name"], "Ann Maria Joseph")  # the family sees the full name
        # Earned when the last lesson was finished.
        self.assertTrue(cert["earned_at"].startswith("2026-11-20T09:"))
        again = certificates.certificates(self.db, "child_1")
        self.assertEqual(again["earned"][0]["code"], cert["code"])
        self.assertEqual(self.db.query(FoundationCertificate).count(), 1)
        self.assertEqual([p["kind"] for p in again["progress"]], ["full"])

    def test_the_whole_course_earns_both_certificates(self):
        self.finish(certificates._lessons("full"))
        kinds = [c["kind"] for c in certificates.certificates(self.db, "child_1")["earned"]]
        self.assertEqual(kinds, ["stage_a", "full"])

    def test_the_public_page_shows_the_first_name_only(self):
        self.finish(certificates._lessons("stage_a"))
        code = certificates.certificates(self.db, "child_1")["earned"][0]["code"]
        public = certificates.verify(self.db, f"  {code.lower()} ")
        self.assertEqual(public["name"], "Ann")
        self.assertEqual(public["code"], code)
        self.assertIsNone(certificates.verify(self.db, "JISR-0000-0000"))
        self.assertIsNone(certificates.verify(self.db, "x" * 50))

    def test_routes_family_only_and_public_verify(self):
        from fastapi.testclient import TestClient
        from backend.api.dependencies import get_current_user
        from backend.database import get_db
        from backend.main import app
        from backend.modules.identity.access import Principal
        self.finish(certificates._lessons("stage_a"))
        app.dependency_overrides[get_db] = lambda: self.db
        try:
            with TestClient(app) as client:
                app.dependency_overrides[get_current_user] = lambda: Principal(id="parent_1", email="p@test.local", role="parent", is_verified=True)
                mine = client.get("/api/modules/foundation/certificates", params={"child_id": "child_1"})
                self.assertEqual(mine.status_code, 200, mine.text)
                code = mine.json()["earned"][0]["code"]

                app.dependency_overrides[get_current_user] = lambda: Principal(id="parent_2", email="q@test.local", role="parent", is_verified=True)
                other = client.get("/api/modules/foundation/certificates", params={"child_id": "child_1"})
                self.assertIn(other.status_code, (403, 404))

                app.dependency_overrides.pop(get_current_user, None)
                public = client.get(f"/api/modules/foundation/certificates/verify/{code}")
                self.assertEqual(public.status_code, 200, public.text)
                self.assertEqual((public.json()["valid"], public.json()["name"]), (True, "Ann"))
                self.assertEqual(client.get("/api/modules/foundation/certificates/verify/JISR-0000-0000").status_code, 404)
        finally:
            app.dependency_overrides.clear()

    def test_deleting_the_learner_removes_their_certificates(self):
        from backend.modules.identity.service import purge_children
        self.finish(certificates._lessons("stage_a"))
        certificates.certificates(self.db, "child_1")
        purge_children(["child_1"], db=self.db)
        self.db.commit()
        self.assertEqual(self.db.query(FoundationCertificate).count(), 0)
        self.assertIsNone(self.db.get(ChildProfile, "child_1"))


if __name__ == "__main__":
    unittest.main()
