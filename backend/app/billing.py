import hashlib
import hmac
import json
import re
import time
import uuid
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request as URLRequest, urlopen

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db
from .models import BillingRecord, ProviderEvent, Subscription, SubscriptionPlan, User
from .plans import current_subscription, plan_for
from .security import current_user

router = APIRouter(tags=["billing"])
STRIPE_API = "https://api.stripe.com/v1"
WEBHOOK_TOLERANCE_SECONDS = 300


class CheckoutIn(BaseModel):
    plan_key: str = Field(min_length=1, max_length=30)


def verify_stripe_signature(
    payload: bytes,
    signature_header: str,
    secret: str,
    *,
    now: int | None = None,
) -> None:
    if not secret or not signature_header or len(signature_header) > 1024:
        raise ValueError("Invalid Stripe signature")
    values: dict[str, list[str]] = {}
    for part in signature_header.split(","):
        key, separator, value = part.partition("=")
        if not separator or not key or not value:
            raise ValueError("Invalid Stripe signature")
        values.setdefault(key, []).append(value)
    timestamps = values.get("t", [])
    signatures = values.get("v1", [])
    if len(timestamps) != 1 or not signatures:
        raise ValueError("Invalid Stripe signature")
    try:
        timestamp = int(timestamps[0])
    except ValueError as exc:
        raise ValueError("Invalid Stripe signature") from exc
    current_time = int(time.time()) if now is None else now
    if abs(current_time - timestamp) > WEBHOOK_TOLERANCE_SECONDS:
        raise ValueError("Expired Stripe signature")
    signed_payload = str(timestamp).encode() + b"." + payload
    expected = hmac.new(secret.encode(), signed_payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, candidate) for candidate in signatures):
        raise ValueError("Invalid Stripe signature")


def _stripe_request(path: str, data: dict[str, str], *, idempotency_key: str) -> dict:
    key = settings.stripe_secret_key
    if not key.startswith(("sk_test_", "sk_live_")):
        raise HTTPException(status_code=503, detail="Stripe secret key is not configured")
    request = URLRequest(
        f"{STRIPE_API}/{path.lstrip('/')}",
        data=urlencode(data).encode(),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/x-www-form-urlencoded",
            "Idempotency-Key": idempotency_key,
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=12) as response:
            result = json.loads(response.read())
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail="Stripe request failed; no billing change was applied") from exc
    if not isinstance(result, dict):
        raise HTTPException(status_code=502, detail="Stripe returned an invalid response")
    return result


def _checkout_ready(plan_key: str) -> bool:
    return bool(
        settings.stripe_secret_key.startswith(("sk_test_", "sk_live_"))
        and settings.stripe_webhook_secret.startswith("whsec_")
        and settings.stripe_price_ids.get(plan_key)
        and settings.stripe_success_url.startswith(("https://", "http://localhost"))
        and settings.stripe_cancel_url.startswith(("https://", "http://localhost"))
    )


@router.get("/api/billing/config")
def billing_config(user: User = Depends(current_user), db: Session = Depends(get_db)):
    available = [
        plan.plan_key
        for plan in db.scalars(
            select(SubscriptionPlan).where(SubscriptionPlan.is_active.is_(True))
        ).all()
        if _checkout_ready(plan.plan_key)
    ]
    return {
        "checkout_enabled": bool(available),
        "enabled_plans": available,
        "webhook_enabled": settings.stripe_webhook_secret.startswith("whsec_"),
        "mode": "test" if settings.stripe_secret_key.startswith("sk_test_") else (
            "live" if settings.stripe_secret_key.startswith("sk_live_") else None
        ),
    }


