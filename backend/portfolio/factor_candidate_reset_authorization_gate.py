"""P9H deterministic RESET authorization gate.

``build_reset_authorization_action`` produces one hash-chained APPROVE / REJECT /
WITHDRAW journal row; ``evaluate_reset_authorization`` replays that journal against
the P9E close evidence and the live P8U activation state to decide whether an
operator may now run the P8U ``RESET`` action (``ROLLED_BACK -> DISABLED``).

Status resolution (fail-closed, first match wins):

1. close not verified / broken binding / non-ROLLED_BACK journal -> ``AUTHORIZATION_BLOCKED``
2. operator REJECT                                               -> ``AUTHORIZATION_REJECTED``
3. operator WITHDRAW                                             -> ``AUTHORIZATION_WITHDRAWN``
4. first approval older than the TTL                             -> ``AUTHORIZATION_EXPIRED``
5. quorum of distinct approvers                                  -> ``RESET_AUTHORIZED``
6. at least one approval                                         -> ``AUTHORIZATION_PARTIALLY_APPROVED``
7. otherwise                                                     -> ``AUTHORIZATION_PENDING``

Nothing here applies the P8U transition, appends to the P8U journal, or executes a
rollback.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from backend.portfolio.factor_candidate_confirm_transition_contracts import (
    assert_confirm_transition_apply_safe,
)
from backend.portfolio.factor_candidate_confirm_transition_models import (
    ConfirmTransitionApplyEvidence,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    RankingActivationJournalState,
)
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    ResetAuthorizationJournalState,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    AUTHORIZED_ACTION,
    AUTHORIZED_FROM_STATE,
    AUTHORIZED_TO_STATE,
    DEFAULT_APPROVAL_TTL_HOURS,
    REQUIRED_ACTIVATION_OUTPUT_MODE,
    REQUIRED_ACTIVATION_STATE,
    REQUIRED_APPROVAL_COUNT,
    TERMINAL_LIFECYCLES,
    ResetAuthorizationAction,
    ResetAuthorizationActionEvidence,
    ResetAuthorizationEvidence,
    ResetAuthorizationLifecycle,
    ResetAuthorizationOperatorAction,
    ResetAuthorizationStatus,
    approval_expires_at,
    reset_authorization_action_fingerprint,
    reset_authorization_fingerprint,
    reset_authorization_operator_fingerprint,
)


class CandidateResetAuthorizationBuildError(RuntimeError):
    """Raised when a P9H authorization action cannot be built safely."""


class ResetAuthorizationPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    required_approval_count: int = Field(default=REQUIRED_APPROVAL_COUNT, ge=2)
    approval_ttl_hours: int = Field(default=DEFAULT_APPROVAL_TTL_HOURS, ge=1)


def default_reset_authorization_policy() -> ResetAuthorizationPolicy:
    return ResetAuthorizationPolicy()


def make_reset_authorization_operator_action(
    action: ResetAuthorizationAction,
    *,
    operator_name: str,
    reason: str,
    recorded_at: datetime,
) -> ResetAuthorizationOperatorAction:
    base = {
        "action": action,
        "operator_name": operator_name.strip(),
        "reason": reason.strip(),
        "recorded_at": recorded_at,
    }
    return ResetAuthorizationOperatorAction(
        **base, action_fingerprint=reset_authorization_operator_fingerprint(base)
    )


def build_reset_authorization_action(
    close_evidence: ConfirmTransitionApplyEvidence,
    action: ResetAuthorizationAction,
    *,
    now: datetime,
    operator_name: str,
    reason: str,
    journal_state: ResetAuthorizationJournalState,
    policy: ResetAuthorizationPolicy | None = None,
    reset_execution_requested: bool = False,
    ranking_replacement_requested: bool = False,
) -> ResetAuthorizationActionEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateResetAuthorizationBuildError("P9H_TIME_NOT_AWARE")
    if reset_execution_requested:
        raise CandidateResetAuthorizationBuildError("P9H_RESET_EXECUTION_FORBIDDEN")
    if ranking_replacement_requested:
        raise CandidateResetAuthorizationBuildError("P9H_RANKING_REPLACEMENT_FORBIDDEN")
    if policy is None:
        policy = default_reset_authorization_policy()

    try:
        assert_confirm_transition_apply_safe(close_evidence)
    except Exception as exc:
        raise CandidateResetAuthorizationBuildError("P9H_CLOSE_EVIDENCE_UNSAFE") from exc

    if journal_state.close_apply_id is not None and (
        journal_state.close_apply_id != close_evidence.apply_id
        or journal_state.close_fingerprint != close_evidence.output_fingerprint
    ):
        raise CandidateResetAuthorizationBuildError("P9H_JOURNAL_CLOSE_MISMATCH")

    if journal_state.lifecycle in TERMINAL_LIFECYCLES:
        raise CandidateResetAuthorizationBuildError("P9H_AUTHORIZATION_CLOSED")

    normalized_operator = operator_name.strip()
    if action is ResetAuthorizationAction.APPROVE:
        if journal_state.lifecycle is ResetAuthorizationLifecycle.AUTHORIZED:
            raise CandidateResetAuthorizationBuildError("P9H_ALREADY_AUTHORIZED")
        if normalized_operator in journal_state.approver_names:
            raise CandidateResetAuthorizationBuildError("P9H_DUPLICATE_APPROVER")
        if _is_expired(journal_state, now=now, policy=policy):
            raise CandidateResetAuthorizationBuildError("P9H_AUTHORIZATION_EXPIRED")

    operator_action = make_reset_authorization_operator_action(
        action, operator_name=normalized_operator, reason=reason, recorded_at=now
    )
    payload = {
        "sequence_index": journal_state.action_count,
        "previous_action_id": journal_state.last_action_id,
        "close_apply_id": close_evidence.apply_id,
        "close_fingerprint": close_evidence.output_fingerprint,
        "operator_action": operator_action,
        "reason_codes": sorted(
            {"P9H_AUTHORIZATION_ACTION_RECORDED", f"P9H_{action.value}"}
        ),
        "missing_inputs": [],
        **_false_flag_payload(),
    }
    fingerprint = reset_authorization_action_fingerprint(payload)
    return ResetAuthorizationActionEvidence(
        action_id="RSAA-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def evaluate_reset_authorization(
    close_evidence: ConfirmTransitionApplyEvidence,
    *,
    chain_close_verified: bool,
    journal_state: ResetAuthorizationJournalState,
    activation_state: RankingActivationJournalState,
    now: datetime,
    policy: ResetAuthorizationPolicy | None = None,
    reset_execution_requested: bool = False,
    ranking_replacement_requested: bool = False,
) -> ResetAuthorizationEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateResetAuthorizationBuildError("P9H_TIME_NOT_AWARE")
    if reset_execution_requested:
        raise CandidateResetAuthorizationBuildError("P9H_RESET_EXECUTION_FORBIDDEN")
    if ranking_replacement_requested:
        raise CandidateResetAuthorizationBuildError("P9H_RANKING_REPLACEMENT_FORBIDDEN")
    if policy is None:
        policy = default_reset_authorization_policy()

    try:
        assert_confirm_transition_apply_safe(close_evidence)
    except Exception as exc:
        raise CandidateResetAuthorizationBuildError("P9H_CLOSE_EVIDENCE_UNSAFE") from exc

    reason_codes: set[str] = {"P9H_AUTHORIZATION_EVALUATED"}
    missing_inputs: list[str] = []

    if not chain_close_verified:
        reason_codes.add("P9H_ROLLBACK_CHAIN_NOT_CLOSED")

    journal_bound = journal_state.close_apply_id is None or (
        journal_state.close_apply_id == close_evidence.apply_id
        and journal_state.close_fingerprint == close_evidence.output_fingerprint
    )
    if not journal_bound:
        reason_codes.add("P9H_JOURNAL_CLOSE_MISMATCH")

    # Re-verify the live P8U activation state: RESET is only legal out of
    # ROLLED_BACK / NONE, and the head must be the P9D CONFIRM_ROLLBACK CRAT.
    state_ok = (
        activation_state.current_state is REQUIRED_ACTIVATION_STATE
        and activation_state.output_mode is REQUIRED_ACTIVATION_OUTPUT_MODE
    )
    if not state_ok:
        reason_codes.add("P9H_ACTIVATION_STATE_NOT_ROLLED_BACK")

    crat_ok = (
        close_evidence.applied_transition_id == activation_state.last_transition_id
    )
    fsa_ok = close_evidence.adoption_id == activation_state.adoption_id
    crrg_ok = close_evidence.source_gate_id == activation_state.source_gate_id
    binding_verified = bool(crat_ok and fsa_ok and crrg_ok)
    if not crat_ok:
        reason_codes.add("P9H_ACTIVATION_TRANSITION_BINDING_MISMATCH")
        missing_inputs.append("current_activation_transition_id")
    if not fsa_ok:
        reason_codes.add("P9H_ADOPTION_BINDING_MISMATCH")
        missing_inputs.append("adoption_id")
    if not crrg_ok:
        reason_codes.add("P9H_SOURCE_GATE_BINDING_MISMATCH")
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

    if not chain_close_verified or not journal_bound or not state_ok or not binding_verified:
        status = ResetAuthorizationStatus.AUTHORIZATION_BLOCKED
        reason_codes.add("P9H_AUTHORIZATION_BLOCKED")
    elif journal_state.lifecycle is ResetAuthorizationLifecycle.REJECTED:
        status = ResetAuthorizationStatus.AUTHORIZATION_REJECTED
        reason_codes.add("P9H_OPERATOR_REJECTED")
    elif journal_state.lifecycle is ResetAuthorizationLifecycle.WITHDRAWN:
        status = ResetAuthorizationStatus.AUTHORIZATION_WITHDRAWN
        reason_codes.add("P9H_OPERATOR_WITHDRAWN")
    elif expired:
        status = ResetAuthorizationStatus.AUTHORIZATION_EXPIRED
        reason_codes.add("P9H_APPROVAL_WINDOW_EXPIRED")
    elif (
        journal_state.lifecycle is ResetAuthorizationLifecycle.AUTHORIZED
        and approval_count >= policy.required_approval_count
    ):
        status = ResetAuthorizationStatus.RESET_AUTHORIZED
        reason_codes.add("P9H_RESET_AUTHORIZED")
        reason_codes.add("P9H_OPERATOR_MUST_APPLY_P8U_TRANSITION_MANUALLY")
    elif approval_count > 0:
        status = ResetAuthorizationStatus.AUTHORIZATION_PARTIALLY_APPROVED
        reason_codes.add("P9H_APPROVAL_QUORUM_PENDING")
    else:
        status = ResetAuthorizationStatus.AUTHORIZATION_PENDING
        reason_codes.add("P9H_AWAITING_FIRST_APPROVAL")

    reset_authorized = status is ResetAuthorizationStatus.RESET_AUTHORIZED

    payload = {
        "status": status.value,
        "lifecycle": journal_state.lifecycle.value,
        "close_apply_id": close_evidence.apply_id,
        "close_fingerprint": close_evidence.output_fingerprint,
        "confirm_authorization_id": close_evidence.authorization_id,
        "confirm_candidate_id": close_evidence.confirm_candidate_id,
        "rollback_apply_id": close_evidence.source_apply_id,
        "request_authorization_id": close_evidence.request_authorization_id,
        "monitoring_candidate_id": close_evidence.monitoring_candidate_id,
        "summary_id": close_evidence.summary_id,
        "source_activation_transition_id": close_evidence.source_transition_id,
        "current_activation_transition_id": close_evidence.applied_transition_id,
        "adoption_id": close_evidence.adoption_id,
        "source_gate_id": close_evidence.source_gate_id,
        "observed_activation_state": activation_state.current_state.value,
        "observed_output_mode": activation_state.output_mode.value,
        "proposed_action": AUTHORIZED_ACTION,
        "from_state": AUTHORIZED_FROM_STATE,
        "to_state": AUTHORIZED_TO_STATE,
        "approval_count": approval_count,
        "required_approvals": policy.required_approval_count,
        "approver_ids": approvers,
        "first_approved_at": first_approved_at,
        "expires_at": expires_at,
        "rejected_by": journal_state.rejected_by,
        "withdrawn_by": journal_state.withdrawn_by,
        "activation_binding_verified": binding_verified,
        "chain_close_verified": chain_close_verified,
        "reset_authorized": reset_authorized,
        "reason_codes": sorted(reason_codes),
        "missing_inputs": sorted(set(missing_inputs)),
        **_false_flag_payload(),
    }
    fingerprint = reset_authorization_fingerprint(payload)
    return ResetAuthorizationEvidence(
        authorization_id="RSAE-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def _false_flag_payload() -> dict[str, object]:
    return {
        "network_calls": 0,
        "reset_applied": False,
        "transition_applied": False,
        "rollback_executed": False,
        "rollback_execution_allowed": False,
        "ranking_replacement_allowed": False,
        "candidate_selection_replacement_allowed": False,
        "adopted_ranking_authoritative": False,
        "target_weight_replacement_allowed": False,
        "order_intent_allowed": False,
        "target_order_path_allowed": False,
        "oms_submit_allowed": False,
        "broker_order_allowed": False,
        "kis_path_allowed": False,
    }


def _is_expired(
    journal_state: ResetAuthorizationJournalState,
    *,
    now: datetime,
    policy: ResetAuthorizationPolicy,
) -> bool:
    if journal_state.first_approved_at is None:
        return False
    return now > approval_expires_at(
        journal_state.first_approved_at, policy.approval_ttl_hours
    )
