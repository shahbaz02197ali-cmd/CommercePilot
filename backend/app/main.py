from contextlib import asynccontextmanager
import os
import json
import hashlib
import hmac
import secrets
import smtplib
from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session
from sqlalchemy import select, func, update
from .database import get_db, SessionLocal
from .models import User, AccountToken, Product, Subscription, ConnectedStore, Order, Customer, InventoryMovement, Supplier, Automation, EmailCampaign, SupportTicket, LoginAttempt, MfaConfig, MfaRecoveryCode, MfaChallenge
from .security import hash_password, verify_password, create_token, current_user
from .config import settings
from .email import send_account_link, send_marketing_campaign
from .ai import AIProviderError, generate_text
from .plans import active_listing_count, current_subscription as subscription_state, plan_catalogue, plan_for, total_product_count
from .admin import router as admin_router
from .billing import router as billing_router
from .catalog import router as catalog_router
from .product_schemas import ProductIn, ProductPatch
from .mfa import new_totp_secret, encrypt_secret, decrypt_secret, provisioning_uri, verify_totp, create_recovery_codes, recovery_code_hash

@asynccontextmanager
async def lifespan(_: FastAPI):
    seed_demo()
    yield

app = FastAPI(title="CommercePilot API", version="1.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.include_router(admin_router)
app.include_router(billing_router)
app.include_router(catalog_router)

class RegisterIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=160)
    password: str = Field(min_length=10, max_length=128)
class LoginIn(BaseModel):
    email: EmailStr
    password: str

class MfaLoginIn(BaseModel):
    challenge_token: str = Field(min_length=20, max_length=256)
    code: str = Field(min_length=6, max_length=32)
class EmailTokenIn(BaseModel):
    token: str = Field(min_length=20, max_length=256)

class ForgotPasswordIn(BaseModel):
    email: EmailStr

class ResetPasswordIn(BaseModel):
    token: str = Field(min_length=20, max_length=256)
    new_password: str = Field(min_length=10, max_length=128)


ACCOUNT_TOKEN_MINUTES = 30


def _issue_account_token(db: Session, user: User, purpose: str) -> str:
    now = datetime.now(timezone.utc)
    db.query(AccountToken).filter(
        AccountToken.user_id == user.id,
        AccountToken.purpose == purpose,
        AccountToken.used_at.is_(None),
    ).update({AccountToken.used_at: now}, synchronize_session=False)
    raw_token = secrets.token_urlsafe(32)
    db.add(AccountToken(
        user_id=user.id,
        purpose=purpose,
        token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
        expires_at=now + timedelta(minutes=ACCOUNT_TOKEN_MINUTES),
    ))
    db.commit()
    return raw_token


def _consume_account_token(db: Session, raw_token: str, purpose: str):
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    row = db.scalar(select(AccountToken).where(
        AccountToken.token_hash == token_hash,
        AccountToken.purpose == purpose,
        AccountToken.used_at.is_(None),
    ))
    if not row:
        return None
    expires_at = row.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        row.used_at = datetime.now(timezone.utc)
        db.commit()
        return None
    row.used_at = datetime.now(timezone.utc)
    return row
def subscription_for(db: Session, user: User):
    sub, plan_key, status = subscription_state(db, user)
    return {
        "plan_key": plan_key,
        "status": status,
        "period_start": sub.current_period_start if sub else None,
        "period_end": sub.current_period_end if sub else None,
        "cancel_at_period_end": sub.cancel_at_period_end if sub else False,
    }

def seed_demo():
    if os.getenv("APP_ENV", "development").lower() != "development":
        return
    db = SessionLocal()
    try:
        if db.scalar(select(User).where(User.email == settings.demo_email)):
            return
        user = User(email=settings.demo_email, full_name="Demo Seller", password_hash=hash_password(settings.demo_password), role="seller", email_verified=True)
        db.add(user); db.commit(); db.refresh(user)
        db.add(Subscription(user_id=user.id, plan_key="free", status="active"))
        db.add(Product(user_id=user.id, sku="CP-DEMO-001", title="Wireless Headphones", description="Demo product — sample data only.", price=29.99, cost=12.00, quantity=50, status="draft"))
        db.add_all([
            ConnectedStore(user_id=user.id, platform="amazon", store_name="Demo Amazon", connection_status="demo"),
            ConnectedStore(user_id=user.id, platform="ebay", store_name="Demo eBay", connection_status="demo"),
            ConnectedStore(user_id=user.id, platform="shopify", store_name="Demo Shopify", connection_status="demo")
        ])
        db.commit()
    finally:
        db.close()

