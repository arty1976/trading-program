"""Secret-safe append-only JSON evidence for P5A collector runs."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


_SENSITIVE_KEY = re.compile(
    r"(?:api[_-]?key|token|secret|password|account(?:[_-]?(?:no|number))?)",
    re.IGNORECASE,
)


class CollectorManifestSecurityError(ValueError):
    """Raised when manifest or fixture content contains credential-like fields."""


class CollectorRunManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1, max_length=100)
    collector_name: str = Field(min_length=1, max_length=50)
    mode: str = Field(min_length=1, max_length=20)
    started_at: datetime
    completed_at: datetime
    status: str = Field(min_length=1, max_length=20)
    record_count: int = Field(ge=0)
    warning_count: int = Field(ge=0)
    error_count: int = Field(ge=0)
    input_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    fixture_path: str | None = None
    real_smoke_confirmed: bool = False
    source_version: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=500)
    network_calls: int = Field(default=0, ge=0)

    @field_validator("started_at", "completed_at")
    @classmethod
    def validate_aware_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Collector manifest timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_manifest(self) -> "CollectorRunManifest":
        if self.completed_at < self.started_at:
            raise ValueError("completed_at cannot precede started_at")
        assert_secret_free(self.model_dump(mode="json"))
        return self


def write_collector_manifest(
    manifest: CollectorRunManifest,
    *,
    artifact_root: str | Path = "artifacts/collector_runs",
) -> Path:
    """Write a new manifest atomically and never overwrite existing evidence."""
    root = Path(artifact_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / f"{manifest.run_id}.json"
    if destination.exists():
        raise FileExistsError("Collector manifest already exists")
    payload = manifest.model_dump(mode="json")
    assert_secret_free(payload)
    temporary = root / f".{manifest.run_id}.{uuid4().hex}.tmp"
    try:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def assert_secret_free(value: Any, *, path: str = "root") -> None:
    """Reject credential-like keys recursively before persistence or replay."""
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if _SENSITIVE_KEY.search(key_text):
                raise CollectorManifestSecurityError(
                    f"Sensitive field is forbidden at {path}.{key_text}"
                )
            assert_secret_free(item, path=f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            assert_secret_free(item, path=f"{path}[{index}]")
