"""Production-oriented authentication helpers for TripMate AI.

Authentication uses PostgreSQL for user records, Argon2id password hashing,
and short-lived JWTs stored in HttpOnly cookies. Browser state-changing
requests must also send the double-submit CSRF token.
"""
from __future__ import annotations

import os
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from dotenv import load_dotenv
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

load_dotenv()

JWT_ALGORITHM = "HS256"
JWT_ISSUER = "tripmate-ai"
ACCESS_TOKEN_MINUTES = int(os.getenv("ACCESS_TOKEN_MINUTES", "30"))
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "true").strip().lower() == "true"
ACCESS_COOKIE = "tripmate_access"
CSRF_COOKIE = "tripmate_csrf"
password_hasher = PasswordHasher()
_DUMMY_PASSWORD_HASH = password_hasher.hash("tripmate-invalid-login-dummy-password")


def _database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL is not configured")
    sslmode = os.getenv("DB_SSLMODE", "").strip()
    if sslmode:
        if "sslmode=" in url:
            url = re.sub(r"([?&])sslmode=[^&]*", rf"\1sslmode={sslmode}", url)
        else:
            url += ("&" if "?" in url else "?") + f"sslmode={sslmode}"
    return url


def _jwt_secret() -> str:
    secret = os.getenv("JWT_SECRET_KEY", "")
    if len(secret) < 32:
        raise RuntimeError("JWT_SECRET_KEY must contain at least 32 characters")
    return secret


def auth_is_configured() -> bool:
    try:
        _database_url()
        _jwt_secret()
        return True
    except RuntimeError:
        return False


def get_connection():
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(_database_url(), row_factory=dict_row, connect_timeout=8)


def init_auth_db() -> None:
    """Create the authentication table and indexes if they do not exist."""
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS app_users (
                id UUID PRIMARY KEY,
                full_name VARCHAR(80) NOT NULL,
                email VARCHAR(254) NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role VARCHAR(20) NOT NULL DEFAULT 'user'
                    CHECK (role IN ('user', 'admin')),
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_app_users_email ON app_users (email)"
        )


def normalize_email(email: str) -> str:
    return email.strip().lower()


def valid_email(email: str) -> bool:
    return bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email))


def create_user(full_name: str, email: str, password: str) -> dict[str, Any]:
    user_id = uuid.uuid4()
    password_hash = password_hasher.hash(password)
    with get_connection() as conn:
        row = conn.execute(
            """
            INSERT INTO app_users (id, full_name, email, password_hash)
            VALUES (%s, %s, %s, %s)
            RETURNING id, full_name, email, role, is_active, created_at
            """,
            (user_id, full_name.strip(), normalize_email(email), password_hash),
        ).fetchone()
    return public_user(row)


def authenticate_user(email: str, password: str) -> dict[str, Any] | None:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, full_name, email, password_hash, role, is_active, created_at
            FROM app_users WHERE email = %s
            """,
            (normalize_email(email),),
        ).fetchone()
    if not row or not row["is_active"]:
        # Perform a dummy verification to reduce account-enumeration timing differences.
        try:
            password_hasher.verify(_DUMMY_PASSWORD_HASH, password)
        except (VerifyMismatchError, InvalidHashError):
            pass
        return None
    try:
        password_hasher.verify(row["password_hash"], password)
    except (VerifyMismatchError, InvalidHashError):
        return None
    if password_hasher.check_needs_rehash(row["password_hash"]):
        new_hash = password_hasher.hash(password)
        with get_connection() as conn:
            conn.execute("UPDATE app_users SET password_hash = %s, updated_at = NOW() WHERE id = %s", (new_hash, row["id"]))
    return public_user(row)


def get_user_by_id(user_id: str) -> dict[str, Any] | None:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, full_name, email, role, is_active, created_at
            FROM app_users WHERE id = %s
            """,
            (user_id,),
        ).fetchone()
    if not row or not row["is_active"]:
        return None
    return public_user(row)


def public_user(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "full_name": row["full_name"],
        "email": row["email"],
        "role": row["role"],
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
    }


def create_access_token(user: dict[str, Any]) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user["id"],
        "role": user["role"],
        "iss": JWT_ISSUER,
        "iat": now,
        "exp": now + timedelta(minutes=ACCESS_TOKEN_MINUTES),
        "jti": secrets.token_urlsafe(12),
    }
    return jwt.encode(payload, _jwt_secret(), algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    return jwt.decode(
        token,
        _jwt_secret(),
        algorithms=[JWT_ALGORITHM],
        issuer=JWT_ISSUER,
        options={"require": ["sub", "exp", "iat", "iss"]},
    )


def set_auth_cookies(response, user: dict[str, Any]) -> None:
    max_age = ACCESS_TOKEN_MINUTES * 60
    response.set_cookie(
        ACCESS_COOKIE,
        create_access_token(user),
        max_age=max_age,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE,
        secrets.token_urlsafe(32),
        max_age=max_age,
        httponly=False,
        secure=COOKIE_SECURE,
        samesite="lax",
        path="/",
    )


def clear_auth_cookies(response) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/", secure=COOKIE_SECURE, httponly=True, samesite="lax")
    response.delete_cookie(CSRF_COOKIE, path="/", secure=COOKIE_SECURE, httponly=False, samesite="lax")


def update_user_profile(user_id: str, full_name: str) -> dict[str, Any] | None:
    with get_connection() as conn:
        row = conn.execute(
            """UPDATE app_users SET full_name = %s, updated_at = NOW()
               WHERE id = %s AND is_active = TRUE
               RETURNING id, full_name, email, role, is_active, created_at""",
            (full_name.strip(), user_id),
        ).fetchone()
    return public_user(row) if row else None
