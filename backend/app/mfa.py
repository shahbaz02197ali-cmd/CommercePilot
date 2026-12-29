"""TOTP MFA primitives. Secrets are authenticated-encrypted at rest using AES-GCM."""
import base64
import hashlib
import hmac
import os
import secrets
import struct
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import settings

ISSUER = "CommercePilot"
TOTP_PERIOD = 30
TOTP_DIGITS = 6


def _encryption_key() -> bytes:
    # Derive a domain-separated 256-bit key. Rotating SECRET_KEY requires MFA re-enrolment.
    return hashlib.sha256((settings.secret_key + ":commercepilot:mfa:v1").encode()).digest()


def encrypt_secret(secret: str) -> str:
    nonce = os.urandom(12)
    encrypted = AESGCM(_encryption_key()).encrypt(nonce, secret.encode(), b"commercepilot-mfa-v1")
    return base64.urlsafe_b64encode(nonce + encrypted).decode()


def decrypt_secret(value: str) -> str:
    raw = base64.urlsafe_b64decode(value.encode())
    if len(raw) < 29:
        raise ValueError("Invalid encrypted MFA secret")
    return AESGCM(_encryption_key()).decrypt(raw[:12], raw[12:], b"commercepilot-mfa-v1").decode()


def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def provisioning_uri(secret: str, email: str) -> str:
    from urllib.parse import quote
    label = quote(f"{ISSUER}:{email}")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}"
        f"&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_PERIOD}"
    )


def totp_code(secret: str, timestamp: int | None = None) -> str:
    padded = secret.upper() + "=" * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(padded, casefold=True)
    counter = int((timestamp if timestamp is not None else time.time()) // TOTP_PERIOD)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** TOTP_DIGITS)
    return f"{number:0{TOTP_DIGITS}d}"


def verify_totp(secret: str, code: str, timestamp: int | None = None) -> bool:
    if not isinstance(code, str) or len(code) != TOTP_DIGITS or not code.isdigit():
        return False
    now = time.time() if timestamp is None else timestamp
    return any(
        hmac.compare_digest(totp_code(secret, int(now) + drift * TOTP_PERIOD), code)
        for drift in (-1, 0, 1)
    )


def create_recovery_codes(count: int = 10) -> list[str]:
    return [secrets.token_hex(5).upper() for _ in range(count)]


def recovery_code_hash(code: str) -> str:
    normalized = "".join(ch for ch in code.upper() if ch.isalnum())
    return hashlib.sha256(normalized.encode()).hexdigest()
