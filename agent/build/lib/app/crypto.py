"""Field-level encryption for phone numbers and addresses (F24).

When no key is configured, values are stored with a `plain:` prefix so local
development works. Production requires `DATA_ENCRYPTION_KEY`.
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from .config import settings


def _fernet() -> Fernet | None:
    raw = settings.data_encryption_key.strip()
    if not raw:
        return None
    try:
        return Fernet(raw.encode())
    except (ValueError, TypeError):
        # Accept any secret: derive a valid Fernet key from it.
        digest = hashlib.sha256(raw.encode()).digest()
        return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(value: str | None) -> str | None:
    if value is None:
        return None
    fernet = _fernet()
    if fernet is None:
        return f"plain:{value}"
    return "enc:" + fernet.encrypt(value.encode()).decode()


def decrypt(value: str | None) -> str | None:
    if value is None:
        return None
    if value.startswith("plain:"):
        return value[len("plain:") :]
    if value.startswith("enc:"):
        fernet = _fernet()
        if fernet is None:
            return None
        try:
            return fernet.decrypt(value[len("enc:") :].encode()).decode()
        except InvalidToken:
            return None
    return value
