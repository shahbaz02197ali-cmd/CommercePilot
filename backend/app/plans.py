import json
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Product, Subscription, SubscriptionPlan, User


def plan_for(db: Session, plan_key: str) -> SubscriptionPlan:
    plan = db.get(SubscriptionPlan, plan_key)
    if not plan or not plan.is_active:
        raise HTTPException(status_code=503, detail="Subscription plan configuration is unavailable")
    return plan


def plan_dict(plan: SubscriptionPlan, *, checkout_enabled: bool = False) -> dict:
    try:
        features = json.loads(plan.features_json)
    except (TypeError, json.JSONDecodeError):
        raise HTTPException(status_code=500, detail="Subscription plan configuration is invalid")
    return {
        "name": plan.name,
        "price_usd": plan.price_cents / 100,
        "interval": plan.interval,
        "listing_limit": plan.listing_limit,
        "features": features,
        "checkout_enabled": checkout_enabled,
    }


def plan_catalogue(
    db: Session,
    stripe_secret_key: str,
    stripe_webhook_secret: str,
    stripe_price_ids: dict[str, str],
) -> dict[str, dict]:
    plans = db.scalars(
        select(SubscriptionPlan).where(SubscriptionPlan.is_active.is_(True)).order_by(SubscriptionPlan.price_cents)
    ).all()
    return {
        plan.plan_key: plan_dict(
            plan,
            checkout_enabled=(
                plan.plan_key != "free"
                and stripe_secret_key.startswith(("sk_test_", "sk_live_"))
                and stripe_webhook_secret.startswith("whsec_")
                and bool(stripe_price_ids.get(plan.plan_key))
            ),
        )
        for plan in plans
    }


def active_listing_count(db: Session, user_id: int) -> int:
    return db.scalar(
        select(func.count(Product.id)).where(
            Product.user_id == user_id,
            Product.status == "active",
        )
    ) or 0


def total_product_count(db: Session, user_id: int) -> int:
    return db.scalar(select(func.count(Product.id)).where(Product.user_id == user_id)) or 0


def current_subscription(db: Session, user: User) -> tuple[Subscription | None, str, str]:
    subscription = db.scalar(
        select(Subscription)
        .where(Subscription.user_id == user.id)
        .order_by(Subscription.id.desc())
    )
    if not subscription:
        return None, "free", "active"

    status = subscription.status
    effective_plan = subscription.plan_key
    end = subscription.current_period_end
    if end and end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    if status in ("active", "trialing") and end and end <= datetime.now(timezone.utc):
        status = "expired"
    if status not in ("active", "trialing"):
        effective_plan = "free"
    return subscription, effective_plan, status


def usage_for(db: Session, user_id: int, plan: SubscriptionPlan) -> dict[str, int]:
    active = active_listing_count(db, user_id)
    used = total_product_count(db, user_id) if plan.plan_key == "free" else active
    return {"used": used, "limit": plan.listing_limit, "active": active}
