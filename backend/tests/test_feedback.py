"""Feedback from the app's Feedback button: anyone can send it, admins read it and mark it fixed."""
import datetime
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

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


    def test_new_feedback_emails_the_team(self):
        self.as_user(None)
        sent = []
        with patch.dict(os.environ, {"FAHIM_FEEDBACK_EMAILS": "team@example.com, owner@example.com", "RESEND_API_KEY": "x"}), \
                patch("backend.email_delivery.send_email", side_effect=lambda to, subject, body, **k: sent.append((to, subject, body))), \
                patch("backend.redis_client.check_rate_limit", return_value=(True, 1, 0)):
            self.client.post("/api/feedback", json={"comment": "Audio too fast\non page 8", "category": "bug",
                                                    "page": "reader", "grade": 3, "contact_email": "mum@example.com"})
        self.assertEqual([to for to, _, _ in sent], ["team@example.com", "owner@example.com"])
        subject, body = sent[0][1], sent[0][2]
        self.assertEqual(subject, "[JISR feedback] Something is wrong: Audio too fast on page 8")   # one line
        for words in ("Screen:  reader", "Class:   3", "From:    mum@example.com", "Audio too fast\non page 8", "Admin > Feedback"):
            self.assertIn(words, body)

    def test_no_email_without_a_mail_service_or_past_the_hourly_limit(self):
        from backend.modules import feedback_alerts
        item = SimpleNamespace(category="general", comment="Hi", page=None, grade=None, contact_email=None,
                               created_at=datetime.datetime(2026, 12, 4, 9, 30))
        with patch.dict(os.environ, {"RESEND_API_KEY": "", "FAHIM_SMTP_HOST": ""}):
            self.assertEqual(feedback_alerts.notify(item)["reason"], "email not configured")
        with patch.dict(os.environ, {"RESEND_API_KEY": "x"}), \
                patch("backend.redis_client.check_rate_limit", return_value=(False, 31, 100)), \
                patch("backend.email_delivery.send_email") as send:
            self.assertEqual(feedback_alerts.notify(item)["reason"], "hourly limit")
        send.assert_not_called()

    def test_a_failing_email_does_not_lose_the_feedback(self):
        self.as_user(None)
        with patch.dict(os.environ, {"FAHIM_FEEDBACK_EMAILS": "team@example.com", "RESEND_API_KEY": "x"}), \
                patch("backend.email_delivery.send_email", side_effect=RuntimeError("mail down")), \
                patch("backend.redis_client.check_rate_limit", return_value=(True, 1, 0)):
            r = self.client.post("/api/feedback", json={"comment": "Still saved"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.db.query(UserFeedback).one().comment, "Still saved")

if __name__ == "__main__":
    unittest.main()
