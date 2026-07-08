"""P9C deterministic CONFIRM_ROLLBACK authorization gate.

``build_confirm_authorization_action`` produces one hash-chained APPROVE / REJECT /
WITHDRAW journal row; ``evaluate_confirm_rollback_authorization`` replays that
journal against the live P8U activation state and the P9B candidate binding to
decide whether an operator may now run the P8U ``CONFIRM_ROLLBACK`` action.

Status resolution (fail-closed, first match wins):

1. stale/broken binding or non-ROLLBACK_REQUESTED journal -> ``AUTHORIZATION_BLOCKED``
2. operator REJECT                                        -> ``AUTHORIZATION_REJECTED``
3. operator WITHDRAW                                      -> ``AUTHORIZATION_WITHDRAWN``
4. first approval older than the TTL                      -> ``AUTHORIZATION_EXPIRED``
5. quorum of distinct approvers                           -> ``CONFIRM_ROLLBACK_AUTHORIZED``
6. otherwise                                              -> ``AUTHORIZATION_PENDING``

Nothing here applies the P8U transition or executes a system rollback.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from backend.portfolio.factor_candidate_confirm_authorization_manifest import (
    ConfirmAuthorizationJournalState,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    AUTHORIZED_ACTION,
    AUTHORIZED_FROM_STATE,
    AUTHORIZED_TO_STATE,
    DEFAULT_APPROVAL_TTL_HOURS,
    REQUIRED_ACTIVATION_OUTPUT_MODE,
    REQUIRED_ACTIVATION_STATE,
    REQUIRED_APPROVAL_COUNT,
    TERMINAL_LIFECYCLES,
    ConfirmAuthorizationAction,
    ConfirmAuthorizationActionEvidence,
    ConfirmAuthorizationLifecycle,
    ConfirmAuthorizationOperatorAction,
    ConfirmAuthorizationStatus,
    ConfirmRollbackAuthorizationEvidence,
    approval_expires_at,
    confirm_authorization_action_fingerprint,
    confirm_authorization_operator_fingerprint,
    confirm_rollback_authorization_fingerprint,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    RankingActivationJournalState,
)
from backend.portfolio.factor_candidate_rollback_transition_persistence_contracts import (
    assert_confirm_candidate_safe,
)
from backend.portfolio.factor_candidate_rollback_transition_persistence_models import (
    ConfirmRollbackReviewCandidate,
)


class CandidateConfirmAuthorizationBuildError(RuntimeError):
    """Raised when a P9C authorization action cannot be built safely."""


class ConfirmAuthorizationPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    required_approval_count: int = Field(default=REQUIRED_APPROVAL_COUNT, ge=2)
    approval_ttl_hours: int = Field(default=DEFAULT_APPROVAL_TTL_HOURS, ge=1)


def default_confirm_authorization_policy() -> ConfirmAuthorizationPolicy:
    return ConfirmAuthorizationPolicy()


def make_confirm_authorization_operator_action(
    action: ConfirmAuthorizationAction,
    *,
    operator_name: str,
    reason: str,
    recorded_at: datetime,
) -> ConfirmAuthorizationOperatorAction:
    base = {
        "action": action,
        "operator_name": operator_name.strip(),
        "reason": reason.strip(),
        "recorded_at": recorded_at,
    }
    return ConfirmAuthorizationOperatorAction(
        **base, action_fingerprint=confirm_authorization_operator_fingerprint(base)
    )


def build_confirm_authorization_action(
    candidate: ConfirmRollbackReviewCandidate,
    action: ConfirmAuthorizationAction,
    *,
    now: datetime,
    operator_name: str,
    reason: str,
    journal_state: ConfirmAuthorizationJournalState,
    policy: ConfirmAuthorizationPolicy | None = None,
    rollback_execution_requested: bool = False,
    ranking_replacement_requested: bool = False,
) -> ConfirmAuthorizationActionEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateConfirmAuthorizationBuildError("P9C_TIME_NOT_AWARE")
    if rollback_execution_requested:
        raise CandidateConfirmAuthorizationBuildError("P9C_ROLLBACK_EXECUTION_FORBIDDEN")
    if ranking_replacement_requested:
        raise CandidateConfirmAuthorizationBuildError("P9C_RANKING_REPLACEMENT_FORBIDDEN")
    if policy is None:
        policy = default_confirm_authorization_policy()

    try:
        assert_confirm_candidate_safe(candidate)
    except Exception as exc:
        raise CandidateConfirmAuthorizationBuildError("P9C_CANDIDATE_UNSAFE") from exc

    if journal_state.confirm_candidate_id is not None and (
        journal_state.confirm_candidate_id != candidate.confirm_candidate_id
        or journal_state.candidate_fingerprint != candidate.output_fingerprint
    ):
        raise CandidateConfirmAuthorizationBuildError("P9C_JOURNAL_CANDIDATE_MISMATCH")

    if journal_state.lifecycle in TERMINAL_LIFECYCLES:
        raise CandidateConfirmAuthorizationBuildError("P9C_AUTHORIZATION_CLOSED")

    normalized_operator = operator_name.strip()
    if action is ConfirmAuthorizationAction.APPROVE:
        if journal_state.lifecycle is ConfirmAuthorizationLifecycle.AUTHORIZED:
            raise CandidateConfirmAuthorizationBuildError("P9C_ALREADY_AUTHORIZED")
        if normalized_operator in journal_state.approver_names:
            raise CandidateConfirmAuthorizationBuildError("P9C_DUPLICATE_APPROVER")
        if _is_expired(journal_state, now=now, policy=policy):
            raise CandidateConfirmAuthorizationBuildError("P9C_AUTHORIZATION_EXPIRED")

    operator_action = make_confirm_authorization_operator_action(
        action, operator_name=normalized_operator, reason=reason, recorded_at=now
    )
    payload = {
        "sequence_index": journal_state.action_count,
        "previous_action_id": journal_state.last_action_id,
        "confirm_candidate_id": candidate.confirm_candidate_id,
        "candidate_fingerprint": candidate.output_fingerprint,
        "operator_action": operator_action,
        "reason_codes": sorted(
            {"P9C_AUTHORIZATION_ACTION_RECORDED", f"P9C_{action.value}"}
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
    fingerprint = confirm_authorization_action_fingerprint(payload)
    return ConfirmAuthorizationActionEvidence(
        action_id="CFAA-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def evaluate_confirm_rollback_authorization(
    candidate: ConfirmRollbackReviewCandidate,
    journal_state: ConfirmAuthorizationJournalState,
    activation_state: RankingActivationJournalState,
    *,
    now: datetime,
    policy: ConfirmAuthorizationPolicy | None = None,
    rollback_execution_requested: bool = False,
    ranking_replacement_requested: bool = False,
) -> ConfirmRollbackAuthorizationEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateConfirmAuthorizationBuildError("P9C_TIME_NOT_AWARE")
    if rollback_execution_requested:
        raise CandidateConfirmAuthorizationBuildError("P9C_ROLLBACK_EXECUTION_FORBIDDEN")
    if ranking_replacement_requested:
        raise CandidateConfirmAuthorizationBuildError("P9C_RANKING_REPLACEMENT_FORBIDDEN")
    if policy is None:
        policy = default_confirm_authorization_policy()

    try:
        assert_confirm_candidate_safe(candidate)
    except Exception as exc:
        raise CandidateConfirmAuthorizationBuildError("P9C_CANDIDATE_UNSAFE") from exc

    reason_codes: set[str] = {"P9C_AUTHORIZATION_EVALUATED"}
    missing_inputs: list[str] = []

    journal_bound = journal_state.confirm_candidate_id is None or (
        journal_state.confirm_candidate_id == candidate.confirm_candidate_id
        and journal_state.candidate_fingerprint == candidate.output_fingerprint
    )
    if not journal_bound:
        reason_codes.add("P9C_JOURNAL_CANDIDATE_MISMATCH")

    # Re-verify the live P8U activation state: CONFIRM_ROLLBACK is only a legal
    # next transition out of ROLLBACK_REQUESTED / LEGACY_ONLY.
    state_ok = (
        activation_state.current_state is REQUIRED_ACTIVATION_STATE
        and activation_state.output_mode is REQUIRED_ACTIVATION_OUTPUT_MODE
    )
    if not state_ok:
        reason_codes.add("P9C_ACTIVATION_STATE_NOT_ROLLBACK_REQUESTED")

    # Re-verify the candidate's CRAT / FSA / CRRG binding against that journal.
    crat_ok = candidate.source_transition_id == activation_state.last_transition_id
    fsa_ok = candidate.adoption_id == activation_state.adoption_id
    crrg_ok = candidate.source_gate_id == activation_state.source_gate_id
    binding_verified = crat_ok and fsa_ok and crrg_ok
    if not crat_ok:
        reason_codes.add("P9C_ACTIVATION_TRANSITION_BINDING_MISMATCH")
        missing_inputs.append("source_transition_id")
    if not fsa_ok:
        reason_codes.add("P9C_ADOPTION_BINDING_MISMATCH")
        missing_inputs.append("adoption_id")
    if not crrg_ok:
        reason_codes.add("P9C_SOURCE_GATE_BINDING_MISMATCH")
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
        status = ConfirmAuthorizationStatus.AUTHORIZATION_BLOCKED
        reason_codes.add("P9C_AUTHORIZATION_BLOCKED")
    elif journal_state.lifecycle is ConfirmAuthorizationLifecycle.REJECTED:
        status = ConfirmAuthorizationStatus.AUTHORIZATION_REJECTED
        reason_codes.add("P9C_OPERATOR_REJECTED")
    elif journal_state.lifecycle is ConfirmAuthorizationLifecycle.WITHDRAWN:
        status = ConfirmAuthorizationStatus.AUTHORIZATION_WITHDRAWN
        reason_codes.add("P9C_OPERATOR_WITHDRAWN")
    elif expired:
        status = ConfirmAuthorizationStatus.AUTHORIZATION_EXPIRED
        reason_codes.add("P9C_APPROVAL_WINDOW_EXPIRED")
    elif (
        journal_state.lifecycle is ConfirmAuthorizationLifecycle.AUTHORIZED
        and approval_count >= policy.required_approval_count
    ):
        status = ConfirmAuthorizationStatus.CONFIRM_ROLLBACK_AUTHORIZED
        reason_codes.add("P9C_CONFIRM_ROLLBACK_AUTHORIZED")
        reason_codes.add("P9C_OPERATOR_MUST_APPLY_P8U_TRANSITION_MANUALLY")
    else:
        status = ConfirmAuthorizationStatus.AUTHORIZATION_PENDING
        reason_codes.add("P9C_APPROVAL_QUORUM_PENDING")

    payload = {
        "status": status.value,
        "lifecycle": journal_state.lifecycle.value,
        "confirm_candidate_id": candidate.confirm_candidate_id,
        "candidate_fingerprint": candidate.output_fingerprint,
        "apply_id": candidate.apply_id,
        "request_authorization_id": candidate.authorization_id,
        "monitoring_candidate_id": candidate.monitoring_candidate_id,
        "summary_id": candidate.summary_id,
        "source_transition_id": candidate.source_transition_id,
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
    fingerprint = confirm_rollback_authorization_fingerprint(payload)
    return ConfirmRollbackAuthorizationEvidence(
        authorization_id="CFAE-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def _is_expired(
    journal_state: ConfirmAuthorizationJournalState,
    *,
    now: datetime,
    policy: ConfirmAuthorizationPolicy,
) -> bool:
    if journal_state.first_approved_at is None:
        return False
    return now > approval_expires_at(
        journal_state.first_approved_at, policy.approval_ttl_hours
    )
