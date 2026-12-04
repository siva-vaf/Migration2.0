from __future__ import annotations

import uuid

import pytest
from cryptography.fernet import Fernet

from app.workbench.security import KeyVault, TokenService, hash_password, mask_key, verify_password


def test_password_hashing() -> None:
    hashed = hash_password("s3cret-pass")
    assert hashed != "s3cret-pass" and verify_password("s3cret-pass", hashed)
    assert not verify_password("wrong", hashed)
    assert not verify_password("anything", None)
    assert not verify_password("anything", "not-a-bcrypt-hash")


def test_tokens_round_trip_and_reject_tampering() -> None:
    tokens = TokenService("k" * 40, 5)
    user_id = uuid.uuid4()
    token, _ = tokens.issue(user_id)
    assert tokens.verify(token) == user_id
    assert tokens.verify(token + "x") is None
    assert TokenService("other" * 10, 5).verify(token) is None
    assert TokenService("k" * 40, -1).verify(TokenService("k" * 40, -1).issue(user_id)[0]) is None  # expired
    with pytest.raises(ValueError):
        TokenService("short", 5)


def test_key_vault() -> None:
    vault = KeyVault(Fernet.generate_key().decode())
    blob = vault.encrypt("AIzaSy-secret-value-1234")
    assert b"AIzaSy" not in blob and vault.decrypt(blob) == "AIzaSy-secret-value-1234"
    with pytest.raises(ValueError):
        KeyVault(Fernet.generate_key().decode()).decrypt(blob)
    with pytest.raises(ValueError):
        KeyVault("")
    assert mask_key("AIzaSy-secret-value-1234") == "1234" and mask_key("short") == ""
