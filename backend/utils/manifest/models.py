"""P5J End-to-End Dry Run Manifest models.

Secret-safe manifest containing:
1. Step-by-step lineage fingerprints with hash chain validation
2. network_calls=0 verification for every step
3. Fail-closed policy enforcement checks
4. Secret-safe manifest (no API keys, no order quantity/price in clear text)
5. oms_submit_attempted=false confirmation
6. LIVE_AUTO_ENABLED=false and KIS_REAL_ORDER_ENABLED=false config verification
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

KST = ZoneInfo("Asia/Seoul")
DRY_RUN_MANIFEST_SCHEMA_VERSION = "p5j.v1"

_SENSITIVE_KEY_RE = re.compile(
    r"(?:api[_-]?key|token|secret|password|account(?:[_-]?(?:no|number))?|"
    r"app[_-]?key|app[_-]?secret|kis[_-]?app[_-]?key|kis[_-]?app[_-]?secret|"
    r"access[_-]?token|refresh[_-]?token|bearer)",
    re.IGNORECASE,
)

_EXECUTABLE_KEY_RE = re.compile(
    r"(?:^quantity$|^qty$|^price$|order[_-]?(?:qty|quantity|price|value|id)|"
    r"limit[_-]?price|market[_-]?order|broker[_-]?order[_-]?id|"
    r"client[_-]?order[_-]?id|hashkey|tr[_-]?id)",
    re.IGNORECASE,
)


class DryRunStepStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    NO_TRADE = "NO_TRADE"
    SKIPPED = "SKIPPED"


class DryRunOverallStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    ABORTED = "ABORTED"


class ConfigVerification(BaseModel):
    """Verification that config flags are safe for dry-run."""

    model_config = ConfigDict(extra="forbid")

    trading_mode: str
    kis_env: str
    live_auto_enabled: bool
    kis_real_order_enabled: bool
    live_auto_require_release_manifest: bool

    @model_validator(mode="after")
    def verify_safe_config(self) -> ConfigVerification:
        if self.trading_mode != "dry_run":
            raise ValueError(
                f"TRADING_MODE must be 'dry_run' for P5J dry-run orchestration, "
                f"got '{self.trading_mode}'"
            )
        if self.kis_env != "":
            raise ValueError(
                f"KIS_ENV must be empty string for dry_run mode, got '{self.kis_env}'"
            )
        if self.live_auto_enabled:
            raise ValueError("LIVE_AUTO_ENABLED must be false")
        if self.kis_real_order_enabled:
            raise ValueError("KIS_REAL_ORDER_ENABLED must be false")
        return self


class DryRunStepResult(BaseModel):
    """Result of a single step in the P5J dry-run chain."""

    model_config = ConfigDict(extra="forbid")

    step_id: str = Field(min_length=1, max_length=20)
    step_name: str = Field(min_length=1, max_length=100)
    status: DryRunStepStatus
    input_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    output_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    lineage_chain_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    network_calls: int = Field(default=0, ge=0)
    fail_closed_checks: list[str] = Field(default_factory=list)
    is_abort_point: bool = False
    abort_reason: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def verify_network_calls_zero(self) -> DryRunStepResult:
        if self.network_calls != 0:
            raise ValueError(
                f"network_calls must be 0 for step {self.step_id}, "
                f"got {self.network_calls}"
            )
        return self

    @model_validator(mode="after")
    def verify_abort_consistency(self) -> DryRunStepResult:
        if self.is_abort_point and self.status not in (
            DryRunStepStatus.FAIL,
            DryRunStepStatus.NO_TRADE,
        ):
            raise ValueError(
                f"is_abort_point is true but status is {self.status}, "
                f"must be FAIL or NO_TRADE"
            )
        if self.is_abort_point and not self.abort_reason:
            raise ValueError("is_abort_point is true but abort_reason is empty")
        return self


class DryRunManifest(BaseModel):
    """End-to-end P5J dry-run manifest.

    Secret-safe: no API keys, no order quantity/price in clear text.
    oms_submit_attempted is always false.
    total_network_calls is always 0.
    """

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1, max_length=120)
    schema_version: str = DRY_RUN_MANIFEST_SCHEMA_VERSION
    trade_date: str
    trading_mode: str
    created_at: datetime
    completed_at: datetime | None = None
    status: DryRunOverallStatus
    config_verification: ConfigVerification
    steps: list[DryRunStepResult] = Field(default_factory=list)
    total_network_calls: int = Field(default=0, ge=0)
    oms_submit_attempted: bool = False
    secret_safe: bool = True
    abort_point: str | None = None
    abort_reason: str | None = None
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("created_at", "completed_at")
    @classmethod
    def validate_timestamp(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Manifest timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def verify_manifest(self) -> DryRunManifest:
        if self.oms_submit_attempted:
            raise ValueError("oms_submit_attempted must be false")
        if self.total_network_calls != 0:
            raise ValueError(
                f"total_network_calls must be 0, got {self.total_network_calls}"
            )
        if not self.secret_safe:
            raise ValueError("secret_safe must be true")
        for step in self.steps:
            if step.network_calls != 0:
                raise ValueError(
                    f"Step {step.step_id} has non-zero network_calls: "
                    f"{step.network_calls}"
                )
        if self.trading_mode != "dry_run":
            raise ValueError("trading_mode must be dry_run")
        if self.status == DryRunOverallStatus.ABORTED:
            if not self.abort_point:
                raise ValueError("ABORTED status requires abort_point")
            if not self.abort_reason:
                raise ValueError("ABORTED status requires abort_reason")
        return self

    def model_post_init(self, __context: Any) -> None:
        _assert_manifest_secret_safe(self.model_dump(mode="json"))


def assert_manifest_secret_safe(value: Any) -> None:
    """Public API for secret-safe check."""
    _assert_manifest_secret_safe(value)


def _assert_manifest_secret_safe(value: Any, *, path: str = "root") -> None:
    """Recursively reject secrets and executable order fields."""
    _check_no_sensitive_keys(value, path=path)
    _check_no_executable_keys(value, path=path)


def _check_no_sensitive_keys(value: Any, *, path: str) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if _SENSITIVE_KEY_RE.search(key_text):
                if key_text == "secret_safe":
                    continue
                raise ValueError(f"Sensitive field is forbidden at {path}.{key_text}")
            _check_no_sensitive_keys(item, path=f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _check_no_sensitive_keys(item, path=f"{path}[{index}]")


def _check_no_executable_keys(value: Any, *, path: str) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if _EXECUTABLE_KEY_RE.search(key_text):
                raise ValueError(
                    f"Executable order field is forbidden at {path}.{key_text}"
                )
            _check_no_executable_keys(item, path=f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _check_no_executable_keys(item, path=f"{path}[{index}]")


def compute_fingerprint(payload: Any) -> str:
    """Compute SHA-256 fingerprint of a payload."""
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_lineage_chain_hash(
    previous_output_fingerprint: str | None,
    current_input_fingerprint: str | None,
) -> str:
    """Compute hash chain linking previous step output to current step input."""
    payload = {
        "previous_output_fingerprint": previous_output_fingerprint or "",
        "current_input_fingerprint": current_input_fingerprint or "",
    }
    return compute_fingerprint(payload)
