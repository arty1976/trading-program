"""P9L new-rollout-cycle readiness gate evidence and persistence models.

P9L is the readiness judgment that fires *after* one rollback/reset cycle has been
fully closed. It fresh-reads four upstream sources and decides whether the system
may proceed to a future, separately authorized rollout-start phase (P9M):

* P9J ``RESET_CYCLE_CLOSED`` persistence status (the applied P9I RESET),
* P9K RESET authorization persistence/audit status (the P9H ``RSAE`` + ``RSAA``),
* P9E ``ROLLBACK_CHAIN_CLOSED`` status (the P9D close of the rollback chain), and
* the live P8U activation journal head (must be ``DISABLED`` / ``NONE`` at RESET).

A ``NEW_ROLLOUT_READY_CANDIDATE`` result is *only* a readiness candidate. It is
never authorization to ``ARM_DRY_RUN``, ``ACTIVATE_SHADOW``, replace ranking or
candidate selection, or submit an order. Every execution / ranking / order / OMS /
KIS / broker flag is pinned false and ``network_calls`` is zero, at the model and
the database boundary alike.

Status priority (deterministic, documented convention):

1. ``NEW_ROLLOUT_READINESS_BLOCKED`` -- a source structural / replay / binding /
   carry-through failure, a blocked upstream close, an ungranted authorization, or
   an authorization that was invalid at P9I apply time.
2. ``NEW_ROLLOUT_READINESS_DISPUTED`` -- an explicit operator DISPUTE, a disputed
   upstream close (P9J / P9E), or a post-evidence RESET authorization
   REJECT / WITHDRAW.
3. ``NEW_ROLLOUT_READY_CANDIDATE`` -- clean source state.

A RESET authorization that expired only *after* a valid P9I application does not
by itself block readiness (``authorization_currently_expired`` is informational);
a post-evidence WITHDRAW / REJECT fails closed as DISPUTED even so.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_confirm_transition_persistence_models import (
    ConfirmTransitionPersistenceStatus,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_reset_transition_persistence_models import (
    ResetTransitionPersistenceStatus,
)


NEW_ROLLOUT_READINESS_SCHEMA_VERSION = "p9l.v1"

# The P8U head the readiness gate requires: RESET has been applied.
REQUIRED_ACTIVATION_STATE = RankingRolloutActivationState.DISABLED
REQUIRED_OUTPUT_MODE = RankingRolloutOutputMode.NONE

# Flags that must stay false everywhere in a P9L payload.
NEW_ROLLOUT_FALSE_FLAG_KEYS = (
    "new_rollout_started",
    "transition_applied",
    "reset_applied",
    "dry_run_armed",
    "shadow_activated",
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
)


class NewRolloutReadinessStatus(StrEnum):
    NEW_ROLLOUT_READY_CANDIDATE = "NEW_ROLLOUT_READY_CANDIDATE"
    NEW_ROLLOUT_READINESS_BLOCKED = "NEW_ROLLOUT_READINESS_BLOCKED"
    NEW_ROLLOUT_READINESS_DISPUTED = "NEW_ROLLOUT_READINESS_DISPUTED"


class NewRolloutReadinessReviewDecision(StrEnum):
    ACK = "ACK"
    DISPUTE = "DISPUTE"


class NewRolloutReadinessLineageType(StrEnum):
    """Normalized upstream source lineage recorded alongside the readiness row."""

    P9J_RESET_CLOSE = "P9J_RESET_CLOSE"
    P9I_RESET_APPLY = "P9I_RESET_APPLY"
    P9K_RESET_AUTHORIZATION = "P9K_RESET_AUTHORIZATION"
    P9E_ROLLBACK_CLOSE = "P9E_ROLLBACK_CLOSE"
    P9C_CONFIRM_AUTHORIZATION = "P9C_CONFIRM_AUTHORIZATION"
    P9B_CONFIRM_CANDIDATE = "P9B_CONFIRM_CANDIDATE"
    P9A_ROLLBACK_APPLY = "P9A_ROLLBACK_APPLY"
    P8Z_REQUEST_AUTHORIZATION = "P8Z_REQUEST_AUTHORIZATION"
    P8Y_MONITORING_CANDIDATE = "P8Y_MONITORING_CANDIDATE"
    P8X_MONITORING_SUMMARY = "P8X_MONITORING_SUMMARY"
    P8U_RESET_TRANSITION = "P8U_RESET_TRANSITION"
    P8U_CONFIRM_TRANSITION = "P8U_CONFIRM_TRANSITION"


# Ordered upstream lineage the readiness evidence threads through.
NEW_ROLLOUT_LINEAGE_SEQUENCE = (
    NewRolloutReadinessLineageType.P9J_RESET_CLOSE,
    NewRolloutReadinessLineageType.P9I_RESET_APPLY,
    NewRolloutReadinessLineageType.P9K_RESET_AUTHORIZATION,
    NewRolloutReadinessLineageType.P9E_ROLLBACK_CLOSE,
    NewRolloutReadinessLineageType.P9C_CONFIRM_AUTHORIZATION,
    NewRolloutReadinessLineageType.P9B_CONFIRM_CANDIDATE,
    NewRolloutReadinessLineageType.P9A_ROLLBACK_APPLY,
    NewRolloutReadinessLineageType.P8Z_REQUEST_AUTHORIZATION,
    NewRolloutReadinessLineageType.P8Y_MONITORING_CANDIDATE,
    NewRolloutReadinessLineageType.P8X_MONITORING_SUMMARY,
    NewRolloutReadinessLineageType.P8U_CONFIRM_TRANSITION,
    NewRolloutReadinessLineageType.P8U_RESET_TRANSITION,
)


class NewRolloutReadinessObservation(BaseModel):
    """Fresh facts read from the four sources at record or status-evaluation time.

    Transient (never persisted on its own row); the readiness evidence snapshots a
    copy and the repository rebuilds it from fresh sources to re-derive status.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    structural_ok: bool
    reset_cycle_status: ResetTransitionPersistenceStatus
    rollback_chain_close_status: ConfirmTransitionPersistenceStatus
    authorization_granted: bool
    authorization_snapshot_verified: bool
    authorization_valid_at_apply: bool
    authorization_currently_expired: bool
    authorization_revoked_after_evidence: bool
    revoking_action_id: str | None = None
    revoking_action_type: str | None = None
    activation_binding_verified: bool
    reset_replay_verified: bool
    rollback_close_replay_verified: bool
    observed_activation_state: RankingRolloutActivationState
    observed_output_mode: RankingRolloutOutputMode


class NewRolloutReadinessReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^NRRR-[0-9a-f]{24}$")
    schema_version: str = NEW_ROLLOUT_READINESS_SCHEMA_VERSION
    readiness_id: str = Field(pattern=r"^NRRE-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: NewRolloutReadinessReviewDecision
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
    def validate_identifier(self) -> "NewRolloutReadinessReview":
        expected = "NRRR-" + new_rollout_readiness_review_fingerprint(self)[:24]
        if self.review_id != expected:
            raise ValueError("new rollout readiness review ID mismatch")
        return self


class NewRolloutCycleReadinessEvidence(BaseModel):
    """Immutable readiness evidence for one cleanly-closed rollback/reset cycle."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    readiness_id: str = Field(pattern=r"^NRRE-[0-9a-f]{24}$")
    schema_version: str = NEW_ROLLOUT_READINESS_SCHEMA_VERSION
    readiness_status: NewRolloutReadinessStatus
    evaluated_at: datetime
    # -- upstream carry-through identity -----------------------------------
    reset_apply_id: str = Field(pattern=r"^RSTE-[0-9a-f]{24}$")  # P9I / P9J record
    reset_authorization_id: str = Field(pattern=r"^RSAE-[0-9a-f]{24}$")  # P9K / P9H
    rollback_close_id: str = Field(pattern=r"^CTAE-[0-9a-f]{24}$")  # P9E / P9D
    confirm_authorization_id: str = Field(pattern=r"^CFAE-[0-9a-f]{24}$")  # P9C
    confirm_candidate_id: str = Field(pattern=r"^CRCC-[0-9a-f]{24}$")  # P9B
    rollback_apply_id: str = Field(pattern=r"^RTAE-[0-9a-f]{24}$")  # P9A
    request_authorization_id: str = Field(pattern=r"^RRAE-[0-9a-f]{24}$")  # P8Z
    monitoring_candidate_id: str = Field(pattern=r"^DMRC-[0-9a-f]{24}$")  # P8Y
    summary_id: str = Field(pattern=r"^CDMS-[0-9a-f]{24}$")  # P8X
    reset_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )  # P9I RESET CRAT (None when RESET was not applied)
    confirm_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")  # P9D CONFIRM CRAT
    source_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")  # pre-confirm CRAT
    adoption_id: str = Field(pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    # -- observed live P8U head --------------------------------------------
    observed_activation_state: RankingRolloutActivationState
    observed_output_mode: RankingRolloutOutputMode
    # -- fresh source snapshot at record time ------------------------------
    reset_cycle_status: ResetTransitionPersistenceStatus
    rollback_chain_close_status: ConfirmTransitionPersistenceStatus
    authorization_snapshot_verified: bool
    authorization_valid_at_apply: bool
    authorization_currently_expired: bool
    authorization_revoked_after_evidence: bool
    revoking_action_id: str | None = Field(default=None, pattern=r"^RSAA-[0-9a-f]{24}$")
    revoking_action_type: str | None = Field(default=None, max_length=20)
    activation_binding_verified: bool
    reset_replay_verified: bool
    rollback_close_replay_verified: bool
    new_rollout_ready_candidate: bool
    readiness_reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: int = Field(default=0, ge=0, le=0)
    # No new rollout is started and no downstream execution is ever permitted.
    new_rollout_started: bool = False
    transition_applied: bool = False
    reset_applied: bool = False
    dry_run_armed: bool = False
    shadow_activated: bool = False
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
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("readiness_reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("readiness_reason_codes must not be empty")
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
    def validate_evidence(self) -> "NewRolloutCycleReadinessEvidence":
        ready = (
            self.readiness_status is NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE
        )
        if ready != self.new_rollout_ready_candidate:
            raise ValueError(
                "new_rollout_ready_candidate must match a READY_CANDIDATE status"
            )
        # A blocked / disputed record can never claim to be a ready candidate.
        if not ready and self.new_rollout_ready_candidate:
            raise ValueError("only READY_CANDIDATE evidence may be a ready candidate")

        if self.authorization_revoked_after_evidence != (
            self.revoking_action_id is not None
        ):
            raise ValueError("revoking_action_id required iff revoked after evidence")
        if (self.revoking_action_id is None) != (self.revoking_action_type is None):
            raise ValueError("revoking_action_id and type must be set together")
        if self.revoking_action_type is not None and self.revoking_action_type not in (
            "REJECT",
            "WITHDRAW",
        ):
            raise ValueError("revoking_action_type must be REJECT or WITHDRAW")

        if ready:
            if self.reset_transition_id is None:
                raise ValueError("a ready candidate requires an applied RESET transition")
            if self.observed_activation_state is not REQUIRED_ACTIVATION_STATE:
                raise ValueError("a ready candidate requires an observed DISABLED state")
            if self.observed_output_mode is not REQUIRED_OUTPUT_MODE:
                raise ValueError("a ready candidate requires an observed NONE output")
            if not (
                self.authorization_snapshot_verified
                and self.authorization_valid_at_apply
                and self.activation_binding_verified
                and self.reset_replay_verified
                and self.rollback_close_replay_verified
            ):
                raise ValueError("a ready candidate requires every check verified")
            if self.authorization_revoked_after_evidence:
                raise ValueError("a ready candidate cannot be revoked after evidence")
            if (
                self.reset_cycle_status
                is not ResetTransitionPersistenceStatus.RESET_CYCLE_CLOSED
            ):
                raise ValueError("a ready candidate requires a closed RESET cycle")
            if (
                self.rollback_chain_close_status
                is not ConfirmTransitionPersistenceStatus.ROLLBACK_CHAIN_CLOSED
            ):
                raise ValueError("a ready candidate requires a closed rollback chain")

        fingerprint = new_rollout_readiness_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("new rollout readiness fingerprint mismatch")
        if self.readiness_id != "NRRE-" + fingerprint[:24]:
            raise ValueError("new rollout readiness ID mismatch")
        return self


class NewRolloutReadinessPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    readiness_id: str = Field(pattern=r"^NRRE-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    lineage_row_count: int = Field(ge=0)
    stored: bool
    idempotent: bool


class NewRolloutReadinessLineageEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sequence_index: int = Field(ge=0)
    lineage_type: NewRolloutReadinessLineageType
    lineage_id: str = Field(min_length=1, max_length=64)
    fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    previous_lineage_id: str | None = Field(default=None, max_length=64)


class StoredNewRolloutReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: NewRolloutCycleReadinessEvidence
    lineage: list[NewRolloutReadinessLineageEntry] = Field(default_factory=list)
    reviews: list[NewRolloutReadinessReview] = Field(default_factory=list)
    evidence_status: NewRolloutReadinessStatus
    persisted_at: datetime


# ---------------------------------------------------------------------------
# Carry-through: every upstream id the readiness evidence threads.
# ---------------------------------------------------------------------------

NEW_ROLLOUT_CARRY_THROUGH_KEYS = (
    "reset_apply_id",
    "reset_authorization_id",
    "rollback_close_id",
    "confirm_authorization_id",
    "confirm_candidate_id",
    "rollback_apply_id",
    "request_authorization_id",
    "monitoring_candidate_id",
    "summary_id",
    "reset_transition_id",
    "confirm_transition_id",
    "source_transition_id",
    "adoption_id",
    "source_gate_id",
)


def new_rollout_readiness_columns(
    evidence: NewRolloutCycleReadinessEvidence,
) -> dict[str, Any]:
    return {
        "readiness_id": evidence.readiness_id,
        "schema_version": evidence.schema_version,
        "readiness_status": evidence.readiness_status.value,
        "reset_apply_id": evidence.reset_apply_id,
        "reset_authorization_id": evidence.reset_authorization_id,
        "rollback_close_id": evidence.rollback_close_id,
        "confirm_authorization_id": evidence.confirm_authorization_id,
        "confirm_candidate_id": evidence.confirm_candidate_id,
        "rollback_apply_id": evidence.rollback_apply_id,
        "request_authorization_id": evidence.request_authorization_id,
        "monitoring_candidate_id": evidence.monitoring_candidate_id,
        "summary_id": evidence.summary_id,
        "reset_transition_id": evidence.reset_transition_id,
        "confirm_transition_id": evidence.confirm_transition_id,
        "source_transition_id": evidence.source_transition_id,
        "adoption_id": evidence.adoption_id,
        "source_gate_id": evidence.source_gate_id,
        "observed_activation_state": evidence.observed_activation_state.value,
        "observed_output_mode": evidence.observed_output_mode.value,
        "reset_cycle_status": evidence.reset_cycle_status.value,
        "rollback_chain_close_status": evidence.rollback_chain_close_status.value,
        "authorization_snapshot_verified": evidence.authorization_snapshot_verified,
        "authorization_valid_at_apply": evidence.authorization_valid_at_apply,
        "authorization_currently_expired": evidence.authorization_currently_expired,
        "authorization_revoked_after_evidence": (
            evidence.authorization_revoked_after_evidence
        ),
        "revoking_action_id": evidence.revoking_action_id,
        "revoking_action_type": evidence.revoking_action_type,
        "activation_binding_verified": evidence.activation_binding_verified,
        "reset_replay_verified": evidence.reset_replay_verified,
        "rollback_close_replay_verified": evidence.rollback_close_replay_verified,
        "new_rollout_ready_candidate": evidence.new_rollout_ready_candidate,
        "output_fingerprint": evidence.output_fingerprint,
    }


def new_rollout_readiness_lineage_columns(
    entry: NewRolloutReadinessLineageEntry,
) -> dict[str, Any]:
    return {
        "sequence_index": entry.sequence_index,
        "lineage_type": entry.lineage_type.value,
        "lineage_id": entry.lineage_id,
        "fingerprint": entry.fingerprint,
        "previous_lineage_id": entry.previous_lineage_id,
    }


def new_rollout_readiness_false_flags(
    evidence: NewRolloutCycleReadinessEvidence,
) -> dict[str, bool]:
    return {key: getattr(evidence, key) for key in NEW_ROLLOUT_FALSE_FLAG_KEYS}


def new_rollout_readiness_storage_payload(
    evidence: NewRolloutCycleReadinessEvidence,
) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def new_rollout_readiness_from_storage_payload(
    payload: dict[str, Any],
) -> NewRolloutCycleReadinessEvidence:
    return NewRolloutCycleReadinessEvidence.model_validate(_jsonable(dict(payload)))


def new_rollout_readiness_fingerprint(
    value: NewRolloutCycleReadinessEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", NEW_ROLLOUT_READINESS_SCHEMA_VERSION)
    for key in ("readiness_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def new_rollout_readiness_review_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault("schema_version", NEW_ROLLOUT_READINESS_SCHEMA_VERSION)
    payload.pop("review_id", None)
    return paper_fingerprint(payload)


def new_rollout_readiness_lineage_entries(
    *,
    evidence_ids: dict[str, str | None],
    confirm_transition: RankingRolloutActivationTransitionEvidence | None,
    reset_transition: RankingRolloutActivationTransitionEvidence | None,
) -> list[NewRolloutReadinessLineageEntry]:
    """Deterministically build the normalized source lineage rows.

    ``reset_transition`` is ``None`` when RESET was never applied (a blocked P9J
    cycle); its lineage row and the reset transition id are then omitted. A
    ``confirm_transition`` that cannot be located in a drifted live journal simply
    omits its fingerprint/previous linkage.
    """

    id_by_type = {
        NewRolloutReadinessLineageType.P9J_RESET_CLOSE: evidence_ids["reset_apply_id"],
        NewRolloutReadinessLineageType.P9I_RESET_APPLY: evidence_ids["reset_apply_id"],
        NewRolloutReadinessLineageType.P9K_RESET_AUTHORIZATION: evidence_ids[
            "reset_authorization_id"
        ],
        NewRolloutReadinessLineageType.P9E_ROLLBACK_CLOSE: evidence_ids[
            "rollback_close_id"
        ],
        NewRolloutReadinessLineageType.P9C_CONFIRM_AUTHORIZATION: evidence_ids[
            "confirm_authorization_id"
        ],
        NewRolloutReadinessLineageType.P9B_CONFIRM_CANDIDATE: evidence_ids[
            "confirm_candidate_id"
        ],
        NewRolloutReadinessLineageType.P9A_ROLLBACK_APPLY: evidence_ids[
            "rollback_apply_id"
        ],
        NewRolloutReadinessLineageType.P8Z_REQUEST_AUTHORIZATION: evidence_ids[
            "request_authorization_id"
        ],
        NewRolloutReadinessLineageType.P8Y_MONITORING_CANDIDATE: evidence_ids[
            "monitoring_candidate_id"
        ],
        NewRolloutReadinessLineageType.P8X_MONITORING_SUMMARY: evidence_ids["summary_id"],
        NewRolloutReadinessLineageType.P8U_CONFIRM_TRANSITION: evidence_ids[
            "confirm_transition_id"
        ],
        NewRolloutReadinessLineageType.P8U_RESET_TRANSITION: evidence_ids[
            "reset_transition_id"
        ],
    }
    fingerprint_by_type: dict[NewRolloutReadinessLineageType, str] = {}
    previous_by_type: dict[NewRolloutReadinessLineageType, str | None] = {}
    if confirm_transition is not None:
        fingerprint_by_type[NewRolloutReadinessLineageType.P8U_CONFIRM_TRANSITION] = (
            confirm_transition.output_fingerprint
        )
        previous_by_type[NewRolloutReadinessLineageType.P8U_CONFIRM_TRANSITION] = (
            confirm_transition.previous_transition_id
        )
    if reset_transition is not None:
        fingerprint_by_type[NewRolloutReadinessLineageType.P8U_RESET_TRANSITION] = (
            reset_transition.output_fingerprint
        )
        previous_by_type[NewRolloutReadinessLineageType.P8U_RESET_TRANSITION] = (
            reset_transition.previous_transition_id
        )
    entries: list[NewRolloutReadinessLineageEntry] = []
    for index, lineage_type in enumerate(NEW_ROLLOUT_LINEAGE_SEQUENCE):
        lineage_id = id_by_type[lineage_type]
        if lineage_id is None:
            continue
        entries.append(
            NewRolloutReadinessLineageEntry(
                sequence_index=len(entries),
                lineage_type=lineage_type,
                lineage_id=lineage_id,
                fingerprint=fingerprint_by_type.get(lineage_type),
                previous_lineage_id=previous_by_type.get(lineage_type),
            )
        )
        _ = index
    return entries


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
