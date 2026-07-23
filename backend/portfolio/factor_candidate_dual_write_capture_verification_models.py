"""P9X authorized dual-write capture verification evidence models.

P9X is an offline verification gate for a completed P9W apply. It fresh-replays
the P9W apply journal and reconciles P9V/P9U/P8U/P8V/P8W artifacts, but never
executes capture, changes ranking, or opens any order path.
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


DUAL_WRITE_CAPTURE_VERIFICATION_SCHEMA_VERSION = "p9x.v1"

DUAL_WRITE_CAPTURE_VERIFICATION_FALSE_FLAG_KEYS = (
    "capture_p5c_dualwrite_called",
    "p9w_apply_called",
    "p9w_recovery_called",
    "p8u_state_changed",
    "new_db_row_written",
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


class DualWriteCaptureVerificationStatus(StrEnum):
    VERIFIED = "VERIFIED"
    NOT_VERIFIED = "NOT_VERIFIED"


class DualWriteCaptureVerificationEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    verification_id: str = Field(pattern=r"^DCVG-[0-9a-f]{24}$")
    schema_version: str = DUAL_WRITE_CAPTURE_VERIFICATION_SCHEMA_VERSION
    status: DualWriteCaptureVerificationStatus
    verified_at: datetime
    p9w_apply_id: str = Field(pattern=r"^DCAP-[0-9a-f]{24}$")
    p9w_apply_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p9w_prepared_event_id: str | None = Field(default=None, pattern=r"^DCAJ-[0-9a-f]{24}$")
    p9w_prepared_event_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    p9w_applied_event_id: str | None = Field(default=None, pattern=r"^DCAJ-[0-9a-f]{24}$")
    p9w_applied_event_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    p9w_prepared_at: datetime | None = None
    p9w_applied_at: datetime | None = None
    authorization_id: str = Field(pattern=r"^DCAE-[0-9a-f]{24}$")
    authorization_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    authorization_confirmed_at: datetime | None = None
    authorization_expires_at: datetime | None = None
    readiness_id: str = Field(pattern=r"^DCRE-[0-9a-f]{24}$")
    readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    activation_transition_id: str | None = Field(default=None, pattern=r"^CRAT-[0-9a-f]{24}$")
    observed_live_state: RankingRolloutActivationState | None = None
    observed_output_mode: RankingRolloutOutputMode | None = None
    observed_live_head: str | None = Field(default=None, pattern=r"^CRAT-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    source_gate_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    capture_session_key: str | None = Field(default=None, min_length=1, max_length=120)
    as_of_date: date
    row_count: int = Field(ge=0)
    input_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    factor_policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    capture_policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    legacy_capture_source: LegacyCaptureSource | None = None
    p8w_capture_id: str | None = Field(default=None, pattern=r"^CDWC-[0-9a-f]{24}$")
    p8w_capture_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    legacy_record_id: str | None = Field(default=None, pattern=r"^CSRO-[0-9a-f]{24}$")
    legacy_record_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    legacy_ranking_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    adopted_record_id: str | None = Field(default=None, pattern=r"^CSRO-[0-9a-f]{24}$")
    adopted_record_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    adopted_ranking_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    comparison_report_id: str | None = Field(default=None, pattern=r"^CSDR-[0-9a-f]{24}$")
    comparison_report_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    comparison_status: ShadowDailyComparisonStatus | None = None
    manifest_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    p9w_journal_replayed: bool = False
    p9w_terminal_applied_verified: bool = False
    p9v_authorization_replayed: bool = False
    authorization_valid_at_applied_at: bool = False
    p9u_readiness_verified: bool = False
    p8u_live_state_verified: bool = False
    p8v_artifacts_verified: bool = False
    p8w_capture_verified: bool = False
    capture_manifest_verified: bool = False
    artifact_replay_verified: bool = False
    invariant_codes: list[str] = Field(min_length=1)
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: int = Field(default=0, ge=0, le=0)
    capture_p5c_dualwrite_called: bool = False
    p9w_apply_called: bool = False
    p9w_recovery_called: bool = False
    p8u_state_changed: bool = False
    new_db_row_written: bool = False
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
            raise ValueError("P9X code lists must not be empty")
        return normalized

    @field_validator("missing_inputs")
    @classmethod
    def sorted_unique(cls, value: list[str]) -> list[str]:
        return sorted(set(value))

    @field_validator("verified_at", "generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamps must be timezone-aware")
        return value

    @field_validator(
        "p9w_prepared_at",
        "p9w_applied_at",
        "authorization_confirmed_at",
        "authorization_expires_at",
    )
    @classmethod
    def require_optional_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("optional timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "DualWriteCaptureVerificationEvidence":
        if self.network_calls != 0:
            raise ValueError("network_calls must be zero")
        for key in DUAL_WRITE_CAPTURE_VERIFICATION_FALSE_FLAG_KEYS:
            if getattr(self, key) is not False:
                raise ValueError(f"P9X safety flag must be false: {key}")
        verified = self.status is DualWriteCaptureVerificationStatus.VERIFIED
        if verified:
            required_fields = (
                "p9w_prepared_event_id",
                "p9w_prepared_event_fingerprint",
                "p9w_applied_event_id",
                "p9w_applied_event_fingerprint",
                "p9w_prepared_at",
                "p9w_applied_at",
                "authorization_confirmed_at",
                "authorization_expires_at",
                "activation_transition_id",
                "observed_live_state",
                "observed_output_mode",
                "observed_live_head",
                "capture_session_key",
                "input_fingerprint",
                "factor_policy_fingerprint",
                "capture_policy_fingerprint",
                "p8w_capture_id",
                "p8w_capture_fingerprint",
                "legacy_record_id",
                "legacy_record_fingerprint",
                "legacy_ranking_fingerprint",
                "adopted_record_id",
                "adopted_record_fingerprint",
                "adopted_ranking_fingerprint",
                "comparison_report_id",
                "comparison_report_fingerprint",
                "comparison_status",
                "manifest_fingerprint",
            )
            for key in required_fields:
                if getattr(self, key) is None:
                    raise ValueError(f"VERIFIED requires {key}")
            required_flags = (
                self.p9w_journal_replayed,
                self.p9w_terminal_applied_verified,
                self.p9v_authorization_replayed,
                self.authorization_valid_at_applied_at,
                self.p9u_readiness_verified,
                self.p8u_live_state_verified,
                self.p8v_artifacts_verified,
                self.p8w_capture_verified,
                self.capture_manifest_verified,
                self.artifact_replay_verified,
            )
            if not all(required_flags):
                raise ValueError("VERIFIED requires every verification flag")
            if self.missing_inputs:
                raise ValueError("VERIFIED cannot carry missing inputs")
        fingerprint = dual_write_capture_verification_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("dual-write capture verification fingerprint mismatch")
        if self.verification_id != "DCVG-" + fingerprint[:24]:
            raise ValueError("dual-write capture verification ID mismatch")
        return self


def dual_write_capture_verification_fingerprint(
    value: DualWriteCaptureVerificationEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", DUAL_WRITE_CAPTURE_VERIFICATION_SCHEMA_VERSION)
    payload["network_calls"] = 0
    for key in DUAL_WRITE_CAPTURE_VERIFICATION_FALSE_FLAG_KEYS:
        payload[key] = False
    for key in ("reason_codes", "invariant_codes"):
        if key in payload:
            payload[key] = sorted(
                {str(item).strip().upper() for item in payload[key] if str(item).strip()}
            )
    if "missing_inputs" in payload:
        payload["missing_inputs"] = sorted(set(payload["missing_inputs"]))
    for key in ("verification_id", "verified_at", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    payload = {
        key: item
        for key, item in payload.items()
        if item is not None and item is not False
    }
    return paper_fingerprint(_jsonable(payload))


def dual_write_capture_verification_manifest_fingerprint(value: Any) -> str:
    return paper_fingerprint(_jsonable(value))


def false_flag_payload() -> dict[str, object]:
    return {
        "network_calls": 0,
        **{key: False for key in DUAL_WRITE_CAPTURE_VERIFICATION_FALSE_FLAG_KEYS},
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
