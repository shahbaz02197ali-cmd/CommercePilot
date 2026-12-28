import unittest

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.main import ProductIn, ProductPatch, archive_product, create_product, update_product
from app.models import Product, Subscription, User
from app.security import create_token, decode_token, hash_password, verify_password


class CommercePilotApiTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.user = User(
            email="seller@example.com",
            full_name="Test Seller",
            password_hash="unused",
        )
        self.other_user = User(
            email="other@example.com",
            full_name="Other Seller",
            password_hash="unused",
        )
        self.db.add_all([self.user, self.other_user])
        self.db.commit()
        self.db.add(Subscription(user_id=self.user.id, plan_key="free", status="active"))
        self.db.add(Subscription(user_id=self.other_user.id, plan_key="starter", status="active"))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def product(self, sku="SKU-1", status="draft"):
        return ProductIn(sku=sku, title="Test Product", price=10, status=status)

    def test_free_plan_keeps_lifetime_product_allowance_after_archive(self):
        product = create_product(self.product(), user=self.user, db=self.db)
        archive_product(product["id"], user=self.user, db=self.db)

        with self.assertRaises(HTTPException) as raised:
            create_product(self.product("SKU-2"), user=self.user, db=self.db)

        self.assertEqual(raised.exception.status_code, 402)

    def test_paid_plan_limits_active_listings_but_not_drafts(self):
        for number in range(3):
            create_product(self.product(f"ACTIVE-{number}", "active"), user=self.other_user, db=self.db)

        draft = create_product(self.product("DRAFT"), user=self.other_user, db=self.db)
        self.assertEqual(draft["status"], "draft")

        with self.assertRaises(HTTPException) as raised:
            create_product(self.product("ACTIVE-4", "active"), user=self.other_user, db=self.db)
        self.assertEqual(raised.exception.status_code, 402)

    def test_product_patch_is_partial_and_enforces_plan_limit(self):
        draft = create_product(self.product(), user=self.other_user, db=self.db)
        update_product(draft["id"], ProductPatch(title="Renamed Product"), user=self.other_user, db=self.db)
        stored = self.db.get(Product, draft["id"])
        self.assertEqual(stored.title, "Renamed Product")
        self.assertEqual(stored.sku, "SKU-1")

        for number in range(3):
            create_product(self.product(f"ACTIVE-{number}", "active"), user=self.other_user, db=self.db)
        with self.assertRaises(HTTPException) as raised:
            update_product(draft["id"], ProductPatch(status="active"), user=self.other_user, db=self.db)
        self.assertEqual(raised.exception.status_code, 402)

    def test_product_updates_cannot_cross_tenant_boundaries(self):
        product = create_product(self.product(), user=self.user, db=self.db)
        with self.assertRaises(HTTPException) as raised:
            update_product(product["id"], ProductPatch(title="Nope"), user=self.other_user, db=self.db)
        self.assertEqual(raised.exception.status_code, 404)

    def test_password_hash_and_signed_token_round_trip(self):
        hashed = hash_password("unit-test-value")
        self.assertTrue(verify_password("unit-test-value", hashed))
        self.assertFalse(verify_password("wrong password", hashed))
        self.assertEqual(decode_token(create_token(self.user.id)), self.user.id)

    def test_tampered_token_is_rejected(self):
        token = create_token(self.user.id)
        with self.assertRaises(HTTPException):
            decode_token(token[:-1] + ("A" if token[-1] != "A" else "B"))


if __name__ == "__main__":
    unittest.main()
