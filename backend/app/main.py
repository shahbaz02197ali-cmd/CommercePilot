from datetime import datetime, timezone
import os
from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session
from sqlalchemy import select, func
from .database import Base, engine, get_db, SessionLocal
from .models import User, Product, Subscription, ConnectedStore, Order, Customer, InventoryMovement, Supplier, Automation, EmailCampaign, SupportTicket
from .security import hash_password, verify_password, create_token, current_user
from .config import settings
from .plans import PLANS

app = FastAPI(title="CommercePilot API", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
Base.metadata.create_all(bind=engine)

class RegisterIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=160)
    password: str = Field(min_length=10, max_length=128)
class LoginIn(BaseModel):
    email: EmailStr
    password: str
class ProductIn(BaseModel):
    sku: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=2, max_length=240)
    description: str = ""
    price: float = Field(gt=0)
    cost: float = Field(default=0, ge=0)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    quantity: int = Field(default=0, ge=0)
    status: str = "draft"

def subscription_for(db: Session, user_id: int):
    sub = db.scalar(select(Subscription).where(Subscription.user_id == user_id).order_by(Subscription.id.desc()))
    if not sub:
        sub = Subscription(user_id=user_id, plan_key="free", status="active")
        db.add(sub); db.commit(); db.refresh(sub)
    if sub.status not in ("active", "trialing"):
        return {"plan_key":"free", "status":"expired"}
    if sub.current_period_end and sub.current_period_end < datetime.now(timezone.utc):
        sub.status = "expired"; db.commit()
        return {"plan_key":"free", "status":"expired"}
    return {"plan_key":sub.plan_key, "status":sub.status, "period_end":sub.current_period_end}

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
seed_demo()

@app.get("/health")
def health():
    return {"status":"ok","service":"CommercePilot API","environment":os.getenv("APP_ENV", "development")}

@app.get("/api/plans")
def plans():
    return PLANS

@app.post("/api/auth/register", status_code=201)
def register(payload: RegisterIn, db: Session = Depends(get_db)):
    email = payload.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "Email already registered")
    user = User(email=email, full_name=payload.full_name, password_hash=hash_password(payload.password))
    db.add(user); db.commit(); db.refresh(user)
    db.add(Subscription(user_id=user.id, plan_key="free", status="active")); db.commit()
    return {"message":"Account created. Email verification must be configured before production login policy.","user_id":user.id}

@app.post("/api/auth/login")
def login(payload: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Incorrect email or password")
    return {"access_token":create_token(user.id), "token_type":"bearer", "user":{"id":user.id,"email":user.email,"full_name":user.full_name,"role":user.role}}

@app.get("/api/auth/me")
def me(user: User = Depends(current_user)):
    return {"id":user.id,"email":user.email,"full_name":user.full_name,"role":user.role,"email_verified":user.email_verified}

@app.get("/api/dashboard")
def dashboard(user: User = Depends(current_user), db: Session = Depends(get_db)):
    sub = subscription_for(db, user.id)
    products = db.scalar(select(func.count(Product.id)).where(Product.user_id == user.id, Product.status != "archived")) or 0
    stores = db.scalar(select(func.count(ConnectedStore.id)).where(ConnectedStore.user_id == user.id)) or 0
    orders = db.scalar(select(func.count(Order.id)).where(Order.user_id == user.id)) or 0
    return {"user":{"name":user.full_name},"subscription":sub,"metrics":{"active_products":products,"connected_stores":stores,"orders":orders},"notice":"Live metrics from CommercePilot database. Marketplace data appears after official connections are implemented."}

@app.get("/api/products")
def list_products(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Product).where(Product.user_id == user.id).order_by(Product.id.desc())).all()
    return [{"id":p.id,"sku":p.sku,"title":p.title,"description":p.description,"price":p.price,"cost":p.cost,"currency":p.currency,"quantity":p.quantity,"status":p.status} for p in rows]

@app.post("/api/products", status_code=201)
def create_product(payload: ProductIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    sub = subscription_for(db, user.id)
    plan_key = sub.get("plan_key","free")
    limit = PLANS.get(plan_key, PLANS["free"])["listing_limit"]
    if plan_key == "free":
        # Free allowance is one lifetime listing; archiving it does not reset the allowance.
        count = db.scalar(select(func.count(Product.id)).where(Product.user_id == user.id)) or 0
    else:
        count = db.scalar(select(func.count(Product.id)).where(Product.user_id == user.id, Product.status != "archived")) or 0
    if count >= limit:
        raise HTTPException(402, f"Listing limit reached ({limit}). Upgrade your monthly plan.")
    if db.scalar(select(Product).where(Product.user_id == user.id, Product.sku == payload.sku)):
        raise HTTPException(409, "SKU already exists in your account")
    p = Product(user_id=user.id, **payload.model_dump())
    db.add(p); db.commit(); db.refresh(p)
    return {"id":p.id,"sku":p.sku,"title":p.title,"status":p.status}

@app.patch("/api/products/{product_id}")
def update_product(product_id: int, payload: ProductIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.scalar(select(Product).where(Product.id == product_id, Product.user_id == user.id))
    if not p: raise HTTPException(404, "Product not found")
    for k,v in payload.model_dump().items(): setattr(p,k,v)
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
    return subscription_for(db, user.id)

@app.get("/api/stores")
def stores(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(ConnectedStore).where(ConnectedStore.user_id == user.id)).all()
    return [{"id":s.id,"platform":s.platform,"store_name":s.store_name,"status":s.connection_status} for s in rows]

