import hashlib
import secrets
import unittest
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from app.database import Base
from app.main import LoginIn, MfaLoginIn, MfaSetupIn, _consume_recovery_code, login, mfa_setup, mfa_verify_login
from app.mfa import (
    create_recovery_codes,
    decrypt_secret,
    encrypt_secret,
    new_totp_secret,
    recovery_code_hash,
    totp_code,
    verify_totp,
)
from app.models import MfaChallenge, MfaConfig, MfaRecoveryCode, User
from app.security import hash_password


class MfaPrimitiveTests(unittest.TestCase):
    def test_encrypted_secret_round_trip_and_ciphertext_is_not_plaintext(self):
        secret = new_totp_secret()
        encrypted = encrypt_secret(secret)
        self.assertNotIn(secret, encrypted)
        self.assertEqual(decrypt_secret(encrypted), secret)

    def test_totp_accepts_current_code_and_rejects_invalid_code(self):
        secret = new_totp_secret()
        now = 1_800_000_000
        code = totp_code(secret, now)
        self.assertTrue(verify_totp(secret, code, now))
        wrong_code = f"{(int(code) + 1) % 1_000_000:06d}"
        self.assertFalse(verify_totp(secret, wrong_code, now))

    def test_recovery_codes_are_random_and_hash_normalizes_format(self):
        codes = create_recovery_codes()
        self.assertEqual(len(codes), 10)
        self.assertEqual(len(set(codes)), 10)
        self.assertEqual(recovery_code_hash(codes[0]), recovery_code_hash(codes[0].lower()))
        self.assertNotEqual(recovery_code_hash(codes[0]), recovery_code_hash(codes[1]))


class MfaFlowTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.secret = new_totp_secret()
        self.user = User(
            email="mfa-seller@example.com",
            full_name="MFA Seller",
            password_hash=hash_password("StrongTestPassword123"),
        )
        self.db.add(self.user)
        self.db.commit()
        self.config = MfaConfig(
            user_id=self.user.id,
            secret_encrypted=encrypt_secret(self.secret),
            enabled=True,
        )
        self.db.add(self.config)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_password_login_returns_challenge_not_access_token_until_totp(self):
        request = Request({"type": "http", "method": "POST", "path": "/api/auth/login", "headers": [], "client": ("192.0.2.10", 1234), "server": ("testserver", 80), "scheme": "http", "query_string": b""})
        result = login(LoginIn(email=self.user.email, password="StrongTestPassword123"), request, self.db)
        self.assertTrue(result["mfa_required"])
        self.assertNotIn("access_token", result)

        verified = mfa_verify_login(
            MfaLoginIn(challenge_token=result["challenge_token"], code=totp_code(self.secret)),
            self.db,
        )
        self.assertIn("access_token", verified)
        with self.assertRaises(HTTPException):
            mfa_verify_login(
                MfaLoginIn(challenge_token=result["challenge_token"], code=totp_code(self.secret)),
                self.db,
            )

    def test_recovery_code_is_hashed_and_single_use(self):
        raw = create_recovery_codes(1)[0]
        row = MfaRecoveryCode(user_id=self.user.id, code_hash=recovery_code_hash(raw))
        self.db.add(row)
        self.db.commit()
        self.assertNotEqual(row.code_hash, raw)
        self.assertTrue(_consume_recovery_code(self.db, self.user.id, raw))
        self.db.commit()
        self.assertFalse(_consume_recovery_code(self.db, self.user.id, raw))

    def test_expired_login_challenge_is_rejected(self):
        token = secrets.token_urlsafe(32)
        self.db.add(MfaChallenge(
            user_id=self.user.id,
            token_hash=hashlib.sha256(token.encode()).hexdigest(),
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        ))
        self.db.commit()
        with self.assertRaises(HTTPException):
            mfa_verify_login(MfaLoginIn(challenge_token=token, code=totp_code(self.secret)), self.db)


if __name__ == "__main__":
    unittest.main()
