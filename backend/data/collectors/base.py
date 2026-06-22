"""P5A collector contract independent from production API endpoints."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.data.collector_manifest import CollectorRunManifest, assert_secret_free


SUPPORTED_SCHEMA_VERSION = "p5a.v1"


class CollectorName(StrEnum):
    KRX_LISTED = "krx-listed"
    KRX_DAILY = "krx-daily"
    DART_DISCLOSURES = "dart-disclosures"
    DART_FINANCIALS = "dart-financials"


class CollectorMode(StrEnum):
    FIXTURE = "FIXTURE"
    MOCK = "MOCK"
    REAL_SMOKE = "REAL_SMOKE"


class CollectorStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class CollectorError(RuntimeError):
    """Base error for collector contract failures."""


class CollectorSchemaError(CollectorError):
    pass


class CollectorRateLimitError(CollectorError):
    pass


class CollectorAuthError(CollectorError):
    pass


class CollectorNetworkError(CollectorError):
    pass


class CollectorStaleDataError(CollectorError):
    pass


class RateLimitState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int | None = Field(default=None, ge=0)
    remaining: int | None = Field(default=None, ge=0)
    reset_at: datetime | None = None


class RawCollectorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    collector_name: CollectorName
    mode: CollectorMode
    source: str
    collected_at: datetime
    payload: dict[str, Any]
    source_version: str | None = None

    @field_validator("collected_at")
    @classmethod
    def validate_aware_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("collected_at must be timezone-aware")
        return value

    def model_post_init(self, __context: Any) -> None:
        assert_secret_free(self.payload)


class NormalizedCollectorResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    collector_name: CollectorName
    mode: CollectorMode
    status: CollectorStatus
    source: str
    collected_at: datetime
    records: list[dict[str, Any]]
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    schema_version: str = SUPPORTED_SCHEMA_VERSION
    input_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    rate_limit_state: RateLimitState = Field(default_factory=RateLimitState)
    manifest: CollectorRunManifest
    is_stale: bool = False
    network_calls: int = Field(default=0, ge=0)

    @field_validator("collected_at")
    @classmethod
    def validate_aware_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("collected_at must be timezone-aware")
        return value

    def model_post_init(self, __context: Any) -> None:
        assert_secret_free(self.model_dump(mode="json"))


class BaseCollector(ABC):
    """Abstract contract implemented by fixture/mock and future real adapters."""

    collector_name: CollectorName

    def __init__(
        self,
        *,
        mode: CollectorMode = CollectorMode.FIXTURE,
        fixture_path: str | Path | None = None,
        real_smoke_confirmed: bool = False,
        settings: Any | None = None,
    ) -> None:
        self.mode = CollectorMode(mode)
        self.fixture_path = Path(fixture_path) if fixture_path is not None else None
        self.real_smoke_confirmed = bool(real_smoke_confirmed)
        self.settings = settings
        self.network_calls = 0

    @abstractmethod
    async def collect(
        self,
        *,
        target_date=None,
        symbol: str | None = None,
    ) -> NormalizedCollectorResult:
        raise NotImplementedError

    def require_real_smoke_confirmation(self) -> None:
        if self.mode is not CollectorMode.REAL_SMOKE:
            return
        if not self.real_smoke_confirmed:
            raise CollectorAuthError(
                "Real data smoke requires --confirm-real-data-smoke"
            )
