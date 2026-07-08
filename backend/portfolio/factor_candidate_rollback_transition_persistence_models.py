"""P9B persistence, review, and confirm-candidate models for P9A apply evidence.

P9B persists the P9A ``RollbackTransitionApplyEvidence`` (``RTAE-``) to an
append-only store together with the P8U ``CRAT`` transition lineage that produced
it, and records operator CONFIRM / DISPUTE / ACK reviews after the fact.

Because P9A's ``preflight`` path deliberately produces no evidence (it must not
write anything), P9B defines its own ``RollbackTransitionPreflightEvidence``
(``RTPE-``) so a preflight -- passed or blocked -- is still auditable. P9A itself
is unmodified.

A ``CONFIRM_ROLLBACK_CANDIDATE`` proposes the next P8U transition
(``ROLLBACK_REQUESTED -> ROLLED_BACK``). It is analysis-only: no P9B path applies
it, no system rollback is executed, and the production P5C candidate ranking is
never replaced.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    RequestRollbackAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_rollback_transition_models import (
    RollbackTransitionApplyEvidence,
)


ROLLBACK_TRANSITION_PERSISTENCE_SCHEMA_VERSION = "p9b.v1"

# The P8U action a CONFIRM_ROLLBACK candidate proposes an operator may run next.
CONFIRM_ACTION = RankingActivationAction.CONFIRM_ROLLBACK.value
CONFIRM_FROM_STATE = RankingRolloutActivationState.ROLLBACK_REQUESTED.value
CONFIRM_TO_STATE = RankingRolloutActivationState.ROLLED_BACK.value


class RollbackTransitionApplyMode(StrEnum):
    PREFLIGHT = "PREFLIGHT"
    APPLY = "APPLY"


class RollbackTransitionPreflightOutcome(StrEnum):
    PREFLIGHT_PASSED = "PREFLIGHT_PASSED"
    PREFLIGHT_BLOCKED = "PREFLIGHT_BLOCKED"


class RollbackTransitionReviewDecision(StrEnum):
    CONFIRM = "CONFIRM"
    DISPUTE = "DISPUTE"
    ACK = "ACK"


class RollbackTransitionPersistenceStatus(StrEnum):
    APPLY_BLOCKED = "APPLY_BLOCKED"
    APPLIED_UNREVIEWED = "APPLIED_UNREVIEWED"
    APPLIED_ACKNOWLEDGED = "APPLIED_ACKNOWLEDGED"
    APPLIED_DISPUTED = "APPLIED_DISPUTED"
    CONFIRM_ROLLBACK_CANDIDATE = "CONFIRM_ROLLBACK_CANDIDATE"


class RollbackTransitionPreflightEvidence(BaseModel):
    """P9B-native record of a P9A preflight, which writes nothing by design."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    preflight_id: str = Field(pattern=r"^RTPE-[0-9a-f]{24}$")
    schema_version: str = ROLLBACK_TRANSITION_PERSISTENCE_SCHEMA_VERSION
    outcome: RollbackTransitionPreflightOutcome
    authorization_id: str = Field(pattern=r"^RRAE-[0-9a-f]{24}$")
    authorization_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate_id: str = Field(pattern=r"^DMRC-[0-9a-f]{24}$")
    summary_id: str = Field(pattern=r"^CDMS-[0-9a-f]{24}$")
    source_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    adoption_id: str = Field(pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    applier_operator_name: str = Field(min_length=1, max_length=120)
    observed_activation_state: RankingRolloutActivationState
    observed_output_mode: RankingRolloutOutputMode
    activation_binding_verified: bool
    authorization_still_authorized: bool
    authorization_within_ttl: bool
    source_state_ok: bool
    applier_is_approver: bool
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: Literal[0] = 0
    transition_applied: Literal[False] = False
    rollback_executed: Literal[False] = False
    rollback_execution_allowed: Literal[False] = False
    ranking_application_allowed: Literal[False] = False
    ranking_replacement_allowed: Literal[False] = False
    candidate_selection_replacement_allowed: Literal[False] = False
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("applier_operator_name")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("applier_operator_name must not be blank")
        return value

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
    def validate_evidence(self) -> "RollbackTransitionPreflightEvidence":
        all_checks_pass = (
            self.activation_binding_verified
            and self.authorization_still_authorized
            and self.authorization_within_ttl
            and self.source_state_ok
            and self.applier_is_approver
        )
        passed = self.outcome is RollbackTransitionPreflightOutcome.PREFLIGHT_PASSED
        if passed != all_checks_pass:
            raise ValueError("preflight outcome must match its individual checks")
        fingerprint = rollback_transition_preflight_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("rollback transition preflight fingerprint mismatch")
        if self.preflight_id != "RTPE-" + fingerprint[:24]:
            raise ValueError("rollback transition preflight ID mismatch")
        return self


class RollbackTransitionReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^RTRR-[0-9a-f]{24}$")
    schema_version: str = ROLLBACK_TRANSITION_PERSISTENCE_SCHEMA_VERSION
    apply_id: str = Field(pattern=r"^RTAE-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: RollbackTransitionReviewDecision
    reason: str = Field(min_length=1, max_length=500)
    reviewed_at: datetime

    @field_validator("operator_name", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("operator_name and reason are required")
        return value

    @field_validator("reviewed_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("reviewed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_identifier(self) -> "RollbackTransitionReview":
        expected = "RTRR-" + rollback_transition_review_fingerprint(self)[:24]
        if self.review_id != expected:
            raise ValueError("rollback transition review ID mismatch")
        return self


class ConfirmRollbackReviewCandidate(BaseModel):
    """Analysis-only proposal to run the P8U ``CONFIRM_ROLLBACK`` action.

    Binds to the applied ``ROLLBACK_REQUESTED`` transition and the CONFIRM review
    that raised it. It grants no authority: ``rollback_execution_allowed``,
    ``executed`` and ``transition_applied`` stay pinned false because P9B never
    applies the transition and never executes a system rollback.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    confirm_candidate_id: str = Field(pattern=r"^CRCC-[0-9a-f]{24}$")
    schema_version: str = ROLLBACK_TRANSITION_PERSISTENCE_SCHEMA_VERSION
    apply_id: str = Field(pattern=r"^RTAE-[0-9a-f]{24}$")
    authorization_id: str = Field(pattern=r"^RRAE-[0-9a-f]{24}$")
    monitoring_candidate_id: str = Field(pattern=r"^DMRC-[0-9a-f]{24}$")
    summary_id: str = Field(pattern=r"^CDMS-[0-9a-f]{24}$")
    source_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    adoption_id: str = Field(pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    confirm_review_id: str = Field(pattern=r"^RTRR-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    reason_codes: list[str] = Field(min_length=1)
    proposed_action: Literal["CONFIRM_ROLLBACK"] = "CONFIRM_ROLLBACK"
    from_state: Literal["ROLLBACK_REQUESTED"] = "ROLLBACK_REQUESTED"
    to_state: Literal["ROLLED_BACK"] = "ROLLED_BACK"
    rollback_execution_allowed: Literal[False] = False
    ranking_replacement_allowed: Literal[False] = False
    candidate_selection_replacement_allowed: Literal[False] = False
    transition_applied: Literal[False] = False
    executed: Literal[False] = False
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("reason_codes must not be empty")
        return normalized

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_candidate(self) -> "ConfirmRollbackReviewCandidate":
        if self.proposed_action != CONFIRM_ACTION:
            raise ValueError("proposed_action must be the P8U CONFIRM_ROLLBACK action")
        if self.from_state != CONFIRM_FROM_STATE or self.to_state != CONFIRM_TO_STATE:
            raise ValueError("confirm candidate must bind the P8U transition states")
        fingerprint = confirm_rollback_candidate_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("confirm rollback candidate fingerprint mismatch")
        if self.confirm_candidate_id != "CRCC-" + fingerprint[:24]:
            raise ValueError("confirm rollback candidate ID mismatch")
        return self


class RollbackTransitionPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    apply_id: str = Field(pattern=r"^RTAE-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    apply_mode: RollbackTransitionApplyMode
    source_status: str
    lineage_row_count: int = Field(ge=0)
    stored: bool
    idempotent: bool


class PreflightPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    preflight_id: str = Field(pattern=r"^RTPE-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    outcome: RollbackTransitionPreflightOutcome
    stored: bool
    idempotent: bool


class StoredRollbackTransitionApply(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: RollbackTransitionApplyEvidence
    apply_mode: RollbackTransitionApplyMode
    lineage: list[RankingRolloutActivationTransitionEvidence] = Field(
        default_factory=list
    )
    reviews: list[RollbackTransitionReview] = Field(default_factory=list)
    confirm_candidates: list[ConfirmRollbackReviewCandidate] = Field(
        default_factory=list
    )
    evidence_status: RollbackTransitionPersistenceStatus
    persisted_at: datetime


# ---------------------------------------------------------------------------
# Preflight evidence builder (P9A stays unmodified)
# ---------------------------------------------------------------------------

_PREFLIGHT_PLACEHOLDER_ID = "RTPE-" + "0" * 24
_PLACEHOLDER_FP = "0" * 64


def build_rollback_transition_preflight_evidence(
    authorization: RequestRollbackAuthorizationEvidence,
    preflight,
    *,
    applier_operator_name: str,
    now: datetime,
) -> RollbackTransitionPreflightEvidence:
    """Turn a P9A ``RollbackTransitionPreflight`` into a persistable record."""
    outcome = (
        RollbackTransitionPreflightOutcome.PREFLIGHT_BLOCKED
        if preflight.blocked
        else RollbackTransitionPreflightOutcome.PREFLIGHT_PASSED
    )
    draft = RollbackTransitionPreflightEvidence.model_construct(
        preflight_id=_PREFLIGHT_PLACEHOLDER_ID,
        outcome=outcome,
        authorization_id=authorization.authorization_id,
        authorization_fingerprint=authorization.output_fingerprint,
        candidate_id=authorization.candidate_id,
        summary_id=authorization.summary_id,
        source_transition_id=authorization.activation_transition_id,
        adoption_id=authorization.adoption_id,
        source_gate_id=authorization.source_gate_id,
        applier_operator_name=applier_operator_name.strip(),
        observed_activation_state=preflight.observed_state,
        observed_output_mode=preflight.observed_output_mode,
        activation_binding_verified=preflight.binding_verified,
        authorization_still_authorized=preflight.still_authorized,
        authorization_within_ttl=preflight.within_ttl,
        source_state_ok=preflight.source_state_ok,
        applier_is_approver=preflight.applier_is_approver,
        reason_codes=sorted(preflight.reason_codes),
        missing_inputs=sorted(set(preflight.missing_inputs)),
        generated_at=now,
        output_fingerprint=_PLACEHOLDER_FP,
    )
    fingerprint = rollback_transition_preflight_fingerprint(draft)
    data = draft.model_dump(mode="python")
    data["preflight_id"] = "RTPE-" + fingerprint[:24]
    data["output_fingerprint"] = fingerprint
    return RollbackTransitionPreflightEvidence.model_validate(data)


# ---------------------------------------------------------------------------
# Column helpers
# ---------------------------------------------------------------------------

def rollback_transition_apply_columns(
    evidence: RollbackTransitionApplyEvidence,
) -> dict[str, Any]:
    return {
        "apply_id": evidence.apply_id,
        "schema_version": evidence.schema_version,
        "status": evidence.status.value,
        "authorization_id": evidence.authorization_id,
        "authorization_fingerprint": evidence.authorization_fingerprint,
        "candidate_id": evidence.candidate_id,
        "summary_id": evidence.summary_id,
        "source_transition_id": evidence.source_transition_id,
        "adoption_id": evidence.adoption_id,
        "source_gate_id": evidence.source_gate_id,
        "applied_transition_id": evidence.applied_transition_id,
        "applier_operator_name": evidence.applier_operator_name,
        "observed_activation_state": evidence.observed_activation_state.value,
        "observed_output_mode": evidence.observed_output_mode.value,
        "resulting_activation_state": (
            evidence.resulting_activation_state.value
            if evidence.resulting_activation_state
            else None
        ),
        "resulting_output_mode": (
            evidence.resulting_output_mode.value if evidence.resulting_output_mode else None
        ),
        "activation_binding_verified": evidence.activation_binding_verified,
        "authorization_still_authorized": evidence.authorization_still_authorized,
        "authorization_within_ttl": evidence.authorization_within_ttl,
        "transition_applied": evidence.transition_applied,
        "authorization_expires_at": evidence.authorization_expires_at,
        "output_fingerprint": evidence.output_fingerprint,
    }


def rollback_transition_lineage_columns(
    transition: RankingRolloutActivationTransitionEvidence,
) -> dict[str, Any]:
    return {
        "sequence_index": transition.sequence_index,
        "transition_id": transition.transition_id,
        "previous_transition_id": transition.previous_transition_id,
        "action": transition.action.value,
        "from_state": transition.from_state.value,
        "to_state": transition.to_state.value,
        "output_mode": transition.output_mode.value,
        "source_gate_id": transition.source_gate_id,
        "adoption_id": transition.adoption_id,
        "transition_fingerprint": transition.output_fingerprint,
    }


def rollback_transition_preflight_columns(
    evidence: RollbackTransitionPreflightEvidence,
) -> dict[str, Any]:
    return {
        "preflight_id": evidence.preflight_id,
        "schema_version": evidence.schema_version,
        "outcome": evidence.outcome.value,
        "authorization_id": evidence.authorization_id,
        "authorization_fingerprint": evidence.authorization_fingerprint,
        "candidate_id": evidence.candidate_id,
        "summary_id": evidence.summary_id,
        "source_transition_id": evidence.source_transition_id,
        "adoption_id": evidence.adoption_id,
        "source_gate_id": evidence.source_gate_id,
        "applier_operator_name": evidence.applier_operator_name,
        "observed_activation_state": evidence.observed_activation_state.value,
        "observed_output_mode": evidence.observed_output_mode.value,
        "activation_binding_verified": evidence.activation_binding_verified,
        "authorization_still_authorized": evidence.authorization_still_authorized,
        "authorization_within_ttl": evidence.authorization_within_ttl,
        "source_state_ok": evidence.source_state_ok,
        "applier_is_approver": evidence.applier_is_approver,
        "output_fingerprint": evidence.output_fingerprint,
    }


def confirm_rollback_candidate_columns(
    candidate: ConfirmRollbackReviewCandidate,
) -> dict[str, Any]:
    return {
        "confirm_candidate_id": candidate.confirm_candidate_id,
        "apply_id": candidate.apply_id,
        "authorization_id": candidate.authorization_id,
        "monitoring_candidate_id": candidate.monitoring_candidate_id,
        "summary_id": candidate.summary_id,
        "source_transition_id": candidate.source_transition_id,
        "adoption_id": candidate.adoption_id,
        "source_gate_id": candidate.source_gate_id,
        "confirm_review_id": candidate.confirm_review_id,
        "operator_name": candidate.operator_name,
        "reason_codes": list(candidate.reason_codes),
        "proposed_action": candidate.proposed_action,
        "from_state": candidate.from_state,
        "to_state": candidate.to_state,
        "rollback_execution_allowed": candidate.rollback_execution_allowed,
        "ranking_replacement_allowed": candidate.ranking_replacement_allowed,
        "candidate_selection_replacement_allowed": (
            candidate.candidate_selection_replacement_allowed
        ),
        "transition_applied": candidate.transition_applied,
        "executed": candidate.executed,
        "output_fingerprint": candidate.output_fingerprint,
    }


def rollback_transition_storage_payload(
    evidence: RollbackTransitionApplyEvidence,
) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def rollback_transition_from_storage_payload(
    payload: dict[str, Any],
) -> RollbackTransitionApplyEvidence:
    return RollbackTransitionApplyEvidence.model_validate(_jsonable(dict(payload)))


def rollback_transition_lineage_from_storage_payload(
    payload: dict[str, Any],
) -> RankingRolloutActivationTransitionEvidence:
    return RankingRolloutActivationTransitionEvidence.model_validate(
        _jsonable(dict(payload))
    )


# The P9A apply evidence pins 24 no-execution flags to false. ``transition_applied``
# is NOT one of them: P9A may set it true when the P8U journal advanced.
_FALSE_FLAG_KEYS = (
    "rollback_executed",
    "rollback_execution_allowed",
    "ranking_application_allowed",
    "ranking_replacement_allowed",
    "candidate_selection_replacement_allowed",
    "adopted_ranking_authoritative",
    "target_weight_replacement_allowed",
    "virtual_execution_allowed",
    "order_submission_allowed",
    "hashkey_allowed",
    "signing_allowed",
    "cash_order_allowed",
    "oms_submit_allowed",
    "submitted",
    "order_endpoint_called",
    "signing_endpoint_called",
    "cash_order_endpoint_called",
    "oms_submit_attempted",
    "live_auto_enabled",
    "kis_real_order_enabled",
    "kis_path_allowed",
    "order_intent_allowed",
    "paper_order_allowed",
    "oms_draft_allowed",
)


def rollback_transition_false_flags(
    evidence: RollbackTransitionApplyEvidence,
) -> dict[str, bool]:
    return {key: getattr(evidence, key) for key in _FALSE_FLAG_KEYS}


def rollback_transition_review_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault("schema_version", ROLLBACK_TRANSITION_PERSISTENCE_SCHEMA_VERSION)
    payload.pop("review_id", None)
    return paper_fingerprint(payload)


def rollback_transition_preflight_fingerprint(
    value: BaseModel | dict[str, Any],
) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault("schema_version", ROLLBACK_TRANSITION_PERSISTENCE_SCHEMA_VERSION)
    for key in ("preflight_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(payload)


def confirm_rollback_candidate_fingerprint(
    value: BaseModel | dict[str, Any],
) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault("schema_version", ROLLBACK_TRANSITION_PERSISTENCE_SCHEMA_VERSION)
    for key in ("confirm_candidate_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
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
