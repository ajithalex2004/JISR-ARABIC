"""Application operations; callers provide explicit database sessions and actors."""
import uuid
import datetime
import os
import hmac
import hashlib
import json
from sqlalchemy.orm import Session
from backend.models import PaymentTransaction, TermAccess, ChildProfile, User, VoucherCode, School
from backend.schemas import PaymentCheckoutRequest, PaymentResponse, AnnualCheckoutRequest, VoucherRedeemRequest, VoucherRedeemResponse, TaxInvoiceResponse, TaxInvoiceItem
from backend.errors import ApplicationError

from backend.modules.billing.pricing import (  # noqa: E402  (prices live in one place)
    PRICE_PER_TERM_USD, PRICE_ANNUAL_PASS_USD, VAT_RATE, clean_terms, find_promo, quote, record_promo_use,
)
# Development-only codes for testing checkout without a real promo code (refused in production).
DEV_PROMOS = {"DEMOFREE": 100.0, "ADEK100": 100.0, "JISR100": 100.0, "HALFPRICE": 50.0}


AED_PEG = 3.6725               # Official UAE Dirham Peg


FAHIM_TRN = "100458923100003"  # UAE FTA Tax Registration Number


def promo_pct_for(promo: str, *, parent_id, db, is_prod: bool) -> float:
    """Discount % of a promo code: admin-made codes (e.g. JISR10), or test codes outside production."""
    if not promo:
        return 0.0
    from backend.models import PromoCode
    from sqlalchemy import func
    if not is_prod and promo in DEV_PROMOS and not db.query(PromoCode).filter(func.upper(PromoCode.code) == promo).first():
        return DEV_PROMOS[promo]
    return float(find_promo(promo, parent_id=parent_id, db=db).discount_pct)


def paid_figures(txn: PaymentTransaction) -> dict:
    """What a payment charged, in its own currency (USD or AED): amount, subtotal, VAT and discount.

    Payments made before AED prices have no paid_* amounts: they were charged in USD."""
    currency = (txn.currency or "USD").upper()
    if txn.paid_amount is None:
        currency = "USD"
        amount = float(txn.amount_usd or 0)
        subtotal = float(txn.subtotal_usd) if txn.subtotal_usd is not None else (round(amount / 1.05, 2) if amount > 0 else 0.0)
        vat = float(txn.vat_amount_usd) if txn.vat_amount_usd is not None else round(amount - subtotal, 2)
        discount = float(txn.discount_amount_usd or 0)
    else:
        amount, subtotal = float(txn.paid_amount), float(txn.paid_subtotal or 0)
        vat, discount = float(txn.paid_vat or 0), float(txn.paid_discount or 0)
    aed = (lambda v: round(v, 2)) if currency == "AED" else (lambda v: round(v * AED_PEG, 2))
    usd = (lambda v: round(v, 2)) if currency == "USD" else (lambda v: round(v / AED_PEG, 2))
    return {"currency": currency, "amount": round(amount, 2), "subtotal": round(subtotal, 2), "vat": round(vat, 2),
            "discount": round(discount, 2), "amount_aed": aed(amount), "subtotal_aed": aed(subtotal),
            "vat_aed": aed(vat), "amount_usd": usd(amount)}


def send_receipt_email(txn: PaymentTransaction, *, db: Session) -> None:
    """Email the parent the receipt and tax invoice summary (best effort; never fails the payment)."""
    import logging
    try:
        from backend.email_delivery import email_configured, send_email
        parent = db.query(User).filter(User.id == txn.parent_id).first() if txn.parent_id else None
        if not parent or not parent.email or not email_configured():
            return
        invoice = get_tax_invoice(txn.receipt_number, db=db)
        item = invoice.items[0]
        cur = invoice.currency
        other = f"AED {invoice.total_aed:.2f}" if cur == "USD" else f"USD {invoice.total_usd:.2f}"
        body = (
            f"Thank you for your payment.\n\n"
            f"Receipt number: {txn.receipt_number}\n"
            f"Tax invoice number: {invoice.invoice_number}\n"
            f"Date: {invoice.issue_date}\n\n"
            f"{item.description_en}\n"
            f"Student: {invoice.student_name} (Class {invoice.grade})\n"
            f"Price: {cur} {item.unit_price:.2f}\n"
            f"Discount: {cur} {item.discount:.2f}\n"
            f"Taxable amount: {cur} {invoice.subtotal:.2f}\n"
            f"VAT 5%: {cur} {invoice.vat_amount:.2f}"
            + (f" (AED {invoice.vat_amount_aed:.2f})" if cur != "AED" else "") + "\n"
            f"Total paid: {cur} {invoice.total:.2f} ({other})\n\n"
            f"Supplier TRN: {invoice.trn}\n"
            "You can view and print the full UAE tax invoice in the app under My Subscriptions & Invoices.\n\n"
            "JISR Arabic"
        )
        send_email(parent.email, f"JISR receipt {txn.receipt_number} / Tax invoice {invoice.invoice_number}", body,
                   record_failures=False)
    except Exception as exc:
        logging.getLogger(__name__).warning("Receipt email for %s not sent: %s", txn.receipt_number, exc)


