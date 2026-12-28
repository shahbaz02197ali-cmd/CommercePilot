import os

class Settings:
    database_url = os.getenv("DATABASE_URL", "sqlite:///./commercepilot.db")
    if database_url.startswith("postgres://"):
        database_url = database_url.replace("postgres://", "postgresql+psycopg://", 1)
    elif database_url.startswith("postgresql://") and "+psycopg" not in database_url:
        database_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    secret_key = os.getenv("SECRET_KEY", "DEV_ONLY_CHANGE_THIS_SECRET_KEY")
    token_hours = int(os.getenv("ACCESS_TOKEN_HOURS", "12"))
    raw_origins = os.getenv("CORS_ORIGINS", "http://localhost:3000")
    cors_origins = [x.strip() if x.strip().startswith(("http://", "https://")) else "https://" + x.strip() for x in raw_origins.split(",") if x.strip()]
    demo_email = os.getenv("DEMO_EMAIL", "demo@commercepilot.local")
    demo_password = os.getenv("DEMO_PASSWORD", "DemoPass123!")

settings = Settings()
