"""Authenticated encryption helpers for marketplace OAuth credentials."""
import base64
import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import settings

_AAD = b"commercepilot-marketplace-token-v1"


def _key() -> bytes:
    return hashlib.sha256(
        (settings.secret_key + ":commercepilot:marketplace-tokens:v1").encode("utf-8")
    ).digest()


def encrypt_token(token: str) -> str:
    if not isinstance(token, str) or not token:
        raise ValueError("Token must be a non-empty string")
    nonce = os.urandom(12)
    ciphertext = AESGCM(_key()).encrypt(nonce, token.encode("utf-8"), _AAD)
    return base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_token(value: str) -> str:
    try:
        raw = base64.urlsafe_b64decode(value.encode("ascii"))
        if len(raw) < 29:
            raise ValueError("Encrypted token is truncated")
        return AESGCM(_key()).decrypt(raw[:12], raw[12:], _AAD).decode("utf-8")
    except Exception as exc:
        raise ValueError("Marketplace token could not be decrypted") from exc
