"""Symmetric token encryption helper (Fernet) for third-party OAuth tokens at rest.

Key resolution:
  1. ``STARTER_TOKEN_KEY`` — a Fernet key (44-char urlsafe base64). Generate one with
     `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
     or `./scripts/generate-secrets.sh`.
  2. Otherwise a key is derived (HKDF-style SHA-256) from an existing server secret so a
     single-provider deployment works without extra configuration. Set an explicit key in
     production so rotating an OAuth client secret does not invalidate stored tokens.

Never log plaintext tokens or the key.
"""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken

_DERIVE_PREFIX = "agentic-app-starter:token-encryption:"


class TokenCryptoError(Exception):
    """Raised when a stored token cannot be decrypted (wrong key / tampered value)."""


class TokenCryptoUnavailable(Exception):
    """Raised when no encryption key or fallback secret is configured."""


def _fernet() -> Fernet:
    key = os.environ.get("STARTER_TOKEN_KEY", "").strip()
    if key:
        try:
            return Fernet(key.encode("ascii"))
        except (ValueError, TypeError) as exc:
            raise TokenCryptoUnavailable("STARTER_TOKEN_KEY is not a valid Fernet key.") from exc
    secret = (
        os.environ.get("STARTER_GOOGLE_CLIENT_SECRET", "").strip()
        or os.environ.get("STARTER_AGENT_TOOL_SECRET", "").strip()
    )
    if not secret:
        raise TokenCryptoUnavailable("Token encryption is not configured on this server (set STARTER_TOKEN_KEY).")
    derived = base64.urlsafe_b64encode(hashlib.sha256((_DERIVE_PREFIX + secret).encode("utf-8")).digest())
    return Fernet(derived)


def configured() -> bool:
    try:
        _fernet()
        return True
    except TokenCryptoUnavailable:
        return False


def encrypt_token(value: str) -> str:
    """Encrypt a secret string; returns an ASCII Fernet token."""
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_token(value: str) -> str:
    """Decrypt a value produced by `encrypt_token`. Raises TokenCryptoError on failure."""
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise TokenCryptoError("Stored token could not be decrypted — reconnect the integration.") from exc
    except ValueError as exc:
        raise TokenCryptoError("Stored token is malformed — reconnect the integration.") from exc
