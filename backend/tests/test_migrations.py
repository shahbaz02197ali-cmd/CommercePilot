import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    column,
    create_engine,
    inspect,
    select,
    table,
)


BACKEND_DIR = Path(__file__).resolve().parents[1]


class MigrationTests(unittest.TestCase):
    def run_upgrade(self, database_url: str):
        environment = os.environ.copy()
        environment.update({
            "APP_ENV": "test",
            "DATABASE_URL": database_url,
            "SECRET_KEY": "test",
        })
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=BACKEND_DIR,
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )

    def test_fresh_database_migrates_and_seeds_plans_idempotently(self):
        with tempfile.TemporaryDirectory(prefix="commercepilot-migration-") as directory:
            database_url = f"sqlite:///{Path(directory) / 'fresh.db'}"
            self.run_upgrade(database_url)
            self.run_upgrade(database_url)
            engine = create_engine(database_url)
            with engine.connect() as connection:
                plans = connection.execute(
                    select(table(
                        "subscription_plans",
                        column("plan_key", String),
                        column("price_cents", Integer),
                        column("listing_limit", Integer),
                    ))
                ).all()
                self.assertEqual(len(plans), 6)
                self.assertEqual(
                    {row.plan_key: (row.price_cents, row.listing_limit) for row in plans},
                    {
                        "free": (0, 1),
                        "starter": (2500, 3),
                        "growth": (7500, 8),
                        "professional": (15000, 20),
                        "business": (20000, 25),
                        "enterprise": (30000, 40),
                    },
                )
                self.assertIn("cancel_at_period_end", {
                    column["name"] for column in inspect(connection).get_columns("subscriptions")
                })
            engine.dispose()

    def test_existing_customer_product_and_subscription_data_is_preserved(self):
        with tempfile.TemporaryDirectory(prefix="commercepilot-legacy-") as directory:
            database_url = f"sqlite:///{Path(directory) / 'legacy.db'}"
            engine = create_engine(database_url)
            metadata = MetaData()
            users = Table(
                "users", metadata,
                Column("id", Integer, primary_key=True),
                Column("email", String(255), unique=True, nullable=False),
                Column("full_name", String(160), nullable=False),
                Column("password_hash", String(512), nullable=False),
                Column("role", String(30), nullable=False),
                Column("is_active", Boolean, nullable=False),
                Column("email_verified", Boolean, nullable=False),
                Column("created_at", DateTime(timezone=True), nullable=False),
            )
            subscriptions = Table(
                "subscriptions", metadata,
                Column("id", Integer, primary_key=True),
                Column("user_id", Integer, ForeignKey("users.id"), nullable=False),
                Column("plan_key", String(30), nullable=False),
                Column("status", String(30), nullable=False),
                Column("billing_interval", String(20)),
                Column("current_period_start", DateTime(timezone=True)),
                Column("current_period_end", DateTime(timezone=True)),
                Column("provider", String(40)),
                Column("provider_subscription_id", String(255)),
                Column("created_at", DateTime(timezone=True), nullable=False),
            )
            products = Table(
                "products", metadata,
                Column("id", Integer, primary_key=True),
                Column("user_id", Integer, ForeignKey("users.id"), nullable=False),
                Column("sku", String(100), nullable=False),
                Column("title", String(240), nullable=False),
                Column("description", Text, nullable=False),
                Column("price", Float, nullable=False),
                Column("cost", Float, nullable=False),
                Column("currency", String(3), nullable=False),
                Column("quantity", Integer, nullable=False),
                Column("status", String(30), nullable=False),
                Column("created_at", DateTime(timezone=True), nullable=False),
                Column("updated_at", DateTime(timezone=True), nullable=False),
            )
            metadata.create_all(engine)
            with engine.begin() as connection:
                connection.execute(users.insert(), [
                    {
                        "id": 41,
                        "email": "existing@example.com",
                        "full_name": "Existing Customer",
                        "password_hash": "unchanged-hash",
                        "role": "seller",
                        "is_active": True,
                        "email_verified": True,
                        "created_at": datetime(2025, 1, 1, tzinfo=timezone.utc),
                    },
                    {
                        "id": 42,
                        "email": "no-subscription@example.com",
                        "full_name": "No Subscription",
                        "password_hash": "another-hash",
                        "role": "seller",
                        "is_active": True,
                        "email_verified": False,
                        "created_at": datetime(2025, 2, 1, tzinfo=timezone.utc),
                    },
                ])
                connection.execute(subscriptions.insert(), {
                    "id": 71,
                    "user_id": 41,
                    "plan_key": "growth",
                    "status": "active",
                    "created_at": datetime(2025, 1, 1, tzinfo=timezone.utc),
                })
                connection.execute(products.insert(), {
                    "id": 91,
                    "user_id": 41,
                    "sku": "KEEP-001",
                    "title": "Keep this product",
                    "description": "Existing customer data",
                    "price": 12.5,
                    "cost": 4.0,
                    "currency": "USD",
                    "quantity": 3,
                    "status": "active",
                    "created_at": datetime(2025, 1, 2, tzinfo=timezone.utc),
                    "updated_at": datetime(2025, 1, 2, tzinfo=timezone.utc),
                })
            engine.dispose()

            self.run_upgrade(database_url)

            engine = create_engine(database_url)
            with engine.connect() as connection:
                self.assertEqual(connection.execute(select(users.c.email).where(users.c.id == 41)).scalar_one(), "existing@example.com")
                self.assertEqual(connection.execute(select(products.c.sku).where(products.c.id == 91)).scalar_one(), "KEEP-001")
                current = connection.execute(
                    select(subscriptions.c.plan_key, subscriptions.c.status).where(subscriptions.c.user_id == 41)
                ).one()
                self.assertEqual(tuple(current), ("growth", "active"))
                added = connection.execute(
                    select(subscriptions.c.plan_key, subscriptions.c.status).where(subscriptions.c.user_id == 42)
                ).one()
                self.assertEqual(tuple(added), ("free", "active"))
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
