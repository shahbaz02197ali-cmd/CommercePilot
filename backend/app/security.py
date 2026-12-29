import base64
import hashlib
import hmac
import json
import os
import time

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db
from .models import User

bearer = HTTPBearer(auto_error=False)
PASSWORD_ITERATIONS = 310_000
MAX_TOKEN_LENGTH = 4096
CLOCK_SKEW_SECONDS = 60


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
    )
    return base64.b64encode(salt).decode("ascii") + "$" + base64.b64encode(digest).decode("ascii")


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_b64, digest_b64 = stored.split("$", 1)
        salt = base64.b64decode(salt_b64, validate=True)
        expected = base64.b64decode(digest_b64, validate=True)
        if len(salt) != 16 or len(expected) != hashlib.sha256().digest_size:
            return False
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
        )
        return hmac.compare_digest(actual, expected)
    except (AttributeError, TypeError, ValueError):
        return False


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(value: str) -> bytes:
    if not value or not all(
        char.isalnum() or char in "-_" for char in value
    ):
        raise ValueError("Invalid base64url value")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def create_token(user_id: int) -> str:
    if user_id <= 0 or settings.token_hours <= 0:
        raise ValueError("A positive user ID and token lifetime are required")
    now = int(time.time())
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(
        json.dumps(
            {"sub": str(user_id), "iat": now, "exp": now + settings.token_hours * 3600},
            separators=(",", ":"),
        ).encode()
    )
    signing = f"{header}.{payload}".encode("ascii")
    signature = _b64(
        hmac.new(settings.secret_key.encode("utf-8"), signing, hashlib.sha256).digest()
    )
    return f"{header}.{payload}.{signature}"


def decode_token(token: str) -> int:
    try:
        if not isinstance(token, str) or not token or len(token) > MAX_TOKEN_LENGTH:
            raise ValueError("Invalid token length")
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Malformed token")
        header, payload, signature = parts
        header_data = json.loads(_unb64(header))
        if not isinstance(header_data, dict) or header_data != {"alg": "HS256", "typ": "JWT"}:
            raise ValueError("Unsupported token header")

        signing = f"{header}.{payload}".encode("ascii")
        expected = _b64(
            hmac.new(settings.secret_key.encode("utf-8"), signing, hashlib.sha256).digest()
        )
        if not hmac.compare_digest(signature, expected):
            raise ValueError("Invalid signature")

        data = json.loads(_unb64(payload))
        if not isinstance(data, dict):
            raise ValueError("Invalid claims")
        subject = data.get("sub")
        issued_at = data.get("iat")
        expires_at = data.get("exp")
        # bool is a subclass of int in Python; explicitly reject it.
        if (
            not isinstance(subject, str)
            or not subject.isdecimal()
            or int(subject) <= 0
            or type(issued_at) is not int
            or type(expires_at) is not int
        ):
            raise ValueError("Invalid required claims")
        now = int(time.time())
        if issued_at > now + CLOCK_SKEW_SECONDS:
            raise ValueError("Token issued in the future")
        if expires_at <= now or expires_at <= issued_at:
            raise ValueError("Expired or invalid token lifetime")
        if expires_at - issued_at > settings.token_hours * 3600:
            raise ValueError("Token lifetime exceeds configured maximum")
        return int(subject)
    except (ValueError, TypeError, KeyError, UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=401, detail="Invalid or expired access token") from None


def current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    db: Session = Depends(get_db),
):
    if not credentials:
        raise HTTPException(status_code=401, detail="Authentication required")
    user_id = decode_token(credentials.credentials)
    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="Account unavailable")
    return user


def current_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user
