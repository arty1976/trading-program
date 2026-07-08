"""P9E persistence and review models for P9D confirm transition-apply evidence.

P9E persists the P9D ``ConfirmTransitionApplyEvidence`` (``CTAE-``) to an
append-only store together with two lineages:

* the P8U ``CRAT`` transition chain that produced the ``ROLLED_BACK`` head, and
* the P9C ``CFAA`` authorization action chain that permitted it.

It then records post-close operator ACK / DISPUTE reviews and reports one of three
terminal statuses: ``ROLLBACK_CHAIN_CLOSED``, ``CLOSE_BLOCKED``, ``CLOSE_DISPUTED``.

The whole rollback chain is carried through and re-verified here: ``CFAE`` ->
``CRCC`` -> ``RTAE`` -> ``RRAE`` -> ``DMRC`` -> ``CDMS``. No P9E path executes a
system rollback, applies a further P8U transition, or replaces the production P5C
candidate ranking.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    ConfirmAuthorizationActionEvidence,
)
from backend.portfolio.factor_candidate_confirm_transition_models import (
    ConfirmTransitionApplyEvidence,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationTransitionEvidence,
)


CONFIRM_TRANSITION_PERSISTENCE_SCHEMA_VERSION = "p9e.v1"


class ConfirmTransitionReviewDecision(StrEnum):
    ACK = "ACK"
    DISPUTE = "DISPUTE"


class ConfirmTransitionPersistenceStatus(StrEnum):
    """Terminal statuses of the rollback chain. There is no further proposal."""

    ROLLBACK_CHAIN_CLOSED = "ROLLBACK_CHAIN_CLOSED"
    CLOSE_BLOCKED = "CLOSE_BLOCKED"
    CLOSE_DISPUTED = "CLOSE_DISPUTED"


class ConfirmTransitionReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^CTRR-[0-9a-f]{24}$")
    schema_version: str = CONFIRM_TRANSITION_PERSISTENCE_SCHEMA_VERSION
    apply_id: str = Field(pattern=r"^CTAE-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: ConfirmTransitionReviewDecision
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
    def validate_identifier(self) -> "ConfirmTransitionReview":
        expected = "CTRR-" + confirm_transition_review_fingerprint(self)[:24]
        if self.review_id != expected:
            raise ValueError("confirm transition review ID mismatch")
        return self


class ConfirmTransitionPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    apply_id: str = Field(pattern=r"^CTAE-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    transition_lineage_row_count: int = Field(ge=0)
    authorization_lineage_row_count: int = Field(ge=0)
    stored: bool
    idempotent: bool


class StoredConfirmTransitionApply(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: ConfirmTransitionApplyEvidence
    transition_lineage: list[RankingRolloutActivationTransitionEvidence] = Field(
        default_factory=list
    )
    authorization_lineage: list[ConfirmAuthorizationActionEvidence] = Field(
        default_factory=list
    )
    reviews: list[ConfirmTransitionReview] = Field(default_factory=list)
    evidence_status: ConfirmTransitionPersistenceStatus
    persisted_at: datetime


# ---------------------------------------------------------------------------
# Carry-through: every id the rollback chain threaded from P8Y to P9D.
# ---------------------------------------------------------------------------

CARRY_THROUGH_KEYS = (
    "authorization_id",          # P9C CFAE
    "confirm_candidate_id",      # P9B CRCC
    "source_apply_id",           # P9A RTAE
    "request_authorization_id",  # P8Z RRAE
    "monitoring_candidate_id",   # P8Y DMRC
    "summary_id",                # P8X CDMS
)


def confirm_transition_carry_through(
    evidence: ConfirmTransitionApplyEvidence,
) -> dict[str, str]:
    return {key: getattr(evidence, key) for key in CARRY_THROUGH_KEYS}


# ---------------------------------------------------------------------------
# Column helpers
# ---------------------------------------------------------------------------

def confirm_transition_apply_columns(
    evidence: ConfirmTransitionApplyEvidence,
) -> dict[str, Any]:
    return {
        "apply_id": evidence.apply_id,
        "schema_version": evidence.schema_version,
        "status": evidence.status.value,
        "authorization_id": evidence.authorization_id,
        "authorization_fingerprint": evidence.authorization_fingerprint,
        "confirm_candidate_id": evidence.confirm_candidate_id,
        "candidate_fingerprint": evidence.candidate_fingerprint,
        "source_apply_id": evidence.source_apply_id,
        "request_authorization_id": evidence.request_authorization_id,
        "monitoring_candidate_id": evidence.monitoring_candidate_id,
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
        "confirm_candidate_still_valid": evidence.confirm_candidate_still_valid,
        "transition_applied": evidence.transition_applied,
        "authorization_expires_at": evidence.authorization_expires_at,
        "output_fingerprint": evidence.output_fingerprint,
    }


def confirm_transition_lineage_columns(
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


def confirm_authorization_lineage_columns(
    action: ConfirmAuthorizationActionEvidence,
) -> dict[str, Any]:
    return {
        "sequence_index": action.sequence_index,
        "action_id": action.action_id,
        "previous_action_id": action.previous_action_id,
        "confirm_candidate_id": action.confirm_candidate_id,
        "candidate_fingerprint": action.candidate_fingerprint,
        "action": action.operator_action.action.value,
        "operator_name": action.operator_action.operator_name,
        "reason": action.operator_action.reason,
        "recorded_at": action.operator_action.recorded_at,
        "action_fingerprint": action.output_fingerprint,
    }


def confirm_transition_storage_payload(
    evidence: ConfirmTransitionApplyEvidence,
) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def confirm_transition_from_storage_payload(
    payload: dict[str, Any],
) -> ConfirmTransitionApplyEvidence:
    return ConfirmTransitionApplyEvidence.model_validate(_jsonable(dict(payload)))


def confirm_transition_lineage_from_storage_payload(
    payload: dict[str, Any],
) -> RankingRolloutActivationTransitionEvidence:
    return RankingRolloutActivationTransitionEvidence.model_validate(
        _jsonable(dict(payload))
    )


def confirm_authorization_lineage_from_storage_payload(
    payload: dict[str, Any],
) -> ConfirmAuthorizationActionEvidence:
    return ConfirmAuthorizationActionEvidence.model_validate(_jsonable(dict(payload)))


# The P9D apply evidence pins 24 no-execution flags to false. ``transition_applied``
# is NOT one of them: P9D may set it true when the P8U journal advanced.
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


def confirm_transition_false_flags(
    evidence: ConfirmTransitionApplyEvidence,
) -> dict[str, bool]:
    return {key: getattr(evidence, key) for key in _FALSE_FLAG_KEYS}


def confirm_transition_review_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault("schema_version", CONFIRM_TRANSITION_PERSISTENCE_SCHEMA_VERSION)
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
