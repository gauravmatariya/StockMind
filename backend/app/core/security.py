"""Cryptographic token protection, hashing, and spreadsheet formula neutralization."""

from __future__ import annotations

import hashlib
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _get_fernet() -> Fernet:
    key = get_settings().get_fernet_key()
    return Fernet(key.encode("utf-8"))


def encrypt_secret(plaintext: str) -> str:
    """Encrypt an integration token at rest using Fernet."""
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    """Decrypt an integration token encrypted with Fernet."""
    try:
        return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Unable to decrypt stored integration token.") from exc


def hash_token(raw_token: str) -> str:
    """Compute SHA-256 hex digest for invite tokens or OAuth state values."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def neutralize_formula_cell(value: Any) -> Any:
    """Prefix dangerous spreadsheet formula prefixes on strings with `'`.

    Preserves numeric values (int/float/Decimal) untouched so quantities and
    prices remain strictly numeric in XLSX/CSV exports.
    """
    if value is None or not isinstance(value, str):
        return value
    if value and value[0] in _FORMULA_PREFIXES:
        return "'" + value
    return value
