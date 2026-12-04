"""Feedback from the app's Feedback button: anyone can send it, admins read it and mark it fixed."""
import unittest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.api.dependencies import get_current_user, get_optional_user
from backend.database import Base, get_db
from backend.main import app
from backend.models import UserFeedback
from backend.modules.identity.access import Principal

ADMIN = Principal(id="a1", email="admin@test.local", role="admin", is_verified=True)
PARENT = Principal(id="p1", email="parent@test.local", role="parent", is_verified=True)


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.db.close()
        self.engine.dispose()

    def as_user(self, who):
        app.dependency_overrides[get_optional_user] = lambda: who
        app.dependency_overrides[get_current_user] = lambda: who

    def test_a_visitor_can_send_feedback_with_the_page_it_came_from(self):
        self.as_user(None)
        r = self.client.post("/api/feedback", json={"comment": "  The audio on page 8 is too fast  ", "page": "reader",
                                                    "category": "bug", "contact_email": "mum@example.com",
                                                    "child_id": "not-theirs"})
        self.assertEqual(r.status_code, 200)
        item = self.db.query(UserFeedback).one()
        self.assertEqual((item.comment, item.page, item.category, item.contact_email, item.user_id, item.child_id),
                         ("The audio on page 8 is too fast", "reader", "bug", "mum@example.com", None, None))

    def test_a_signed_in_parent_is_recorded_with_their_email(self):
        self.as_user(PARENT)
        self.client.post("/api/feedback", json={"comment": "Love the word cards", "grade": 3})
        item = self.db.query(UserFeedback).one()
        self.assertEqual((item.user_id, item.contact_email, item.grade), ("p1", "parent@test.local", 3))

    def test_empty_or_very_long_feedback_is_refused(self):
        self.as_user(None)
        self.assertEqual(self.client.post("/api/feedback", json={"comment": "   "}).status_code, 400)
        self.assertEqual(self.client.post("/api/feedback", json={"comment": "x" * 4001}).status_code, 400)

    def test_admins_list_feedback_and_mark_it_fixed(self):
        self.as_user(None)
        self.client.post("/api/feedback", json={"comment": "First"})
        self.client.post("/api/feedback", json={"comment": "Second"})
        self.as_user(PARENT)
        self.assertEqual(self.client.get("/api/feedback").status_code, 403)
        self.as_user(ADMIN)
        items = self.client.get("/api/feedback").json()
        self.assertEqual([i["status"] for i in items], ["new", "new"])
        first = next(i for i in items if i["comment"] == "First")
        self.assertEqual(self.client.post(f"/api/feedback/{first['id']}/status", json={"status": "fixed"}).json()["status"], "fixed")
        self.assertEqual([i["comment"] for i in self.client.get("/api/feedback", params={"status": "new"}).json()], ["Second"])
        self.assertEqual([i["comment"] for i in self.client.get("/api/feedback", params={"status": "fixed"}).json()], ["First"])
        self.assertEqual(self.client.post(f"/api/feedback/{first['id']}/status", json={"status": "done"}).status_code, 400)
        self.assertEqual(self.client.post("/api/feedback/nope/status", json={"status": "fixed"}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
