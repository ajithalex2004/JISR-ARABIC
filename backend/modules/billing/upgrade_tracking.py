"""Upgrade report: which upgrade prompts are seen, clicked and lead to payments.

Each prompt in the app has a source name (e.g. "chapter_card", "ask_fahim_button"). The app
records when a prompt is shown and clicked; the source the parent last clicked (remembered on
their device for 7 days) travels with the checkout, so a checkout start and the payment it
leads to are counted for it too, with the payment's currency and amount. Renewals of a
subscription are not counted again: only the first payment came from the prompt.
"""
import datetime
import re
from typing import Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.errors import ApplicationError
from backend.models import PaymentTransaction, UpgradeEvent

SOURCE_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
BROWSER_EVENTS = ("shown", "clicked")

# How each source is labelled in the admin report (unknown sources show their name).
SOURCE_LABELS = {
    "term_card": "Locked term (card)",
    "chapter_card": "Locked chapter (card)",
    "ask_fahim_card": "Ask Fahim (card)",
    "foundation_card": "Foundation: Stage A finished",
    "foundation_stage_card": "Foundation: locked stage B-E",
    "ask_fahim_button": "Ask Fahim button",
    "catalogue_unlock_term": "Curriculum: Unlock All Chapters",
    "catalogue_locked_chapter": "Curriculum: locked chapter",
    "catalogue_other_grade": "Curriculum: unlock another grade",
    "profile": "Profile: plans",
    "subscriptions": "My Subscriptions",
    "parent_dashboard": "Parent Dashboard: plans",
    "store_app": "Mobile app Buy button",
    "reader_locked_page": "Read & Decode: locked page",
    "other": "Other",
}


def clean_source(source: Optional[str]) -> Optional[str]:
    """A valid source name, or None (an unknown or malformed value is never stored)."""
    value = (source or "").strip().lower()
    return value if SOURCE_RE.match(value) else None


def record(db: Session, *, event: str, source: str, actor=None, currency: Optional[str] = None) -> None:
    """Store one event; never fails the request it belongs to."""
    source = clean_source(source)
    if not source:
        return
    try:
        db.add(UpgradeEvent(event=event, source=source, user_id=getattr(actor, "id", None),
                            role=getattr(actor, "role", None), currency=currency))
        db.commit()
    except Exception:
        db.rollback()


def record_from_browser(db: Session, *, event: str, source: str, actor=None) -> dict:
    if event not in BROWSER_EVENTS:
        raise ApplicationError(400, f"event must be one of: {', '.join(BROWSER_EVENTS)}")
    if not clean_source(source):
        raise ApplicationError(400, "source must be a short lowercase name, e.g. chapter_card")
    record(db, event=event, source=source, actor=actor)
    return {"recorded": True}


def report(db: Session, *, days: int = 30, now: Optional[datetime.datetime] = None) -> dict:
    """Per source over the last `days` days: shown, clicked, checkouts started, payments and revenue."""
    now = now or datetime.datetime.utcnow()
    since = now - datetime.timedelta(days=days)
    rows: Dict[str, dict] = {}

    def row(source: str) -> dict:
        return rows.setdefault(source, {
            "source": source, "label": SOURCE_LABELS.get(source, source), "shown": 0, "clicked": 0,
            "checkout_started": 0, "payments": 0, "revenue": {}, "revenue_usd": 0.0,
        })

    counts = (db.query(UpgradeEvent.source, UpgradeEvent.event, func.count(UpgradeEvent.id))
              .filter(UpgradeEvent.created_at >= since).group_by(UpgradeEvent.source, UpgradeEvent.event).all())
    for source, event, count in counts:
        if event in ("shown", "clicked", "checkout_started"):
            row(source)[event] = int(count)

    from backend.modules.billing.service import paid_figures
    unattributed = {"payments": 0, "revenue": {}, "revenue_usd": 0.0}
    paid = (db.query(PaymentTransaction)
            .filter(PaymentTransaction.created_at >= since, PaymentTransaction.status == "succeeded",
                    PaymentTransaction.refunded_at.is_(None), PaymentTransaction.amount_usd > 0).all())
    for txn in paid:
        target = row(txn.upgrade_source) if txn.upgrade_source else unattributed
        figures = paid_figures(txn)
        target["payments"] += 1
        target["revenue"][figures["currency"]] = round(target["revenue"].get(figures["currency"], 0.0) + figures["amount"], 2)
        target["revenue_usd"] = round(target["revenue_usd"] + float(txn.amount_usd or 0), 2)

    def rates(r: dict) -> dict:
        r["click_rate_pct"] = round(r["clicked"] / r["shown"] * 100, 1) if r["shown"] else None
        r["payment_rate_pct"] = round(r["payments"] / r["clicked"] * 100, 1) if r["clicked"] else None
        return r

    sources: List[dict] = sorted((rates(r) for r in rows.values()),
                                 key=lambda r: (-r["revenue_usd"], -r["payments"], -r["clicked"], -r["shown"]))
    totals = {k: sum(r[k] for r in sources) for k in ("shown", "clicked", "checkout_started", "payments")}
    totals["revenue_usd"] = round(sum(r["revenue_usd"] for r in sources), 2)
    return {"days": days, "since": since.isoformat(), "sources": sources, "totals": totals,
            "unattributed": unattributed}
