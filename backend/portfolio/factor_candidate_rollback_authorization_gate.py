"""P8Z deterministic REQUEST_ROLLBACK authorization gate.

``build_rollback_authorization_action`` produces one hash-chained APPROVE /
REJECT / WITHDRAW journal row; ``evaluate_request_rollback_authorization`` replays
that journal against the live P8U activation state and the P8Y candidate binding
to decide whether an operator may now run the P8U ``REQUEST_ROLLBACK`` action.

Status resolution (fail-closed, first match wins):

1. stale/ broken binding or non-SHADOW_ACTIVE journal -> ``AUTHORIZATION_BLOCKED``
2. operator REJECT                                    -> ``AUTHORIZATION_REJECTED``
3. operator WITHDRAW                                  -> ``AUTHORIZATION_WITHDRAWN``
4. first approval older than the TTL                  -> ``AUTHORIZATION_EXPIRED``
5. quorum of distinct approvers                       -> ``REQUEST_ROLLBACK_AUTHORIZED``
6. otherwise                                          -> ``AUTHORIZATION_PENDING``

Nothing here applies the P8U transition or replaces the P5C candidate ranking.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from backend.portfolio.factor_candidate_daily_monitoring_persistence_contracts import (
    assert_rollback_candidate_safe,
)
from backend.portfolio.factor_candidate_daily_monitoring_persistence_models import (
    RankingRollbackReviewCandidate,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    RankingActivationJournalState,
)
from backend.portfolio.factor_candidate_rollback_authorization_manifest import (
    RollbackAuthorizationJournalState,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    AUTHORIZED_ACTION,
    AUTHORIZED_FROM_STATE,
    AUTHORIZED_TO_STATE,
    DEFAULT_APPROVAL_TTL_HOURS,
    REQUIRED_ACTIVATION_OUTPUT_MODE,
    REQUIRED_ACTIVATION_STATE,
    REQUIRED_APPROVAL_COUNT,
    TERMINAL_LIFECYCLES,
    RequestRollbackAuthorizationEvidence,
    RollbackAuthorizationAction,
    RollbackAuthorizationActionEvidence,
    RollbackAuthorizationLifecycle,
    RollbackAuthorizationOperatorAction,
    RollbackAuthorizationStatus,
    approval_expires_at,
    request_rollback_authorization_fingerprint,
    rollback_authorization_action_fingerprint,
    rollback_authorization_operator_fingerprint,
)


class CandidateRollbackAuthorizationBuildError(RuntimeError):
    """Raised when a P8Z authorization action cannot be built safely."""


class RollbackAuthorizationPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    required_approval_count: int = Field(default=REQUIRED_APPROVAL_COUNT, ge=2)
    approval_ttl_hours: int = Field(default=DEFAULT_APPROVAL_TTL_HOURS, ge=1)


def default_rollback_authorization_policy() -> RollbackAuthorizationPolicy:
    return RollbackAuthorizationPolicy()


def make_rollback_authorization_operator_action(
    action: RollbackAuthorizationAction,
    *,
    operator_name: str,
    reason: str,
    recorded_at: datetime,
) -> RollbackAuthorizationOperatorAction:
    base = {
        "action": action,
        "operator_name": operator_name.strip(),
        "reason": reason.strip(),
        "recorded_at": recorded_at,
    }
    return RollbackAuthorizationOperatorAction(
        **base, action_fingerprint=rollback_authorization_operator_fingerprint(base)
    )


def build_rollback_authorization_action(
    candidate: RankingRollbackReviewCandidate,
    action: RollbackAuthorizationAction,
    *,
    now: datetime,
    operator_name: str,
    reason: str,
    journal_state: RollbackAuthorizationJournalState,
    policy: RollbackAuthorizationPolicy | None = None,
    rollback_execution_requested: bool = False,
    ranking_replacement_requested: bool = False,
) -> RollbackAuthorizationActionEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateRollbackAuthorizationBuildError("P8Z_TIME_NOT_AWARE")
    if rollback_execution_requested:
        raise CandidateRollbackAuthorizationBuildError("P8Z_ROLLBACK_EXECUTION_FORBIDDEN")
    if ranking_replacement_requested:
        raise CandidateRollbackAuthorizationBuildError("P8Z_RANKING_REPLACEMENT_FORBIDDEN")
    if policy is None:
        policy = default_rollback_authorization_policy()

    try:
        assert_rollback_candidate_safe(candidate)
    except Exception as exc:
        raise CandidateRollbackAuthorizationBuildError("P8Z_CANDIDATE_UNSAFE") from exc

    if journal_state.candidate_id is not None and (
        journal_state.candidate_id != candidate.candidate_id
        or journal_state.candidate_fingerprint != candidate.output_fingerprint
    ):
        raise CandidateRollbackAuthorizationBuildError("P8Z_JOURNAL_CANDIDATE_MISMATCH")

    if journal_state.lifecycle in TERMINAL_LIFECYCLES:
        raise CandidateRollbackAuthorizationBuildError("P8Z_AUTHORIZATION_CLOSED")

    normalized_operator = operator_name.strip()
    if action is RollbackAuthorizationAction.APPROVE:
        if journal_state.lifecycle is RollbackAuthorizationLifecycle.AUTHORIZED:
            raise CandidateRollbackAuthorizationBuildError("P8Z_ALREADY_AUTHORIZED")
        if normalized_operator in journal_state.approver_names:
            raise CandidateRollbackAuthorizationBuildError("P8Z_DUPLICATE_APPROVER")
        if _is_expired(journal_state, now=now, policy=policy):
            raise CandidateRollbackAuthorizationBuildError("P8Z_AUTHORIZATION_EXPIRED")

    operator_action = make_rollback_authorization_operator_action(
        action, operator_name=normalized_operator, reason=reason, recorded_at=now
    )
    payload = {
        "sequence_index": journal_state.action_count,
        "previous_action_id": journal_state.last_action_id,
        "candidate_id": candidate.candidate_id,
        "candidate_fingerprint": candidate.output_fingerprint,
        "operator_action": operator_action,
        "reason_codes": sorted(
            {"P8Z_AUTHORIZATION_ACTION_RECORDED", f"P8Z_{action.value}"}
        ),
        "missing_inputs": [],
        "network_calls": 0,
        "kis_path_allowed": False,
        "ranking_application_allowed": False,
        "ranking_replacement_allowed": False,
        "candidate_selection_replacement_allowed": False,
        "adopted_ranking_authoritative": False,
        "target_weight_replacement_allowed": False,
        "order_intent_allowed": False,
        "paper_order_allowed": False,
        "oms_draft_allowed": False,
        "rollback_execution_allowed": False,
        "transition_applied": False,
        "rollback_executed": False,
    }
    fingerprint = rollback_authorization_action_fingerprint(payload)
    return RollbackAuthorizationActionEvidence(
        action_id="RBAA-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def evaluate_request_rollback_authorization(
    candidate: RankingRollbackReviewCandidate,
    journal_state: RollbackAuthorizationJournalState,
    activation_state: RankingActivationJournalState,
    *,
    now: datetime,
    policy: RollbackAuthorizationPolicy | None = None,
    rollback_execution_requested: bool = False,
    ranking_replacement_requested: bool = False,
) -> RequestRollbackAuthorizationEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateRollbackAuthorizationBuildError("P8Z_TIME_NOT_AWARE")
    if rollback_execution_requested:
        raise CandidateRollbackAuthorizationBuildError("P8Z_ROLLBACK_EXECUTION_FORBIDDEN")
    if ranking_replacement_requested:
        raise CandidateRollbackAuthorizationBuildError("P8Z_RANKING_REPLACEMENT_FORBIDDEN")
    if policy is None:
        policy = default_rollback_authorization_policy()

    try:
        assert_rollback_candidate_safe(candidate)
    except Exception as exc:
        raise CandidateRollbackAuthorizationBuildError("P8Z_CANDIDATE_UNSAFE") from exc

    reason_codes: set[str] = {"P8Z_AUTHORIZATION_EVALUATED"}
    missing_inputs: list[str] = []

    # The journal, if it has any rows, must belong to this exact candidate.
    journal_bound = journal_state.candidate_id is None or (
        journal_state.candidate_id == candidate.candidate_id
        and journal_state.candidate_fingerprint == candidate.output_fingerprint
    )
    if not journal_bound:
        reason_codes.add("P8Z_JOURNAL_CANDIDATE_MISMATCH")

    # Re-verify the live P8U activation state: REQUEST_ROLLBACK is only a legal
    # next transition out of SHADOW_ACTIVE / DUAL_WRITE_SHADOW.
    state_ok = (
        activation_state.current_state is REQUIRED_ACTIVATION_STATE
        and activation_state.output_mode is REQUIRED_ACTIVATION_OUTPUT_MODE
    )
    if not state_ok:
        reason_codes.add("P8Z_ACTIVATION_STATE_NOT_SHADOW_ACTIVE")

    # Re-verify the candidate's CRAT / FSA / CRRG binding against that journal.
    crat_ok = candidate.activation_transition_id == activation_state.last_transition_id
    fsa_ok = candidate.adoption_id == activation_state.adoption_id
    crrg_ok = candidate.source_gate_id == activation_state.source_gate_id
    binding_verified = crat_ok and fsa_ok and crrg_ok
    if not crat_ok:
        reason_codes.add("P8Z_ACTIVATION_TRANSITION_BINDING_MISMATCH")
        missing_inputs.append("activation_transition_id")
    if not fsa_ok:
        reason_codes.add("P8Z_ADOPTION_BINDING_MISMATCH")
        missing_inputs.append("adoption_id")
    if not crrg_ok:
        reason_codes.add("P8Z_SOURCE_GATE_BINDING_MISMATCH")
        missing_inputs.append("source_gate_id")

    approvers = sorted(set(journal_state.approver_names))
    approval_count = len(approvers)
    first_approved_at = journal_state.first_approved_at
    expires_at = (
        approval_expires_at(first_approved_at, policy.approval_ttl_hours)
        if first_approved_at is not None
        else None
    )
    expired = expires_at is not None and now > expires_at

    if not journal_bound or not state_ok or not binding_verified:
        status = RollbackAuthorizationStatus.AUTHORIZATION_BLOCKED
        reason_codes.add("P8Z_AUTHORIZATION_BLOCKED")
    elif journal_state.lifecycle is RollbackAuthorizationLifecycle.REJECTED:
        status = RollbackAuthorizationStatus.AUTHORIZATION_REJECTED
        reason_codes.add("P8Z_OPERATOR_REJECTED")
    elif journal_state.lifecycle is RollbackAuthorizationLifecycle.WITHDRAWN:
        status = RollbackAuthorizationStatus.AUTHORIZATION_WITHDRAWN
        reason_codes.add("P8Z_OPERATOR_WITHDRAWN")
    elif expired:
        status = RollbackAuthorizationStatus.AUTHORIZATION_EXPIRED
        reason_codes.add("P8Z_APPROVAL_WINDOW_EXPIRED")
    elif (
        journal_state.lifecycle is RollbackAuthorizationLifecycle.AUTHORIZED
        and approval_count >= policy.required_approval_count
    ):
        status = RollbackAuthorizationStatus.REQUEST_ROLLBACK_AUTHORIZED
        reason_codes.add("P8Z_REQUEST_ROLLBACK_AUTHORIZED")
        reason_codes.add("P8Z_OPERATOR_MUST_APPLY_P8U_TRANSITION_MANUALLY")
    else:
        status = RollbackAuthorizationStatus.AUTHORIZATION_PENDING
        reason_codes.add("P8Z_APPROVAL_QUORUM_PENDING")

    payload = {
        "status": status.value,
        "lifecycle": journal_state.lifecycle.value,
        "candidate_id": candidate.candidate_id,
        "candidate_fingerprint": candidate.output_fingerprint,
        "summary_id": candidate.summary_id,
        "activation_transition_id": candidate.activation_transition_id,
        "adoption_id": candidate.adoption_id,
        "source_gate_id": candidate.source_gate_id,
        "activation_state": activation_state.current_state.value,
        "activation_output_mode": activation_state.output_mode.value,
        "activation_binding_verified": binding_verified,
        "approval_count": approval_count,
        "required_approval_count": policy.required_approval_count,
        "approver_names": approvers,
        "first_approved_at": first_approved_at,
        "expires_at": expires_at,
        "rejected_by": journal_state.rejected_by,
        "withdrawn_by": journal_state.withdrawn_by,
        "authorized_action": AUTHORIZED_ACTION,
        "authorized_from_state": AUTHORIZED_FROM_STATE,
        "authorized_to_state": AUTHORIZED_TO_STATE,
        "reason_codes": sorted(reason_codes),
        "missing_inputs": sorted(set(missing_inputs)),
        "network_calls": 0,
        "virtual_execution_allowed": False,
        "order_submission_allowed": False,
        "hashkey_allowed": False,
        "signing_allowed": False,
        "cash_order_allowed": False,
        "oms_submit_allowed": False,
        "submitted": False,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "cash_order_endpoint_called": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
        "kis_path_allowed": False,
        "ranking_application_allowed": False,
        "ranking_replacement_allowed": False,
        "candidate_selection_replacement_allowed": False,
        "adopted_ranking_authoritative": False,
        "target_weight_replacement_allowed": False,
        "order_intent_allowed": False,
        "paper_order_allowed": False,
        "oms_draft_allowed": False,
        "rollback_execution_allowed": False,
        "transition_applied": False,
        "rollback_executed": False,
    }
    fingerprint = request_rollback_authorization_fingerprint(payload)
    return RequestRollbackAuthorizationEvidence(
        authorization_id="RRAE-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def _is_expired(
    journal_state: RollbackAuthorizationJournalState,
    *,
    now: datetime,
    policy: RollbackAuthorizationPolicy,
) -> bool:
    if journal_state.first_approved_at is None:
        return False
    return now > approval_expires_at(
        journal_state.first_approved_at, policy.approval_ttl_hours
    )
