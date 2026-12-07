"""Unit tests: password hashing (app/security.py) and auth tokens (app/auth.py)."""
import time

import pytest

from app import auth
from app.security import hash_password, verify_password


def test_hash_is_salted_and_not_plaintext():
    """UT-01 | Password hash is salted and never stores the plain password | Two hashes of the same password differ; neither contains it"""
    a, b = hash_password("Secret#1"), hash_password("Secret#1")
    assert a != b and "Secret#1" not in a
    assert a.startswith("pbkdf2_sha256$") and len(a.split("$")) == 4


def test_verify_correct_password():
    """UT-02 | Correct password verifies against its hash | True"""
    assert verify_password("Secret#1", hash_password("Secret#1")) is True


def test_verify_wrong_password():
    """UT-03 | Wrong password is rejected | False"""
    assert verify_password("secret#1", hash_password("Secret#1")) is False


@pytest.mark.parametrize("stored", ["", "garbage", "md5$1$salt$abc", "pbkdf2_sha256$1$salt"])
def test_verify_malformed_hash(stored):
    """UT-04 | Malformed or foreign hash formats never verify | False (no exception)"""
    assert verify_password("x", stored) is False


def test_token_roundtrip():
    """UT-05 | Signed token decodes to the same user and role | sub=7, role=admin, exp in the future"""
    tok, exp = auth.make_token(7, "admin")
    data = auth.read_token(tok)
    assert data["sub"] == 7 and data["role"] == "admin" and data["exp"] == exp > time.time()


def test_token_tampered_payload_rejected():
    """UT-06 | Token with an edited payload (role escalation) is rejected | None"""
    tok, _ = auth.make_token(7, "analyst")
    body, sig = tok.split(".")
    forged = auth._b64(auth._unb64(body).replace(b"analyst", b"admin"))
    assert auth.read_token(f"{forged}.{sig}") is None


def test_token_expired_rejected(monkeypatch):
    """UT-07 | Expired token is rejected | None"""
    tok, exp = auth.make_token(1, "admin")
    monkeypatch.setattr(auth.time, "time", lambda: exp + 1)
    assert auth.read_token(tok) is None


@pytest.mark.parametrize("tok", ["", "abc", "a.b.c", "!!!.???"])
def test_token_garbage_rejected(tok):
    """UT-08 | Garbage tokens are rejected safely | None (no exception)"""
    assert auth.read_token(tok) is None


def test_token_ttl_from_settings(monkeypatch):
    """UT-09 | Token lifetime follows TOKEN_TTL_HOURS | exp = now + 12 h"""
    monkeypatch.setattr(auth.time, "time", lambda: 1_000_000)
    _, exp = auth.make_token(1, "admin")
    assert exp == 1_000_000 + 12 * 3600
