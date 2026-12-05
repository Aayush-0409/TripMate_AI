from auth import normalize_email, valid_email


def test_normalize_email_trims_and_lowercases():
    assert normalize_email("  User@Example.COM ") == "user@example.com"


def test_valid_email_accepts_basic_address():
    assert valid_email("traveler@example.com")


def test_valid_email_rejects_missing_domain_or_whitespace():
    assert not valid_email("traveler@")
    assert not valid_email("traveler example.com")


def test_password_hash_is_not_plain_text_and_verifies():
    from auth import password_hasher

    password = "a-long-unique-password-123"
    hashed = password_hasher.hash(password)
    assert hashed != password
    assert hashed.startswith("$argon2id$")
    assert password_hasher.verify(hashed, password)


def test_jwt_contains_user_identity(monkeypatch):
    from auth import create_access_token, decode_access_token

    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret-key-that-is-long-enough-for-jwt-123456")
    user = {"id": "2f1c1a28-6d21-4f83-bd13-4b7a32bbd4c2", "role": "user"}
    token = create_access_token(user)
    payload = decode_access_token(token)
    assert payload["sub"] == user["id"]
    assert payload["role"] == "user"
