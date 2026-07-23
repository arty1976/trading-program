"""P9W authorized dual-write capture apply evidence models.

P9W consumes a current P9V ``DUAL_WRITE_CAPTURE_AUTHORIZED`` and executes one
local shadow capture through the existing P8W/P8V boundary. It does not replace
ranking, mutate candidate selection, apply target weights, or open order paths.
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


DUAL_WRITE_CAPTURE_APPLY_SCHEMA_VERSION = "p9w.v1"

DUAL_WRITE_CAPTURE_APPLY_FALSE_FLAG_KEYS = (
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
    "live_auto_enabled",
    "kis_real_order_enabled",
    "paper_order_allowed",
    "oms_draft_allowed",
)


class DualWriteCaptureApplyStatus(StrEnum):
    DUAL_WRITE_CAPTURE_APPLIED = "DUAL_WRITE_CAPTURE_APPLIED"
    DUAL_WRITE_CAPTURE_APPLY_BLOCKED = "DUAL_WRITE_CAPTURE_APPLY_BLOCKED"


class DualWriteCaptureApplyEventType(StrEnum):
    PREPARED = "PREPARED"
    APPLIED = "APPLIED"
    BLOCKED = "BLOCKED"


class DualWriteCaptureApplyRecoveryMode(StrEnum):
    NEW_ATTEMPT = "NEW_ATTEMPT"
    IDEMPOTENT_APPLIED = "IDEMPOTENT_APPLIED"
    PREPARED_RECOVERY = "PREPARED_RECOVERY"
    BLOCKED = "BLOCKED"


class DualWriteCaptureApplyBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    authorization_id: str = Field(pattern=r"^DCAE-[0-9a-f]{24}$")
    authorization_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    readiness_id: str = Field(pattern=r"^DCRE-[0-9a-f]{24}$")
    readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    activation_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    capture_session_key: str = Field(min_length=1, max_length=120)
    as_of_date: date
    row_count: int = Field(ge=2)
    input_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    factor_policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    capture_policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    legacy_capture_source: LegacyCaptureSource
    apply_operator_principal_id: str = Field(min_length=1, max_length=120)
    proxy_explicitly_allowed: bool = False
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("apply_operator_principal_id")
    @classmethod
    def normalize_principal(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("apply_operator_principal_id must not be blank")
        return value

    @model_validator(mode="after")
    def validate_fingerprint(self) -> "DualWriteCaptureApplyBinding":
        fingerprint = dual_write_capture_apply_binding_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("dual-write capture apply binding fingerprint mismatch")
        return self


class DualWriteCaptureApplyJournalEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(pattern=r"^DCAJ-[0-9a-f]{24}$")
    schema_version: str = DUAL_WRITE_CAPTURE_APPLY_SCHEMA_VERSION
    event_type: DualWriteCaptureApplyEventType
    sequence_index: int = Field(ge=0)
    previous_event_id: str | None = Field(default=None, pattern=r"^DCAJ-[0-9a-f]{24}$")
    attempt_id: str = Field(pattern=r"^DCAP-[0-9a-f]{24}$")
    binding: DualWriteCaptureApplyBinding
    capture_id: str | None = Field(default=None, pattern=r"^CDWC-[0-9a-f]{24}$")
    capture_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    legacy_record_id: str | None = Field(default=None, pattern=r"^CSRO-[0-9a-f]{24}$")
    adopted_record_id: str | None = Field(default=None, pattern=r"^CSRO-[0-9a-f]{24}$")
    comparison_report_id: str | None = Field(default=None, pattern=r"^CSDR-[0-9a-f]{24}$")
    comparison_status: ShadowDailyComparisonStatus | None = None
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
    def sorted_unique(cls, value: list[str]) -> list[str]:
        return sorted(set(value))

    @field_validator("recorded_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("recorded_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_event(self) -> "DualWriteCaptureApplyJournalEvent":
        if (self.sequence_index == 0) != (self.previous_event_id is None):
            raise ValueError("previous_event_id required iff sequence_index > 0")
        if self.event_type is DualWriteCaptureApplyEventType.PREPARED:
            if any((self.capture_id, self.legacy_record_id, self.adopted_record_id)):
                raise ValueError("PREPARED cannot claim capture artifacts")
        if self.event_type is DualWriteCaptureApplyEventType.APPLIED:
            for key in (
                "capture_id",
                "capture_fingerprint",
                "legacy_record_id",
                "adopted_record_id",
                "comparison_report_id",
                "comparison_status",
            ):
                if getattr(self, key) is None:
                    raise ValueError(f"APPLIED requires {key}")
        fingerprint = dual_write_capture_apply_event_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("dual-write capture apply event fingerprint mismatch")
        if self.event_id != "DCAJ-" + fingerprint[:24]:
            raise ValueError("dual-write capture apply event ID mismatch")
        if self.attempt_id != "DCAP-" + self.binding.output_fingerprint[:24]:
            raise ValueError("dual-write capture apply attempt ID mismatch")
        return self


class DualWriteCaptureApplyEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    apply_id: str = Field(pattern=r"^DCAP-[0-9a-f]{24}$")
    schema_version: str = DUAL_WRITE_CAPTURE_APPLY_SCHEMA_VERSION
    status: DualWriteCaptureApplyStatus
    evaluated_at: datetime
    prepared_at: datetime | None = None
    applied_at: datetime | None = None
    authorization_id: str = Field(pattern=r"^DCAE-[0-9a-f]{24}$")
    authorization_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    initiate_action_id: str | None = Field(default=None, pattern=r"^DCAA-[0-9a-f]{24}$")
    initiate_action_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    confirm_action_id: str | None = Field(default=None, pattern=r"^DCAA-[0-9a-f]{24}$")
    confirm_action_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    designated_operator_principal_id: str = Field(min_length=1, max_length=120)
    apply_operator_principal_id: str = Field(min_length=1, max_length=120)
    authorization_expires_at: datetime | None = None
    authorization_valid_at_apply: bool = False
    readiness_id: str = Field(pattern=r"^DCRE-[0-9a-f]{24}$")
    readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    readiness_status: str = Field(min_length=1, max_length=80)
    shadow_activation_apply_id: str = Field(pattern=r"^SATE-[0-9a-f]{24}$")
    activation_transition_id: str | None = Field(default=None, pattern=r"^CRAT-[0-9a-f]{24}$")
    observed_live_state: RankingRolloutActivationState | None = None
    observed_output_mode: RankingRolloutOutputMode | None = None
    observed_live_head: str | None = Field(default=None, pattern=r"^CRAT-[0-9a-f]{24}$")
    capture_session_key: str | None = Field(default=None, min_length=1, max_length=120)
    as_of_date: date
    row_count: int = Field(ge=0)
    input_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    factor_policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    capture_policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    source_gate_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    legacy_capture_source: LegacyCaptureSource | None = None
    proxy_explicitly_allowed: bool = False
    p8w_capture_id: str | None = Field(default=None, pattern=r"^CDWC-[0-9a-f]{24}$")
    p8w_capture_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    legacy_record_id: str | None = Field(default=None, pattern=r"^CSRO-[0-9a-f]{24}$")
    legacy_record_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    adopted_record_id: str | None = Field(default=None, pattern=r"^CSRO-[0-9a-f]{24}$")
    adopted_record_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    comparison_report_id: str | None = Field(default=None, pattern=r"^CSDR-[0-9a-f]{24}$")
    comparison_report_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    comparison_status: ShadowDailyComparisonStatus | None = None
    authorization_replay_verified: bool = False
    p9u_readiness_verified: bool = False
    p9t_close_verified: bool = False
    live_activation_verified: bool = False
    capture_prerequisites_verified: bool = False
    input_verified: bool = False
    artifact_replay_verified: bool = False
    recovery_mode: DualWriteCaptureApplyRecoveryMode
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: int = Field(default=0, ge=0, le=0)
    capture_applied: bool = False
    capture_execution_started: bool = False
    capture_execution_completed: bool = False
    dual_write_capture_started: bool = False
    dual_write_capture_completed: bool = False
    p8v_called: bool = False
    p8w_called: bool = False
    p8w_called_this_invocation: bool = False
    recovered_existing_authorized_capture: bool = False
    capture_manifest_appended: bool = False
    capture_file_written: bool = False
    capture_dataset_written: bool = False
    comparison_started: bool = False
    comparison_completed: bool = False
    legacy_selection_unchanged: bool = False
    shadow_output_captured: bool = False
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
    live_auto_enabled: bool = False
    kis_real_order_enabled: bool = False
    paper_order_allowed: bool = False
    oms_draft_allowed: bool = False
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

    @field_validator("evaluated_at", "generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamps must be timezone-aware")
        return value

    @field_validator("prepared_at", "applied_at", "authorization_expires_at")
    @classmethod
    def require_optional_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("optional timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "DualWriteCaptureApplyEvidence":
        if self.network_calls != 0:
            raise ValueError("network_calls must be zero")
        for key in DUAL_WRITE_CAPTURE_APPLY_FALSE_FLAG_KEYS:
            if getattr(self, key) is not False:
                raise ValueError(f"P9W safety flag must be false: {key}")
        applied = self.status is DualWriteCaptureApplyStatus.DUAL_WRITE_CAPTURE_APPLIED
        if applied:
            for key in (
                "prepared_at",
                "applied_at",
                "activation_transition_id",
                "capture_session_key",
                "input_fingerprint",
                "factor_policy_fingerprint",
                "capture_policy_fingerprint",
                "p8w_capture_id",
                "p8w_capture_fingerprint",
                "legacy_record_id",
                "legacy_record_fingerprint",
                "adopted_record_id",
                "adopted_record_fingerprint",
                "comparison_report_id",
                "comparison_report_fingerprint",
                "comparison_status",
            ):
                if getattr(self, key) is None:
                    raise ValueError(f"APPLIED requires {key}")
            if not (
                self.authorization_valid_at_apply
                and self.authorization_replay_verified
                and self.p9u_readiness_verified
                and self.p9t_close_verified
                and self.live_activation_verified
                and self.capture_prerequisites_verified
                and self.input_verified
                and self.artifact_replay_verified
                and self.capture_applied
                and self.capture_execution_started
                and self.capture_execution_completed
                and self.dual_write_capture_started
                and self.dual_write_capture_completed
                and self.p8v_called
                and self.p8w_called
                and self.capture_manifest_appended
                and self.capture_file_written
                and self.capture_dataset_written
                and self.comparison_started
                and self.comparison_completed
                and self.legacy_selection_unchanged
                and self.shadow_output_captured
            ):
                raise ValueError("APPLIED requires verified capture facts")
        else:
            if any(
                (
                    self.capture_applied,
                    self.capture_execution_completed,
                    self.dual_write_capture_completed,
                    self.p8w_capture_id,
                    self.legacy_record_id,
                    self.adopted_record_id,
                    self.comparison_report_id,
                )
            ):
                raise ValueError("BLOCKED cannot claim successful artifacts")
        fingerprint = dual_write_capture_apply_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("dual-write capture apply fingerprint mismatch")
        return self


def dual_write_capture_apply_binding_fingerprint(
    value: DualWriteCaptureApplyBinding | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.pop("output_fingerprint", None)
    return paper_fingerprint(_jsonable(payload))


def dual_write_capture_apply_event_fingerprint(
    value: DualWriteCaptureApplyJournalEvent | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", DUAL_WRITE_CAPTURE_APPLY_SCHEMA_VERSION)
    for key in ("event_id", "recorded_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def dual_write_capture_apply_fingerprint(
    value: DualWriteCaptureApplyEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", DUAL_WRITE_CAPTURE_APPLY_SCHEMA_VERSION)
    payload["network_calls"] = 0
    for key in DUAL_WRITE_CAPTURE_APPLY_FALSE_FLAG_KEYS:
        payload[key] = False
    for key in ("apply_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    payload = {
        key: item
        for key, item in payload.items()
        if item is not None and item is not False
    }
    return paper_fingerprint(_jsonable(payload))


def false_flag_payload() -> dict[str, object]:
    return {
        "network_calls": 0,
        **{key: False for key in DUAL_WRITE_CAPTURE_APPLY_FALSE_FLAG_KEYS},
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