def compute_tax_breakdown(total_amount: float):
    """Compute subtotal (excl. VAT) and 5% UAE VAT from gross total."""
    if total_amount <= 0:
        return 0.0, 0.0
    subtotal = round(total_amount / (1.0 + VAT_RATE), 2)
    vat_amount = round(total_amount - subtotal, 2)
    return subtotal, vat_amount


def checkout_term(req: PaymentCheckoutRequest, *, db: Session, is_verified_provider: bool = False):
    """
    Unlock one term for USD 10, two terms for USD 20, or all three terms (the annual plan) for
    USD 30 less 15% = USD 25.50, less any promo code.
    In production: direct client calls create a pending checkout transaction.
    Access is unlocked only when is_verified_provider=True (via signed provider webhook).
    """
    child = db.query(ChildProfile).filter(ChildProfile.id == req.child_id).first()
    if not child:
        raise ApplicationError(status_code=404, detail="Child profile not found")

    is_prod = os.getenv("FAHIM_ENV", "development").lower() == "production"

    if is_prod and (req.card_number or req.cvc):
        raise ApplicationError(400, "Direct submission of raw card numbers (PAN/CVC) is forbidden in production for PCI-DSS compliance. Use provider-hosted checkout.")

    if req.idempotency_key:
        prior = db.query(PaymentTransaction).filter(PaymentTransaction.idempotency_key == req.idempotency_key).first()
        if prior:
            return _payment_response(prior, db)
    if is_prod:
        if not req.provider_payment_id:
            raise ApplicationError(402, "Complete payment with the configured provider; direct card checkout is disabled")
        if os.getenv("FAHIM_PAYMENT_PROVIDER", "").lower() not in ("stripe", "paypal"):
            raise ApplicationError(503, "A verified Stripe or PayPal provider is required")

    # In development, auto-succeed for developer convenience. In production, require verified provider.
    is_succeeded = is_verified_provider or (not is_prod)
    txn_status = "succeeded" if is_succeeded else "pending"

    is_annual = req.package_type == "annual"
    terms_to_unlock = [1, 2, 3] if is_annual else clean_terms(req.terms, req.term)
    is_annual = len(terms_to_unlock) == 3

    # An unknown or used-up promo code is refused before anything else.
    promo = (req.promo_code or "").strip().upper()
    promo_pct = promo_pct_for(promo, parent_id=child.parent_id, db=db, is_prod=is_prod)

    # Check if all selected terms are already unlocked
    if not is_annual and len(terms_to_unlock) == 1:
        single_term = terms_to_unlock[0]
        existing_access = db.query(TermAccess).filter(
            TermAccess.child_id == child.id,
            TermAccess.grade == req.grade,
            TermAccess.term == single_term,
            TermAccess.is_unlocked == True
        ).first()
        if existing_access:
            return PaymentResponse(
                success=True,
                transaction_id=existing_access.transaction_ref or "ALREADY_ACTIVE",
                receipt_number=f"REC-{req.grade}-{single_term}-ACTIVE",
                amount_usd=0.0,
                grade=req.grade,
                term=single_term,
                package_type="term",
                unlocked_terms=[single_term],
                subtotal_usd=0.0,
                vat_amount_usd=0.0,
                tax_invoice_number=f"INV-REC-{req.grade}-{single_term}",
                status="succeeded",
                message=f"Term {single_term} for Class {req.grade} is already active!"
            )

    # Price: USD 10 a term; all three terms together get 15% off; then any promo code.
    price = quote(terms_to_unlock, promo_pct=promo_pct)
    final_amount = price["total_usd"]
    subtotal, vat_amount = price["subtotal_usd"], price["vat_usd"]

    # Generate transaction reference and receipt
    txn_id = str(uuid.uuid4())
    receipt_num = f"FHM-{datetime.datetime.utcnow().strftime('%Y%m%d')}-{txn_id[:8].upper()}"
    tax_inv_num = f"INV-{datetime.datetime.utcnow().strftime('%Y%m%d')}-{txn_id[:6].upper()}"
    card_last4 = req.card_number[-4:] if req.card_number and len(req.card_number) >= 4 else "4242"

    amount_cents = int(round(final_amount * 100))
    txn = PaymentTransaction(
        id=txn_id,
        parent_id=child.parent_id,
        child_id=child.id,
        grade=req.grade,
        term=0 if is_annual else (terms_to_unlock[0] if len(terms_to_unlock) == 1 else 0),
        amount_usd=round(final_amount, 2),
        subtotal_usd=subtotal,
        vat_amount_usd=vat_amount,
        discount_amount_usd=price["discount_usd"],
        amount_cents=amount_cents,
        currency="USD",
        package_type="annual" if is_annual else "term",
        status=txn_status,
        payment_method=req.payment_method,
        card_last4=card_last4,
        promo_code=promo if promo else None,
        receipt_number=receipt_num,
        tax_invoice_number=tax_inv_num,
        idempotency_key=req.idempotency_key,
        provider_event_id=req.provider_payment_id,
        terms_purchased=",".join(map(str, terms_to_unlock)),
    )
    db.add(txn)

    # Only unlock TermAccess if payment is confirmed
    if is_succeeded:
        for t_num in terms_to_unlock:
            access = db.query(TermAccess).filter(
                TermAccess.child_id == child.id,
                TermAccess.grade == req.grade,
                TermAccess.term == t_num
            ).first()

            if not access:
                access = TermAccess(
                    child_id=child.id,
                    grade=req.grade,
                    term=t_num,
                    is_unlocked=True,
                    unlocked_at=datetime.datetime.utcnow(),
                    transaction_ref=receipt_num
                )
                db.add(access)
            else:
                access.is_unlocked = True
                access.unlocked_at = datetime.datetime.utcnow()
                access.transaction_ref = receipt_num

        # Paying unlocks this grade; it does not move the child to it. A parent
        # switches grades explicitly (POST /api/curriculum/active-grade).
        if req.grade and not child.default_grade:
            child.default_grade = req.grade
        if promo and promo not in DEV_PROMOS:
            record_promo_use(promo, parent_id=child.parent_id, payment_id=txn_id, db=db)

    db.commit()
    if is_succeeded:
        send_receipt_email(txn, db=db)

    pkg_label = "Annual Pass (All Terms 1, 2, & 3 + Ask Fahim AI)" if is_annual else f"Term(s) {', '.join(map(str, terms_to_unlock))} + Ask Fahim AI"
    return PaymentResponse(
        success=is_succeeded,
        transaction_id=txn_id,
        receipt_number=receipt_num,
        amount_usd=float(final_amount),
        grade=req.grade,
        term=terms_to_unlock[0] if len(terms_to_unlock) == 1 else 0,
        package_type="annual" if is_annual else "term",
        unlocked_terms=terms_to_unlock if is_succeeded else [],
        subtotal_usd=float(subtotal),
        vat_amount_usd=float(vat_amount),
        tax_invoice_number=tax_inv_num,
        status=txn_status,
        message=f"Payment of USD {final_amount:.2f} successful! {pkg_label} for Class {req.grade} has been cracked and unlocked." if is_succeeded else f"Checkout initiated for Class {req.grade}. Entitlements will activate once confirmed by the payment provider webhook."
    )


