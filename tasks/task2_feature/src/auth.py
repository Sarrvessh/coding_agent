"""JWT-based authentication module."""

import hmac
import hashlib
import base64
import json
import time


SECRET_KEY = "dev-secret-key-change-in-production"

# Simple in-memory user store for the demo
_USERS = {
    "alice": "password123",
    "bob": "securepass",
}


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64url_decode(s: str) -> bytes:
    padding = 4 - len(s) % 4
    return base64.urlsafe_b64decode(s + "=" * padding)


def _sign(payload: str) -> str:
    return _b64url_encode(
        hmac.new(SECRET_KEY.encode(), payload.encode(), hashlib.sha256).digest()
    )


def create_token(username: str) -> str:
    """Create a signed JWT-like token for the given username."""
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = _b64url_encode(json.dumps({
        "sub": username,
        "iat": int(time.time()),
        "exp": int(time.time()) + 3600,
    }).encode())
    signature = _sign(f"{header}.{payload}")
    return f"{header}.{payload}.{signature}"


def verify_token(token: str) -> dict | None:
    """
    Verify a token. Returns the payload dict on success, None on failure.
    Checks signature validity and expiry.
    """
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        header_b64, payload_b64, sig = parts
        expected_sig = _sign(f"{header_b64}.{payload_b64}")
        if not hmac.compare_digest(sig, expected_sig):
            return None
        payload = json.loads(_b64url_decode(payload_b64))
        if payload.get("exp", 0) < time.time():
            return None
        return payload
    except Exception:
        return None


def login(username: str, password: str) -> str | None:
    """Authenticate user and return a token, or None if credentials invalid."""
    if _USERS.get(username) == password:
        return create_token(username)
    return None
