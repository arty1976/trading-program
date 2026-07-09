"""P9J persistence and review models for P9I RESET apply evidence.

P9J persists the P9I ``ResetTransitionApplyEvidence`` (``RSTE-``) together with:

* the P8U ``CRAT`` transition chain up to the observed or applied RESET head, and
* the P9H ``RSAA`` authorization action chain that permitted, or blocked, RESET.

It then records post-reset operator ACK / DISPUTE reviews and reports one of
three terminal statuses: ``RESET_CYCLE_CLOSED``, ``RESET_CLOSE_BLOCKED``, or
``RESET_CLOSE_DISPUTED``. This phase is persistence and audit only: it never
executes a system rollback, replaces rankings, or touches order / OMS / KIS paths.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationTransitionEvidence,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    ResetAuthorizationActionEvidence,
)
from backend.portfolio.factor_candidate_reset_transition_models import (
    ResetTransitionApplyEvidence,
)


RESET_TRANSITION_PERSISTENCE_SCHEMA_VERSION = "p9j.v1"


class ResetTransitionReviewDecision(StrEnum):
    ACK = "ACK"
    DISPUTE = "DISPUTE"


class ResetTransitionPersistenceStatus(StrEnum):
    """Terminal audit statuses for one RESET cycle."""

    RESET_CYCLE_CLOSED = "RESET_CYCLE_CLOSED"
    RESET_CLOSE_BLOCKED = "RESET_CLOSE_BLOCKED"
    RESET_CLOSE_DISPUTED = "RESET_CLOSE_DISPUTED"


class ResetTransitionReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^RSTR-[0-9a-f]{24}$")
    schema_version: str = RESET_TRANSITION_PERSISTENCE_SCHEMA_VERSION
    apply_id: str = Field(pattern=r"^RSTE-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: ResetTransitionReviewDecision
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
    def validate_identifier(self) -> "ResetTransitionReview":
        expected = "RSTR-" + reset_transition_review_fingerprint(self)[:24]
        if self.review_id != expected:
            raise ValueError("reset transition review ID mismatch")
        return self


class ResetTransitionPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    apply_id: str = Field(pattern=r"^RSTE-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    transition_lineage_row_count: int = Field(ge=0)
    authorization_lineage_row_count: int = Field(ge=0)
    stored: bool
    idempotent: bool


class StoredResetTransitionApply(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: ResetTransitionApplyEvidence
    transition_lineage: list[RankingRolloutActivationTransitionEvidence] = Field(
        default_factory=list
    )
    authorization_lineage: list[ResetAuthorizationActionEvidence] = Field(
        default_factory=list
    )
    reviews: list[ResetTransitionReview] = Field(default_factory=list)
    evidence_status: ResetTransitionPersistenceStatus
    persisted_at: datetime


# P9I carries both the RESET authorization ids and the closed rollback chain ids.
RESET_CARRY_THROUGH_KEYS = (
    "authorization_id",  # P9H RSAE
    "close_apply_id",  # P9E/P9D CTAE
    "confirm_authorization_id",  # P9C CFAE
    "confirm_candidate_id",  # P9B CRCC
    "rollback_apply_id",  # P9A RTAE
    "request_authorization_id",  # P8Z RRAE
    "monitoring_candidate_id",  # P8Y DMRC
    "summary_id",  # P8X CDMS
    "source_activation_transition_id",  # pre-confirm CRAT
    "current_activation_transition_id",  # P9D CONFIRM_ROLLBACK CRAT
    "adoption_id",  # P8U/P8T FSA
)


def reset_transition_carry_through(
    evidence: ResetTransitionApplyEvidence,
) -> dict[str, str | None]:
    payload = {key: getattr(evidence, key) for key in RESET_CARRY_THROUGH_KEYS}
    payload["source_gate_id"] = evidence.source_gate_id
    return payload


def reset_transition_apply_columns(
    evidence: ResetTransitionApplyEvidence,
) -> dict[str, Any]:
    return {
        "apply_id": evidence.apply_id,
        "schema_version": evidence.schema_version,
        "status": evidence.status.value,
        "authorization_id": evidence.authorization_id,
        "authorization_fingerprint": evidence.authorization_fingerprint,
        "close_apply_id": evidence.close_apply_id,
        "close_fingerprint": evidence.close_fingerprint,
        "confirm_authorization_id": evidence.confirm_authorization_id,
        "confirm_candidate_id": evidence.confirm_candidate_id,
        "rollback_apply_id": evidence.rollback_apply_id,
        "request_authorization_id": evidence.request_authorization_id,
        "monitoring_candidate_id": evidence.monitoring_candidate_id,
        "summary_id": evidence.summary_id,
        "source_activation_transition_id": evidence.source_activation_transition_id,
        "current_activation_transition_id": evidence.current_activation_transition_id,
        "adoption_id": evidence.adoption_id,
        "source_gate_id": evidence.source_gate_id,
        "applied_transition_id": evidence.applied_transition_id,
        "applier_operator_name": evidence.applier_operator_name,
        "approver_names": list(evidence.approver_names),
        "authorization_expires_at": evidence.authorization_expires_at,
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
        "close_still_closed": evidence.close_still_closed,
        "source_state_ok": evidence.source_state_ok,
        "head_is_confirm_rollback": evidence.head_is_confirm_rollback,
        "applier_is_approver": evidence.applier_is_approver,
        "transition_applied": evidence.transition_applied,
        "reset_applied": evidence.reset_applied,
        "output_fingerprint": evidence.output_fingerprint,
    }


def reset_transition_lineage_columns(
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


def reset_authorization_lineage_columns(
    action: ResetAuthorizationActionEvidence,
) -> dict[str, Any]:
    return {
        "sequence_index": action.sequence_index,
        "action_id": action.action_id,
        "previous_action_id": action.previous_action_id,
        "close_apply_id": action.close_apply_id,
        "close_fingerprint": action.close_fingerprint,
        "action": action.operator_action.action.value,
        "operator_name": action.operator_action.operator_name,
        "reason": action.operator_action.reason,
        "recorded_at": action.operator_action.recorded_at,
        "action_fingerprint": action.output_fingerprint,
    }


def reset_transition_storage_payload(
    evidence: ResetTransitionApplyEvidence,
) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def reset_transition_from_storage_payload(
    payload: dict[str, Any],
) -> ResetTransitionApplyEvidence:
    return ResetTransitionApplyEvidence.model_validate(_jsonable(dict(payload)))


def reset_transition_lineage_from_storage_payload(
    payload: dict[str, Any],
) -> RankingRolloutActivationTransitionEvidence:
    return RankingRolloutActivationTransitionEvidence.model_validate(
        _jsonable(dict(payload))
    )


def reset_authorization_lineage_from_storage_payload(
    payload: dict[str, Any],
) -> ResetAuthorizationActionEvidence:
    return ResetAuthorizationActionEvidence.model_validate(_jsonable(dict(payload)))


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


def reset_transition_false_flags(
    evidence: ResetTransitionApplyEvidence,
) -> dict[str, bool]:
    return {key: getattr(evidence, key) for key in _FALSE_FLAG_KEYS}


def reset_transition_review_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault("schema_version", RESET_TRANSITION_PERSISTENCE_SCHEMA_VERSION)
    payload.pop("review_id", None)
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