def _payment_response(txn: PaymentTransaction, db: Session):
    is_succeeded = txn.status == "succeeded"
    terms = ([1, 2, 3] if txn.package_type == "annual" else [txn.term]) if is_succeeded else []
    return PaymentResponse(
        success=is_succeeded,
        transaction_id=txn.id,
        receipt_number=txn.receipt_number,
        amount_usd=float(txn.amount_usd) if txn.amount_usd is not None else 0.0,
        grade=txn.grade,
        term=txn.term,
        package_type=txn.package_type,
        unlocked_terms=terms,
        subtotal_usd=float(txn.subtotal_usd) if txn.subtotal_usd is not None else 0.0,
        vat_amount_usd=float(txn.vat_amount_usd) if txn.vat_amount_usd is not None else 0.0,
        tax_invoice_number=txn.tax_invoice_number,
        status=txn.status,
        message="Payment already processed." if is_succeeded else "Payment remains pending provider webhook confirmation."
    )


def reconcile_provider_event(event_id: str, child_id: str, grade: int, term: int,
                             status: str, signature: str, *, db: Session):
    secret = os.getenv("FAHIM_PAYMENT_WEBHOOK_SECRET")
    if not secret:
        raise ApplicationError(503, "Payment provider webhook is not configured")
    payload = f"{event_id}:{child_id}:{grade}:{term}:{status}"
    expected = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature or ""):
        raise ApplicationError(401, "Invalid payment provider signature")
    prior = db.query(PaymentTransaction).filter(PaymentTransaction.provider_event_id == event_id).first()
    if prior:
        return _payment_response(prior, db)
    child = db.query(ChildProfile).filter(ChildProfile.id == child_id).first()
    if not child:
        raise ApplicationError(404, "Child profile not found")
    if status != "succeeded":
        return {"success": False, "status": status, "message": "Payment not confirmed; access remains locked."}
    req = PaymentCheckoutRequest(child_id=child_id, grade=grade, term=term, provider_payment_id=event_id,
                                 idempotency_key=f"provider:{event_id}")
    return checkout_term(req, db=db, is_verified_provider=True)


STRIPE_REF_PREFIXES = ("cs_", "in_", "pi_", "ch_")


def paid_through_stripe(txn: PaymentTransaction) -> bool:
    """A real card payment taken by Stripe (not a voucher, simulated or zero-amount checkout)."""
    if txn.provider_payment_intent_id:
        return True
    return bool(txn.provider_event_id and txn.provider_event_id.startswith(STRIPE_REF_PREFIXES)
                and (txn.amount_cents or 0) > 0)


