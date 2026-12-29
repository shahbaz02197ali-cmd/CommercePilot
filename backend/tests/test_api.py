import asyncio
import hashlib
import hmac
import io
import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from starlette.datastructures import UploadFile

from app.admin import (
    UserUpdate,
    admin_overview,
    admin_user_detail,
    update_user,
)
from app.billing import verify_stripe_signature
from app.ai import AIProviderError
from app.catalog import export_products, import_products, validate_csv_for_user
from app.database import Base
from app.main import (AIChatIn, AIProductDescriptionIn, AutomationPatch, CampaignPatch, CustomerPatch, OrderPatch, StoreIn, StorePatch, SupplierPatch, ProductIn, ProductPatch, _consume_account_token, _issue_account_token, _login_rate_limited, _marketing_unsubscribe_token, ai_product_chat, ai_product_description, archive_product, create_product, create_store, delete_store, delete_automation, delete_campaign, delete_customer, delete_order, delete_supplier, reset_password, send_campaign, unsubscribe_marketing, update_store, update_automation, update_campaign, update_customer, update_order, update_supplier, update_product, ResetPasswordIn, health)
from app.models import AccountToken, Automation, ConnectedStore, Customer, EmailCampaign, LoginAttempt, Order, Product, Supplier, Subscription, SubscriptionPlan, User
from app.security import current_admin, create_token, decode_token, hash_password, verify_password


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
        self.admin = User(
            email="admin@example.com",
            full_name="Test Admin",
            password_hash="unused",
            role="admin",
        )
        self.db.add_all([self.user, self.other_user, self.admin])
        self.db.commit()
        self.db.add(Subscription(user_id=self.user.id, plan_key="free", status="active"))
        self.db.add(Subscription(user_id=self.other_user.id, plan_key="starter", status="active"))
        self.db.add_all([
            SubscriptionPlan(
                plan_key="free", name="Free", price_cents=0, interval=None,
                listing_limit=1, features_json="[]",
            ),
            SubscriptionPlan(
                plan_key="starter", name="Starter", price_cents=2500, interval="month",
                listing_limit=3, features_json="[]",
            ),
        ])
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

    def test_health_check_confirms_database_connectivity(self):
        result = health(db=self.db)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["database"], "connected")

    def test_password_hash_and_signed_token_round_trip(self):
        hashed = hash_password("unit-test-value")
        self.assertTrue(verify_password("unit-test-value", hashed))
        self.assertFalse(verify_password("wrong password", hashed))
        self.assertEqual(decode_token(create_token(self.user.id)), self.user.id)

    def test_tampered_token_is_rejected(self):
        token = create_token(self.user.id)
        with self.assertRaises(HTTPException):
            decode_token(token[:-1] + ("A" if token[-1] != "A" else "B"))

    def test_seller_cannot_access_admin_authorization(self):
        with self.assertRaises(HTTPException) as raised:
            current_admin(user=self.user)
        self.assertEqual(raised.exception.status_code, 403)
        self.assertIs(current_admin(user=self.admin), self.admin)

    def test_admin_overview_and_user_detail_omit_credentials(self):
        overview = admin_overview(admin=self.admin, db=self.db)
        detail = admin_user_detail(self.user.id, admin=self.admin, db=self.db)
        self.assertEqual(overview["users"]["total"], 3)
        self.assertEqual(detail["email"], self.user.email)
        self.assertNotIn("password_hash", detail)
        self.assertNotIn("access_token", detail)

    def test_admin_can_suspend_users_but_not_themselves(self):
        result = update_user(
            self.user.id,
            UserUpdate(is_active=False),
            admin=self.admin,
            db=self.db,
        )
        self.assertFalse(result["is_active"])
        with self.assertRaises(HTTPException) as raised:
            update_user(
                self.admin.id,
                UserUpdate(is_active=False),
                admin=self.admin,
                db=self.db,
            )
        self.assertEqual(raised.exception.status_code, 400)

    def test_csv_import_validation_is_row_scoped_and_respects_free_allowance(self):
        content = (
            "sku,title,price\n"
            "CSV-1,Valid product,14.50\n"
            "CSV-2,Second product,not-a-price\n"
        ).encode()
        records, errors = validate_csv_for_user(self.db, self.user, content)
        self.assertEqual([row["row"] for row in records], [2])
        self.assertEqual([error["row"] for error in errors], [3])

        two_valid_rows = b"sku,title,price\nCSV-1,One,14.50\nCSV-2,Two,8.00\n"
        records, errors = validate_csv_for_user(self.db, self.user, two_valid_rows)
        self.assertEqual(len(records), 2)
        self.assertEqual(errors[-1]["row"], 3)

    def test_csv_import_commits_valid_rows_and_rejects_bad_rows_without_partial_writes(self):
        valid_file = UploadFile(
            filename="products.csv",
            file=io.BytesIO(b"sku,title,price\nCSV-1,Valid product,14.50\n"),
        )
        result = asyncio.run(import_products(file=valid_file, user=self.user, db=self.db))
        self.assertEqual(result["imported"], 1)

        invalid_file = UploadFile(
            filename="products.csv",
            file=io.BytesIO(b"sku,title,price\nCSV-2,Valid,11.00\nCSV-3,Bad,NaN\n"),
        )
        with self.assertRaises(HTTPException) as raised:
            asyncio.run(import_products(file=invalid_file, user=self.other_user, db=self.db))
        self.assertEqual(raised.exception.status_code, 422)
        self.assertEqual(
            self.db.scalar(select(Product).where(Product.user_id == self.other_user.id)),
            None,
        )

    def test_csv_export_is_tenant_scoped_and_formula_safe(self):
        create_product(
            ProductIn(sku="OWN-1", title="=HYPERLINK(\"bad\")", price=3),
            user=self.user,
            db=self.db,
        )
        create_product(
            ProductIn(sku="OTHER-1", title="Other seller", price=3),
            user=self.other_user,
            db=self.db,
        )
        response = export_products(user=self.user, db=self.db)
        exported = response.body.decode()
        self.assertIn("'=HYPERLINK", exported)
        self.assertIn("OWN-1", exported)
        self.assertNotIn("OTHER-1", exported)

    def test_stripe_webhook_signature_is_verified_and_timestamp_limited(self):
        body = json.dumps({"id": "evt_test", "type": "invoice.paid"}).encode()
        timestamp = 1_800_000_000
        secret = "whsec_unit_test"
        signature = hmac.new(
            secret.encode(),
            str(timestamp).encode() + b"." + body,
            hashlib.sha256,
        ).hexdigest()
        header = f"t={timestamp},v1={signature}"
        verify_stripe_signature(body, header, secret, now=timestamp)
        with self.assertRaises(ValueError):
            verify_stripe_signature(body, "t=1,v1=wrong", secret, now=timestamp)
        with self.assertRaises(ValueError):
            verify_stripe_signature(body, header, secret, now=timestamp + 301)


    def test_token_rejects_future_issued_at_and_excessive_lifetime(self):
        import time
        from app import security
        now = int(time.time())
        def signed(claims):
            header = security._b64(b'{"alg":"HS256","typ":"JWT"}')
            payload = security._b64(json.dumps(claims, separators=(",", ":")).encode())
            signing = f"{header}.{payload}".encode("ascii")
            signature = security._b64(hmac.new(security.settings.secret_key.encode(), signing, hashlib.sha256).digest())
            return f"{header}.{payload}.{signature}"
        with self.assertRaises(HTTPException):
            decode_token(signed({"sub": str(self.user.id), "iat": now + 120, "exp": now + 600}))
        with self.assertRaises(HTTPException):
            decode_token(signed({"sub": str(self.user.id), "iat": now, "exp": now + 13 * 3600}))

    def test_token_rejects_invalid_claim_types_and_unsupported_headers(self):
        import time
        from app import security
        now = int(time.time())
        def signed(claims, header_data=None):
            header = security._b64(json.dumps(header_data or {"alg": "HS256", "typ": "JWT"}).encode())
            payload = security._b64(json.dumps(claims).encode())
            signing = f"{header}.{payload}".encode("ascii")
            signature = security._b64(hmac.new(security.settings.secret_key.encode(), signing, hashlib.sha256).digest())
            return f"{header}.{payload}.{signature}"
        invalid_claims = [
            {"sub": str(self.user.id), "iat": now, "exp": str(now + 600)},
            {"sub": "0", "iat": now, "exp": now + 600},
            {"sub": str(self.user.id), "iat": True, "exp": now + 600},
        ]
        for claims in invalid_claims:
            with self.subTest(claims=claims), self.assertRaises(HTTPException):
                decode_token(signed(claims))
        with self.assertRaises(HTTPException):
            decode_token(signed({"sub": str(self.user.id), "iat": now, "exp": now + 600}, {"alg": "none", "typ": "JWT"}))

    def test_password_hash_parser_rejects_malformed_and_noncanonical_values(self):
        self.assertFalse(verify_password("anything", "not-a-valid-hash"))
        self.assertFalse(verify_password("anything", "!!!!$!!!!"))
        self.assertFalse(verify_password("anything", "YQ==$Yg=="))


    def test_login_rate_limit_uses_separate_email_and_ip_thresholds(self):
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        for index in range(5):
            self.db.add(LoginAttempt(
                email="target@example.com",
                ip_address=f"198.51.100.{index + 1}",
                succeeded=False,
                attempted_at=now,
            ))
        for index in range(20):
            self.db.add(LoginAttempt(
                email=f"other{index}@example.com",
                ip_address="203.0.113.8",
                succeeded=False,
                attempted_at=now,
            ))
        self.db.commit()
        self.assertTrue(_login_rate_limited(self.db, "target@example.com", "192.0.2.1", now))
        self.assertTrue(_login_rate_limited(self.db, "new@example.com", "203.0.113.8", now))
        self.assertFalse(_login_rate_limited(self.db, "new@example.com", "192.0.2.1", now))

    def test_login_rate_limit_ignores_old_and_successful_attempts(self):
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        for index in range(8):
            self.db.add(LoginAttempt(
                email="target@example.com",
                ip_address="203.0.113.8",
                succeeded=(index % 2 == 0),
                attempted_at=now - timedelta(minutes=30),
            ))
        self.db.commit()
        self.assertFalse(_login_rate_limited(self.db, "target@example.com", "203.0.113.8", now))


    def test_account_tokens_are_hashed_single_use_and_purpose_scoped(self):
        raw = _issue_account_token(self.db, self.user, "verify_email")
        stored = self.db.scalar(select(AccountToken).where(AccountToken.user_id == self.user.id))
        self.assertNotEqual(stored.token_hash, raw)
        self.assertEqual(len(stored.token_hash), 64)
        self.assertIsNotNone(_consume_account_token(self.db, raw, "verify_email"))
        self.db.commit()
        self.assertIsNone(_consume_account_token(self.db, raw, "verify_email"))
        self.assertIsNone(_consume_account_token(self.db, raw, "password_reset"))

    def test_password_reset_changes_password_and_consumes_token(self):
        raw = _issue_account_token(self.db, self.user, "password_reset")
        result = reset_password(
            ResetPasswordIn(token=raw, new_password="NewStrongPassword123"),
            db=self.db,
        )
        self.assertIn("Password updated", result["message"])
        self.assertTrue(verify_password("NewStrongPassword123", self.user.password_hash))
        with self.assertRaises(HTTPException) as raised:
            reset_password(
                ResetPasswordIn(token=raw, new_password="AnotherStrongPassword123"),
                db=self.db,
            )
        self.assertEqual(raised.exception.status_code, 400)

    def test_account_token_issue_invalidates_previous_token_of_same_purpose(self):
        first = _issue_account_token(self.db, self.user, "verify_email")
        second = _issue_account_token(self.db, self.user, "verify_email")
        self.assertIsNone(_consume_account_token(self.db, first, "verify_email"))
        self.assertIsNotNone(_consume_account_token(self.db, second, "verify_email"))

    def test_automation_update_and_delete_are_owner_scoped(self):
        row = Automation(user_id=self.user.id, name="Welcome", trigger_event="signup", action_type="notify", enabled=False, config_json="{}")
        self.db.add(row)
        self.db.commit()
        with self.assertRaises(HTTPException) as raised:
            update_automation(row.id, AutomationPatch(name="Changed"), user=self.other_user, db=self.db)
        self.assertEqual(raised.exception.status_code, 404)
        update_automation(row.id, AutomationPatch(name="Updated"), user=self.user, db=self.db)
        self.assertEqual(self.db.get(Automation, row.id).name, "Updated")
        with self.assertRaises(HTTPException) as raised:
            update_automation(row.id, AutomationPatch(enabled=True), user=self.user, db=self.db)
        self.assertEqual(raised.exception.status_code, 409)
        delete_automation(row.id, user=self.user, db=self.db)
        self.assertIsNone(self.db.get(Automation, row.id))

    def test_store_records_are_owner_scoped_and_never_fake_oauth_connection(self):
        created = create_store(StoreIn(platform="Shopify", store_name="My Shopify"), user=self.user, db=self.db)
        store = self.db.get(ConnectedStore, created["id"])
        self.assertEqual(store.platform, "shopify")
        self.assertEqual(store.connection_status, "not_connected")
        with self.assertRaises(HTTPException) as raised:
            update_store(store.id, StorePatch(store_name="Other tenant"), user=self.other_user, db=self.db)
        self.assertEqual(raised.exception.status_code, 404)
        update_store(store.id, StorePatch(store_name="Renamed shop"), user=self.user, db=self.db)
        self.assertEqual(self.db.get(ConnectedStore, store.id).store_name, "Renamed shop")
        delete_store(store.id, user=self.user, db=self.db)
        self.assertIsNone(self.db.get(ConnectedStore, store.id))

    def test_store_rejects_unsupported_platform_and_protects_connected_store(self):
        with self.assertRaises(HTTPException) as raised:
            create_store(StoreIn(platform="unknown", store_name="Bad"), user=self.user, db=self.db)
        self.assertEqual(raised.exception.status_code, 422)
        store = ConnectedStore(user_id=self.user.id, platform="shopify", store_name="Live", connection_status="connected")
        self.db.add(store)
        self.db.commit()
        with self.assertRaises(HTTPException) as raised:
            delete_store(store.id, user=self.user, db=self.db)
        self.assertEqual(raised.exception.status_code, 409)

    def test_customer_update_delete_and_order_history_protection(self):
        customer = Customer(user_id=self.user.id, name="Original", email="old@example.com")
        self.db.add(customer)
        self.db.commit()
        with self.assertRaises(HTTPException) as raised:
            update_customer(customer.id, CustomerPatch(name="Changed"), user=self.other_user, db=self.db)
        self.assertEqual(raised.exception.status_code, 404)
        update_customer(customer.id, CustomerPatch(name="Updated", marketing_consent=True), user=self.user, db=self.db)
        self.assertEqual(self.db.get(Customer, customer.id).name, "Updated")
        self.assertTrue(self.db.get(Customer, customer.id).marketing_consent)
        self.db.add(Order(user_id=self.user.id, customer_id=customer.id, channel="manual", status="pending"))
        self.db.commit()
        with self.assertRaises(HTTPException) as raised:
            delete_customer(customer.id, user=self.user, db=self.db)
        self.assertEqual(raised.exception.status_code, 409)

    def test_order_update_delete_and_tenant_isolation(self):
        customer = Customer(user_id=self.user.id, name="Buyer")
        self.db.add(customer)
        self.db.flush()
        order = Order(user_id=self.user.id, customer_id=customer.id, channel="manual", status="pending", currency="USD", subtotal=10, shipping=0, fees=0, total=10)
        self.db.add(order)
        self.db.commit()
        with self.assertRaises(HTTPException) as raised:
            update_order(order.id, OrderPatch(status="paid"), user=self.other_user, db=self.db)
        self.assertEqual(raised.exception.status_code, 404)
        update_order(order.id, OrderPatch(status="paid", total=12), user=self.user, db=self.db)
        self.assertEqual(self.db.get(Order, order.id).status, "paid")
        delete_order(order.id, user=self.user, db=self.db)
        self.assertIsNone(self.db.get(Order, order.id))

    def test_marketplace_order_cannot_be_deleted(self):
        order = Order(user_id=self.user.id, external_order_id="market-123", channel="shopify", status="paid", currency="USD", total=10)
        self.db.add(order)
        self.db.commit()
        with self.assertRaises(HTTPException) as raised:
            delete_order(order.id, user=self.user, db=self.db)
        self.assertEqual(raised.exception.status_code, 409)

    def test_supplier_update_and_delete_are_owner_scoped(self):
        supplier = Supplier(user_id=self.user.id, name="Original Supplier")
        self.db.add(supplier)
        self.db.commit()
        with self.assertRaises(HTTPException) as raised:
            update_supplier(supplier.id, SupplierPatch(name="Wrong tenant"), user=self.other_user, db=self.db)
        self.assertEqual(raised.exception.status_code, 404)
        update_supplier(supplier.id, SupplierPatch(name="Updated Supplier", email=None), user=self.user, db=self.db)
        self.assertEqual(self.db.get(Supplier, supplier.id).name, "Updated Supplier")
        self.assertEqual(self.db.get(Supplier, supplier.id).email, "")
        delete_supplier(supplier.id, user=self.user, db=self.db)
        self.assertIsNone(self.db.get(Supplier, supplier.id))

    def test_campaign_send_only_targets_opted_in_customers_and_is_single_use(self):
        opted_in = Customer(user_id=self.user.id, email="yes@example.com", name="Yes", marketing_consent=True)
        opted_out = Customer(user_id=self.user.id, email="no@example.com", name="No", marketing_consent=False)
        other_tenant = Customer(user_id=self.other_user.id, email="other@example.com", name="Other", marketing_consent=True)
        campaign = EmailCampaign(user_id=self.user.id, name="Launch", subject="Hello", body_html="<p>Offer</p>", status="draft")
        self.db.add_all([opted_in, opted_out, other_tenant, campaign])
        self.db.commit()
        with patch("app.main.send_marketing_campaign", return_value=1) as deliver:
            result = send_campaign(campaign.id, user=self.user, db=self.db)
        self.assertEqual(result["sent_count"], 1)
        self.assertEqual(self.db.get(EmailCampaign, campaign.id).status, "sent")
        recipients = deliver.call_args.args[0]
        self.assertEqual([item[0] for item in recipients], ["yes@example.com"])
        with self.assertRaises(HTTPException) as raised:
            send_campaign(campaign.id, user=self.user, db=self.db)
        self.assertEqual(raised.exception.status_code, 409)

    def test_marketing_unsubscribe_requires_valid_signature_and_revokes_consent(self):
        customer = Customer(user_id=self.user.id, email="yes@example.com", marketing_consent=True)
        self.db.add(customer)
        self.db.commit()
        token = _marketing_unsubscribe_token(self.user.id, customer.id)
        result = unsubscribe_marketing(customer.id, user_id=self.user.id, token=token, db=self.db)
        self.assertFalse(self.db.get(Customer, customer.id).marketing_consent)
        self.assertIn("unsubscribed", result["message"].lower())
        with self.assertRaises(HTTPException) as raised:
            unsubscribe_marketing(customer.id, user_id=self.user.id, token="invalid", db=self.db)
        self.assertEqual(raised.exception.status_code, 400)

    def test_ai_product_description_uses_provider_adapter(self):
        with patch("app.main.generate_text", return_value="Generated description") as generate:
            result = ai_product_description(
                AIProductDescriptionIn(title="Wireless Headphones", features=["Bluetooth"]),
                user=self.user,
            )
        self.assertEqual(result["description"], "Generated description")
        self.assertIn("Wireless Headphones", generate.call_args.args[0])

    def test_ai_chat_uses_only_current_sellers_catalogue(self):
        own = Product(user_id=self.user.id, sku="OWN", title="Own Product", description="Own details", price=10, currency="USD", quantity=2)
        other = Product(user_id=self.other_user.id, sku="OTHER", title="Private Product", description="Private details", price=20, currency="USD", quantity=1)
        self.db.add_all([own, other])
        self.db.commit()
        with patch("app.main.generate_text", return_value="This is your product.") as generate:
            result = ai_product_chat(AIChatIn(message="Tell me about my product"), user=self.user, db=self.db)
        prompt = generate.call_args.args[0]
        self.assertIn("Own Product", prompt)
        self.assertNotIn("Private Product", prompt)
        self.assertEqual(result["reply"], "This is your product.")

    def test_campaign_update_and_delete_are_owner_scoped(self):
        row = EmailCampaign(user_id=self.user.id, name="Launch", subject="Hello", body_html="Body", status="draft")
        self.db.add(row)
        self.db.commit()
        with self.assertRaises(HTTPException) as raised:
            update_campaign(row.id, CampaignPatch(subject="Changed"), user=self.other_user, db=self.db)
        self.assertEqual(raised.exception.status_code, 404)
        update_campaign(row.id, CampaignPatch(subject="Updated", status="archived"), user=self.user, db=self.db)
        self.assertEqual(self.db.get(EmailCampaign, row.id).subject, "Updated")
        self.assertEqual(self.db.get(EmailCampaign, row.id).status, "archived")
        with self.assertRaises(HTTPException) as raised:
            update_campaign(row.id, CampaignPatch(status="sent"), user=self.user, db=self.db)
        self.assertEqual(raised.exception.status_code, 422)
        delete_campaign(row.id, user=self.user, db=self.db)
        self.assertIsNone(self.db.get(EmailCampaign, row.id))


if __name__ == "__main__":
    unittest.main()
