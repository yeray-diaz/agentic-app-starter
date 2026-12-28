#!/usr/bin/env python3
"""Generate a VAPID key pair for Web Push reminders.

Run from backend/:  .venv/bin/python scripts/generate-vapid-keys.py
Then add the output to the server .env (chmod 600) and restart the backend.
The private key is a secret: never commit it, paste it in chat or store it in git.
"""

from __future__ import annotations

import base64
import os


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def main() -> None:
    try:
        from py_vapid import Vapid
    except ImportError:
        raise SystemExit("py_vapid is missing — install backend requirements first (pip install -r requirements.txt)")
    v = Vapid()
    v.generate_keys()
    priv = v.private_key.private_numbers().private_value.to_bytes(32, "big")
    nums = v.public_key.public_numbers()
    pub = b"\x04" + nums.x.to_bytes(32, "big") + nums.y.to_bytes(32, "big")
    subject = os.environ.get("STARTER_VAPID_SUBJECT", "mailto:you@example.com")
    print("# Add these to the server .env (chmod 600). Keep the private key secret.")
    print("STARTER_VAPID_PUBLIC_KEY=" + b64(pub))
    print("STARTER_VAPID_PRIVATE_KEY=" + b64(priv))
    print("STARTER_VAPID_SUBJECT=" + subject)


if __name__ == "__main__":
    main()