MANUAL_REFUND_METHODS = {"bank_transfer": "Bank transfer", "cash": "Cash", "cheque": "Cheque", "other": "Other"}


def _mark_refunded(txn: PaymentTransaction, *, refund_id: str | None, db: Session, method: str,
                   reference: str | None = None, actor_id: str | None = None) -> None:
    """Record the refund and lock the terms this payment unlocked."""
    txn.status = "refunded"
    txn.refunded_at = datetime.datetime.utcnow()
    if refund_id:
        txn.provider_refund_id = refund_id
    txn.refund_method, txn.refund_reference, txn.refunded_by = method, reference, actor_id
    txn.refund_failure_reason = None
    db.query(TermAccess).filter(TermAccess.transaction_ref == txn.receipt_number).update({"is_unlocked": False})
    db.commit()


def refund_transaction(receipt_number: str, *, db: Session, actor_id: str | None = None):
    """Refund a payment in full: through Stripe for card payments, then lock its terms.

    Stripe is called first, so access is only withdrawn once the money is actually on its way back.
    Safe to retry: an already-refunded receipt is returned as is, and Stripe de-duplicates by receipt.
    """
    from backend.modules.billing import stripe_api

    txn = db.query(PaymentTransaction).filter(PaymentTransaction.receipt_number == receipt_number).first()
    if not txn:
        raise ApplicationError(404, "Payment transaction not found")
    if txn.refunded_at or txn.status == "refunded":
        return {"success": True, "status": "refunded", "receipt_number": receipt_number, "already_refunded": True,
                "refund_id": txn.provider_refund_id}
    if txn.status != "succeeded":
        raise ApplicationError(400, f"Only completed payments can be refunded (this one is {txn.status})")

    refund = None
    if paid_through_stripe(txn):
        if not stripe_api.secret_key():
            raise ApplicationError(503, "This card payment was taken by Stripe, but STRIPE_SECRET_KEY is not set, "
                                        "so it cannot be refunded from here.")
        target = stripe_api.refund_target(txn.provider_event_id, txn.provider_payment_intent_id)
        refund = stripe_api.create_refund(target, receipt_number=receipt_number, after_failed=txn.failed_refund_id)
        if refund.get("status") in ("failed", "canceled"):
            raise ApplicationError(502, f"Stripe could not refund this payment (refund {refund.get('id')} "
                                        f"{refund.get('status')}: {refund.get('failure_reason') or 'no reason given'})")
        if target.get("payment_intent") and not txn.provider_payment_intent_id:
            txn.provider_payment_intent_id = target["payment_intent"]

    _mark_refunded(txn, refund_id=(refund or {}).get("id"), db=db, method="stripe" if refund else "in_app",
                   actor_id=actor_id)
    return {"success": True, "status": "refunded", "receipt_number": receipt_number,
            "provider": "stripe" if refund else "none", "refund_id": (refund or {}).get("id"),
            "refund_status": (refund or {}).get("status")}


def handle_charge_refunded(charge: dict, *, db: Session) -> dict:
    """Stripe `charge.refunded`: a refund made anywhere (here or in the Stripe Dashboard) locks the terms.

    Only a full refund withdraws access; a partial refund is acknowledged and left to an admin.
    """
    from backend.modules.billing import stripe_api

    if not charge.get("refunded"):
        return {"received": True, "partial_refund": True, "charge": charge.get("id")}
    as_id = lambda v: v.get("id") if isinstance(v, dict) else v  # noqa: E731
    pi = as_id(charge.get("payment_intent"))
    refs = [r for r in (pi, charge.get("id"), as_id(charge.get("invoice"))) if r]

    query = db.query(PaymentTransaction)
    txn = (query.filter(PaymentTransaction.provider_payment_intent_id == pi).first() if pi else None) \
        or (query.filter(PaymentTransaction.provider_event_id.in_(refs)).first() if refs else None)
    if txn is None and pi and stripe_api.secret_key():
        purchase_refs = stripe_api.purchase_refs_for(pi)
        txn = query.filter(PaymentTransaction.provider_event_id.in_(purchase_refs)).first() if purchase_refs else None
        if txn is not None and not txn.provider_payment_intent_id:
            txn.provider_payment_intent_id = pi
    if txn is None:
        import logging
        logging.getLogger("fahim.billing").warning("charge.refunded for %s matched no payment", charge.get("id"))
        return {"received": True, "unmatched": True, "charge": charge.get("id")}
    if txn.refunded_at or txn.status == "refunded":
        return {"received": True, "receipt_number": txn.receipt_number, "already_refunded": True}
    # A refund that failed straight after (refund.failed may arrive first) must not lock access.
    if stripe_api.secret_key() and charge.get("id") and stripe_api.charge_fully_refunded(charge["id"]) is False:
        db.commit()
        return {"received": True, "receipt_number": txn.receipt_number, "refund_no_longer_valid": True}

    refunds = (charge.get("refunds") or {}).get("data") or []
    _mark_refunded(txn, refund_id=refunds[0].get("id") if refunds else None, db=db, method="stripe")
    return {"received": True, "receipt_number": txn.receipt_number, "status": "refunded"}


