"""P8T candidate-ranking rollout readiness / promotion-gate evidence models.

P8T consumes the P8S ``CANARY_REVIEW_CANDIDATE`` persistence evidence (and its
underlying P8R read-only canary execution evidence) and produces the final
promotion-gate evidence required *before* an adopted candidate scoring could be
applied to the production P5C candidate ranking.

A ``RANKING_ROLLOUT_READY_CANDIDATE`` status is analysis-only. It grants no
authority to apply, replace, or mutate the P5C candidate ranking, no target
weight / order / paper-order / OMS / KIS path, and no rollback execution.
``ranking_application_allowed`` and every no-submit flag stay pinned to false in
every state, and ``network_calls`` is always ``0``.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_canary_execution_models import (
    CandidateCanaryExecutionStatus,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    CandidateCanaryExecutionPersistenceStatus,
)
from backend.portfolio.factor_candidate_canary_models import CanaryRollbackSeverity


CANDIDATE_RANKING_ROLLOUT_SCHEMA_VERSION = "p8t.v1"

REQUIRED_ROLLBACK_READINESS_CHECKS = (
    "active_adoption_revocation_path_available",
    "adopted_scoring_disable_switch_available",
    "breach_detection_available",
    "daily_replay_audit_available",
    "emergency_stop_path_available",
    "legacy_ranking_fallback_available",
    "no_submit_contract_monitor_available",
    "policy_fingerprint_lock_available",
    "rollback_manifest_path_available",
    "rollback_operator_approval_path_available",
)

REQUIRED_FINAL_SAFETY_GATE_CHECKS = (
    "active_adoption_singleton",
    "dual_operator_approval",
    "kis_oms_network_disabled",
    "legacy_fallback_ready",
    "no_submit_flags_false",
    "order_paths_not_allowed",
    "p8r_status_canary_observed",
    "p8s_status_canary_review_candidate",
    "policy_fingerprint_lock",
    "ranking_application_not_allowed",
    "rollback_readiness_ready",
    "source_fingerprint_parity",
)


class CandidateRankingRolloutStatus(StrEnum):
    RANKING_ROLLOUT_READY_CANDIDATE = "RANKING_ROLLOUT_READY_CANDIDATE"
    RANKING_ROLLOUT_BLOCKED = "RANKING_ROLLOUT_BLOCKED"
    REVIEW_ONLY = "REVIEW_ONLY"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class RankingRolloutApprovalType(StrEnum):
    PRIMARY_OPERATOR = "PRIMARY_OPERATOR"
    RISK_OPERATOR = "RISK_OPERATOR"
    SYSTEM_OWNER = "SYSTEM_OWNER"


REQUIRED_APPROVAL_TYPES = (
    RankingRolloutApprovalType.PRIMARY_OPERATOR,
    RankingRolloutApprovalType.RISK_OPERATOR,
    RankingRolloutApprovalType.SYSTEM_OWNER,
)


class CandidateRankingRolloutGateConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    source_canary_review_id: str = Field(pattern=r"^CCRR-[0-9a-f]{24}$")
    source_execution_id: str = Field(pattern=r"^CSCE-[0-9a-f]{24}$")
    expected_p8s_output_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    expected_p8r_output_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    expected_p8q_plan_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    expected_policy_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    expected_adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    require_active_adoption_singleton: bool = True
    require_dual_operator_approval: bool = True
    require_legacy_fallback: bool = True
    require_rollback_readiness: bool = True
    require_final_safety_gate: bool = True
    require_no_breach_canary: bool = True
    require_daily_replay_parity: bool = True
    require_no_submit_contract: bool = True
    min_approved_canary_days: int = Field(default=20, ge=1)
    max_breach_day_ratio: Decimal = Field(default=Decimal("0"), ge=0, le=1)
    max_replay_failure_count: int = Field(default=0, ge=0)
    max_top_n_drift_ratio: Decimal = Field(default=Decimal("0.25"), ge=0, le=1)
    max_worst_rank_delta: Decimal = Field(default=Decimal("10"), ge=0)
    max_daily_churn_ratio: Decimal = Field(default=Decimal("0.25"), ge=0, le=1)
    min_top_n_overlap_ratio: Decimal = Field(default=Decimal("0.75"), ge=0, le=1)
    output_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class RankingRolloutApprovalRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    approval_type: RankingRolloutApprovalType
    required: Literal[True] = True
    satisfied: bool
    reviewer_name: str | None = Field(default=None, max_length=120)
    reviewed_at: datetime | None = None
    reason: str | None = Field(default=None, max_length=500)
    approval_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("reviewer_name", "reason")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("reviewed_at")
    @classmethod
    def require_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("reviewed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_fingerprint(self) -> "RankingRolloutApprovalRequirement":
        if ranking_rollout_approval_fingerprint(self) != self.approval_fingerprint:
            raise ValueError("ranking rollout approval fingerprint mismatch")
        return self


class RankingRolloutRollbackReadinessCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    check_name: str = Field(min_length=1, max_length=120)
    required: Literal[True] = True
    passed: bool
    severity: CanaryRollbackSeverity
    reason_code: str = Field(min_length=1, max_length=120)
    details: str | None = Field(default=None, max_length=500)
    check_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_fingerprint(self) -> "RankingRolloutRollbackReadinessCheck":
        if ranking_rollout_readiness_fingerprint(self) != self.check_fingerprint:
            raise ValueError("ranking rollout readiness check fingerprint mismatch")
        return self


class RankingRolloutSafetyGateCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    check_name: str = Field(min_length=1, max_length=120)
    required: Literal[True] = True
    passed: bool
    reason_code: str = Field(min_length=1, max_length=120)
    check_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_fingerprint(self) -> "RankingRolloutSafetyGateCheck":
        if ranking_rollout_safety_gate_fingerprint(self) != self.check_fingerprint:
            raise ValueError("ranking rollout safety gate check fingerprint mismatch")
        return self


class CandidateRankingRolloutGateEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    gate_id: str = Field(pattern=r"^CRRG-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_RANKING_ROLLOUT_SCHEMA_VERSION
    status: CandidateRankingRolloutStatus
    source_canary_review_id: str = Field(pattern=r"^CCRR-[0-9a-f]{24}$")
    source_execution_id: str = Field(pattern=r"^CSCE-[0-9a-f]{24}$")
    source_p8s_status: CandidateCanaryExecutionPersistenceStatus
    source_p8r_status: CandidateCanaryExecutionStatus
    source_p8s_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_p8r_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_p8q_plan_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    approved_canary_day_count: int = Field(ge=0)
    breach_day_ratio: Decimal = Field(ge=0, le=1)
    replay_failure_count: int = Field(ge=0)
    worst_top_n_drift_ratio: Decimal = Field(ge=0, le=1)
    worst_rank_delta: Decimal = Field(ge=0)
    worst_daily_churn_ratio: Decimal = Field(ge=0, le=1)
    worst_top_n_overlap_ratio: Decimal = Field(ge=0, le=1)
    approval_requirements: list[RankingRolloutApprovalRequirement]
    rollback_readiness_checks: list[RankingRolloutRollbackReadinessCheck]
    final_safety_gate_checks: list[RankingRolloutSafetyGateCheck]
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
    ranking_application_allowed: Literal[False] = False
    ranking_replacement_allowed: Literal[False] = False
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

    @field_validator("approval_requirements")
    @classmethod
    def sort_approvals(
        cls, value: list[RankingRolloutApprovalRequirement]
    ) -> list[RankingRolloutApprovalRequirement]:
        return sorted(value, key=lambda item: item.approval_type.value)

    @field_validator("rollback_readiness_checks", "final_safety_gate_checks")
    @classmethod
    def sort_checks(cls, value: list[Any]) -> list[Any]:
        return sorted(value, key=lambda item: item.check_name)

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "CandidateRankingRolloutGateEvidence":
        fingerprint = candidate_ranking_rollout_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("candidate ranking rollout fingerprint mismatch")
        if self.gate_id != "CRRG-" + fingerprint[:24]:
            raise ValueError("candidate ranking rollout gate ID mismatch")
        return self


def ranking_rollout_approval_fingerprint(
    value: RankingRolloutApprovalRequirement | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.pop("approval_fingerprint", None)
    return paper_fingerprint(_jsonable(payload))


def ranking_rollout_readiness_fingerprint(
    value: RankingRolloutRollbackReadinessCheck | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.pop("check_fingerprint", None)
    return paper_fingerprint(_jsonable(payload))


def ranking_rollout_safety_gate_fingerprint(
    value: RankingRolloutSafetyGateCheck | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.pop("check_fingerprint", None)
    return paper_fingerprint(_jsonable(payload))


def candidate_ranking_rollout_fingerprint(
    value: CandidateRankingRolloutGateEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", CANDIDATE_RANKING_ROLLOUT_SCHEMA_VERSION)
    for key in ("gate_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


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
