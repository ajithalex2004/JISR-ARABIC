"""Email the team when someone sends feedback with the app's Feedback button.

Recipients: ``FAHIM_FEEDBACK_EMAILS`` (comma separated); when unset, the same people as the
failure alerts (``FAHIM_ALERT_EMAILS``, or every admin account). Nothing is sent when no email
transport is configured. At most ``FAHIM_FEEDBACK_EMAILS_PER_HOUR`` emails go out an hour (30
by default), so a flood of feedback cannot flood the inbox; everything is still in
Admin > Feedback.
"""
import logging
import os
from typing import List

logger = logging.getLogger("fahim.feedback")

KIND = {
    "bug": "Something is wrong",
    "curriculum": "A word, page or translation is wrong",
    "feature": "An idea",
    "general": "Something else",
}


def recipients() -> List[str]:
    configured = [e.strip() for e in os.getenv("FAHIM_FEEDBACK_EMAILS", "").split(",") if e.strip()]
    if configured:
        return configured
    from backend.alerts import alert_recipients
    return alert_recipients()


def _per_hour() -> int:
    try:
        return max(1, int(os.getenv("FAHIM_FEEDBACK_EMAILS_PER_HOUR", "30")))
    except ValueError:
        return 30


def compose(item) -> tuple:
    """Subject and plain-text body for one piece of feedback."""
    from backend.modules.billing.subscriptions import app_url
    kind = KIND.get(item.category, item.category or "Feedback")
    first_line = " ".join((item.comment or "").split())[:60]
    subject = f"[JISR feedback] {kind}: {first_line}"
    lines = [
        "New feedback from the JISR app.",
        "",
        f"About:   {kind}",
        f"Screen:  {item.page or 'not recorded'}",
        f"Class:   {item.grade or 'not given'}",
        f"From:    {item.contact_email or 'a visitor (no email given)'}",
        f"Sent:    {item.created_at:%d %b %Y, %H:%M} UTC" if item.created_at else "Sent:    just now",
        "",
        "Message:",
        item.comment or "",
        "",
        f"Read and mark it fixed: {app_url()}/#admin  (Admin > Feedback)",
    ]
    if item.contact_email:
        lines.append(f"Reply to the sender: {item.contact_email}")
    return subject, "\n".join(lines)


def notify(item) -> dict:
    """Email the team about one piece of feedback (a saved copy of it); never raises."""
    from backend.email_delivery import email_configured, send_email
    from backend.redis_client import check_rate_limit
    if not email_configured():
        return {"sent": 0, "reason": "email not configured"}
    allowed, _, _ = check_rate_limit("feedback-email", limit=_per_hour(), window_seconds=3600)
    if not allowed:
        logger.info("Feedback email skipped: the hourly limit is reached (it is in Admin > Feedback)")
        return {"sent": 0, "reason": "hourly limit"}
    try:
        subject, body = compose(item)
        sent = 0
        for recipient in recipients():
            try:
                send_email(recipient, subject, body)
                sent += 1
            except Exception as exc:   # send_email records it for Admin > System health
                logger.warning("Feedback email failed: %s", exc)
        return {"sent": sent}
    except Exception as exc:
        logger.warning("Feedback email could not be prepared: %s", exc)
        return {"sent": 0, "reason": str(exc)[:200]}