def mark_refunded_manually(receipt_number: str, *, method: str, reference: str, actor_id: str, db: Session) -> dict:
    """Record a refund paid outside Stripe (e.g. by bank transfer after a card refund failed).

    Nothing is sent to Stripe: the admin confirms the money has already gone back. The method,
    reference and admin are kept for the audit trail, and the terms are locked as for any refund.
    """
    method = (method or "").strip().lower()
    reference = (reference or "").strip()
    if method not in MANUAL_REFUND_METHODS:
        raise ApplicationError(400, f"Choose how the money was returned: {', '.join(MANUAL_REFUND_METHODS)}")
    if len(reference) < 3:
        raise ApplicationError(400, "Add a reference (e.g. the bank transfer reference) of at least 3 characters")
    txn = db.query(PaymentTransaction).filter(PaymentTransaction.receipt_number == receipt_number).first()
    if not txn:
        raise ApplicationError(404, "Payment transaction not found")
    if txn.refunded_at or txn.status == "refunded":
        raise ApplicationError(409, f"This payment is already refunded ({txn.refund_method or 'refunded'})")
    if txn.status != "succeeded":
        raise ApplicationError(400, f"Only completed payments can be refunded (this one is {txn.status})")
    _mark_refunded(txn, refund_id=None, db=db, method=method, reference=reference[:255], actor_id=actor_id)
    from backend.observability import audit_event
    audit_event("payment.refund_marked_manual", receipt_number=receipt_number, method=method, user_id=actor_id)
    return {"success": True, "status": "refunded", "receipt_number": receipt_number, "provider": "manual",
            "refund_method": method, "refund_reference": txn.refund_reference}


def handle_refund_failed(refund: dict, *, db: Session) -> dict:
    """Stripe `refund.failed`: the money never went back (e.g. the card was closed), so the payment
    stands again. Access is restored, the reason is kept for admins, and admins are alerted to
    return the money another way (bank transfer) or retry.
    """
    as_id = lambda v: v.get("id") if isinstance(v, dict) else v  # noqa: E731
    refund_id = refund.get("id")
    pi, charge = as_id(refund.get("payment_intent")), as_id(refund.get("charge"))
    receipt = (refund.get("metadata") or {}).get("receipt_number")

    query = db.query(PaymentTransaction)
    txn = (query.filter(PaymentTransaction.provider_refund_id == refund_id).first() if refund_id else None) \
        or (query.filter(PaymentTransaction.receipt_number == receipt).first() if receipt else None) \
        or (query.filter(PaymentTransaction.provider_payment_intent_id == pi).first() if pi else None)
    if txn is None:
        refs = [r for r in (pi, charge) if r]
        txn = query.filter(PaymentTransaction.provider_event_id.in_(refs)).first() if refs else None
    if txn is None:
        import logging
        logging.getLogger("fahim.billing").warning("refund.failed for %s matched no payment", refund_id)
        return {"received": True, "unmatched": True, "refund": refund_id}
    if txn.failed_refund_id == refund_id:
        return {"received": True, "receipt_number": txn.receipt_number, "already_recorded": True}
    if txn.refunded_at and txn.refund_method in MANUAL_REFUND_METHODS:
        # The money was returned outside Stripe; an old Stripe refund failing doesn't undo that.
        return {"received": True, "receipt_number": txn.receipt_number, "ignored": True}
    if txn.provider_refund_id and txn.provider_refund_id != refund_id:
        # A different refund of this payment succeeded; this failure changes nothing.
        return {"received": True, "receipt_number": txn.receipt_number, "ignored": True}

    reason = refund.get("failure_reason") or "unknown"
    was_refunded = bool(txn.refunded_at or txn.status == "refunded")
    txn.status, txn.refunded_at, txn.provider_refund_id = "succeeded", None, None
    txn.refund_method = txn.refund_reference = txn.refunded_by = None
    txn.failed_refund_id, txn.refund_failure_reason = refund_id, f"Stripe refund {refund_id} failed: {reason}"[:255]
    if was_refunded:
        db.query(TermAccess).filter(TermAccess.transaction_ref == txn.receipt_number).update(
            {"is_unlocked": True, "unlocked_at": datetime.datetime.utcnow()})
    db.commit()

    from backend.observability import audit_event
    audit_event("payment.refund_failed", receipt_number=txn.receipt_number, refund_id=refund_id, reason=reason)
    try:
        from backend import alerts
        amount = f"USD {float(txn.amount_usd or 0):.2f}"
        alerts.notify("payments", f"[JISR] Refund failed for receipt {txn.receipt_number}",
                      f"Stripe could not return {amount} for receipt {txn.receipt_number} "
                      f"(refund {refund_id}, reason: {reason}).\n\n"
                      "The payment is marked as paid again and the family's access has been restored.\n"
                      "Retry the refund from the admin payments page, or return the money another way "
                      "(e.g. bank transfer) and use \"Mark refunded\" there to record it.")
    except Exception:  # an alert problem must never make Stripe retry the event
        import logging
        logging.getLogger("fahim.billing").exception("Could not send the refund-failed alert")
    return {"received": True, "receipt_number": txn.receipt_number, "status": "refund_failed",
            "access_restored": was_refunded}