@app.get("/api/integrations/marketplaces")
def marketplace_integrations(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Report provider app readiness without exposing any credential values."""
    providers = [
        ("amazon", "Amazon", ("AMAZON_LWA_CLIENT_ID", "AMAZON_LWA_CLIENT_SECRET", "AMAZON_REDIRECT_URI"),
         "Amazon SP-API app credentials and seller authorization are required."),
        ("ebay", "eBay", ("EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET", "EBAY_REDIRECT_URI"),
         "eBay developer application credentials and seller consent are required."),
        ("shopify", "Shopify", ("SHOPIFY_API_KEY", "SHOPIFY_API_SECRET"),
         "A Shopify app and shop-specific OAuth approval are required."),
        ("etsy", "Etsy", ("ETSY_CLIENT_ID", "ETSY_CLIENT_SECRET", "ETSY_REDIRECT_URI"),
         "Etsy app credentials and seller authorization are required."),
        ("woocommerce", "WooCommerce", (),
         "Each store owner must provide its HTTPS store URL and REST API credentials."),
    ]
    results = []
    for key, label, env_names, note in providers:
        configured = bool(env_names) and all(os.getenv(name, "").strip() for name in env_names)
        stores = db.scalars(select(ConnectedStore).where(
            ConnectedStore.user_id == user.id, ConnectedStore.platform == key
        )).all()
        results.append({
            "provider": key,
            "name": label,
            "app_configured": configured,
            "connected_stores": sum(1 for store in stores if store.connection_status == "connected"),
            "store_records": len(stores),
            "status": "app_ready" if configured else "credentials_required",
            "next_step": note,
        })
    return {"providers": results, "token_storage": "AES-GCM encrypted at rest"}


@app.get("/api/ai/status")
def ai_status(user: User = Depends(current_user)):
    return {
        "provider": "Google Gemini",
        "configured": bool(settings.gemini_api_key),
        "model": settings.gemini_model,
        "note": "Provider quota and pricing depend on your Google AI Studio account and current terms.",
    }


@app.post("/api/ai/product-description")
def ai_product_description(payload: AIProductDescriptionIn, user: User = Depends(current_user)):
    features = "; ".join(item.strip()[:180] for item in payload.features if item.strip())
    prompt = (
        "Write an original, accurate e-commerce product description. Do not invent certifications, "
        "materials, performance claims, warranties, or specifications. Use only the supplied facts. "
        "Return a concise title, a readable paragraph, and 4 to 6 factual bullet points.\n"
        f"Product: {payload.title}\nCategory: {payload.category}\n"
        f"Known features: {features or 'Not supplied'}\nTone: {payload.tone}"
    )
    try:
        return {"description": generate_text(prompt, 700), "provider": "gemini"}
    except AIProviderError as exc:
        raise HTTPException(503, str(exc)) from exc


@app.post("/api/ai/chat")
def ai_product_chat(payload: AIChatIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    products = db.scalars(select(Product).where(Product.user_id == user.id).order_by(Product.updated_at.desc()).limit(30)).all()
    catalogue = [
        {"title": item.title, "description": item.description[:500], "price": item.price,
         "currency": item.currency, "quantity": item.quantity, "status": item.status}
        for item in products
    ]
    prompt = (
        "You are CommercePilot's seller product assistant. Answer using the seller catalogue below. "
        "Do not claim stock, price, shipping, or policy details that are not present. If the catalogue "
        "does not contain the answer, say what information is missing. Do not reveal other users' data.\n"
        f"Seller catalogue JSON: {json.dumps(catalogue, ensure_ascii=False)}\n"
        f"Customer question: {payload.message}"
    )
    try:
        return {"reply": generate_text(prompt, 700), "provider": "gemini"}
    except AIProviderError as exc:
        raise HTTPException(503, str(exc)) from exc


@app.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(select(1))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database health check failed") from exc
    return {"status":"ok","service":"CommercePilot API","environment":os.getenv("APP_ENV", "development"),"database":"connected"}

@app.get("/api/plans")
def plans(db: Session = Depends(get_db)):
    return plan_catalogue(
        db,
        settings.stripe_secret_key,
        settings.stripe_webhook_secret,
        settings.stripe_price_ids,
    )

@app.post("/api/auth/register", status_code=201)
def register(payload: RegisterIn, db: Session = Depends(get_db)):
    email = payload.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "Email already registered")
    user = User(email=email, full_name=payload.full_name, password_hash=hash_password(payload.password))
    db.add(user)
    db.flush()
    db.add(Subscription(user_id=user.id, plan_key="free", status="active"))
    db.commit()
    db.refresh(user)
    raw_token = _issue_account_token(db, user, "verify_email")
    verification_url = f"{settings.frontend_url}/verify-email?token={raw_token}"
    try:
        email_sent = send_account_link(user.email, "Verify your CommercePilot account", verification_url)
    except (OSError, smtplib.SMTPException):
        email_sent = False
    return {
        "message": "Account created. Check your email to verify your address." if email_sent
                  else "Account created. Email delivery is not configured; verification email could not be sent.",
        "user_id": user.id,
        "verification_email_sent": email_sent,
    }

LOGIN_EMAIL_FAILURE_LIMIT = 5
LOGIN_IP_FAILURE_LIMIT = 20
LOGIN_FAILURE_WINDOW_MINUTES = 15


def _login_rate_limited(db: Session, email: str, ip_address: str, now=None) -> bool:
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(minutes=LOGIN_FAILURE_WINDOW_MINUTES)
    recent_failures = LoginAttempt.attempted_at >= cutoff
    failed_attempt = LoginAttempt.succeeded.is_(False)
    email_failures = db.scalar(
        select(func.count(LoginAttempt.id)).where(
            failed_attempt,
            recent_failures,
            LoginAttempt.email == email,
        )
    ) or 0
    if email_failures >= LOGIN_EMAIL_FAILURE_LIMIT:
        return True

    ip_failures = db.scalar(
        select(func.count(LoginAttempt.id)).where(
            failed_attempt,
            recent_failures,
            LoginAttempt.ip_address == ip_address,
        )
    ) or 0
    return ip_failures >= LOGIN_IP_FAILURE_LIMIT



@app.post("/api/auth/verify-email")
def verify_email(payload: EmailTokenIn, db: Session = Depends(get_db)):
    token = _consume_account_token(db, payload.token, "verify_email")
    if not token:
        raise HTTPException(400, "Verification link is invalid or expired")
    user = db.get(User, token.user_id)
    if not user or not user.is_active:
        db.rollback()
        raise HTTPException(400, "Verification link is invalid or expired")
    user.email_verified = True
    db.commit()
    return {"message": "Email address verified successfully"}


@app.post("/api/auth/verification-email")
def resend_verification_email(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.email_verified:
        return {"message": "Email address is already verified"}
    now = datetime.now(timezone.utc)
    recent = db.scalar(select(AccountToken.id).where(
        AccountToken.user_id == user.id,
        AccountToken.purpose == "verify_email",
        AccountToken.created_at >= now - timedelta(minutes=1),
    ))
    if recent:
        raise HTTPException(429, "Please wait before requesting another verification email")
    raw_token = _issue_account_token(db, user, "verify_email")
    url = f"{settings.frontend_url}/verify-email?token={raw_token}"
    try:
        sent = send_account_link(user.email, "Verify your CommercePilot account", url)
    except (OSError, smtplib.SMTPException):
        sent = False
    if not sent:
        raise HTTPException(503, "Email delivery is not configured")
    return {"message": "Verification email sent"}


@app.post("/api/auth/forgot-password")
def forgot_password(payload: ForgotPasswordIn, request: Request, db: Session = Depends(get_db)):
    email = payload.email.lower()
    user = db.scalar(select(User).where(User.email == email, User.is_active.is_(True)))
    if user:
        now = datetime.now(timezone.utc)
        recent = db.scalar(select(AccountToken.id).where(
            AccountToken.user_id == user.id,
            AccountToken.purpose == "password_reset",
            AccountToken.created_at >= now - timedelta(minutes=1),
        ))
        if not recent:
            raw_token = _issue_account_token(db, user, "password_reset")
            url = f"{settings.frontend_url}/reset-password?token={raw_token}"
            try:
                send_account_link(user.email, "Reset your CommercePilot password", url)
            except (OSError, smtplib.SMTPException):
                pass
    return {"message": "If an account matches that email, password reset instructions will be sent."}


@app.post("/api/auth/reset-password")
def reset_password(payload: ResetPasswordIn, db: Session = Depends(get_db)):
    token = _consume_account_token(db, payload.token, "password_reset")
    if not token:
        raise HTTPException(400, "Password reset link is invalid or expired")
    user = db.get(User, token.user_id)
    if not user or not user.is_active:
        db.rollback()
        raise HTTPException(400, "Password reset link is invalid or expired")
    user.password_hash = hash_password(payload.new_password)
    db.query(AccountToken).filter(
        AccountToken.user_id == user.id,
        AccountToken.purpose == "password_reset",
        AccountToken.used_at.is_(None),
    ).update({AccountToken.used_at: datetime.now(timezone.utc)}, synchronize_session=False)
    db.commit()
    return {"message": "Password updated. Please sign in with your new password."}


class MfaSetupIn(BaseModel):
    password: str = Field(min_length=10, max_length=128)


class MfaCodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=32)


class MfaDisableIn(MfaCodeIn):
    password: str = Field(min_length=10, max_length=128)


def _mfa_code_valid(config: MfaConfig, code: str) -> bool:
    try:
        return verify_totp(decrypt_secret(config.secret_encrypted), code)
    except (ValueError, TypeError):
        return False


def _consume_recovery_code(db: Session, user_id: int, code: str) -> bool:
    digest = recovery_code_hash(code)
    result = db.execute(update(MfaRecoveryCode).where(
        MfaRecoveryCode.user_id == user_id,
        MfaRecoveryCode.code_hash == digest,
        MfaRecoveryCode.used_at.is_(None),
    ).values(used_at=datetime.now(timezone.utc)))
    return result.rowcount == 1


@app.get("/api/auth/mfa")
def mfa_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    config = db.scalar(select(MfaConfig).where(MfaConfig.user_id == user.id))
    remaining = db.scalar(select(func.count(MfaRecoveryCode.id)).where(
        MfaRecoveryCode.user_id == user.id,
        MfaRecoveryCode.used_at.is_(None),
    )) or 0
    return {"enabled": bool(config and config.enabled), "recovery_codes_remaining": remaining}


@app.post("/api/auth/mfa/setup")
def mfa_setup(payload: MfaSetupIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Incorrect password")
    config = db.scalar(select(MfaConfig).where(MfaConfig.user_id == user.id))
    if config and config.enabled:
        raise HTTPException(409, "Two-factor authentication is already enabled")
    secret = new_totp_secret()
    if config:
        config.secret_encrypted = encrypt_secret(secret)
        config.failed_attempts = 0
        config.locked_until = None
    else:
        config = MfaConfig(user_id=user.id, secret_encrypted=encrypt_secret(secret), enabled=False)
        db.add(config)
    db.commit()
    return {"secret": secret, "otpauth_uri": provisioning_uri(secret, user.email), "message": "Add this account to your authenticator app, then confirm with its current six-digit code."}


@app.post("/api/auth/mfa/confirm")
def mfa_confirm(payload: MfaCodeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    config = db.scalar(select(MfaConfig).where(MfaConfig.user_id == user.id))
    if not config or config.enabled:
        raise HTTPException(400, "Start two-factor setup before confirming")
    if not _mfa_code_valid(config, payload.code):
        raise HTTPException(400, "Authenticator code is invalid or expired")
    config.enabled = True
    config.failed_attempts = 0
    config.locked_until = None
    db.query(MfaRecoveryCode).filter(MfaRecoveryCode.user_id == user.id).delete(synchronize_session=False)
    codes = create_recovery_codes()
    for code in codes:
        db.add(MfaRecoveryCode(user_id=user.id, code_hash=recovery_code_hash(code)))
    db.commit()
    return {"enabled": True, "recovery_codes": codes, "message": "Save these recovery codes somewhere safe. They are shown only once."}


@app.post("/api/auth/mfa/disable")
def mfa_disable(payload: MfaDisableIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Incorrect password")
    config = db.scalar(select(MfaConfig).where(MfaConfig.user_id == user.id, MfaConfig.enabled.is_(True)))
    if not config or not _mfa_code_valid(config, payload.code):
        raise HTTPException(400, "Authenticator code is invalid")
    db.query(MfaRecoveryCode).filter(MfaRecoveryCode.user_id == user.id).delete(synchronize_session=False)
    db.delete(config)
    db.commit()
    return {"enabled": False, "message": "Two-factor authentication disabled"}


@app.post("/api/auth/mfa/verify-login")
def mfa_verify_login(payload: MfaLoginIn, db: Session = Depends(get_db)):
    challenge_hash = hashlib.sha256(payload.challenge_token.encode("utf-8")).hexdigest()
    challenge = db.scalar(select(MfaChallenge).where(MfaChallenge.token_hash == challenge_hash))
    now = datetime.now(timezone.utc)
    if not challenge or challenge.used_at is not None:
        raise HTTPException(401, "Login challenge is invalid or already used")
    expires_at = challenge.expires_at.replace(tzinfo=timezone.utc) if challenge.expires_at.tzinfo is None else challenge.expires_at
    if expires_at <= now or challenge.attempts >= 5:
        challenge.used_at = now
        db.commit()
        raise HTTPException(401, "Login challenge expired. Sign in again.")
    config = db.scalar(select(MfaConfig).where(MfaConfig.user_id == challenge.user_id, MfaConfig.enabled.is_(True)))
    if config and config.locked_until:
        locked_until = config.locked_until.replace(tzinfo=timezone.utc) if config.locked_until.tzinfo is None else config.locked_until
        if locked_until > now:
            challenge.used_at = now
            db.commit()
            raise HTTPException(429, "MFA is temporarily locked after repeated failures. Try again later.")
        config.failed_attempts = 0
        config.locked_until = None
    valid = bool(config and _mfa_code_valid(config, payload.code))
    if not valid and config:
        valid = _consume_recovery_code(db, challenge.user_id, payload.code)
    if not valid:
        if config:
            config.failed_attempts += 1
            if config.failed_attempts >= 10:
                config.locked_until = now + timedelta(minutes=15)
        db.execute(update(MfaChallenge).where(
            MfaChallenge.id == challenge.id,
            MfaChallenge.used_at.is_(None),
            MfaChallenge.attempts < 5,
        ).values(attempts=MfaChallenge.attempts + 1))
        db.commit()
        raise HTTPException(401, "Authenticator or recovery code is invalid")
    if config:
        config.failed_attempts = 0
        config.locked_until = None
    claimed = db.execute(update(MfaChallenge).where(
        MfaChallenge.id == challenge.id,
        MfaChallenge.used_at.is_(None),
        MfaChallenge.attempts < 5,
    ).values(used_at=now))
    if claimed.rowcount != 1:
        db.rollback()
        raise HTTPException(401, "Login challenge has already been used. Sign in again.")
    db.commit()
    user = db.get(User, challenge.user_id)
    if not user or not user.is_active:
        raise HTTPException(401, "Account unavailable")
    return {"access_token": create_token(user.id), "token_type": "bearer", "user": {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role}}


@app.post("/api/auth/login")
def login(payload: LoginIn, request: Request, db: Session = Depends(get_db)):
    email = payload.email.lower()
    ip_address = request.client.host if request.client else "unknown"
    now = datetime.now(timezone.utc)
    if _login_rate_limited(db, email, ip_address, now):
        raise HTTPException(
            status_code=429,
            detail="Too many failed login attempts. Try again in 15 minutes.",
            headers={"Retry-After": str(LOGIN_FAILURE_WINDOW_MINUTES * 60)},
        )
    user = db.scalar(select(User).where(User.email == email))
    if not user or not verify_password(payload.password, user.password_hash):
        db.add(LoginAttempt(email=email, ip_address=ip_address, succeeded=False, attempted_at=now))
        db.commit()
        raise HTTPException(401, "Incorrect email or password")
    mfa = db.scalar(select(MfaConfig).where(MfaConfig.user_id == user.id, MfaConfig.enabled.is_(True)))
    if mfa:
        challenge_token = secrets.token_urlsafe(32)
        db.add(MfaChallenge(
            user_id=user.id,
            token_hash=hashlib.sha256(challenge_token.encode("utf-8")).hexdigest(),
            expires_at=now + timedelta(minutes=5),
        ))
        db.commit()
        return {"mfa_required": True, "challenge_token": challenge_token, "message": "Enter your authenticator code or a recovery code."}
    return {"access_token":create_token(user.id), "token_type":"bearer", "user":{"id":user.id,"email":user.email,"full_name":user.full_name,"role":user.role}}

@app.get("/api/auth/me")
def me(user: User = Depends(current_user)):
    return {"id":user.id,"email":user.email,"full_name":user.full_name,"role":user.role,"email_verified":user.email_verified}

@app.get("/api/dashboard")
def dashboard(user: User = Depends(current_user), db: Session = Depends(get_db)):
    sub = subscription_for(db, user)
    products = active_listing_count(db, user.id)
    stores = db.scalar(select(func.count(ConnectedStore.id)).where(ConnectedStore.user_id == user.id)) or 0
    orders = db.scalar(select(func.count(Order.id)).where(Order.user_id == user.id)) or 0
    return {"user":{"name":user.full_name,"role":user.role},"subscription":sub,"metrics":{"active_products":products,"connected_stores":stores,"orders":orders},"notice":"Live metrics from CommercePilot database. Marketplace data appears after official connections are implemented."}

@app.get("/api/products")
def list_products(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Product).where(Product.user_id == user.id).order_by(Product.id.desc())).all()
    return [{"id":p.id,"sku":p.sku,"title":p.title,"description":p.description,"price":p.price,"cost":p.cost,"currency":p.currency,"quantity":p.quantity,"status":p.status} for p in rows]

@app.post("/api/products", status_code=201)
def create_product(payload: ProductIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    sub = subscription_for(db, user)
    plan = plan_for(db, sub["plan_key"])
    count = total_product_count(db, user.id) if plan.plan_key == "free" else active_listing_count(db, user.id)
    if (plan.plan_key == "free" and count >= plan.listing_limit) or (
        payload.status == "active" and count >= plan.listing_limit
    ):
        raise HTTPException(402, f"Listing limit reached ({plan.listing_limit}). Upgrade your monthly plan.")
    if db.scalar(select(Product).where(Product.user_id == user.id, Product.sku == payload.sku)):
        raise HTTPException(409, "SKU already exists in your account")
    p = Product(user_id=user.id, **payload.model_dump())
    db.add(p); db.commit(); db.refresh(p)
    return {"id":p.id,"sku":p.sku,"title":p.title,"status":p.status}

@app.patch("/api/products/{product_id}")
def update_product(product_id: int, payload: ProductPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.scalar(select(Product).where(Product.id == product_id, Product.user_id == user.id))
    if not p: raise HTTPException(404, "Product not found")
    changes = payload.changes()
    if not changes:
        raise HTTPException(422, "At least one product field must be provided")
    if "sku" in changes and db.scalar(
        select(Product).where(
            Product.user_id == user.id,
            Product.sku == changes["sku"],
            Product.id != product_id,
        )
    ):
        raise HTTPException(409, "SKU already exists in your account")
    if changes.get("status") == "active" and p.status != "active":
        sub = subscription_for(db, user)
        plan = plan_for(db, sub["plan_key"])
        if active_listing_count(db, user.id) >= plan.listing_limit:
            raise HTTPException(402, f"Listing limit reached ({plan.listing_limit}). Upgrade your monthly plan.")
    for key, value in changes.items():
        setattr(p, key, value)
    db.commit()
    return {"message":"Product updated","id":p.id}

@app.delete("/api/products/{product_id}")
def archive_product(product_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.scalar(select(Product).where(Product.id == product_id, Product.user_id == user.id))
    if not p: raise HTTPException(404, "Product not found")
    p.status = "archived"; db.commit()
    return {"message":"Product archived"}

@app.get("/api/subscription")
def current_subscription(user: User = Depends(current_user), db: Session = Depends(get_db)):
    subscription = subscription_for(db, user)
    plan = plan_for(db, subscription["plan_key"])
    used = total_product_count(db, user.id) if plan.plan_key == "free" else active_listing_count(db, user.id)
    return {**subscription, "usage": {"used": used, "limit": plan.listing_limit}}

class StoreIn(BaseModel):
    platform: str = Field(min_length=2, max_length=40)
    store_name: str = Field(min_length=2, max_length=160)

class StorePatch(BaseModel):
    store_name: str | None = Field(default=None, min_length=2, max_length=160)


@app.get("/api/stores")
def stores(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(ConnectedStore).where(ConnectedStore.user_id == user.id).order_by(ConnectedStore.id.desc())).all()
    return [{"id":s.id,"platform":s.platform,"store_name":s.store_name,"status":s.connection_status} for s in rows]


@app.post("/api/stores", status_code=201)
def create_store(payload: StoreIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    platform = payload.platform.strip().lower()
    if platform not in {"amazon", "ebay", "shopify", "woocommerce", "etsy"}:
        raise HTTPException(422, "Unsupported sales channel")
    row = ConnectedStore(user_id=user.id, platform=platform, store_name=payload.store_name.strip(), connection_status="not_connected")
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "message": "Store record created. Complete OAuth setup before syncing."}


@app.patch("/api/stores/{store_id}")
def update_store(store_id: int, payload: StorePatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(ConnectedStore).where(ConnectedStore.id == store_id, ConnectedStore.user_id == user.id))
    if not row:
        raise HTTPException(404, "Store not found")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Store name is required")
    row.store_name = changes["store_name"].strip()
    db.commit()
    return {"id": row.id, "message": "Store record updated"}


@app.delete("/api/stores/{store_id}")
def delete_store(store_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(ConnectedStore).where(ConnectedStore.id == store_id, ConnectedStore.user_id == user.id))
    if not row:
        raise HTTPException(404, "Store not found")
    if row.connection_status == "connected":
        raise HTTPException(409, "Disconnect the marketplace before deleting this store")
    db.delete(row)
    db.commit()
    return {"message": "Store record deleted"}


class CustomerIn(BaseModel):
    email: EmailStr | None = None
    name: str = Field(default="", max_length=160)
    country: str = Field(default="", max_length=80)
    marketing_consent: bool = False

class OrderIn(BaseModel):
    channel: str = Field(default="manual", max_length=40)
    status: str = Field(default="pending", max_length=40)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    subtotal: float = Field(default=0, ge=0)
    shipping: float = Field(default=0, ge=0)
    fees: float = Field(default=0, ge=0)
    total: float = Field(default=0, ge=0)
    customer_id: int | None = None

class CustomerPatch(BaseModel):
    email: EmailStr | None = None
    name: str | None = Field(default=None, min_length=2, max_length=160)
    country: str | None = Field(default=None, max_length=80)
    marketing_consent: bool | None = None

class SupplierPatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=180)
    email: str | None = Field(default=None, max_length=255)
    country: str | None = Field(default=None, max_length=80)
    notes: str | None = None

class OrderPatch(BaseModel):
    channel: str | None = Field(default=None, max_length=40)
    status: str | None = Field(default=None, max_length=40)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    subtotal: float | None = Field(default=None, ge=0)
    shipping: float | None = Field(default=None, ge=0)
    fees: float | None = Field(default=None, ge=0)
    total: float | None = Field(default=None, ge=0)
    customer_id: int | None = None

class InventoryIn(BaseModel):
    product_id: int
    quantity_delta: int
    note: str = ""

class SupplierIn(BaseModel):
    name: str = Field(min_length=2, max_length=180)
    email: str | None = None
    country: str = ""
    notes: str = ""

class AutomationIn(BaseModel):
    name: str = Field(min_length=2, max_length=180)
    trigger_event: str = Field(min_length=2, max_length=80)
    action_type: str = Field(min_length=2, max_length=80)
    enabled: bool = False
    config_json: str = "{}"

class CampaignIn(BaseModel):
    name: str = Field(min_length=2, max_length=180)
    subject: str = ""
    body_html: str = ""

class AutomationPatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=180)
    trigger_event: str | None = Field(default=None, min_length=2, max_length=80)
    action_type: str | None = Field(default=None, min_length=2, max_length=80)
    enabled: bool | None = None
    config_json: str | None = None

class CampaignPatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=180)
    subject: str | None = None
    body_html: str | None = None
    status: str | None = None

class AIProductDescriptionIn(BaseModel):
    title: str = Field(min_length=2, max_length=240)
    category: str = Field(default="", max_length=120)
    features: list[str] = Field(default_factory=list, max_length=20)
    tone: str = Field(default="clear and persuasive", max_length=80)


class AIChatIn(BaseModel):
    message: str = Field(min_length=2, max_length=2000)


class TicketIn(BaseModel):
    customer_email: str = ""
    subject: str = Field(min_length=2, max_length=255)
    priority: str = "normal"
    body: str = ""

@app.get("/api/customers")
def list_customers(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Customer).where(Customer.user_id == user.id).order_by(Customer.id.desc())).all()
    return [{"id":x.id,"email":x.email,"name":x.name,"country":x.country,"marketing_consent":x.marketing_consent} for x in rows]

@app.post("/api/customers", status_code=201)
def create_customer(payload: CustomerIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = Customer(user_id=user.id, **payload.model_dump())
    db.add(row); db.commit(); db.refresh(row)
    return {"id":row.id,"message":"Customer saved"}

@app.patch("/api/customers/{customer_id}")
def update_customer(customer_id: int, payload: CustomerPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(Customer).where(Customer.id == customer_id, Customer.user_id == user.id))
    if not row:
        raise HTTPException(404, "Customer not found")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "At least one customer field must be provided")
    for key, value in changes.items():
        setattr(row, key, value)
    db.commit()
    return {"id": row.id, "message": "Customer updated"}

@app.delete("/api/customers/{customer_id}")
def delete_customer(customer_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(Customer).where(Customer.id == customer_id, Customer.user_id == user.id))
    if not row:
        raise HTTPException(404, "Customer not found")
    if db.scalar(select(Order.id).where(Order.customer_id == row.id).limit(1)):
        raise HTTPException(409, "Customer has order history and cannot be deleted")
    db.delete(row)
    db.commit()
    return {"message": "Customer deleted"}

@app.get("/api/orders")
def list_orders(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.id.desc())).all()
    return [{"id":x.id,"channel":x.channel,"status":x.status,"currency":x.currency,"subtotal":x.subtotal,"shipping":x.shipping,"fees":x.fees,"total":x.total,"customer_id":x.customer_id,"created_at":x.created_at} for x in rows]

@app.post("/api/orders", status_code=201)
def create_order(payload: OrderIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if payload.customer_id and not db.scalar(select(Customer).where(Customer.id == payload.customer_id, Customer.user_id == user.id)):
        raise HTTPException(404, "Customer not found")
    row = Order(user_id=user.id, **payload.model_dump())
    db.add(row); db.commit(); db.refresh(row)
    return {"id":row.id,"message":"Order saved"}

@app.patch("/api/orders/{order_id}")
def update_order(order_id: int, payload: OrderPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    if not row:
        raise HTTPException(404, "Order not found")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "At least one order field must be provided")
    if changes.get("customer_id") is not None and not db.scalar(select(Customer.id).where(Customer.id == changes["customer_id"], Customer.user_id == user.id)):
        raise HTTPException(404, "Customer not found")
    for key, value in changes.items():
        setattr(row, key, value)
    db.commit()
    return {"id": row.id, "message": "Order updated"}

@app.delete("/api/orders/{order_id}")
def delete_order(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    if not row:
        raise HTTPException(404, "Order not found")
    if row.external_order_id:
        raise HTTPException(409, "Synced marketplace orders cannot be deleted")
    db.delete(row)
    db.commit()
    return {"message": "Order deleted"}

@app.get("/api/inventory/movements")
def inventory_movements(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(InventoryMovement).where(InventoryMovement.user_id == user.id).order_by(InventoryMovement.id.desc())).all()
    return [{"id":x.id,"product_id":x.product_id,"movement_type":x.movement_type,"quantity_delta":x.quantity_delta,"note":x.note,"created_at":x.created_at} for x in rows]

@app.post("/api/inventory/movements", status_code=201)
def add_inventory_movement(payload: InventoryIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    product = db.scalar(select(Product).where(Product.id == payload.product_id, Product.user_id == user.id))
    if not product: raise HTTPException(404, "Product not found")
    if product.quantity + payload.quantity_delta < 0: raise HTTPException(400, "Insufficient stock")
    product.quantity += payload.quantity_delta
    row = InventoryMovement(user_id=user.id, product_id=product.id, movement_type="adjustment", quantity_delta=payload.quantity_delta, note=payload.note)
    db.add(row); db.commit(); db.refresh(row)
    return {"id":row.id,"stock":product.quantity}

@app.get("/api/suppliers")
def list_suppliers(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Supplier).where(Supplier.user_id == user.id).order_by(Supplier.id.desc())).all()
    return [{"id":x.id,"name":x.name,"email":x.email,"country":x.country,"notes":x.notes} for x in rows]

@app.post("/api/suppliers", status_code=201)
def create_supplier(payload: SupplierIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = Supplier(user_id=user.id, **{**payload.model_dump(), "email": payload.email or ""})
    db.add(row); db.commit(); db.refresh(row)
    return {"id":row.id,"message":"Supplier saved"}

@app.patch("/api/suppliers/{supplier_id}")
def update_supplier(supplier_id: int, payload: SupplierPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(Supplier).where(Supplier.id == supplier_id, Supplier.user_id == user.id))
    if not row:
        raise HTTPException(404, "Supplier not found")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "At least one supplier field must be provided")
    for key, value in changes.items():
        setattr(row, key, (value or "") if key == "email" else value)
    db.commit()
    return {"id": row.id, "message": "Supplier updated"}

@app.delete("/api/suppliers/{supplier_id}")
def delete_supplier(supplier_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(Supplier).where(Supplier.id == supplier_id, Supplier.user_id == user.id))
    if not row:
        raise HTTPException(404, "Supplier not found")
    db.delete(row)
    db.commit()
    return {"message": "Supplier deleted"}

@app.get("/api/automations")
def list_automations(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Automation).where(Automation.user_id == user.id).order_by(Automation.id.desc())).all()
    return [{"id":x.id,"name":x.name,"trigger_event":x.trigger_event,"action_type":x.action_type,"enabled":x.enabled,"config_json":x.config_json} for x in rows]

@app.post("/api/automations", status_code=201)
def create_automation(payload: AutomationIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = Automation(user_id=user.id, **{**payload.model_dump(), "enabled": False})
    db.add(row); db.commit(); db.refresh(row)
    return {"id":row.id,"message":"Automation saved. Execution engine/provider integration is not enabled yet."}

@app.patch("/api/automations/{automation_id}")
def update_automation(automation_id: int, payload: AutomationPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(Automation).where(Automation.id == automation_id, Automation.user_id == user.id))
    if not row:
        raise HTTPException(404, "Automation not found")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "At least one automation field must be provided")
    if changes.get("enabled") is True:
        raise HTTPException(409, "Automation execution is not available until its event and delivery providers are configured")
    for key, value in changes.items():
        setattr(row, key, value)
    db.commit()
    return {"id": row.id, "message": "Automation updated. Execution remains disabled until providers are configured."}

@app.delete("/api/automations/{automation_id}")
def delete_automation(automation_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(Automation).where(Automation.id == automation_id, Automation.user_id == user.id))
    if not row:
        raise HTTPException(404, "Automation not found")
    db.delete(row)
    db.commit()
    return {"message": "Automation deleted"}

def _marketing_unsubscribe_token(user_id: int, customer_id: int) -> str:
    message = f"marketing-unsubscribe:{user_id}:{customer_id}".encode("utf-8")
    return hmac.new(settings.secret_key.encode("utf-8"), message, hashlib.sha256).hexdigest()


@app.get("/api/marketing/unsubscribe/{customer_id}")
def unsubscribe_marketing(customer_id: int, user_id: int, token: str, db: Session = Depends(get_db)):
    expected = _marketing_unsubscribe_token(user_id, customer_id)
    if not hmac.compare_digest(expected, token):
        raise HTTPException(400, "Unsubscribe link is invalid")
    customer = db.scalar(select(Customer).where(Customer.id == customer_id, Customer.user_id == user_id))
    if not customer:
        raise HTTPException(404, "Customer not found")
    customer.marketing_consent = False
    db.commit()
    return {"message": "You have been unsubscribed from marketing emails."}


@app.post("/api/campaigns/{campaign_id}/send")
def send_campaign(campaign_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    campaign = db.scalar(select(EmailCampaign).where(
        EmailCampaign.id == campaign_id, EmailCampaign.user_id == user.id
    ))
    if not campaign:
        raise HTTPException(404, "Campaign not found")
    if campaign.status != "draft":
        raise HTTPException(409, "Only draft campaigns can be sent")
    if not campaign.subject.strip() or not campaign.body_html.strip():
        raise HTTPException(422, "Campaign subject and message are required")
    customers = db.scalars(select(Customer).where(
        Customer.user_id == user.id,
        Customer.marketing_consent.is_(True),
        Customer.email.is_not(None),
        Customer.email != "",
    ).order_by(Customer.id).limit(500)).all()
    if not customers:
        raise HTTPException(409, "No customers have opted in to marketing emails")
    recipients = []
    for customer in customers:
        token = _marketing_unsubscribe_token(user.id, customer.id)
        unsubscribe_url = (
            f"{settings.public_api_url}/api/marketing/unsubscribe/{customer.id}"
            f"?user_id={user.id}&token={token}"
        )
        recipients.append((customer.email, unsubscribe_url))
    try:
        sent_count = send_marketing_campaign(recipients, campaign.subject, campaign.body_html)
    except (OSError, smtplib.SMTPException) as exc:
        campaign.status = "send_failed"
        db.commit()
        raise HTTPException(502, "Email delivery failed. Check SMTP configuration before retrying.") from exc
    campaign.status = "sent"
    db.commit()
    return {"id": campaign.id, "status": campaign.status, "sent_count": sent_count}


@app.get("/api/campaigns")
def list_campaigns(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(EmailCampaign).where(EmailCampaign.user_id == user.id).order_by(EmailCampaign.id.desc())).all()
    return [{"id":x.id,"name":x.name,"subject":x.subject,"body_html":x.body_html,"status":x.status} for x in rows]

@app.post("/api/campaigns", status_code=201)
def create_campaign(payload: CampaignIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = EmailCampaign(user_id=user.id, **payload.model_dump())
    db.add(row); db.commit(); db.refresh(row)
    return {"id":row.id,"status":row.status,"message":"Campaign draft saved. Email delivery provider is not configured."}

@app.patch("/api/campaigns/{campaign_id}")
def update_campaign(campaign_id: int, payload: CampaignPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(EmailCampaign).where(EmailCampaign.id == campaign_id, EmailCampaign.user_id == user.id))
    if not row:
        raise HTTPException(404, "Campaign not found")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "At least one campaign field must be provided")
    if "status" in changes and changes["status"] not in ("draft", "archived"):
        raise HTTPException(422, "Campaign status can only be draft or archived until delivery is configured")
    for key, value in changes.items():
        setattr(row, key, value)
    db.commit()
    return {"id": row.id, "status": row.status, "message": "Campaign updated. Sending is unavailable until a compliant email provider is configured."}

@app.delete("/api/campaigns/{campaign_id}")
def delete_campaign(campaign_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(EmailCampaign).where(EmailCampaign.id == campaign_id, EmailCampaign.user_id == user.id))
    if not row:
        raise HTTPException(404, "Campaign not found")
    db.delete(row)
    db.commit()
    return {"message": "Campaign deleted"}

@app.get("/api/support/tickets")
def list_tickets(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(SupportTicket).where(SupportTicket.user_id == user.id).order_by(SupportTicket.id.desc())).all()
    return [{"id":x.id,"customer_email":x.customer_email,"subject":x.subject,"status":x.status,"priority":x.priority,"body":x.body} for x in rows]

@app.post("/api/support/tickets", status_code=201)
def create_ticket(payload: TicketIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = SupportTicket(user_id=user.id, **payload.model_dump())
    db.add(row); db.commit(); db.refresh(row)
    return {"id":row.id,"message":"Support ticket created"}
