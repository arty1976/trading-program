import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class LiveAutoManifestError(ValueError):
    """Raised when a release manifest exists but cannot be trusted."""


class LiveAutoReleaseManifest(BaseModel):
    release_id: str = Field(min_length=1, max_length=100)
    status: Literal["APPROVED", "REVOKED", "EXPIRED"]
    approved_by: str = Field(min_length=1, max_length=100)
    approved_at: datetime
    valid_until: datetime
    strategy_id: str = Field(min_length=1, max_length=100)
    allowed_symbols: list[str] | None = None
    max_order_value_krw: int = Field(ge=0)
    max_daily_order_count: int = Field(ge=1, le=100)
    max_daily_notional_krw: int = Field(ge=0)
    requires_reconciler_clean: bool = True
    requires_no_pending_approvals: bool = True
    notes: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_release_window(self) -> "LiveAutoReleaseManifest":
        if self.approved_at.tzinfo is None or self.valid_until.tzinfo is None:
            raise ValueError("release manifest datetimes must be timezone-aware")
        if self.valid_until <= self.approved_at:
            raise ValueError("valid_until must be later than approved_at")
        if self.allowed_symbols is not None:
            normalized = [symbol.strip() for symbol in self.allowed_symbols]
            if any(not symbol for symbol in normalized):
                raise ValueError("allowed_symbols cannot contain blank values")
            if len(set(normalized)) != len(normalized):
                raise ValueError("allowed_symbols cannot contain duplicates")
            self.allowed_symbols = normalized
        return self


async def load_live_auto_release_manifest(
    path: str | None = None,
) -> LiveAutoReleaseManifest | None:
    if path is None:
        from backend.config import get_settings

        path = get_settings().LIVE_AUTO_RELEASE_MANIFEST_PATH

    manifest_path = Path(path)
    if not manifest_path.is_file():
        return None

    try:
        raw_text = await asyncio.to_thread(manifest_path.read_text, encoding="utf-8")
        payload = json.loads(raw_text)
        return LiveAutoReleaseManifest.model_validate(payload)
    except Exception as exc:
        raise LiveAutoManifestError("release manifest is invalid") from exc
