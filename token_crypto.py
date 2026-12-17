"""Authenticated encryption for server-side OIDC access tokens with key rotation."""

import base64, json, os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PREFIX = "aesgcm:v1"


def keys(env=None):
    env = env or os.environ
    try:
        raw = json.loads(env.get("TOKEN_ENCRYPTION_KEYS", "{}"))
        if not isinstance(raw, dict) or not raw:
            raise ValueError()
        result = {}
        for name, value in raw.items():
            if not isinstance(name, str) or not name or not isinstance(value, str):
                raise ValueError()
            decoded = base64.b64decode(value, validate=True)
            if len(decoded) != 32:
                raise ValueError()
            result[name] = decoded
        active = env.get("TOKEN_ENCRYPTION_ACTIVE", "")
        if active not in result:
            raise ValueError()
        return active, result
    except (ValueError, TypeError, AttributeError):
        raise ValueError("TOKEN_ENCRYPTION_KEYS requires named base64-encoded 32-byte keys and an active key ID") from None


def encrypt(value):
    active, keyring = keys()
    nonce = os.urandom(12)
    encrypted = AESGCM(keyring[active]).encrypt(nonce, value.encode(), active.encode())
    return ":".join((PREFIX, active, base64.b64encode(nonce).decode(), base64.b64encode(encrypted).decode()))


def decrypt(value):
    if not value.startswith(PREFIX + ":"):
        # Legacy tokens remain readable during the first authenticated request only.
        return value
    try:
        _, _, name, nonce, encrypted = value.split(":")
        _, keyring = keys()
        return AESGCM(keyring[name]).decrypt(base64.b64decode(nonce, validate=True), base64.b64decode(encrypted, validate=True), name.encode()).decode()
    except Exception:
        raise ValueError("Stored identity token cannot be decrypted") from None
