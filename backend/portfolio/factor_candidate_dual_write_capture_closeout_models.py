"""P9Y authorized dual-write capture closeout evidence models.

P9Y closes a completed P9V -> P9W -> P9X lineage. It records only its own
append-only closeout journal/manifest/export and never executes capture, apply,
verification export, ranking, order, OMS, KIS, broker, or network paths.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_dualwrite_capture_models import (
    LegacyCaptureSource,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    ShadowDailyComparisonStatus,
)


DUAL_WRITE_CAPTURE_CLOSEOUT_SCHEMA_VERSION = "p9y.v1"

DUAL_WRITE_CAPTURE_CLOSEOUT_FALSE_FLAG_KEYS = (
    "capture_p5c_dualwrite_called",
    "p8w_runner_called",
    "p8w_writer_called",
    "p9w_apply_called",
    "p9w_recovery_called",
    "p9x_export_runner_called",
    "p8u_state_changed",
    "new_db_row_written",
    "primary_shadow_row_written",
    "capture_row_written",
    "ranking_execution_started",
    "ranking_application_allowed",
    "ranking_replacement_allowed",
    "candidate_selection_replacement_allowed",
    "adopted_ranking_authoritative",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "target_order_path_allowed",
    "oms_submit_allowed",
    "broker_order_allowed",
    "kis_path_allowed",
    "rollback_executed",
    "rollback_execution_allowed",
    "virtual_execution_allowed",
    "order_submission_allowed",
    "hashkey_allowed",
    "signing_allowed",
    "cash_order_allowed",
    "submitted",
    "order_endpoint_called",
    "signing_endpoint_called",
    "cash_order_endpoint_called",
    "oms_submit_attempted",
    "live_approval_enabled",
    "live_auto_enabled",
    "kis_real_order_enabled",
    "paper_order_allowed",
    "oms_draft_allowed",
)


class DualWriteCaptureCloseoutStatus(StrEnum):
    CLOSED = "CLOSED"


class DualWriteCaptureCloseoutEventType(StrEnum):
    PREPARED = "PREPARED"
    CLOSED = "CLOSED"


class DualWriteCaptureCloseoutBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    p9x_verification_id: str = Field(pattern=r"^DCVG-[0-9a-f]{24}$")
    p9x_verification_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p9x_manifest_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p9w_apply_id: str = Field(pattern=r"^DCAP-[0-9a-f]{24}$")
    p9w_apply_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p9w_prepared_event_id: str = Field(pattern=r"^DCAJ-[0-9a-f]{24}$")
    p9w_applied_event_id: str = Field(pattern=r"^DCAJ-[0-9a-f]{24}$")
    p9v_authorization_id: str = Field(pattern=r"^DCAE-[0-9a-f]{24}$")
    p9v_authorization_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p9u_readiness_id: str = Field(pattern=r"^DCRE-[0-9a-f]{24}$")
    p9u_readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p8u_activation_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    observed_live_state: RankingRolloutActivationState
    observed_output_mode: RankingRolloutOutputMode
    observed_live_head: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    source_gate_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    capture_session_key: str = Field(min_length=1, max_length=120)
    as_of_date: date
    row_count: int = Field(ge=2)
    input_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    factor_policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    capture_policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    legacy_capture_source: LegacyCaptureSource
    p8w_capture_id: str = Field(pattern=r"^CDWC-[0-9a-f]{24}$")
    p8w_capture_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    legacy_record_id: str = Field(pattern=r"^CSRO-[0-9a-f]{24}$")
    legacy_record_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    legacy_ranking_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    adopted_record_id: str = Field(pattern=r"^CSRO-[0-9a-f]{24}$")
    adopted_record_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    adopted_ranking_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    comparison_report_id: str = Field(pattern=r"^CSDR-[0-9a-f]{24}$")
    comparison_report_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    comparison_status: ShadowDailyComparisonStatus
    lineage_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    authorization_reuse_check_scope: str = Field(min_length=1, max_length=160)
    authorization_reuse_checked: bool = True
    authorization_reuse_conflict_detected: bool = False
    authorization_reuse_limitations: list[str]
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("authorization_reuse_limitations")
    @classmethod
    def sorted_unique(cls, value: list[str]) -> list[str]:
        return sorted(set(item.strip() for item in value if item.strip()))

    @model_validator(mode="after")
    def validate_binding(self) -> "DualWriteCaptureCloseoutBinding":
        if not self.authorization_reuse_checked:
            raise ValueError("P9Y requires authorization reuse check")
        if self.authorization_reuse_conflict_detected:
            raise ValueError("P9Y authorization reuse conflict")
        fingerprint = dual_write_capture_closeout_binding_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("dual-write capture closeout binding fingerprint mismatch")
        return self


class DualWriteCaptureCloseoutJournalEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(pattern=r"^DCYJ-[0-9a-f]{24}$")
    schema_version: str = DUAL_WRITE_CAPTURE_CLOSEOUT_SCHEMA_VERSION
    event_type: DualWriteCaptureCloseoutEventType
    sequence_index: int = Field(ge=0)
    previous_event_id: str | None = Field(default=None, pattern=r"^DCYJ-[0-9a-f]{24}$")
    closeout_id: str = Field(pattern=r"^DCYC-[0-9a-f]{24}$")
    binding: DualWriteCaptureCloseoutBinding
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    recorded_at: datetime
    network_calls: int = Field(default=0, ge=0, le=0)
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
    def normalize_missing(cls, value: list[str]) -> list[str]:
        return sorted(set(value))

    @field_validator("recorded_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("recorded_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_event(self) -> "DualWriteCaptureCloseoutJournalEvent":
        if self.network_calls != 0:
            raise ValueError("network_calls must be zero")
        if (self.sequence_index == 0) != (self.previous_event_id is None):
            raise ValueError("previous_event_id required iff sequence_index > 0")
        if self.event_type is DualWriteCaptureCloseoutEventType.PREPARED:
            if self.sequence_index != 0 or self.previous_event_id is not None:
                raise ValueError("PREPARED must be first P9Y event")
        if self.event_type is DualWriteCaptureCloseoutEventType.CLOSED:
            if self.sequence_index < 1 or self.previous_event_id is None:
                raise ValueError("CLOSED requires previous PREPARED event")
            if self.missing_inputs:
                raise ValueError("CLOSED cannot carry missing inputs")
        fingerprint = dual_write_capture_closeout_event_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("dual-write capture closeout event fingerprint mismatch")
        if self.event_id != "DCYJ-" + fingerprint[:24]:
            raise ValueError("dual-write capture closeout event ID mismatch")
        if self.closeout_id != "DCYC-" + self.binding.output_fingerprint[:24]:
            raise ValueError("dual-write capture closeout ID mismatch")
        return self


class DualWriteCaptureCloseoutEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    closeout_id: str = Field(pattern=r"^DCYC-[0-9a-f]{24}$")
    schema_version: str = DUAL_WRITE_CAPTURE_CLOSEOUT_SCHEMA_VERSION
    status: DualWriteCaptureCloseoutStatus
    prepared_at: datetime
    closed_at: datetime
    prepared_event_id: str = Field(pattern=r"^DCYJ-[0-9a-f]{24}$")
    prepared_event_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    closed_event_id: str = Field(pattern=r"^DCYJ-[0-9a-f]{24}$")
    closed_event_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p9x_verification_id: str = Field(pattern=r"^DCVG-[0-9a-f]{24}$")
    p9x_verification_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p9x_manifest_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p9w_apply_id: str = Field(pattern=r"^DCAP-[0-9a-f]{24}$")
    p9w_apply_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p9v_authorization_id: str = Field(pattern=r"^DCAE-[0-9a-f]{24}$")
    p9v_authorization_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p9u_readiness_id: str = Field(pattern=r"^DCRE-[0-9a-f]{24}$")
    p9u_readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p8u_activation_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    p8u_live_state: RankingRolloutActivationState
    p8u_output_mode: RankingRolloutOutputMode
    p8u_live_head: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    p8v_lineage_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p8w_capture_id: str = Field(pattern=r"^CDWC-[0-9a-f]{24}$")
    p8w_capture_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p5c_capture_identity: str = Field(min_length=1, max_length=160)
    capture_artifact_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    legacy_record_id: str = Field(pattern=r"^CSRO-[0-9a-f]{24}$")
    adopted_record_id: str = Field(pattern=r"^CSRO-[0-9a-f]{24}$")
    comparison_report_id: str = Field(pattern=r"^CSDR-[0-9a-f]{24}$")
    comparison_status: ShadowDailyComparisonStatus
    row_count: int = Field(ge=2)
    input_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    as_of_date: date
    lineage_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    closeout_binding_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    closeout_manifest_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    authorization_valid_at_applied_at: bool = True
    p9x_verified_replayed: bool = True
    p9w_applied_replayed: bool = True
    p9v_authorization_replayed: bool = True
    p9u_readiness_replayed: bool = True
    p8u_live_state_replayed: bool = True
    p8v_artifacts_replayed: bool = True
    p8w_capture_manifest_replayed: bool = True
    p5c_capture_identity_replayed: bool = True
    authorization_reuse_checked: bool = True
    authorization_reuse_conflict_detected: bool = False
    authorization_reuse_check_scope: str = Field(min_length=1, max_length=160)
    authorization_reuse_limitations: list[str]
    invariant_codes: list[str] = Field(min_length=1)
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: int = Field(default=0, ge=0, le=0)
    capture_p5c_dualwrite_called: bool = False
    p8w_runner_called: bool = False
    p8w_writer_called: bool = False
    p9w_apply_called: bool = False
    p9w_recovery_called: bool = False
    p9x_export_runner_called: bool = False
    p8u_state_changed: bool = False
    new_db_row_written: bool = False
    primary_shadow_row_written: bool = False
    capture_row_written: bool = False
    ranking_execution_started: bool = False
    ranking_application_allowed: bool = False
    ranking_replacement_allowed: bool = False
    candidate_selection_replacement_allowed: bool = False
    adopted_ranking_authoritative: bool = False
    target_weight_replacement_allowed: bool = False
    order_intent_allowed: bool = False
    target_order_path_allowed: bool = False
    oms_submit_allowed: bool = False
    broker_order_allowed: bool = False
    kis_path_allowed: bool = False
    rollback_executed: bool = False
    rollback_execution_allowed: bool = False
    virtual_execution_allowed: bool = False
    order_submission_allowed: bool = False
    hashkey_allowed: bool = False
    signing_allowed: bool = False
    cash_order_allowed: bool = False
    submitted: bool = False
    order_endpoint_called: bool = False
    signing_endpoint_called: bool = False
    cash_order_endpoint_called: bool = False
    oms_submit_attempted: bool = False
    live_approval_enabled: bool = False
    live_auto_enabled: bool = False
    kis_real_order_enabled: bool = False
    paper_order_allowed: bool = False
    oms_draft_allowed: bool = False
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("reason_codes", "invariant_codes")
    @classmethod
    def normalize_codes(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("P9Y code lists must not be empty")
        return normalized

    @field_validator("missing_inputs", "authorization_reuse_limitations")
    @classmethod
    def normalize_lists(cls, value: list[str]) -> list[str]:
        return sorted(set(item.strip() for item in value if item.strip()))

    @field_validator("prepared_at", "closed_at", "generated_at")
    @classmethod
    def require_aware_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "DualWriteCaptureCloseoutEvidence":
        if self.network_calls != 0:
            raise ValueError("network_calls must be zero")
        for key in DUAL_WRITE_CAPTURE_CLOSEOUT_FALSE_FLAG_KEYS:
            if getattr(self, key) is not False:
                raise ValueError(f"P9Y safety flag must be false: {key}")
        if self.status is not DualWriteCaptureCloseoutStatus.CLOSED:
            raise ValueError("P9Y evidence must be terminal CLOSED")
        required_flags = (
            self.authorization_valid_at_applied_at,
            self.p9x_verified_replayed,
            self.p9w_applied_replayed,
            self.p9v_authorization_replayed,
            self.p9u_readiness_replayed,
            self.p8u_live_state_replayed,
            self.p8v_artifacts_replayed,
            self.p8w_capture_manifest_replayed,
            self.p5c_capture_identity_replayed,
            self.authorization_reuse_checked,
        )
        if not all(required_flags):
            raise ValueError("CLOSED requires every P9Y verification flag")
        if self.authorization_reuse_conflict_detected:
            raise ValueError("CLOSED cannot carry authorization reuse conflict")
        if self.missing_inputs:
            raise ValueError("CLOSED cannot carry missing inputs")
        fingerprint = dual_write_capture_closeout_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("dual-write capture closeout fingerprint mismatch")
        if self.closeout_id != "DCYC-" + self.closeout_binding_fingerprint[:24]:
            raise ValueError("dual-write capture closeout ID mismatch")
        return self


def dual_write_capture_closeout_binding_fingerprint(
    value: DualWriteCaptureCloseoutBinding | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", DUAL_WRITE_CAPTURE_CLOSEOUT_SCHEMA_VERSION)
    payload.pop("output_fingerprint", None)
    payload = {key: item for key, item in payload.items() if item is not None}
    return paper_fingerprint(_jsonable(payload))


def dual_write_capture_closeout_event_fingerprint(
    value: DualWriteCaptureCloseoutJournalEvent | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", DUAL_WRITE_CAPTURE_CLOSEOUT_SCHEMA_VERSION)
    payload["network_calls"] = 0
    for key in ("event_id", "recorded_at", "output_fingerprint"):
        payload.pop(key, None)
    payload = {key: item for key, item in payload.items() if item is not None}
    return paper_fingerprint(_jsonable(payload))


def dual_write_capture_closeout_fingerprint(
    value: DualWriteCaptureCloseoutEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", DUAL_WRITE_CAPTURE_CLOSEOUT_SCHEMA_VERSION)
    payload["network_calls"] = 0
    for key in DUAL_WRITE_CAPTURE_CLOSEOUT_FALSE_FLAG_KEYS:
        payload[key] = False
    for key in ("reason_codes", "invariant_codes"):
        if key in payload:
            payload[key] = sorted(
                {str(item).strip().upper() for item in payload[key] if str(item).strip()}
            )
    for key in ("missing_inputs", "authorization_reuse_limitations"):
        if key in payload:
            payload[key] = sorted(set(payload[key]))
    for key in (
        "closeout_id",
        "prepared_at",
        "closed_at",
        "generated_at",
        "output_fingerprint",
    ):
        payload.pop(key, None)
    payload = {
        key: item
        for key, item in payload.items()
        if item is not None and item is not False
    }
    return paper_fingerprint(_jsonable(payload))


def dual_write_capture_closeout_manifest_fingerprint(value: Any) -> str:
    return paper_fingerprint(_jsonable(value))


def false_flag_payload() -> dict[str, object]:
    return {
        "network_calls": 0,
        **{key: False for key in DUAL_WRITE_CAPTURE_CLOSEOUT_FALSE_FLAG_KEYS},
    }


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
