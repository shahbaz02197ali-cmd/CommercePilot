import os

class Settings:
    app_env = os.getenv("APP_ENV", "development").lower()
    database_url = os.getenv("DATABASE_URL", "sqlite:///./commercepilot.db")
    if database_url.startswith("postgres://"):
        database_url = database_url.replace("postgres://", "postgresql+psycopg://", 1)
    elif database_url.startswith("postgresql://") and "+psycopg" not in database_url:
        database_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    secret_key = os.getenv("SECRET_KEY", "DEV_ONLY_CHANGE_THIS_SECRET_KEY")
    if app_env == "production" and (
        secret_key == "DEV_ONLY_CHANGE_THIS_SECRET_KEY" or len(secret_key) < 32
    ):
        raise RuntimeError("SECRET_KEY must be configured with at least 32 characters in production")
    token_hours = int(os.getenv("ACCESS_TOKEN_HOURS", "12"))
    raw_origins = os.getenv("CORS_ORIGINS", "http://localhost:3000")
    cors_origins = [x.strip() if x.strip().startswith(("http://", "https://")) else "https://" + x.strip() for x in raw_origins.split(",") if x.strip()]
    demo_email = os.getenv("DEMO_EMAIL", "demo@commercepilot.local")
    demo_password = os.getenv("DEMO_PASSWORD", "DemoPass123!")
    frontend_url = os.getenv("FRONTEND_URL", "http://localhost:3000").rstrip("/")
    public_api_url = os.getenv("PUBLIC_API_URL", "http://localhost:8000").rstrip("/")
    stripe_secret_key = os.getenv("STRIPE_SECRET_KEY", "")
    stripe_webhook_secret = os.getenv("STRIPE_WEBHOOK_SECRET", "")
    stripe_success_url = os.getenv(
        "STRIPE_SUCCESS_URL",
        frontend_url + "/plans?checkout=success&session_id={CHECKOUT_SESSION_ID}",
    )
    stripe_cancel_url = os.getenv("STRIPE_CANCEL_URL", frontend_url + "/plans?checkout=cancelled")
    stripe_price_ids = {
        plan: os.getenv(f"STRIPE_PRICE_{plan.upper()}", "")
        for plan in ("starter", "growth", "professional", "business", "enterprise")
    }


    smtp_host = os.getenv("SMTP_HOST", "")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_username = os.getenv("SMTP_USERNAME", "")
    smtp_password = os.getenv("SMTP_PASSWORD", "")
    smtp_from_email = os.getenv("SMTP_FROM_EMAIL", "")
    smtp_use_tls = os.getenv("SMTP_USE_TLS", "true").lower() == "true"
    gemini_api_key = os.getenv("GEMINI_API_KEY", "")
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

settings = Settings()
