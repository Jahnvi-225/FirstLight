"""At-rest encryption for project integration credentials (Fernet)."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from src.config.settings import get_settings


class CryptoNotConfiguredError(RuntimeError):
    pass


@lru_cache
def _fernet() -> Fernet:
    key = get_settings().encryption_key
    if not key:
        raise CryptoNotConfiguredError(
            "ENCRYPTION_KEY is not set - cannot store integration credentials"
        )
    return Fernet(key.encode())


def encrypt_json(payload: dict[str, Any]) -> str:
    """Encrypt a JSON-serializable dict to a base64 Fernet token."""
    return _fernet().encrypt(json.dumps(payload).encode()).decode()


def decrypt_json(token: str) -> dict[str, Any]:
    """Decrypt a Fernet token back to a dict. Raises InvalidToken on tamper."""
    raw = _fernet().decrypt(token.encode())
    return json.loads(raw)
