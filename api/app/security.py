import base64
import hashlib
import hmac
import time

import bcrypt

from . import config


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def sign_session(user_id: int, expires_at: int) -> str:
    payload = f"{user_id}:{expires_at}"
    signature = hmac.new(
        config.APP_KEY.encode(), payload.encode(), hashlib.sha256
    ).digest()
    return _b64encode(f"{payload}:{_b64encode(signature)}".encode())


def session_user_id(value: str) -> int | None:
    try:
        user_id_text, expiry_text, _signature = _b64decode(value).decode().split(":")
        user_id = int(user_id_text)
        expires_at = int(expiry_text)
        if user_id < 1 or expires_at < int(time.time()):
            return None
        if not hmac.compare_digest(sign_session(user_id, expires_at), value):
            return None
        return user_id
    except Exception:
        return None


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=10)).decode()


def check_password(password: str, hashed: str) -> bool:
    if hashed.startswith("$2y$"):
        hashed = "$2b$" + hashed[4:]
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def session_seconds(remember: bool) -> int:
    days = config.REMEMBER_DAYS if remember else 0
    return days * 86400 if days else config.SESSION_HOURS * 3600