def handle_stripe_webhook(body: bytes, stripe_signature: str | None, *, db: Session):
    """
    Verifies Stripe signature v1 and idempotently processes successful checkout events.
    Enforces secret configuration and replay window checks.
    """
    secret = os.getenv("FAHIM_PAYMENT_WEBHOOK_SECRET", "").strip()
    if not secret:
        raise ApplicationError(503, "Payment provider webhook secret is not configured")
    if not stripe_signature:
        raise ApplicationError(401, "Missing Stripe-Signature header")

    parts = {}
    for item in stripe_signature.split(","):
        if "=" in item:
            k, v = item.strip().split("=", 1)
            parts[k] = v
    timestamp = parts.get("t")
    v1 = parts.get("v1")
    if not timestamp or not v1:
        raise ApplicationError(401, "Malformed Stripe-Signature header")

    # Anti-replay window check in production
    try:
        t_int = int(timestamp)
        now_ts = int(datetime.datetime.utcnow().timestamp())
        if abs(now_ts - t_int) > 300 and os.getenv("FAHIM_ENV", "development").lower() == "production":
            raise ApplicationError(400, "Webhook timestamp outside tolerance window")
    except ValueError:
        raise ApplicationError(401, "Invalid timestamp in Stripe-Signature")

    signed_payload = f"{timestamp}.".encode("utf-8") + body
    expected_sig = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_sig, v1):
        raise ApplicationError(401, "Invalid Stripe webhook cryptographic signature")

    try:
        event = json.loads(body.decode("utf-8"))
    except Exception:
        raise ApplicationError(400, "Invalid JSON payload in Stripe webhook")

    event_id = event.get("id")
    event_type = event.get("type")
    data_obj = event.get("data", {}).get("object", {})

    # Hosted checkout (one-off and auto-renewing) and subscription lifecycle events.
    from backend.modules.billing import subscriptions
    handled = subscriptions.handle_event(event_type, data_obj, db)
    if handled is not None:
        return handled
    if event_type == "charge.refunded":
        return handle_charge_refunded(data_obj, db=db)
    if event_type == "refund.failed":
        return handle_refund_failed(data_obj, db=db)

    if event_type in ("checkout.session.completed", "payment_intent.succeeded"):
        metadata = data_obj.get("metadata", {})
        child_id = metadata.get("child_id")
        grade = int(metadata.get("grade", 5))
        term = int(metadata.get("term", 1))
        package_type = metadata.get("package_type", "term")
        provider_id = data_obj.get("id") or event_id

        if not child_id:
            # e.g. the payment_intent of a hosted checkout, recorded from checkout.session.completed instead
            return {"received": True, "event_type": event_type, "ignored": True}

        # Idempotency check
        prior = db.query(PaymentTransaction).filter(
            (PaymentTransaction.provider_event_id == provider_id) |
            (PaymentTransaction.idempotency_key == f"stripe:{provider_id}")
        ).first()
        if prior:
            return _payment_response(prior, db)

        child = db.query(ChildProfile).filter(ChildProfile.id == child_id).first()
        if not child:
            raise ApplicationError(404, "Child profile not found for webhook event")

        req = PaymentCheckoutRequest(
            child_id=child_id,
            grade=grade,
            term=term,
            package_type=package_type,
            provider_payment_id=provider_id,
            idempotency_key=f"stripe:{provider_id}"
        )
        return checkout_term(req, db=db, is_verified_provider=True)

    return {"received": True, "event_type": event_type}


def checkout_annual_pass(req: AnnualCheckoutRequest, *, db: Session, is_verified_provider: bool = False):
    """
    Unlock the full academic year (Terms 1, 2 and 3): USD 30 less 15% = USD 25.50.
    """
    checkout_req = PaymentCheckoutRequest(
        child_id=req.child_id,
        grade=req.grade,
        term=1,
        package_type="annual",
        payment_method=req.payment_method,
        card_number=req.card_number,
        exp_month=req.exp_month,
        exp_year=req.exp_year,
        cvc=req.cvc,
        cardholder_name=req.cardholder_name,
        promo_code=req.promo_code,
        idempotency_key=req.idempotency_key,
        provider_payment_id=req.provider_payment_id
    )
    return checkout_term(checkout_req, db=db, is_verified_provider=is_verified_provider)


