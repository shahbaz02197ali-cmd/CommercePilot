from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .database import get_db
from .models import AuditLog, Product, Subscription, User
from .plans import current_subscription, plan_for, total_product_count, usage_for
from .security import current_admin

router = APIRouter(prefix="/api/admin", tags=["admin"])


class UserUpdate(BaseModel):
    is_active: bool | None = None
    role: str | None = Field(default=None, pattern="^(seller|admin)$")


class SubscriptionUpdate(BaseModel):
    plan_key: str = Field(min_length=1, max_length=30)
    status: str = Field(pattern="^(active|past_due|canceled|expired)$")


def _subscription_summary(db: Session, user: User) -> dict:
    subscription, effective_plan_key, effective_status = current_subscription(db, user)
    plan = plan_for(db, effective_plan_key)
    return {
        "plan_key": effective_plan_key,
        "status": effective_status,
        "usage": usage_for(db, user.id, plan),
        "period_start": subscription.current_period_start if subscription else None,
        "period_end": subscription.current_period_end if subscription else None,
        "cancel_at_period_end": subscription.cancel_at_period_end if subscription else False,
    }


def _record_admin_action(db: Session, admin: User, action: str, target: User, details: str) -> None:
    db.add(
        AuditLog(
            user_id=admin.id,
            action=action,
            entity_type="user",
            entity_id=str(target.id),
            details=details,
        )
    )

def _latest_subscription_ids():
    return (
        select(
            Subscription.user_id.label("user_id"),
            func.max(Subscription.id).label("subscription_id"),
        )
        .group_by(Subscription.user_id)
        .subquery()
    )


@router.get("/overview")
def admin_overview(
    admin: User = Depends(current_admin),
    db: Session = Depends(get_db),
):
    total_users = db.scalar(select(func.count(User.id))) or 0
    active_users = db.scalar(select(func.count(User.id)).where(User.is_active.is_(True))) or 0
    suspended_users = total_users - active_users
    total_products = db.scalar(select(func.count(Product.id))) or 0
    active_listings = db.scalar(select(func.count(Product.id)).where(Product.status == "active")) or 0
    latest = _latest_subscription_ids()
    subscriptions = db.execute(
        select(Subscription.plan_key, func.count(Subscription.id))
        .join(latest, Subscription.id == latest.c.subscription_id)
        .group_by(Subscription.plan_key)
    ).all()
    return {
        "users": {
            "total": total_users,
            "active": active_users,
            "suspended": suspended_users,
        },
        "subscriptions_by_plan": {plan_key: count for plan_key, count in subscriptions},
        "products": {"total": total_products, "active_listings": active_listings},
    }


@router.get("/users")
def admin_users(
    search: str = Query(default="", max_length=160),
    status: str = Query(default="all", pattern="^(all|active|suspended)$"),
    plan_key: str | None = Query(default=None, max_length=30),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    admin: User = Depends(current_admin),
    db: Session = Depends(get_db),
):
    latest = _latest_subscription_ids()
    query = (
        select(User)
        .outerjoin(latest, User.id == latest.c.user_id)
        .outerjoin(Subscription, Subscription.id == latest.c.subscription_id)
        .order_by(User.id.desc())
    )
    if search.strip():
        term = f"%{search.strip().lower()}%"
        query = query.where(
            func.lower(User.email).like(term) | func.lower(User.full_name).like(term)
        )
    if status == "active":
        query = query.where(User.is_active.is_(True))
    elif status == "suspended":
        query = query.where(User.is_active.is_(False))
    if plan_key:
        query = query.where(Subscription.plan_key == plan_key)

    users = db.scalars(query.offset(offset).limit(limit)).all()
    result = []
    for user in users:
        summary = _subscription_summary(db, user)
        result.append({
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "is_active": user.is_active,
            "created_at": user.created_at,
            "subscription": summary,
        })
    return {"items": result, "offset": offset, "limit": limit}


@router.get("/users/{user_id}")
def admin_user_detail(
    user_id: int,
    admin: User = Depends(current_admin),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "is_active": user.is_active,
        "email_verified": user.email_verified,
        "created_at": user.created_at,
        "subscription": _subscription_summary(db, user),
    }


@router.patch("/users/{user_id}")
def update_user(
    user_id: int,
    payload: UserUpdate,
    admin: User = Depends(current_admin),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="At least one account field is required")
    if user.id == admin.id and (
        changes.get("is_active") is False or changes.get("role") not in (None, "admin")
    ):
        raise HTTPException(status_code=400, detail="You cannot suspend or demote your own account")
    for key, value in changes.items():
        setattr(user, key, value)
    _record_admin_action(db, admin, "admin.user.updated", user, ",".join(sorted(changes)))
    db.commit()
    return {"id": user.id, "role": user.role, "is_active": user.is_active}


@router.get("/subscriptions")
def admin_subscriptions(
    plan_key: str | None = Query(default=None, max_length=30),
    status: str | None = Query(default=None, max_length=30),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    admin: User = Depends(current_admin),
    db: Session = Depends(get_db),
):
    latest = _latest_subscription_ids()
    query = (
        select(Subscription)
        .join(latest, Subscription.id == latest.c.subscription_id)
        .order_by(Subscription.id.desc())
    )
    if plan_key:
        query = query.where(Subscription.plan_key == plan_key)
    if status:
        query = query.where(Subscription.status == status)
    rows = db.scalars(query.offset(offset).limit(limit)).all()
    items = []
    for subscription in rows:
        user = db.get(User, subscription.user_id)
        if not user:
            continue
        items.append({
            "id": subscription.id,
            "user_id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "plan_key": subscription.plan_key,
            "status": subscription.status,
            "period_start": subscription.current_period_start,
            "period_end": subscription.current_period_end,
            "cancel_at_period_end": subscription.cancel_at_period_end,
        })
    return {"items": items, "offset": offset, "limit": limit, "requested_by": admin.id}


@router.patch("/users/{user_id}/subscription")
def update_user_subscription(
    user_id: int,
    payload: SubscriptionUpdate,
    admin: User = Depends(current_admin),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    plan_for(db, payload.plan_key)
    subscription = db.scalar(
        select(Subscription)
        .where(Subscription.user_id == user_id)
        .order_by(Subscription.id.desc())
    )
    if not subscription:
        subscription = Subscription(user_id=user_id, plan_key=payload.plan_key, status=payload.status)
        db.add(subscription)
    else:
        if subscription.provider_subscription_id and subscription.status in ("active", "trialing", "past_due"):
            raise HTTPException(
                status_code=409,
                detail="Cancel the provider subscription before applying a manual plan change",
            )
        subscription.plan_key = payload.plan_key
        subscription.status = payload.status
        subscription.provider = None
        subscription.provider_customer_id = None
        subscription.provider_subscription_id = None
        subscription.cancel_at_period_end = False
        subscription.current_period_start = None
        subscription.current_period_end = None
        subscription.canceled_at = datetime.now(timezone.utc) if payload.status == "canceled" else None
    _record_admin_action(
        db,
        admin,
        "admin.subscription.updated",
        user,
        f"plan={payload.plan_key};status={payload.status}",
    )
    db.commit()
    return {"user_id": user.id, "plan_key": payload.plan_key, "status": payload.status}
