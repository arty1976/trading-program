"""P9A applier: drive the P8U REQUEST_ROLLBACK transition, and nothing else.

``preflight_rollback_transition_apply`` reports every precondition failure without
touching any journal. ``apply_request_rollback_transition`` re-checks the same
preconditions and, only when all of them hold, builds the transition with the P8U
machine (``build_ranking_activation_transition``) and appends it to the P8U
journal. P9A never constructs a transition by hand and never advances the machine
past ``ROLLBACK_REQUESTED``.

Preconditions, all re-derived from live sources at apply time:

* the P8Z evidence is a valid ``REQUEST_ROLLBACK_AUTHORIZED``
* ``now`` is still inside the authorization TTL (``expires_at``)
* the P8Z authorization journal still replays to ``AUTHORIZED`` for this exact
  candidate and approver set (a later WITHDRAW/REJECT blocks the apply)
* the P8U journal currently sits at ``SHADOW_ACTIVE`` / ``DUAL_WRITE_SHADOW``
* the CRAT / FSA / CRRG binding still matches the live P8U journal head
* the applying operator is one of the two P8Z approvers

Nothing here executes a system rollback, replaces a candidate ranking, or touches
an order / OMS / KIS path.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from backend.portfolio.factor_candidate_ranking_activation_machine import (
    build_ranking_activation_transition,
    make_ranking_activation_operator_action,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    append_ranking_activation_transition,
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    ACTIVATION_OUTPUT_MODES,
    INITIAL_ACTIVATION_STATE,
    RankingActivationAction,
    RankingRolloutActivationTransitionEvidence,
)
from backend.portfolio.factor_candidate_rollback_authorization_contracts import (
    assert_request_rollback_authorized,
)
from backend.portfolio.factor_candidate_rollback_authorization_manifest import (
    replay_rollback_authorization_journal,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    RequestRollbackAuthorizationEvidence,
    RollbackAuthorizationLifecycle,
)
from backend.portfolio.factor_candidate_rollback_transition_models import (
    APPLIED_ACTION,
    APPLIED_FROM_STATE,
    APPLIED_TO_STATE,
    REQUIRED_SOURCE_OUTPUT_MODE,
    REQUIRED_SOURCE_STATE,
    RollbackTransitionApplyEvidence,
    RollbackTransitionApplyResult,
    RollbackTransitionApplyStatus,
    rollback_transition_apply_fingerprint,
)


class CandidateRollbackTransitionApplyError(RuntimeError):
    """Raised when a P9A apply cannot even be attempted safely."""


# Every permission P9A pins false on its evidence. ``transition_applied`` is the
# only flag P9A may set true, and it is supplied per-call.
_NO_EXECUTION_PINS = {
    "network_calls": 0,
    "rollback_executed": False,
    "rollback_execution_allowed": False,
    "ranking_application_allowed": False,
    "ranking_replacement_allowed": False,
    "candidate_selection_replacement_allowed": False,
    "adopted_ranking_authoritative": False,
    "target_weight_replacement_allowed": False,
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
    "order_intent_allowed": False,
    "paper_order_allowed": False,
    "oms_draft_allowed": False,
}


class RollbackTransitionPreflight:
    """Precondition outcome, shared by preflight and apply."""

    def __init__(
        self,
        *,
        last_transition: RankingRolloutActivationTransitionEvidence | None,
        reason_codes: set[str],
        missing_inputs: list[str],
        binding_verified: bool,
        still_authorized: bool,
        within_ttl: bool,
        source_state_ok: bool,
        applier_is_approver: bool,
    ) -> None:
        self.last_transition = last_transition
        self.reason_codes = reason_codes
        self.missing_inputs = missing_inputs
        self.binding_verified = binding_verified
        self.still_authorized = still_authorized
        self.within_ttl = within_ttl
        self.source_state_ok = source_state_ok
        self.applier_is_approver = applier_is_approver

    @property
    def blocked(self) -> bool:
        return not (
            self.binding_verified
            and self.still_authorized
            and self.within_ttl
            and self.source_state_ok
            and self.applier_is_approver
        )

    @property
    def observed_state(self):
        if self.last_transition is None:
            return INITIAL_ACTIVATION_STATE
        return self.last_transition.to_state

    @property
    def observed_output_mode(self):
        if self.last_transition is None:
            return ACTIVATION_OUTPUT_MODES[INITIAL_ACTIVATION_STATE]
        return self.last_transition.output_mode


def preflight_rollback_transition_apply(
    authorization: RequestRollbackAuthorizationEvidence,
    *,
    activation_transitions: list[RankingRolloutActivationTransitionEvidence],
    authorization_state,
    applier_operator_name: str,
    now: datetime,
) -> RollbackTransitionPreflight:
    reason_codes: set[str] = {"P9A_APPLY_EVALUATED"}
    missing_inputs: list[str] = []

    last = activation_transitions[-1] if activation_transitions else None

    # 1. Authorization TTL, re-checked at apply time.
    within_ttl = (
        authorization.expires_at is not None and now <= authorization.expires_at
    )
    if not within_ttl:
        reason_codes.add("P9A_AUTHORIZATION_EXPIRED")

    # 2. The P8Z journal must still replay to AUTHORIZED for this candidate.
    still_authorized = (
        authorization_state.lifecycle is RollbackAuthorizationLifecycle.AUTHORIZED
        and authorization_state.candidate_id == authorization.candidate_id
        and authorization_state.candidate_fingerprint == authorization.candidate_fingerprint
        and sorted(set(authorization_state.approver_names)) == authorization.approver_names
    )
    if not still_authorized:
        reason_codes.add("P9A_AUTHORIZATION_REVOKED_OR_MISMATCHED")
        missing_inputs.append("authorization_journal")

    # 3. The live P8U journal must still sit at SHADOW_ACTIVE / DUAL_WRITE_SHADOW.
    source_state_ok = last is not None and (
        last.to_state is REQUIRED_SOURCE_STATE
        and last.output_mode is REQUIRED_SOURCE_OUTPUT_MODE
    )
    if not source_state_ok:
        reason_codes.add("P9A_ACTIVATION_STATE_NOT_SHADOW_ACTIVE")

    # 4. The CRAT / FSA / CRRG binding must still match the live journal head.
    crat_ok = last is not None and last.transition_id == authorization.activation_transition_id
    fsa_ok = last is not None and last.adoption_id == authorization.adoption_id
    crrg_ok = last is not None and last.source_gate_id == authorization.source_gate_id
    binding_verified = bool(crat_ok and fsa_ok and crrg_ok)
    if not crat_ok:
        reason_codes.add("P9A_ACTIVATION_TRANSITION_BINDING_MISMATCH")
        missing_inputs.append("activation_transition_id")
    if not fsa_ok:
        reason_codes.add("P9A_ADOPTION_BINDING_MISMATCH")
        missing_inputs.append("adoption_id")
    if not crrg_ok:
        reason_codes.add("P9A_SOURCE_GATE_BINDING_MISMATCH")
        missing_inputs.append("source_gate_id")

    # 5. The applier must be one of the two P8Z approvers.
    applier_is_approver = applier_operator_name.strip() in authorization.approver_names
    if not applier_is_approver:
        reason_codes.add("P9A_APPLIER_NOT_APPROVER")

    preflight = RollbackTransitionPreflight(
        last_transition=last,
        reason_codes=reason_codes,
        missing_inputs=missing_inputs,
        binding_verified=binding_verified,
        still_authorized=still_authorized,
        within_ttl=within_ttl,
        source_state_ok=source_state_ok,
        applier_is_approver=applier_is_approver,
    )
    if preflight.blocked:
        reason_codes.add("P9A_APPLY_BLOCKED")
    else:
        reason_codes.add("P9A_APPLY_PRECONDITIONS_MET")
    return preflight


def apply_request_rollback_transition(
    authorization: RequestRollbackAuthorizationEvidence,
    *,
    activation_journal_path: str | Path,
    authorization_journal_path: str | Path,
    applier_operator_name: str,
    reason: str,
    now: datetime,
    apply_manifest_path: str | Path | None = None,
    rollback_execution_requested: bool = False,
    candidate_selection_replacement_requested: bool = False,
    ranking_replacement_requested: bool = False,
) -> RollbackTransitionApplyResult:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateRollbackTransitionApplyError("P9A_TIME_NOT_AWARE")
    if rollback_execution_requested:
        raise CandidateRollbackTransitionApplyError("P9A_ROLLBACK_EXECUTION_FORBIDDEN")
    if candidate_selection_replacement_requested:
        raise CandidateRollbackTransitionApplyError(
            "P9A_SELECTION_REPLACEMENT_FORBIDDEN"
        )
    if ranking_replacement_requested:
        raise CandidateRollbackTransitionApplyError("P9A_RANKING_REPLACEMENT_FORBIDDEN")

    try:
        assert_request_rollback_authorized(authorization)
    except Exception as exc:
        raise CandidateRollbackTransitionApplyError("P9A_NOT_AUTHORIZED") from exc

    transitions = read_ranking_activation_journal(activation_journal_path)
    authorization_state = replay_rollback_authorization_journal(
        authorization_journal_path
    )
    preflight = preflight_rollback_transition_apply(
        authorization,
        activation_transitions=transitions,
        authorization_state=authorization_state,
        applier_operator_name=applier_operator_name,
        now=now,
    )

    if preflight.blocked:
        evidence = _build_evidence(
            authorization,
            preflight,
            applier_operator_name=applier_operator_name,
            now=now,
            transition=None,
        )
        _record(apply_manifest_path, evidence)
        return RollbackTransitionApplyResult(evidence=evidence, transition=None)

    # The transition is built by the P8U machine and by nothing else.
    operator_action = make_ranking_activation_operator_action(
        RankingActivationAction.REQUEST_ROLLBACK,
        operator_name=applier_operator_name,
        reason=reason,
        approved_at=now,
    )
    transition = build_ranking_activation_transition(
        RankingActivationAction.REQUEST_ROLLBACK,
        now=now,
        operator_action=operator_action,
        previous_transition=preflight.last_transition,
    )
    append_ranking_activation_transition(activation_journal_path, transition)

    evidence = _build_evidence(
        authorization,
        preflight,
        applier_operator_name=applier_operator_name,
        now=now,
        transition=transition,
    )
    _record(apply_manifest_path, evidence)
    return RollbackTransitionApplyResult(evidence=evidence, transition=transition)


def _build_evidence(
    authorization: RequestRollbackAuthorizationEvidence,
    preflight: RollbackTransitionPreflight,
    *,
    applier_operator_name: str,
    now: datetime,
    transition: RankingRolloutActivationTransitionEvidence | None,
) -> RollbackTransitionApplyEvidence:
    applied = transition is not None
    reason_codes = set(preflight.reason_codes)
    if applied:
        reason_codes.add("P9A_ROLLBACK_REQUESTED_APPLIED")
        reason_codes.add("P9A_NO_SYSTEM_ROLLBACK_EXECUTED")

    payload = {
        "status": (
            RollbackTransitionApplyStatus.ROLLBACK_REQUESTED_APPLIED.value
            if applied
            else RollbackTransitionApplyStatus.APPLY_BLOCKED.value
        ),
        "authorization_id": authorization.authorization_id,
        "authorization_fingerprint": authorization.output_fingerprint,
        "candidate_id": authorization.candidate_id,
        "summary_id": authorization.summary_id,
        "source_transition_id": authorization.activation_transition_id,
        "adoption_id": authorization.adoption_id,
        "source_gate_id": authorization.source_gate_id,
        "applied_transition_id": transition.transition_id if applied else None,
        "applier_operator_name": applier_operator_name.strip(),
        "approver_names": list(authorization.approver_names),
        "authorization_expires_at": authorization.expires_at,
        "observed_activation_state": preflight.observed_state.value,
        "observed_output_mode": preflight.observed_output_mode.value,
        "resulting_activation_state": transition.to_state.value if applied else None,
        "resulting_output_mode": transition.output_mode.value if applied else None,
        "activation_binding_verified": preflight.binding_verified,
        "authorization_still_authorized": preflight.still_authorized,
        "authorization_within_ttl": preflight.within_ttl,
        "transition_applied": applied,
        "applied_action": APPLIED_ACTION,
        "applied_from_state": APPLIED_FROM_STATE,
        "applied_to_state": APPLIED_TO_STATE,
        "reason_codes": sorted(reason_codes),
        "missing_inputs": sorted(set(preflight.missing_inputs)),
        **_NO_EXECUTION_PINS,
    }
    fingerprint = rollback_transition_apply_fingerprint(payload)
    return RollbackTransitionApplyEvidence(
        apply_id="RTAE-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def _record(path: str | Path | None, evidence: RollbackTransitionApplyEvidence) -> None:
    if path is None:
        return
    from backend.portfolio.factor_candidate_rollback_transition_manifest import (
        append_rollback_transition_apply_evidence,
    )

    append_rollback_transition_apply_evidence(path, evidence)