def redeem_voucher(req: VoucherRedeemRequest, *, db: Session):
    """
    Redeem a school-sponsored license code or institutional pass (e.g., SUNRISE2026, ADEK-ARABIC-100).
    Grants immediate full access without requiring card details.
    """
    child = db.query(ChildProfile).filter(ChildProfile.id == req.child_id).first()
    if not child:
        raise ApplicationError(status_code=404, detail="Child profile not found")

    clean_code = (req.code or "").strip().upper()
    voucher = db.query(VoucherCode).filter(VoucherCode.code == clean_code).first()

    if not voucher or not voucher.is_active:
        raise ApplicationError(
            status_code=400,
            detail=f"Voucher code '{clean_code}' is invalid, inactive, or does not exist."
        )

    if voucher.expires_at and voucher.expires_at < datetime.datetime.utcnow():
        raise ApplicationError(
            status_code=400,
            detail=f"Voucher code '{clean_code}' expired on {voucher.expires_at.strftime('%Y-%m-%d')}."
        )

    if voucher.redeemed_count >= voucher.max_redemptions:
        raise ApplicationError(
            status_code=400,
            detail=f"Voucher code '{clean_code}' has reached its maximum quota of {voucher.max_redemptions} redemptions."
        )

    # School affinity check if designated
    school_name = "UAE Partner Institution"
    if voucher.school_id:
        sch = db.query(School).filter(School.id == voucher.school_id).first()
        if sch:
            school_name = sch.name

    # Increment redemption counter
    voucher.redeemed_count += 1

    # Determine terms to unlock
    is_annual = voucher.package_type == "annual"
    terms_to_unlock = [1, 2, 3] if is_annual else [1]

    # Generate receipt and invoice identifiers
    txn_id = str(uuid.uuid4())
    receipt_num = f"VCH-{datetime.datetime.utcnow().strftime('%Y%m%d')}-{txn_id[:8].upper()}"
    tax_inv_num = f"INV-VCH-{datetime.datetime.utcnow().strftime('%Y%m%d')}-{txn_id[:6].upper()}"

    # Record 100% sponsored transaction
    txn = PaymentTransaction(
        id=txn_id,
        parent_id=child.parent_id,
        child_id=child.id,
        grade=req.grade,
        term=0 if is_annual else 1,
        amount_usd=0.0,
        subtotal_usd=0.0,
        vat_amount_usd=0.0,
        discount_amount_usd=quote(terms_to_unlock)["list_price_usd"],
        terms_purchased=",".join(map(str, terms_to_unlock)),
        currency="USD",
        package_type="annual" if is_annual else "term",
        status="succeeded",
        payment_method="school_voucher",
        voucher_code=clean_code,
        card_last4="VCHR",
        receipt_number=receipt_num,
        tax_invoice_number=tax_inv_num
    )
    db.add(txn)

    # Unlock student terms
    for t_num in terms_to_unlock:
        access = db.query(TermAccess).filter(
            TermAccess.child_id == child.id,
            TermAccess.grade == req.grade,
            TermAccess.term == t_num
        ).first()

        if not access:
            access = TermAccess(
                child_id=child.id,
                grade=req.grade,
                term=t_num,
                is_unlocked=True,
                unlocked_at=datetime.datetime.utcnow(),
                transaction_ref=receipt_num
            )
            db.add(access)
        else:
            access.is_unlocked = True
            access.unlocked_at = datetime.datetime.utcnow()
            access.transaction_ref = receipt_num

    # Redeeming unlocks this grade; it does not move the child to it.
    if req.grade and not child.default_grade:
        child.default_grade = req.grade

    db.commit()

    pkg_text = "Full Academic Year (Terms 1, 2, & 3)" if is_annual else "Term 1"
    return VoucherRedeemResponse(
        success=True,
        message=f"Institutional voucher '{clean_code}' redeemed successfully! {pkg_text} is now activated courtesy of {school_name}.",
        voucher_code=clean_code,
        package_type=voucher.package_type,
        unlocked_terms=terms_to_unlock,
        receipt_number=receipt_num,
        school_name=school_name
    )


