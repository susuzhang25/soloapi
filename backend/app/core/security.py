"""Password hashing helpers.

Currently uses a plain SHA-256 because that's what the legacy ``users.password_hash``
column already contains. If you ever rotate the algorithm, do so by:

1. Pick a new function (bcrypt/argon2) and a new label (e.g. ``bcrypt$``).
2. Update :func:`hash_password` to emit labelled hashes for new accounts.
3. Make :func:`verify_password` understand both the legacy SHA-256 form and
   the new labelled form so existing accounts keep working.

Keeping the abstraction in one place means callers never call ``hashlib``
directly and we have one obvious place to upgrade.
"""
from __future__ import annotations

import hashlib


def hash_password(password: str) -> str:
    """Return the canonical password hash for storage in ``users.password_hash``."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def verify_password(plain: str, stored_hash: str) -> bool:
    """Return True if ``plain`` matches ``stored_hash``."""
    if not stored_hash:
        return False
    return hash_password(plain) == stored_hash
