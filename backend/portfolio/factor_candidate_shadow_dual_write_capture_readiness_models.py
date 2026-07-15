"""P9U SHADOW_ACTIVE dual-write capture readiness gate evidence models.

P9U consumes a *currently* clean P9T ``SHADOW_ACTIVATION_TRANSITION_CLOSED`` apply,
independently re-verifies that live P8U is still ``SHADOW_ACTIVE`` / ``DUAL_WRITE_SHADOW``
with the exact P9S ``ACTIVATE_SHADOW`` CRAT as the current head, validates the P8T /
adoption / source-gate / policy bindings, and validates the *existing* P8V/P8W capture
prerequisites -- and produces capture-readiness evidence only.

``DUAL_WRITE_CAPTURE_READY_CANDIDATE`` is readiness evidence, never authorization and
never execution. No capture session has started, P8V/P8W have not executed, legacy
ranking stays authoritative, and no order path is open. Every execution / capture /
ranking / order flag is pinned false and ``network_calls`` is always zero.

Production governance is ``SINGLE_OPERATOR_TWO_STEP``: exactly one real
decision-maker/operator. P9U never requires or simulates a second operator, and an ACK
is not capture authorization.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ShadowActivationTransitionApplyEvidence,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_models import (
    ShadowActivationTransitionPersistenceStatus,
)


SHADOW_DUAL_WRITE_CAPTURE_READINESS_SCHEMA_VERSION = "p9u.v1"

REQUIRED_ACTIVATION_STATE = RankingRolloutActivationState.SHADOW_ACTIVE
REQUIRED_OUTPUT_MODE = RankingRolloutOutputMode.DUAL_WRITE_SHADOW

# Facts that must always stay false in P9U evidence. Readiness never authorizes or
# executes capture, never consumes shadow output, and never opens an order path.
CAPTURE_READINESS_FALSE_FLAG_KEYS = (
    "transition_applied",
    "activate_shadow_applied",
    "capture_authorized",
    "capture_started",
    "capture_session_started",
    "capture_execution_started",
    "dual_write_capture_started",
    "capture_manifest_appended",
    "capture_dataset_written",
    "capture_file_written",
    "shadow_output_consumed",
    "comparison_started",
    "comparison_completed",
    "p8v_called",
    "p8w_called",
    "rollout_started",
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

# Verification booleans that must all be true for a READY_CANDIDATE.
CAPTURE_READINESS_VERIFICATION_KEYS = (
    "p9t_close_verified",
    "p8u_live_replay_verified",
    "governance_verified",
    "source_gate_verified",
    "capture_contract_verified",
    "capture_schema_verified",
    "capture_policy_verified",
    "lineage_verified",
)

# Secret-safe source IDs carried through onto the readiness evidence for a READY row.
CAPTURE_READINESS_CARRY_THROUGH_KEYS = (
    "shadow_activation_apply_id",
    "shadow_activation_apply_fingerprint",
    "shadow_activation_transition_id",
    "shadow_activation_authorization_id",
    "shadow_activation_readiness_id",
    "arm_dry_run_transition_id",
    "designated_operator_principal_id",
    "governance_proof_fingerprint",
    "adoption_id",
    "source_gate_id",
    "source_gate_fingerprint",
    "policy_fingerprint",
)


class ShadowDualWriteCaptureReadinessStatus(StrEnum):
    DUAL_WRITE_CAPTURE_READY_CANDIDATE = "DUAL_WRITE_CAPTURE_READY_CANDIDATE"
    DUAL_WRITE_CAPTURE_READINESS_BLOCKED = "DUAL_WRITE_CAPTURE_READINESS_BLOCKED"
    DUAL_WRITE_CAPTURE_READINESS_DISPUTED = "DUAL_WRITE_CAPTURE_READINESS_DISPUTED"


class ShadowDualWriteCaptureReadinessReviewDecision(StrEnum):
    ACK = "ACK"
    DISPUTE = "DISPUTE"


class ShadowDualWriteCaptureReadinessLineageType(StrEnum):
    P9T_TRANSITION_CLOSE = "P9T_TRANSITION_CLOSE"
    P9S_ACTIVATE_SHADOW_CRAT = "P9S_ACTIVATE_SHADOW_CRAT"
    P9R_SHAE_AUTHORIZATION = "P9R_SHAE_AUTHORIZATION"
    P9Q_SARE_READINESS = "P9Q_SARE_READINESS"
    P8U_ARM_DRY_RUN_CRAT = "P8U_ARM_DRY_RUN_CRAT"
    P8U_RESET_CRAT = "P8U_RESET_CRAT"
    P8T_PROMOTION_GATE = "P8T_PROMOTION_GATE"
    ADOPTION = "ADOPTION"
    POLICY = "POLICY"
    P8V_SHADOW_OUTPUT_CONTRACT = "P8V_SHADOW_OUTPUT_CONTRACT"
    P8W_CAPTURE_CONTRACT = "P8W_CAPTURE_CONTRACT"


class DualWriteCapturePrerequisites(BaseModel):
    """A validation-only description of what a future capture attempt *would* bind.

    This is a capture *plan*, never a capture record: it carries schema versions,
    the comparison policy, the deterministic bindings the capture would use, and a
    minimum-observation requirement. Validating it performs no capture execution,
    writes no dataset, and appends no manifest.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    shadow_output_schema_version: str = Field(min_length=1, max_length=20)
    capture_schema_version: str = Field(min_length=1, max_length=20)
    comparison_schema_version: str = Field(min_length=1, max_length=20)
    capture_policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    bound_activation_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    bound_source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    bound_adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    bound_policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    minimum_observation_count: int = Field(ge=1)
    capture_session_key: str = Field(min_length=1, max_length=120)

    @field_validator("capture_session_key")
    @classmethod
    def normalize_session_key(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("capture_session_key must not be blank")
        return value


class ShadowDualWriteCaptureReadinessObservation(BaseModel):
    """Read-derived P9U facts. Never persisted as immutable facts on their own."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    structural_ok: bool = False
    shadow_activation_close_status: (
        ShadowActivationTransitionPersistenceStatus | None
    ) = None
    p9t_close_verified: bool = False
    p8u_live_replay_verified: bool = False
    governance_verified: bool = False
    source_gate_verified: bool = False
    capture_contract_verified: bool = False
    capture_schema_verified: bool = False
    capture_policy_verified: bool = False
    lineage_verified: bool = False
    observed_activation_state: RankingRolloutActivationState | None = None
    observed_output_mode: RankingRolloutOutputMode | None = None
    observed_activation_head: str | None = None
    expected_activation_head: str | None = None
    applied_transition_is_current_head: bool = False
    shadow_currently_active: bool = False
    live_lineage_descends_from_transition: bool = False
    live_fork_detected: bool = False
    source_disputed: bool = False


class ShadowDualWriteCaptureReadinessReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^DCRR-[0-9a-f]{24}$")
    schema_version: str = SHADOW_DUAL_WRITE_CAPTURE_READINESS_SCHEMA_VERSION
    readiness_id: str = Field(pattern=r"^DCRE-[0-9a-f]{24}$")
    operator_principal_id: str = Field(min_length=1, max_length=120)
    decision: ShadowDualWriteCaptureReadinessReviewDecision
    reason: str = Field(min_length=1, max_length=500)
    reviewed_at: datetime

    @field_validator("operator_principal_id", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("operator_principal_id and reason are required")
        return value

    @field_validator("reviewed_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("reviewed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_identifier(self) -> "ShadowDualWriteCaptureReadinessReview":
        expected = (
            "DCRR-" + shadow_dual_write_capture_readiness_review_fingerprint(self)[:24]
        )
        if self.review_id != expected:
            raise ValueError("dual-write capture readiness review ID mismatch")
        return self


class ShadowDualWriteCaptureReadinessEvidence(BaseModel):
    """Outcome of the P9U SHADOW_ACTIVE dual-write capture readiness gate."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    readiness_id: str = Field(pattern=r"^DCRE-[0-9a-f]{24}$")
    schema_version: str = SHADOW_DUAL_WRITE_CAPTURE_READINESS_SCHEMA_VERSION
    readiness_status: ShadowDualWriteCaptureReadinessStatus
    evaluated_at: datetime

    # P9T / P9S source binding.
    shadow_activation_apply_id: str = Field(pattern=r"^SATE-[0-9a-f]{24}$")
    shadow_activation_apply_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    shadow_activation_close_status: str = Field(min_length=1, max_length=60)
    shadow_activation_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    shadow_activation_authorization_id: str = Field(pattern=r"^SHAE-[0-9a-f]{24}$")
    shadow_activation_readiness_id: str = Field(pattern=r"^SARE-[0-9a-f]{24}$")
    arm_dry_run_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    designated_operator_principal_id: str = Field(min_length=1, max_length=120)
    governance_mode: str = Field(min_length=1, max_length=40)
    governance_proof_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    source_gate_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    # Observed live P8U facts.
    observed_activation_state: RankingRolloutActivationState | None = None
    observed_output_mode: RankingRolloutOutputMode | None = None
    observed_activation_head: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    expected_activation_head: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    applied_transition_is_current_head: bool = False
    shadow_currently_active: bool = False
    live_lineage_descends_from_transition: bool = False
    live_fork_detected: bool = False

    # Capture prerequisites (validation-only plan facts).
    capture_schema_version: str = Field(min_length=1, max_length=20)
    shadow_output_schema_version: str = Field(min_length=1, max_length=20)
    comparison_schema_version: str = Field(min_length=1, max_length=20)
    capture_policy_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    capture_bound_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    capture_session_key: str | None = Field(default=None, min_length=1, max_length=120)
    minimum_observation_count: int = Field(ge=0)

    # Verification booleans.
    p9t_close_verified: bool = False
    p8u_live_replay_verified: bool = False
    governance_verified: bool = False
    source_gate_verified: bool = False
    capture_contract_verified: bool = False
    capture_schema_verified: bool = False
    capture_policy_verified: bool = False
    lineage_verified: bool = False
    capture_readiness_candidate: bool = False

    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: int = Field(default=0, ge=0, le=0)

    # Always-false safety flags.
    transition_applied: bool = False
    activate_shadow_applied: bool = False
    capture_authorized: bool = False
    capture_started: bool = False
    capture_session_started: bool = False
    capture_execution_started: bool = False
    dual_write_capture_started: bool = False
    capture_manifest_appended: bool = False
    capture_dataset_written: bool = False
    capture_file_written: bool = False
    shadow_output_consumed: bool = False
    comparison_started: bool = False
    comparison_completed: bool = False
    p8v_called: bool = False
    p8w_called: bool = False
    rollout_started: bool = False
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

    @model_validator(mode="after")
    def validate_evidence(self) -> "ShadowDualWriteCaptureReadinessEvidence":
        if self.network_calls != 0:
            raise ValueError("network_calls must be zero")
        for key in CAPTURE_READINESS_FALSE_FLAG_KEYS:
            if getattr(self, key) is not False:
                raise ValueError(f"P9U safety flag must be false: {key}")

        ready = (
            self.readiness_status
            is ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READY_CANDIDATE
        )
        if ready:
            if not self.capture_readiness_candidate:
                raise ValueError("READY_CANDIDATE requires capture_readiness_candidate")
            if self.observed_activation_state is not REQUIRED_ACTIVATION_STATE:
                raise ValueError("READY_CANDIDATE requires observed SHADOW_ACTIVE")
            if self.observed_output_mode is not REQUIRED_OUTPUT_MODE:
                raise ValueError("READY_CANDIDATE requires observed DUAL_WRITE_SHADOW")
            if not (
                self.applied_transition_is_current_head
                and self.shadow_currently_active
                and self.live_lineage_descends_from_transition
            ):
                raise ValueError(
                    "READY_CANDIDATE requires the P9S CRAT as the current live head"
                )
            if self.live_fork_detected:
                raise ValueError("READY_CANDIDATE cannot carry a live fork")
            for key in CAPTURE_READINESS_VERIFICATION_KEYS:
                if getattr(self, key) is not True:
                    raise ValueError(f"READY_CANDIDATE requires {key}")
            if self.shadow_activation_transition_id is None:
                raise ValueError("READY_CANDIDATE requires the applied CRAT")
            if self.observed_activation_head != self.shadow_activation_transition_id:
                raise ValueError("READY_CANDIDATE head must equal the applied CRAT")
            if self.expected_activation_head != self.shadow_activation_transition_id:
                raise ValueError("READY_CANDIDATE expected head must equal the CRAT")
            if self.capture_bound_transition_id != self.shadow_activation_transition_id:
                raise ValueError("READY_CANDIDATE capture must bind the applied CRAT")
            if self.capture_policy_fingerprint is None:
                raise ValueError("READY_CANDIDATE requires a capture policy fingerprint")
            if self.governance_proof_fingerprint is None:
                raise ValueError("READY_CANDIDATE requires the governance proof")
            for key in CAPTURE_READINESS_CARRY_THROUGH_KEYS:
                if getattr(self, key) is None:
                    raise ValueError(f"READY_CANDIDATE requires {key}")
        else:
            if self.capture_readiness_candidate:
                raise ValueError(
                    "blocked/disputed status cannot claim capture_readiness_candidate"
                )

        fingerprint = shadow_dual_write_capture_readiness_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("dual-write capture readiness fingerprint mismatch")
        if self.readiness_id != "DCRE-" + fingerprint[:24]:
            raise ValueError("dual-write capture readiness ID mismatch")
        return self


class ShadowDualWriteCaptureReadinessLineageEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sequence_index: int = Field(ge=0)
    lineage_type: ShadowDualWriteCaptureReadinessLineageType
    lineage_id: str = Field(min_length=1, max_length=120)
    fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    previous_lineage_id: str | None = Field(default=None, max_length=120)
    schema_version: str = Field(min_length=1, max_length=20)


class ShadowDualWriteCaptureReadinessPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    readiness_id: str = Field(pattern=r"^DCRE-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    lineage_row_count: int = Field(ge=0)
    stored: bool
    idempotent: bool


class StoredShadowDualWriteCaptureReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: ShadowDualWriteCaptureReadinessEvidence
    lineage: list[ShadowDualWriteCaptureReadinessLineageEntry] = Field(
        default_factory=list
    )
    reviews: list[ShadowDualWriteCaptureReadinessReview] = Field(default_factory=list)
    evidence_status: ShadowDualWriteCaptureReadinessStatus
    persisted_at: datetime
    source_close_status: str | None = None


def shadow_dual_write_capture_readiness_columns(
    evidence: ShadowDualWriteCaptureReadinessEvidence,
) -> dict[str, Any]:
    return {
        "readiness_id": evidence.readiness_id,
        "schema_version": evidence.schema_version,
        "readiness_status": evidence.readiness_status.value,
        "shadow_activation_apply_id": evidence.shadow_activation_apply_id,
        "shadow_activation_apply_fingerprint": (
            evidence.shadow_activation_apply_fingerprint
        ),
        "shadow_activation_close_status": evidence.shadow_activation_close_status,
        "shadow_activation_transition_id": evidence.shadow_activation_transition_id,
        "shadow_activation_authorization_id": (
            evidence.shadow_activation_authorization_id
        ),
        "shadow_activation_readiness_id": evidence.shadow_activation_readiness_id,
        "arm_dry_run_transition_id": evidence.arm_dry_run_transition_id,
        "designated_operator_principal_id": (
            evidence.designated_operator_principal_id
        ),
        "governance_mode": evidence.governance_mode,
        "governance_proof_fingerprint": evidence.governance_proof_fingerprint,
        "adoption_id": evidence.adoption_id,
        "source_gate_id": evidence.source_gate_id,
        "source_gate_fingerprint": evidence.source_gate_fingerprint,
        "policy_fingerprint": evidence.policy_fingerprint,
        "observed_activation_state": (
            evidence.observed_activation_state.value
            if evidence.observed_activation_state is not None
            else None
        ),
        "observed_output_mode": (
            evidence.observed_output_mode.value
            if evidence.observed_output_mode is not None
            else None
        ),
        "observed_activation_head": evidence.observed_activation_head,
        "expected_activation_head": evidence.expected_activation_head,
        "applied_transition_is_current_head": (
            evidence.applied_transition_is_current_head
        ),
        "shadow_currently_active": evidence.shadow_currently_active,
        "live_lineage_descends_from_transition": (
            evidence.live_lineage_descends_from_transition
        ),
        "live_fork_detected": evidence.live_fork_detected,
        "capture_schema_version": evidence.capture_schema_version,
        "shadow_output_schema_version": evidence.shadow_output_schema_version,
        "comparison_schema_version": evidence.comparison_schema_version,
        "capture_policy_fingerprint": evidence.capture_policy_fingerprint,
        "capture_bound_transition_id": evidence.capture_bound_transition_id,
        "capture_session_key": evidence.capture_session_key,
        "minimum_observation_count": evidence.minimum_observation_count,
        "p9t_close_verified": evidence.p9t_close_verified,
        "p8u_live_replay_verified": evidence.p8u_live_replay_verified,
        "governance_verified": evidence.governance_verified,
        "source_gate_verified": evidence.source_gate_verified,
        "capture_contract_verified": evidence.capture_contract_verified,
        "capture_schema_verified": evidence.capture_schema_verified,
        "capture_policy_verified": evidence.capture_policy_verified,
        "lineage_verified": evidence.lineage_verified,
        "capture_readiness_candidate": evidence.capture_readiness_candidate,
        "output_fingerprint": evidence.output_fingerprint,
    }


def shadow_dual_write_capture_readiness_false_flags(
    evidence: ShadowDualWriteCaptureReadinessEvidence,
) -> dict[str, bool]:
    return {
        key: getattr(evidence, key) for key in CAPTURE_READINESS_FALSE_FLAG_KEYS
    }


def shadow_dual_write_capture_readiness_lineage_columns(
    entry: ShadowDualWriteCaptureReadinessLineageEntry,
) -> dict[str, Any]:
    return {
        "sequence_index": entry.sequence_index,
        "lineage_type": entry.lineage_type.value,
        "lineage_id": entry.lineage_id,
        "fingerprint": entry.fingerprint,
        "previous_lineage_id": entry.previous_lineage_id,
        "schema_version": entry.schema_version,
    }


def shadow_dual_write_capture_readiness_storage_payload(
    evidence: ShadowDualWriteCaptureReadinessEvidence,
) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def shadow_dual_write_capture_readiness_from_storage_payload(
    payload: dict[str, Any],
) -> ShadowDualWriteCaptureReadinessEvidence:
    return ShadowDualWriteCaptureReadinessEvidence.model_validate(
        _jsonable(dict(payload))
    )


def shadow_dual_write_capture_readiness_fingerprint(
    value: ShadowDualWriteCaptureReadinessEvidence | dict[str, Any],
) -> str:
    payload = (
        value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    )
    payload.setdefault(
        "schema_version", SHADOW_DUAL_WRITE_CAPTURE_READINESS_SCHEMA_VERSION
    )
    payload["network_calls"] = 0
    for key in CAPTURE_READINESS_FALSE_FLAG_KEYS:
        payload[key] = False
    for key in ("readiness_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def shadow_dual_write_capture_readiness_review_fingerprint(
    value: BaseModel | dict[str, Any],
) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault(
        "schema_version", SHADOW_DUAL_WRITE_CAPTURE_READINESS_SCHEMA_VERSION
    )
    payload.pop("review_id", None)
    return paper_fingerprint(payload)


def capture_prerequisites_policy_fingerprint(policy_payload: Any) -> str:
    """Deterministic fingerprint of a capture comparison policy payload."""
    return paper_fingerprint(_jsonable(policy_payload))


def shadow_activation_apply_carry_through(
    evidence: ShadowActivationTransitionApplyEvidence,
) -> dict[str, str | None]:
    return {
        "shadow_activation_apply_id": evidence.apply_id,
        "shadow_activation_apply_fingerprint": evidence.output_fingerprint,
        "shadow_activation_transition_id": evidence.applied_transition_id,
        "shadow_activation_authorization_id": evidence.authorization_id,
        "shadow_activation_readiness_id": evidence.readiness_id,
        "arm_dry_run_transition_id": evidence.source_arm_dry_run_transition_id,
        "designated_operator_principal_id": (
            evidence.designated_operator_principal_id
        ),
        "governance_mode": evidence.governance_mode.value,
        "governance_proof_fingerprint": evidence.governance_proof_fingerprint,
        "adoption_id": evidence.adoption_id,
        "source_gate_id": evidence.source_gate_id,
        "source_gate_fingerprint": evidence.source_gate_fingerprint,
        "policy_fingerprint": evidence.policy_fingerprint,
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
