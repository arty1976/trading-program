"""P8U deterministic rollout activation state-machine transition builder.

Builds hash-chained ``RankingRolloutActivationTransitionEvidence`` records.
Arming (``ARM_DRY_RUN``) and shadow activation (``ACTIVATE_SHADOW``) require a
P8T ``RANKING_ROLLOUT_READY_CANDIDATE`` promotion gate; shadow activation is the
operator final-activation step and additionally requires a distinct co-signing
operator. Every state only ever emits dry-run or legacy/adopted dual-write
shadow output — actual candidate selection replacement and rollback execution
are rejected fail-closed before any evidence is produced.
"""

from __future__ import annotations

from datetime import datetime

from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    CandidateRankingActivationContractError,
    assert_ranking_activation_gate_ready,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    ACTIVATION_OUTPUT_MODES,
    ALLOWED_ACTIVATION_TRANSITIONS,
    DUAL_OPERATOR_ACTIONS,
    GATE_REQUIRED_ACTIONS,
    INITIAL_ACTIVATION_STATE,
    RankingActivationAction,
    RankingActivationOperatorAction,
    RankingRolloutActivationTransitionEvidence,
    ranking_activation_operator_fingerprint,
    ranking_activation_transition_fingerprint,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)


class CandidateRankingActivationBuildError(RuntimeError):
    """Raised when a P8U activation transition cannot be built safely."""


def build_ranking_activation_transition(
    action: RankingActivationAction,
    *,
    now: datetime,
    operator_action: RankingActivationOperatorAction,
    co_operator_action: RankingActivationOperatorAction | None = None,
    previous_transition: RankingRolloutActivationTransitionEvidence | None = None,
    p8t_gate: CandidateRankingRolloutGateEvidence | None = None,
    candidate_selection_replacement_requested: bool = False,
    adopted_ranking_authoritative_requested: bool = False,
    rollback_execution_requested: bool = False,
) -> RankingRolloutActivationTransitionEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateRankingActivationBuildError("P8U_TIME_NOT_AWARE")
    if candidate_selection_replacement_requested or adopted_ranking_authoritative_requested:
        raise CandidateRankingActivationBuildError(
            "P8U_SELECTION_REPLACEMENT_FORBIDDEN"
        )
    if rollback_execution_requested:
        raise CandidateRankingActivationBuildError("P8U_ROLLBACK_EXECUTION_FORBIDDEN")

    from_state = (
        previous_transition.to_state
        if previous_transition is not None
        else INITIAL_ACTIVATION_STATE
    )
    expected = ALLOWED_ACTIVATION_TRANSITIONS.get(action)
    if expected is None or expected[0] is not from_state:
        raise CandidateRankingActivationBuildError("P8U_INVALID_TRANSITION")
    to_state = expected[1]

    if operator_action.action is not action:
        raise CandidateRankingActivationBuildError("P8U_OPERATOR_ACTION_MISMATCH")
    if action in DUAL_OPERATOR_ACTIONS:
        if co_operator_action is None:
            raise CandidateRankingActivationBuildError(
                "P8U_FINAL_ACTIVATION_DUAL_OPERATOR_REQUIRED"
            )
        if co_operator_action.operator_name == operator_action.operator_name:
            raise CandidateRankingActivationBuildError(
                "P8U_FINAL_ACTIVATION_DUAL_OPERATOR_REQUIRED"
            )
    if co_operator_action is not None and co_operator_action.action is not action:
        raise CandidateRankingActivationBuildError("P8U_OPERATOR_ACTION_MISMATCH")

    if action in GATE_REQUIRED_ACTIONS:
        if p8t_gate is None:
            raise CandidateRankingActivationBuildError("P8U_SOURCE_GATE_REQUIRED")
        try:
            assert_ranking_activation_gate_ready(p8t_gate)
        except CandidateRankingActivationContractError as exc:
            raise CandidateRankingActivationBuildError(
                "P8U_SOURCE_GATE_NOT_READY"
            ) from exc
        if (
            previous_transition is not None
            and previous_transition.source_gate_id is not None
            and previous_transition.source_gate_id != p8t_gate.gate_id
        ):
            raise CandidateRankingActivationBuildError("P8U_GATE_BINDING_MISMATCH")
        source_gate_id = p8t_gate.gate_id
        source_gate_fingerprint = p8t_gate.output_fingerprint
        adoption_id = p8t_gate.adoption_id
        policy_fingerprint = p8t_gate.policy_fingerprint
    elif previous_transition is not None:
        # Non-gated transitions inherit the lineage of the chain they extend.
        source_gate_id = previous_transition.source_gate_id
        source_gate_fingerprint = previous_transition.source_gate_fingerprint
        adoption_id = previous_transition.adoption_id
        policy_fingerprint = previous_transition.policy_fingerprint
    else:
        source_gate_id = None
        source_gate_fingerprint = None
        adoption_id = None
        policy_fingerprint = None

    payload = {
        "sequence_index": (
            previous_transition.sequence_index + 1
            if previous_transition is not None
            else 0
        ),
        "previous_transition_id": (
            previous_transition.transition_id if previous_transition is not None else None
        ),
        "action": action.value,
        "from_state": from_state.value,
        "to_state": to_state.value,
        "output_mode": ACTIVATION_OUTPUT_MODES[to_state].value,
        "source_gate_id": source_gate_id,
        "source_gate_fingerprint": source_gate_fingerprint,
        "adoption_id": adoption_id,
        "policy_fingerprint": policy_fingerprint,
        "operator_action": operator_action,
        "co_operator_action": co_operator_action,
        "reason_codes": sorted(
            {"P8U_ACTIVATION_TRANSITION_APPLIED", f"P8U_{action.value}"}
        ),
        "missing_inputs": [],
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
        "ranking_application_allowed": False,
        "ranking_replacement_allowed": False,
        "candidate_selection_replacement_allowed": False,
        "adopted_ranking_authoritative": False,
        "target_weight_replacement_allowed": False,
        "order_intent_allowed": False,
        "paper_order_allowed": False,
        "oms_draft_allowed": False,
        "rollback_execution_allowed": False,
    }
    fingerprint = ranking_activation_transition_fingerprint(payload)
    return RankingRolloutActivationTransitionEvidence(
        transition_id="CRAT-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def make_ranking_activation_operator_action(
    action: RankingActivationAction,
    *,
    operator_name: str,
    reason: str,
    approved_at: datetime,
) -> RankingActivationOperatorAction:
    base = {
        "action": action,
        "operator_name": operator_name.strip(),
        "reason": reason.strip(),
        "approved_at": approved_at,
    }
    return RankingActivationOperatorAction(
        **base, action_fingerprint=ranking_activation_operator_fingerprint(base)
    )
