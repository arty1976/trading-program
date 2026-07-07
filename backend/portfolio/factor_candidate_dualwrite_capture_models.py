"""P8W P5C dual-write capture-bridge evidence models.

P8W is the bridge between the production P5C candidate ranking and the P8V
shadow dual-write store. For one cross-section date it captures the legacy
candidate ranking output (either the actual P5C engine output supplied by the
caller, or the P5C-compatible composite proxy from the P8M hook), computes the
adopted-policy shadow ranking in parallel, and hands both to the P8V store —
but only while the P8U activation journal is ``SHADOW_ACTIVE``.

The bridge is strictly read-only towards P5C: the actual candidate selection
result stays the legacy output (``legacy_selection_unchanged`` is pinned true),
the adopted ranking is never authoritative, and no target-weight / order / OMS
/ KIS path is ever touched (all pinned false, ``network_calls`` = 0).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    ShadowDailyComparisonStatus,
)


CANDIDATE_DUALWRITE_CAPTURE_SCHEMA_VERSION = "p8w.v1"


class LegacyCaptureSource(StrEnum):
    """Where the legacy ranking came from."""

    P5C_ENGINE_OUTPUT = "P5C_ENGINE_OUTPUT"
    P5C_COMPOSITE_PROXY = "P5C_COMPOSITE_PROXY"


class CandidateDualwriteCaptureEvidence(BaseModel):
    """One day's capture of the legacy + adopted dual-write into the P8V store."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    capture_id: str = Field(pattern=r"^CDWC-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_DUALWRITE_CAPTURE_SCHEMA_VERSION
    as_of_date: date
    activation_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    adoption_id: str = Field(pattern=r"^FSA-[0-9a-f]{24}$")
    policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    legacy_capture_source: LegacyCaptureSource
    row_count: int = Field(ge=2)
    input_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    legacy_record_id: str = Field(pattern=r"^CSRO-[0-9a-f]{24}$")
    adopted_record_id: str = Field(pattern=r"^CSRO-[0-9a-f]{24}$")
    legacy_ranking_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    adopted_ranking_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    comparison_report_id: str | None = Field(
        default=None, pattern=r"^CSDR-[0-9a-f]{24}$"
    )
    comparison_status: ShadowDailyComparisonStatus | None = None
    legacy_selection_unchanged: Literal[True] = True
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: Literal[0] = 0
    virtual_execution_allowed: Literal[False] = False
    order_submission_allowed: Literal[False] = False
    hashkey_allowed: Literal[False] = False
    signing_allowed: Literal[False] = False
    cash_order_allowed: Literal[False] = False
    oms_submit_allowed: Literal[False] = False
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    kis_path_allowed: Literal[False] = False
    ranking_application_allowed: Literal[False] = False
    ranking_replacement_allowed: Literal[False] = False
    candidate_selection_replacement_allowed: Literal[False] = False
    adopted_ranking_authoritative: Literal[False] = False
    target_weight_replacement_allowed: Literal[False] = False
    order_intent_allowed: Literal[False] = False
    paper_order_allowed: Literal[False] = False
    oms_draft_allowed: Literal[False] = False
    rollback_execution_allowed: Literal[False] = False
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("reason_codes must not be empty")
        return normalized

    @field_validator("missing_inputs")
    @classmethod
    def sorted_unique(cls, value: list[str]) -> list[str]:
        return sorted(set(value))

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "CandidateDualwriteCaptureEvidence":
        if self.legacy_record_id == self.adopted_record_id:
            raise ValueError("legacy and adopted records must differ")
        if (self.comparison_report_id is None) != (self.comparison_status is None):
            raise ValueError("comparison report id and status must be set together")
        fingerprint = candidate_dualwrite_capture_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("dualwrite capture fingerprint mismatch")
        if self.capture_id != "CDWC-" + fingerprint[:24]:
            raise ValueError("dualwrite capture ID mismatch")
        return self


def candidate_dualwrite_capture_fingerprint(
    value: CandidateDualwriteCaptureEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", CANDIDATE_DUALWRITE_CAPTURE_SCHEMA_VERSION)
    for key in ("capture_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def dualwrite_capture_input_fingerprint(rows: list[Any]) -> str:
    """Fingerprint of the raw factor cross-section, order-independent."""
    payload = sorted(
        (_jsonable(row) for row in rows),
        key=lambda item: item["symbol"],
    )
    return paper_fingerprint(payload)


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _jsonable(value.model_dump(mode="python"))
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, StrEnum):
        return value.value
    return value
