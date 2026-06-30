"""Deterministic evidence identifiers for fixture/replay-safe contracts."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from typing import Any


def deterministic_evidence_id(
    prefix: str,
    as_of_date: date,
    payload: Any,
) -> str:
    """Return a stable dated ID without exposing the hashed evidence payload."""
    normalized_prefix = prefix.strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9]{1,11}", normalized_prefix):
        raise ValueError("Invalid deterministic evidence ID prefix")
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"{normalized_prefix}-{as_of_date:%Y%m%d}-{digest[:24]}"
