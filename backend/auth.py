"""Password hashing and signed HttpOnly session cookies."""

import base64
import hashlib
import hmac
import os
import re
import secrets
import time
from pathlib import Path
from typing import Optional

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from .database import BASE_DIR, get_db
from .models import User


COOKIE_NAME = "travel_tracker_session"
SESSION_MAX_AGE = int(os.getenv("SESSION_MAX_AGE_DAYS", "30")) * 24 * 60 * 60
PASSWORD_ITERATIONS = 600_000
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def _urlsafe_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _urlsafe_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _load_app_secret() -> bytes:
    configured = os.getenv("APP_SECRET", "").strip()
    if configured:
        if len(configured) < 32:
            raise RuntimeError("APP_SECRET must contain at least 32 characters")
        return configured.encode("utf-8")

    if os.getenv("VERCEL"):
        raise RuntimeError("APP_SECRET is required on Vercel")

    runtime_dir = BASE_DIR / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    secret_path = Path(os.getenv("TRAVEL_TRACKER_SECRET_PATH", runtime_dir / "session-secret"))
    if secret_path.exists():
        return secret_path.read_bytes().strip()

    generated = secrets.token_urlsafe(48).encode("ascii")
    secret_path.write_bytes(generated)
    return generated


APP_SECRET = _load_app_secret()


def normalize_email(email: str) -> str:
    # Unicode-aware case folding makes the account identifier consistently
    # case-insensitive at registration and login. Passwords are never folded.
    normalized = email.strip().casefold()
    if len(normalized) > 320 or not EMAIL_PATTERN.fullmatch(normalized):
        raise ValueError("Please enter a valid email address")
    return normalized


def hash_password(password: str) -> str:
    if len(password) < 8:
        raise ValueError("Password must contain at least 8 characters")
    if len(password) > 200:
        raise ValueError("Password is too long")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
    )
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${_urlsafe_encode(salt)}${_urlsafe_encode(digest)}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, iterations, salt_value, expected_value = stored_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            _urlsafe_decode(salt_value),
            int(iterations),
        )
        return hmac.compare_digest(digest, _urlsafe_decode(expected_value))
    except (TypeError, ValueError):
        return False


def create_session_token(user_id: int) -> str:
    expires_at = int(time.time()) + SESSION_MAX_AGE
    payload = f"v1:{user_id}:{expires_at}".encode("ascii")
    signature = hmac.new(APP_SECRET, payload, hashlib.sha256).digest()
    return f"{_urlsafe_encode(payload)}.{_urlsafe_encode(signature)}"


def read_session_token(token: str) -> Optional[int]:
    try:
        payload_value, signature_value = token.split(".", 1)
        payload = _urlsafe_decode(payload_value)
        supplied_signature = _urlsafe_decode(signature_value)
        expected_signature = hmac.new(APP_SECRET, payload, hashlib.sha256).digest()
        if not hmac.compare_digest(supplied_signature, expected_signature):
            return None
        version, user_id, expires_at = payload.decode("ascii").split(":", 2)
        if version != "v1" or int(expires_at) < int(time.time()):
            return None
        return int(user_id)
    except (UnicodeDecodeError, ValueError):
        return None


def set_session_cookie(response: Response, request: Request, user_id: int) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=create_session_token(user_id),
        max_age=SESSION_MAX_AGE,
        httponly=True,
        secure=bool(os.getenv("VERCEL")) or request.url.scheme == "https",
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="lax")


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    token = request.cookies.get(COOKIE_NAME, "")
    user_id = read_session_token(token) if token else None
    user = db.get(User, user_id) if user_id else None
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Please sign in",
        )
    return user