def get_tax_invoice(receipt_number: str, *, db: Session):
    """
    Retrieve official UAE Federal Tax Authority (FTA)-compliant Tax Invoice.
    Includes TRN and 5% VAT itemization in the currency paid (USD or AED), with the AED amounts the
    UAE VAT return needs and USD equivalents.
    """
    clean_receipt = receipt_number.strip()
    txn = db.query(PaymentTransaction).filter(
        (PaymentTransaction.receipt_number == clean_receipt) |
        (PaymentTransaction.tax_invoice_number == clean_receipt) |
        (PaymentTransaction.id == clean_receipt)
    ).first()

    if not txn:
        raise ApplicationError(
            status_code=404,
            detail=f"Tax invoice not found for receipt '{clean_receipt}'"
        )

    child = db.query(ChildProfile).filter(ChildProfile.id == txn.child_id).first()
    parent = db.query(User).filter(User.id == txn.parent_id).first()

    parent_name = parent.full_name if parent else "Parent Account"
    parent_email = parent.email if parent else "parent@fahim.ae"
    student_name = child.name if child else "Student"
    school_name = child.school_name if child and child.school_name else "Sunrise International School, Abu Dhabi"

    terms = [int(t) for t in (txn.terms_purchased or "").split(",") if t.strip().isdigit()] \
        or ([1, 2, 3] if (txn.package_type == "annual" or txn.term == 0) else [txn.term])
    is_annual = len(terms) == 3
    # In the currency the parent paid (USD or AED), with AED figures for the UAE VAT return and USD equivalents.
    paid = paid_figures(txn)
    cur = paid["currency"]
    to_usd = (lambda v: round(v, 2)) if cur == "USD" else (lambda v: round(v / AED_PEG, 2))
    gross_total, discount = paid["amount"], paid["discount"]
    unit_price = round(gross_total + discount, 2)  # list price before the annual discount and promo
    taxable_amount, vat_amt = paid["subtotal"], paid["vat"]
    total_aed = paid["amount_aed"]
    renewal = " - auto-renewing subscription" if txn.subscription_id else ""
    terms_en = ", ".join(map(str, terms))

    item = TaxInvoiceItem(
        description_ar=("باقة الاشتراك السنوي الشامل - لغة عربية (الفصول 1، 2، 3)" if is_annual
                        else f"ترخيص الفصل الدراسي {'، '.join(map(str, terms))} - لغة عربية"),
        description_en=(f"Annual Full Academic Pass - Arabic Curriculum (Terms 1, 2, 3) - Class {txn.grade}{renewal}" if is_annual
                        else f"Term{'s' if len(terms) > 1 else ''} {terms_en} Full Arabic Curriculum License - Class {txn.grade}{renewal}"),
        qty=1,
        currency=cur,
        unit_price=unit_price,
        discount=discount,
        taxable_amount=taxable_amount,
        vat_amount=vat_amt,
        total=gross_total,
        unit_price_usd=to_usd(unit_price),
        discount_usd=to_usd(discount),
        taxable_amount_usd=to_usd(taxable_amount),
        vat_rate_pct=5.0,
        vat_amount_usd=to_usd(vat_amt),
        total_usd=to_usd(gross_total),
        total_aed=total_aed
    )

    inv_num = txn.tax_invoice_number or f"INV-{txn.receipt_number}"
    issue_date_str = txn.created_at.strftime("%d %B %Y, %I:%M %p UTC")

    return TaxInvoiceResponse(
        invoice_number=inv_num,
        trn=FAHIM_TRN,
        issue_date=issue_date_str,
        parent_name=parent_name,
        parent_email=parent_email,
        student_name=student_name,
        school_name=school_name,
        grade=txn.grade,
        package_type="annual" if is_annual else "term",
        payment_method=txn.payment_method,
        currency=cur,
        subtotal=taxable_amount,
        vat_amount=vat_amt,
        total=gross_total,
        subtotal_aed=paid["subtotal_aed"],
        vat_amount_aed=paid["vat_aed"],
        currency_usd="USD",
        currency_aed="AED",
        fx_rate=AED_PEG,
        subtotal_usd=to_usd(taxable_amount),
        vat_amount_usd=to_usd(vat_amt),
        total_usd=to_usd(gross_total),
        total_aed=total_aed,
        items=[item],
        status=txn.status.upper()
    )


def list_receipts(child_id: str, *, db: Session):
    """List purchase receipts and transaction history for a learner."""
    txns = db.query(PaymentTransaction).filter(
        PaymentTransaction.child_id == child_id
    ).order_by(PaymentTransaction.created_at.desc()).all()

    child = db.query(ChildProfile).filter(ChildProfile.id == child_id).first()
    school_name = child.school_name if child and child.school_name else "Sunrise International School"

    return [
        {
            "id": t.id,
            "receipt_number": t.receipt_number,
            "tax_invoice_number": t.tax_invoice_number or f"INV-{t.receipt_number}",
            "grade": t.grade,
            "term": t.term,
            "package_type": t.package_type or ("annual" if t.term == 0 else "term"),
            "amount_usd": float(t.amount_usd) if t.amount_usd is not None else 0.0,
            "subtotal_usd": float(t.subtotal_usd) if t.subtotal_usd is not None else round(float(t.amount_usd or 0) / 1.05, 2),
            "vat_amount_usd": float(t.vat_amount_usd) if t.vat_amount_usd is not None else round(float(t.amount_usd or 0) - (float(t.amount_usd or 0) / 1.05), 2),
            "amount_aed": paid_figures(t)["amount_aed"],
            # What was charged, in its currency (USD or AED).
            "currency": paid_figures(t)["currency"],
            "amount": paid_figures(t)["amount"],
            "vat_amount": paid_figures(t)["vat"],
            "status": t.status,
            "payment_method": t.payment_method,
            "card_last4": t.card_last4,
            "promo_code": t.promo_code,
            "voucher_code": t.voucher_code,
            "terms_purchased": t.terms_purchased,
            "subscription_id": t.subscription_id,
            "school_name": school_name,
            "trn": FAHIM_TRN,
            "created_at": t.created_at.isoformat()
        }
        for t in txns
    ]
