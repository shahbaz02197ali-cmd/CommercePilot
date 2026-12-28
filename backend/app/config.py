import os
class Settings:
    database_url = os.getenv("DATABASE_URL", "sqlite:///./commercepilot.db")
    secret_key = os.getenv("SECRET_KEY", "DEV_ONLY_CHANGE_THIS_SECRET_KEY")
    token_hours = int(os.getenv("ACCESS_TOKEN_HOURS", "12"))
    cors_origins = os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
    demo_email = os.getenv("DEMO_EMAIL", "demo@commercepilot.local")
    demo_password = os.getenv("DEMO_PASSWORD", "DemoPass123!")
settings = Settings()