@router.post("/api/billing/checkout")
def create_checkout(
    payload: CheckoutIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    plan = plan_for(db, payload.plan_key)
    if plan.plan_key == "free":
        raise HTTPException(status_code=400, detail="Free plan does not require checkout")
    if not _checkout_ready(plan.plan_key):
        raise HTTPException(status_code=503, detail="Stripe checkout is not configured for this plan")
    if not idempotency_key or not re.fullmatch(r"[A-Za-z0-9._:-]{1,255}", idempotency_key):
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    subscription, current_plan, status = current_subscription(db, user)
    if current_plan == plan.plan_key and status in ("active", "trialing"):
        raise HTTPException(status_code=409, detail="This plan is already active")
    if subscription and subscription.provider_subscription_id and status in ("active", "trialing", "past_due"):
        raise HTTPException(status_code=409, detail="Cancel the current provider subscription before changing plans")

    session = _stripe_request(
        "checkout/sessions",
        {
            "mode": "subscription",
            "success_url": settings.stripe_success_url,
            "cancel_url": settings.stripe_cancel_url,
            "customer_email": user.email,
            "client_reference_id": str(user.id),
            "line_items[0][price]": settings.stripe_price_ids[plan.plan_key],
            "line_items[0][quantity]": "1",
            "metadata[user_id]": str(user.id),
            "metadata[plan_key]": plan.plan_key,
            "subscription_data[metadata][user_id]": str(user.id),
            "subscription_data[metadata][plan_key]": plan.plan_key,
        },
        idempotency_key=idempotency_key,
    )
    if not isinstance(session.get("url"), str) or not isinstance(session.get("id"), str):
        raise HTTPException(status_code=502, detail="Stripe did not return a usable checkout session")
    return {"checkout_url": session["url"], "session_id": session["id"]}


@router.post("/api/billing/cancel")
def cancel_subscription(user: User = Depends(current_user), db: Session = Depends(get_db)):
    subscription, plan_key, status = current_subscription(db, user)
    if not subscription or not subscription.provider_subscription_id:
        raise HTTPException(status_code=409, detail="No provider-managed subscription can be canceled")
    if subscription.cancel_at_period_end:
        return {
            "status": status,
            "cancel_at_period_end": True,
            "period_end": subscription.current_period_end,
        }
    if status not in ("active", "trialing", "past_due"):
        raise HTTPException(status_code=409, detail="Subscription is not in a cancellable state")
    response = _stripe_request(
        f"subscriptions/{quote(subscription.provider_subscription_id, safe='')}",
        {"cancel_at_period_end": "true"},
        idempotency_key=f"commercepilot-cancel-{subscription.id}-{uuid.uuid4()}",
    )
    subscription.cancel_at_period_end = bool(response.get("cancel_at_period_end", True))
    if response.get("current_period_end"):
        subscription.current_period_end = datetime.fromtimestamp(
            int(response["current_period_end"]), tz=timezone.utc
        )
    db.commit()
    return {
        "status": subscription.status,
        "cancel_at_period_end": subscription.cancel_at_period_end,
        "period_end": subscription.current_period_end,
    }


@router.get("/api/billing/history")
def billing_history(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(BillingRecord)
        .where(BillingRecord.user_id == user.id)
        .order_by(BillingRecord.created_at.desc(), BillingRecord.id.desc())
        .limit(100)
    ).all()
    return [{
        "id": row.id,
        "amount_cents": row.amount_cents,
        "currency": row.currency,
        "status": row.status,
        "description": row.description,
        "hosted_invoice_url": row.hosted_invoice_url,
        "created_at": row.created_at,
    } for row in rows]


def _metadata_value(obj: dict, key: str) -> str | None:
    metadata = obj.get("metadata")
    value = metadata.get(key) if isinstance(metadata, dict) else None
    return str(value) if value is not None else None


def _stripe_id(value) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and isinstance(value.get("id"), str):
        return value["id"]
    return None


def _unix_time(value) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc) if value else None
    except (TypeError, ValueError, OverflowError):
        return None


def _subscription_for_event(db: Session, obj: dict) -> Subscription | None:
    provider_id = _stripe_id(obj.get("id")) if obj.get("object") == "subscription" else _stripe_id(obj.get("subscription"))
    if provider_id:
        found = db.scalar(
            select(Subscription).where(Subscription.provider_subscription_id == provider_id)
        )
        if found:
            return found
    customer_id = _stripe_id(obj.get("customer"))
    if customer_id:
        found = db.scalar(
            select(Subscription)
            .where(Subscription.provider_customer_id == customer_id)
            .order_by(Subscription.id.desc())
        )
        if found:
            return found
    user_id = _metadata_value(obj, "user_id")
    if user_id and user_id.isdecimal():
        return db.scalar(
            select(Subscription)
            .where(Subscription.user_id == int(user_id))
            .order_by(Subscription.id.desc())
        )
    return None


def _sync_stripe_subscription(db: Session, obj: dict, event_type: str) -> None:
    subscription_id = _stripe_id(obj.get("id"))
    metadata_user = _metadata_value(obj, "user_id")
    user_id = int(metadata_user) if metadata_user and metadata_user.isdecimal() else None
    if not subscription_id:
        raise HTTPException(status_code=400, detail="Stripe subscription event is missing its subscription ID")
    subscription = _subscription_for_event(db, obj)
    if not subscription and user_id:
        user = db.get(User, user_id)
        if user:
            subscription = Subscription(user_id=user.id, plan_key="free", status="incomplete")
            db.add(subscription)
            db.flush()
    if not subscription:
        raise HTTPException(status_code=400, detail="Stripe subscription is not linked to a CommercePilot user")

    price_id = None
    items = obj.get("items")
    item_rows = items.get("data") if isinstance(items, dict) else None
    if isinstance(item_rows, list) and item_rows:
        price_id = _stripe_id(item_rows[0].get("price")) if isinstance(item_rows[0], dict) else None
    plan_key = next(
        (key for key, configured_price in settings.stripe_price_ids.items() if configured_price and configured_price == price_id),
        None,
    )
    if not plan_key:
        raise HTTPException(status_code=400, detail="Stripe subscription price is not configured for CommercePilot")
    plan_for(db, plan_key)

    status = obj.get("status")
    if status not in ("active", "trialing", "past_due", "canceled", "incomplete", "incomplete_expired", "unpaid", "paused"):
        raise HTTPException(status_code=400, detail="Stripe subscription has an unsupported status")
    subscription.plan_key = plan_key
    subscription.status = "canceled" if event_type == "customer.subscription.deleted" else status
    subscription.provider = "stripe"
    subscription.provider_subscription_id = subscription_id
    subscription.provider_customer_id = _stripe_id(obj.get("customer"))
    subscription.billing_interval = "month"
    subscription.current_period_start = _unix_time(obj.get("current_period_start"))
    subscription.current_period_end = _unix_time(obj.get("current_period_end"))
    subscription.cancel_at_period_end = bool(obj.get("cancel_at_period_end", False))
    subscription.canceled_at = _unix_time(obj.get("canceled_at"))


