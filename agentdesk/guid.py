"""Short GUID helpers.

A GUID is 8 characters of lowercase Crockford Base32: ``0123456789abcdefghjkmnpqrstvwxyz``.
There is no prefix. The same string is used in the roster, task cards, folder names,
and all audit records.
"""

from __future__ import annotations

import re
import secrets
from typing import Iterable

ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"
GUID_LENGTH = 8
# Crockford Base32 excludes i, l, o, u.
GUID_RE = re.compile(r"^[0-9a-hjkmnp-tv-z]{8}$")


def generate_guid(existing: Iterable[str] | None = None) -> str:
    """Return a random 8-character GUID, avoiding values in ``existing``."""

    used = set(existing or ())
    for _ in range(1000):
        value = "".join(secrets.choice(ALPHABET) for _ in range(GUID_LENGTH))
        if value not in used:
            return value
    raise RuntimeError("unable to generate a non-colliding GUID")


def is_valid_guid(value: object) -> bool:
    return isinstance(value, str) and bool(GUID_RE.fullmatch(value))