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
    description: str = Field(default="", max_length=10000)
    price: float = Field(gt=0, allow_inf_nan=False)
    cost: float = Field(default=0, ge=0, allow_inf_nan=False)
    currency: str = Field(default="USD", min_length=3, max_length=3, pattern="^[A-Za-z]{3}$")
    quantity: int = Field(default=0, ge=0)
    status: str = Field(default="draft", pattern="^(draft|active)$")

class ProductPatch(BaseModel):
    sku: str | None = Field(default=None, min_length=1, max_length=100)
    title: str | None = Field(default=None, min_length=2, max_length=240)
    description: str | None = Field(default=None, max_length=10000)
    price: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    cost: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern="^[A-Za-z]{3}$")
    quantity: int | None = Field(default=None, ge=0)
    status: str | None = Field(default=None, pattern="^(draft|active|archived)$")

    def changes(self):
        return self.model_dump(exclude_unset=True, exclude_none=True)

def active_listing_count(db: Session, user_id: int) -> int:
    return db.scalar(
        select(func.count(Product.id)).where(Product.user_id == user_id, Product.status == "active")
    ) or 0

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
        count = db.scalar(select(func.count(Product.id)).where(Product.user_id == user.id)) or 0
    else:
        count = active_listing_count(db, user.id)
    if (plan_key == "free" and count >= limit) or (payload.status == "active" and count >= limit):
        raise HTTPException(402, f"Listing limit reached ({limit}). Upgrade your monthly plan.")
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
        sub = subscription_for(db, user.id)
        limit = PLANS.get(sub.get("plan_key", "free"), PLANS["free"])["listing_limit"]
        if active_listing_count(db, user.id) >= limit:
            raise HTTPException(402, f"Listing limit reached ({limit}). Upgrade your monthly plan.")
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
    return subscription_for(db, user.id)

@app.get("/api/stores")
def stores(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(ConnectedStore).where(ConnectedStore.user_id == user.id)).all()
    return [{"id":s.id,"platform":s.platform,"store_name":s.store_name,"status":s.connection_status} for s in rows]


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

class InventoryIn(BaseModel):
    product_id: int
    quantity_delta: int
    note: str = ""

class SupplierIn(BaseModel):
    name: str = Field(min_length=2, max_length=180)
    email: str = ""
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
    row = Supplier(user_id=user.id, **payload.model_dump())
    db.add(row); db.commit(); db.refresh(row)
    return {"id":row.id,"message":"Supplier saved"}

@app.get("/api/automations")
def list_automations(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Automation).where(Automation.user_id == user.id).order_by(Automation.id.desc())).all()
    return [{"id":x.id,"name":x.name,"trigger_event":x.trigger_event,"action_type":x.action_type,"enabled":x.enabled,"config_json":x.config_json} for x in rows]

@app.post("/api/automations", status_code=201)
def create_automation(payload: AutomationIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = Automation(user_id=user.id, **{**payload.model_dump(), "enabled": False})
    db.add(row); db.commit(); db.refresh(row)
    return {"id":row.id,"message":"Automation saved. Execution engine/provider integration is not enabled yet."}

@app.get("/api/campaigns")
def list_campaigns(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(EmailCampaign).where(EmailCampaign.user_id == user.id).order_by(EmailCampaign.id.desc())).all()
    return [{"id":x.id,"name":x.name,"subject":x.subject,"body_html":x.body_html,"status":x.status} for x in rows]

@app.post("/api/campaigns", status_code=201)
def create_campaign(payload: CampaignIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = EmailCampaign(user_id=user.id, **payload.model_dump())
    db.add(row); db.commit(); db.refresh(row)
    return {"id":row.id,"status":row.status,"message":"Campaign draft saved. Email delivery provider is not configured."}

@app.get("/api/support/tickets")
def list_tickets(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(SupportTicket).where(SupportTicket.user_id == user.id).order_by(SupportTicket.id.desc())).all()
    return [{"id":x.id,"customer_email":x.customer_email,"subject":x.subject,"status":x.status,"priority":x.priority,"body":x.body} for x in rows]

@app.post("/api/support/tickets", status_code=201)
def create_ticket(payload: TicketIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = SupportTicket(user_id=user.id, **payload.model_dump())
    db.add(row); db.commit(); db.refresh(row)
    return {"id":row.id,"message":"Support ticket created"}