def _record_invoice(db: Session, obj: dict, event_id: str, status: str) -> None:
    subscription = _subscription_for_event(db, obj)
    if not subscription:
        raise HTTPException(status_code=400, detail="Stripe invoice is not linked to a CommercePilot user")
    invoice_id = _stripe_id(obj.get("id"))
    record = db.scalar(
        select(BillingRecord).where(
            BillingRecord.user_id == subscription.user_id,
            BillingRecord.provider_invoice_id == invoice_id,
        )
    ) if invoice_id else None
    amount = obj.get("amount_paid") if status == "paid" else obj.get("amount_due")
    try:
        amount_cents = max(0, int(amount or 0))
    except (TypeError, ValueError):
        amount_cents = 0
    if record:
        record.provider_event_id = event_id
        record.amount_cents = amount_cents
        record.status = status
    else:
        record = BillingRecord(
            user_id=subscription.user_id,
            provider="stripe",
            provider_event_id=event_id,
            provider_invoice_id=invoice_id,
            amount_cents=amount_cents,
            currency=str(obj.get("currency") or "usd").lower(),
            status=status,
        )
        db.add(record)
    record.description = str(obj.get("description") or "CommercePilot subscription invoice")[:255]
    record.hosted_invoice_url = obj.get("hosted_invoice_url")


@router.post("/api/webhooks/stripe")
async def stripe_webhook(
    request: Request,
    stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
    db: Session = Depends(get_db),
):
    if not settings.stripe_webhook_secret.startswith("whsec_"):
        raise HTTPException(status_code=503, detail="Stripe webhook signing secret is not configured")
    body = await request.body()
    try:
        verify_stripe_signature(body, stripe_signature or "", settings.stripe_webhook_secret)
        event = json.loads(body)
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid Stripe webhook signature or payload") from exc
    if not isinstance(event, dict) or not isinstance(event.get("id"), str) or not isinstance(event.get("type"), str):
        raise HTTPException(status_code=400, detail="Invalid Stripe event shape")
    event_id = event["id"]
    if db.scalar(select(ProviderEvent).where(ProviderEvent.provider_event_id == event_id)):
        return {"received": True, "duplicate": True}

    event_type = event["type"]
    event_data = event.get("data")
    obj = event_data.get("object") if isinstance(event_data, dict) else None
    if not isinstance(obj, dict):
        raise HTTPException(status_code=400, detail="Stripe event is missing its object")
    if event_type == "checkout.session.completed":
        user_id = _metadata_value(obj, "user_id")
        plan_key = _metadata_value(obj, "plan_key")
        subscription_id = _stripe_id(obj.get("subscription"))
        customer_id = _stripe_id(obj.get("customer"))
        if not user_id or not user_id.isdecimal() or not subscription_id or not plan_key:
            raise HTTPException(status_code=400, detail="Checkout event is missing CommercePilot metadata")
        user = db.get(User, int(user_id))
        plan = plan_for(db, plan_key)
        if not user or plan.plan_key == "free":
            raise HTTPException(status_code=400, detail="Checkout event references an invalid account or plan")
        subscription = db.scalar(
            select(Subscription)
            .where(Subscription.user_id == user.id)
            .order_by(Subscription.id.desc())
        )
        if not subscription:
            subscription = Subscription(user_id=user.id, plan_key=plan.plan_key, status="incomplete")
            db.add(subscription)
        subscription.provider = "stripe"
        subscription.provider_customer_id = customer_id
        subscription.provider_subscription_id = subscription_id
        subscription.plan_key = plan.plan_key
        subscription.status = "incomplete"
    elif event_type in ("customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted"):
        _sync_stripe_subscription(db, obj, event_type)
    elif event_type in ("invoice.paid", "invoice.payment_failed"):
        _record_invoice(db, obj, event_id, "paid" if event_type == "invoice.paid" else "failed")

    db.add(ProviderEvent(provider="stripe", provider_event_id=event_id, event_type=event_type))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if db.scalar(select(ProviderEvent).where(ProviderEvent.provider_event_id == event_id)):
            return {"received": True, "duplicate": True}
        raise
    return {"received": True, "duplicate": False}
