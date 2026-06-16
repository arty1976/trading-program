import hashlib
import json
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class ManifestStatus(StrEnum):
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


class CollectionManifestRecord(BaseModel):
    source: str
    target_date: date
    snapshot_id: str
    requested_universe_hash: str
    requested_symbol_count: int = Field(ge=0)
    covered_symbol_count: int = Field(ge=0)
    http_success: bool
    complete_pages_fetched: bool
    pagination_cursor: str | None = None
    collector_name: str
    collector_version: str
    started_at: datetime
    completed_at: datetime | None = None
    status: ManifestStatus
    error_code: str | None = None

    @model_validator(mode="after")
    def validate_manifest_consistency(self) -> "CollectionManifestRecord":
        if self.covered_symbol_count > self.requested_symbol_count:
            raise ValueError("covered_symbol_count cannot exceed requested_symbol_count")
        if self.completed_at is not None and self.completed_at < self.started_at:
            raise ValueError("completed_at must be greater than or equal to started_at")
        if self.status == ManifestStatus.SUCCESS and self.error_code is not None:
            raise ValueError("successful manifest cannot have an error_code")
        if self.status == ManifestStatus.FAILED and not self.error_code:
            raise ValueError("failed manifest must include an error_code")
        return self

    @property
    def zero_rows_are_proven_complete(self) -> bool:
        return (
            self.http_success
            and self.complete_pages_fetched
            and self.requested_symbol_count == self.covered_symbol_count
        )

    def to_repository_details(self) -> dict[str, Any]:
        return {
            "requested_universe_hash": self.requested_universe_hash,
            "requested_symbol_count": self.requested_symbol_count,
            "covered_symbol_count": self.covered_symbol_count,
            "http_success": self.http_success,
            "complete_pages_fetched": self.complete_pages_fetched,
            "pagination_cursor": self.pagination_cursor,
            "collector_name": self.collector_name,
            "collector_version": self.collector_version,
            "error_code": self.error_code,
        }


def requested_universe_hash(symbols: list[str] | tuple[str, ...]) -> str:
    canonical = json.dumps(sorted(symbols), ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
