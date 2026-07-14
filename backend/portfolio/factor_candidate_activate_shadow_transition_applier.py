"""P9S applier: drive the P8U ACTIVATE_SHADOW transition, and nothing else.

Production governance is SINGLE_OPERATOR_TWO_STEP. One canonical operator principal
performs P9R INITIATE, waits out the cooldown, performs P9R CONFIRM, and then
performs this apply. P9S never requests a second approval, never creates a synthetic
co-operator, never treats a display name as a principal, and never falls back to
dual-operator when single-operator validation fails -- it fails closed instead.

Preconditions, all re-derived from live sources immediately before mutation:

* the P9R ``SHAE`` evidence is currently ``SHADOW_ACTIVATION_AUTHORIZED``
* the ``SHAA`` journal replays to exactly one INITIATE and one CONFIRM, same principal
* the cooldown was honoured and ``now`` is still inside the authorization TTL
* P9Q fresh-reads to ``SHADOW_ACTIVATION_READY_CANDIDATE`` (re-reading P9O/P9P)
* the live P8U journal is still at the linked ``ARM_DRY_RUN`` head, DRY_RUN_ARMED/DRY_RUN
* the applying principal is the designated P9R principal
* the P8T gate still matches the live CRAT lineage

Only then does this module build the ACTIVATE_SHADOW transition via
``build_ranking_activation_transition`` and append it via
``append_ranking_activation_transition``. It never fabricates a CRAT, never runs
P8V/P8W capture, never replaces ranking, and never touches an order path.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.portfolio.factor_candidate_activate_shadow_transition_contracts import (
    ShadowActivationTransitionContractError,
    assert_activate_shadow_transition_apply_safe,
    assert_single_operator_activate_shadow_transition,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ACTIVATE_SHADOW_FALSE_FLAG_KEYS,
    APPLIED_ACTION,
    APPLIED_FROM_STATE,
    APPLIED_TO_STATE,
    PRODUCTION_GOVERNANCE_MODE,
    REQUIRED_PREDECESSOR_ACTION,
    REQUIRED_PREVIOUS_ACTION,
    REQUIRED_SOURCE_ACTION,
    REQUIRED_SOURCE_OUTPUT_MODE,
    REQUIRED_SOURCE_STATE,
    RESULTING_OUTPUT_MODE,
    RESULTING_STATE,
    ShadowActivationTransitionApplyEvidence,
    ShadowActivationTransitionApplyResult,
    ShadowActivationTransitionApplyStatus,
    activate_shadow_transition_apply_fingerprint,
)
from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    assert_ranking_activation_gate_ready,
    assert_ranking_activation_transition_safe,
)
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
    SingleOperatorTwoStepActivationProof,
    single_operator_two_step_proof_fingerprint,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_gate import (
    evaluate_shadow_activation_authorization,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_manifest import (
    ShadowActivationAuthorizationJournalState,
    derive_shadow_activation_authorization_state,
    read_shadow_activation_authorization_journal,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    ShadowActivationAuthorizationAction,
    ShadowActivationAuthorizationActionType,
    ShadowActivationAuthorizationEvidence,
    ShadowActivationAuthorizationStatus,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
    ShadowActivationReadinessStatus,
    StoredShadowActivationReadiness,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_repository import (
    ShadowActivationReadinessRepository,
)


class CandidateActivateShadowTransitionApplyError(RuntimeError):
    """Raised when a P9S apply cannot even be attempted safely."""


_NO_SUBMIT_PINS: dict[str, Any] = {
    "network_calls": 0,
    **{key: False for key in ACTIVATE_SHADOW_FALSE_FLAG_KEYS},
}


class ActivateShadowPreflight:
    """Precondition outcome, shared by preflight and apply."""

    def __init__(
        self,
        *,
        last_transition: RankingRolloutActivationTransitionEvidence | None,
        initiate_action: ShadowActivationAuthorizationAction | None,
        confirm_action: ShadowActivationAuthorizationAction | None,
        reason_codes: set[str],
        missing_inputs: list[str],
        authorization_still_authorized: bool,
        authorization_within_ttl: bool,
        authorization_journal_replay_verified: bool,
        cooldown_satisfied: bool,
        same_principal_verified: bool,
        readiness_verified: bool,
        activation_binding_verified: bool,
        source_state_ok: bool,
        head_is_arm_dry_run: bool,
        previous_is_reset: bool,
        source_gate_verified: bool,
    ) -> None:
        self.last_transition = last_transition
        self.initiate_action = initiate_action
        self.confirm_action = confirm_action
        self.reason_codes = reason_codes
        self.missing_inputs = missing_inputs
        self.authorization_still_authorized = authorization_still_authorized
        self.authorization_within_ttl = authorization_within_ttl
        self.authorization_journal_replay_verified = (
            authorization_journal_replay_verified
        )
        self.cooldown_satisfied = cooldown_satisfied
        self.same_principal_verified = same_principal_verified
        self.readiness_verified = readiness_verified
        self.activation_binding_verified = activation_binding_verified
        self.source_state_ok = source_state_ok
        self.head_is_arm_dry_run = head_is_arm_dry_run
        self.previous_is_reset = previous_is_reset
        self.source_gate_verified = source_gate_verified

    @property
    def blocked(self) -> bool:
        return not (
            self.authorization_still_authorized
            and self.authorization_within_ttl
            and self.authorization_journal_replay_verified
            and self.cooldown_satisfied
            and self.same_principal_verified
            and self.readiness_verified
            and self.activation_binding_verified
            and self.source_state_ok
            and self.head_is_arm_dry_run
            and self.previous_is_reset
            and self.source_gate_verified
            and self.initiate_action is not None
            and self.confirm_action is not None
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

    @property
    def observed_head(self) -> str | None:
        return self.last_transition.transition_id if self.last_transition else None


def preflight_activate_shadow_transition_apply(
    authorization: ShadowActivationAuthorizationEvidence,
    *,
    activation_transitions: list[RankingRolloutActivationTransitionEvidence],
    authorization_actions: list[ShadowActivationAuthorizationAction] | None,
    authorization_state: ShadowActivationAuthorizationJournalState | None,
    stored_readiness: StoredShadowActivationReadiness | None,
    source_gate: CandidateRankingRolloutGateEvidence | None,
    apply_operator_principal_id: str,
    now: datetime,
    authorization_journal_error: bool = False,
    activation_journal_error: bool = False,
) -> ActivateShadowPreflight:
    reason_codes: set[str] = {"P9S_APPLY_EVALUATED", "P9S_SINGLE_OPERATOR_TWO_STEP"}
    missing_inputs: list[str] = []
    last = activation_transitions[-1] if activation_transitions else None

    if authorization_journal_error:
        reason_codes.add("P9S_AUTHORIZATION_JOURNAL_REPLAY_FAILED")
        missing_inputs.append("shadow_activation_authorization_journal")
    if activation_journal_error:
        reason_codes.add("P9S_ACTIVATION_JOURNAL_REPLAY_FAILED")
        missing_inputs.append("activation_journal")

    authorization_within_ttl = (
        authorization.expires_at is not None and now <= authorization.expires_at
    )
    if not authorization_within_ttl:
        reason_codes.add("P9S_AUTHORIZATION_EXPIRED_AT_APPLY")

    initiate_action, confirm_action = _two_step_actions(
        authorization_actions or [],
        reason_codes=reason_codes,
        missing_inputs=missing_inputs,
    )

    (
        replay_verified,
        still_authorized,
    ) = _authorization_still_clean(
        authorization,
        stored_readiness=stored_readiness,
        authorization_state=authorization_state,
        activation_transitions=activation_transitions,
        now=now,
        reason_codes=reason_codes,
        missing_inputs=missing_inputs,
    )

    cooldown_satisfied = _cooldown_satisfied(
        authorization, reason_codes=reason_codes, missing_inputs=missing_inputs
    )
    same_principal_verified = _same_principal(
        authorization,
        initiate_action,
        confirm_action,
        apply_operator_principal_id,
        reason_codes=reason_codes,
        missing_inputs=missing_inputs,
    )
    readiness_verified = _readiness_still_ready(
        authorization,
        stored_readiness,
        reason_codes=reason_codes,
        missing_inputs=missing_inputs,
    )
    (
        activation_binding_verified,
        source_state_ok,
        head_is_arm,
        previous_is_reset,
    ) = _activation_still_at_arm_head(
        authorization,
        activation_transitions,
        reason_codes=reason_codes,
        missing_inputs=missing_inputs,
    )
    source_gate_verified = _source_gate_verified(
        source_gate,
        last,
        authorization,
        reason_codes=reason_codes,
        missing_inputs=missing_inputs,
    )

    preflight = ActivateShadowPreflight(
        last_transition=last,
        initiate_action=initiate_action,
        confirm_action=confirm_action,
        reason_codes=reason_codes,
        missing_inputs=missing_inputs,
        authorization_still_authorized=still_authorized,
        authorization_within_ttl=authorization_within_ttl,
        authorization_journal_replay_verified=replay_verified,
        cooldown_satisfied=cooldown_satisfied,
        same_principal_verified=same_principal_verified,
        readiness_verified=readiness_verified,
        activation_binding_verified=activation_binding_verified,
        source_state_ok=source_state_ok,
        head_is_arm_dry_run=head_is_arm,
        previous_is_reset=previous_is_reset,
        source_gate_verified=source_gate_verified,
    )
    if preflight.blocked:
        reason_codes.add("P9S_SHADOW_ACTIVATION_APPLY_BLOCKED")
    else:
        reason_codes.add("P9S_SHADOW_ACTIVATION_PRECONDITIONS_MET")
    return preflight


def _two_step_actions(
    actions: list[ShadowActivationAuthorizationAction],
    *,
    reason_codes: set[str],
    missing_inputs: list[str],
) -> tuple[
    ShadowActivationAuthorizationAction | None,
    ShadowActivationAuthorizationAction | None,
]:
    initiates = [
        item
        for item in actions
        if item.operator_action.action
        is ShadowActivationAuthorizationActionType.INITIATE
    ]
    confirms = [
        item
        for item in actions
        if item.operator_action.action
        is ShadowActivationAuthorizationActionType.CONFIRM
    ]
    terminal = [
        item
        for item in actions
        if item.operator_action.action
        in (
            ShadowActivationAuthorizationActionType.REJECT,
            ShadowActivationAuthorizationActionType.WITHDRAW,
        )
    ]
    if terminal:
        reason_codes.add("P9S_AUTHORIZATION_REJECTED_OR_WITHDRAWN")
        missing_inputs.append("shadow_activation_authorization_journal")
        return None, None
    if len(initiates) != 1 or len(confirms) != 1:
        reason_codes.add("P9S_AUTHORIZATION_ACTION_COUNT_INVALID")
        missing_inputs.append("shadow_activation_authorization_journal")
        return None, None

    initiate, confirm = initiates[0], confirms[0]
    if actions[-1] is not confirm:
        reason_codes.add("P9S_AUTHORIZATION_ACTION_AFTER_CONFIRM")
        missing_inputs.append("shadow_activation_authorization_journal")
        return None, None
    if initiate.action_id == confirm.action_id:
        reason_codes.add("P9S_AUTHORIZATION_ACTIONS_NOT_DISTINCT")
        return None, None
    if initiate.output_fingerprint == confirm.output_fingerprint:
        reason_codes.add("P9S_AUTHORIZATION_ACTIONS_NOT_DISTINCT")
        return None, None
    if (
        initiate.operator_action.recorded_at
        >= confirm.operator_action.recorded_at
    ):
        reason_codes.add("P9S_AUTHORIZATION_ACTIONS_NOT_TIME_SEPARATED")
        return None, None
    reason_codes.add("P9S_TWO_TIME_SEPARATED_CONFIRMATIONS")
    return initiate, confirm


def _authorization_still_clean(
    authorization: ShadowActivationAuthorizationEvidence,
    *,
    stored_readiness: StoredShadowActivationReadiness | None,
    authorization_state: ShadowActivationAuthorizationJournalState | None,
    activation_transitions: list[RankingRolloutActivationTransitionEvidence],
    now: datetime,
    reason_codes: set[str],
    missing_inputs: list[str],
) -> tuple[bool, bool]:
    if authorization_state is None or stored_readiness is None:
        missing_inputs.append("authorization_replay")
        reason_codes.add("P9S_AUTHORIZATION_REPLAY_UNAVAILABLE")
        return False, False

    journal_bound = authorization_state.binding is not None and (
        authorization_state.binding.readiness_id == authorization.readiness_id
        and authorization_state.binding.readiness_fingerprint
        == authorization.readiness_fingerprint
    )
    source_snapshot_match = False
    current_authorized = False
    try:
        replayed = evaluate_shadow_activation_authorization(
            stored_readiness,
            journal_state=authorization_state,
            activation_lineage=activation_transitions,
            now=authorization.evaluated_at,
        )
        source_snapshot_match = (
            replayed.authorization_id == authorization.authorization_id
            and replayed.output_fingerprint == authorization.output_fingerprint
        )
        current = evaluate_shadow_activation_authorization(
            stored_readiness,
            journal_state=authorization_state,
            activation_lineage=activation_transitions,
            now=now,
        )
        current_authorized = (
            current.status
            is ShadowActivationAuthorizationStatus.SHADOW_ACTIVATION_AUTHORIZED
        )
        if not current_authorized:
            reason_codes.add(f"P9S_AUTHORIZATION_STATUS_{current.status.value}")
    except Exception:
        reason_codes.add("P9S_AUTHORIZATION_REPLAY_MISMATCH")
        missing_inputs.append("authorization_replay")

    if not journal_bound:
        reason_codes.add("P9S_AUTHORIZATION_READINESS_BINDING_MISMATCH")
        missing_inputs.append("readiness_id")
    if not source_snapshot_match:
        reason_codes.add("P9S_SHAE_FINGERPRINT_REPLAY_MISMATCH")
        missing_inputs.append("authorization_fingerprint")
    if not authorization_state.violations:
        pass
    else:
        reason_codes.update(authorization_state.violations)

    replay_verified = (
        journal_bound and source_snapshot_match and not authorization_state.violations
    )
    still_authorized = replay_verified and current_authorized
    if replay_verified:
        reason_codes.add("P9S_AUTHORIZATION_JOURNAL_REPLAY_VERIFIED")
    if still_authorized:
        reason_codes.add("P9S_AUTHORIZATION_STILL_AUTHORIZED")
    else:
        reason_codes.add("P9S_AUTHORIZATION_NOT_CURRENTLY_AUTHORIZED")
    return replay_verified, still_authorized


def _cooldown_satisfied(
    authorization: ShadowActivationAuthorizationEvidence,
    *,
    reason_codes: set[str],
    missing_inputs: list[str],
) -> bool:
    ok = bool(
        authorization.cooldown_satisfied
        and authorization.initiated_at is not None
        and authorization.confirmed_at is not None
        and authorization.earliest_confirm_at is not None
        and authorization.initiated_at < authorization.confirmed_at
        and authorization.confirmed_at >= authorization.earliest_confirm_at
    )
    if ok:
        reason_codes.add("P9S_COOLDOWN_SATISFIED")
    else:
        reason_codes.add("P9S_COOLDOWN_NOT_SATISFIED")
        missing_inputs.append("confirmed_at")
    return ok


def _same_principal(
    authorization: ShadowActivationAuthorizationEvidence,
    initiate: ShadowActivationAuthorizationAction | None,
    confirm: ShadowActivationAuthorizationAction | None,
    apply_operator_principal_id: str,
    *,
    reason_codes: set[str],
    missing_inputs: list[str],
) -> bool:
    principal = (apply_operator_principal_id or "").strip()
    designated = authorization.designated_operator_principal_id
    if not principal:
        reason_codes.add("P9S_APPLY_PRINCIPAL_REQUIRED")
        missing_inputs.append("apply_operator_principal_id")
        return False
    if initiate is None or confirm is None:
        return False
    # Identity is the principal id only. A display name is audit metadata and can
    # never make one person into two, nor two people into one.
    ok = (
        designated
        == authorization.initiated_by_principal_id
        == authorization.confirmed_by_principal_id
        == initiate.operator_action.operator_principal_id
        == confirm.operator_action.operator_principal_id
        == principal
    )
    if ok:
        reason_codes.add("P9S_SAME_PRINCIPAL_VERIFIED")
    else:
        reason_codes.add("P9S_APPLY_PRINCIPAL_MISMATCH")
        missing_inputs.append("apply_operator_principal_id")
    return ok


def _readiness_still_ready(
    authorization: ShadowActivationAuthorizationEvidence,
    stored_readiness: StoredShadowActivationReadiness | None,
    *,
    reason_codes: set[str],
    missing_inputs: list[str],
) -> bool:
    if stored_readiness is None:
        reason_codes.add("P9S_READINESS_NOT_FOUND")
        missing_inputs.append("readiness_id")
        return False
    if (
        stored_readiness.evidence_status
        is not ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READY_CANDIDATE
    ):
        reason_codes.add(f"P9S_READINESS_STATUS_{stored_readiness.evidence_status.value}")
        missing_inputs.append("readiness_id")
        return False
    evidence = stored_readiness.evidence
    ok = (
        evidence.readiness_id == authorization.readiness_id
        and evidence.output_fingerprint == authorization.readiness_fingerprint
        and evidence.shadow_activation_ready_candidate
    )
    if ok:
        reason_codes.add("P9S_READINESS_VERIFIED")
    else:
        reason_codes.add("P9S_READINESS_FINGERPRINT_MISMATCH")
        missing_inputs.append("readiness_fingerprint")
    return ok


def _activation_still_at_arm_head(
    authorization: ShadowActivationAuthorizationEvidence,
    activation_transitions: list[RankingRolloutActivationTransitionEvidence],
    *,
    reason_codes: set[str],
    missing_inputs: list[str],
) -> tuple[bool, bool, bool, bool]:
    if not activation_transitions:
        reason_codes.add("P9S_ACTIVATION_LINEAGE_EMPTY")
        missing_inputs.append("activation_lineage")
        return False, False, False, False

    chain_ok = _chain_is_intact(activation_transitions)
    if not chain_ok:
        reason_codes.add("P9S_ACTIVATION_LINEAGE_REPLAY_MISMATCH")
        missing_inputs.append("activation_lineage")

    head = activation_transitions[-1]
    source_state_ok = (
        head.to_state is REQUIRED_SOURCE_STATE
        and head.output_mode is REQUIRED_SOURCE_OUTPUT_MODE
    )
    if not source_state_ok:
        reason_codes.add("P9S_ACTIVATION_NOT_DRY_RUN_ARMED")

    head_is_arm = (
        head.action is REQUIRED_SOURCE_ACTION
        and head.transition_id == authorization.arm_dry_run_transition_id
    )
    if not head_is_arm:
        reason_codes.add("P9S_HEAD_NOT_LINKED_ARM_DRY_RUN")
        missing_inputs.append("source_arm_dry_run_transition_id")
    if head.action is RankingActivationAction.ACTIVATE_SHADOW:
        reason_codes.add("P9S_ACTIVATE_SHADOW_ALREADY_APPLIED")
    if head.action is RankingActivationAction.DISARM:
        reason_codes.add("P9S_DISARM_HEAD")

    # A rolled-back cycle legitimately leaves a historical ACTIVATE_SHADOW earlier in
    # the chain, so only this cycle matters: nothing may follow the source ARM_DRY_RUN.
    source_arm = next(
        (
            item
            for item in activation_transitions
            if item.transition_id == authorization.arm_dry_run_transition_id
        ),
        None,
    )
    if source_arm is not None:
        later = activation_transitions[activation_transitions.index(source_arm) + 1 :]
        if later:
            reason_codes.add("P9S_TRANSITION_AFTER_SOURCE_ARM_DRY_RUN")
            missing_inputs.append("activation_head")
        if any(
            item.action is RankingActivationAction.ACTIVATE_SHADOW for item in later
        ):
            reason_codes.add("P9S_ACTIVATE_SHADOW_ALREADY_APPLIED")

    previous = activation_transitions[-2] if len(activation_transitions) >= 2 else None
    predecessor = activation_transitions[-3] if len(activation_transitions) >= 3 else None
    previous_is_reset = (
        previous is not None
        and previous.action is REQUIRED_PREVIOUS_ACTION
        and previous.transition_id == authorization.reset_transition_id
        and head.previous_transition_id == authorization.reset_transition_id
    )
    if not previous_is_reset:
        reason_codes.add("P9S_PREVIOUS_NOT_P9I_RESET")
        missing_inputs.append("source_reset_transition_id")
    elif (
        previous.previous_transition_id != authorization.confirm_transition_id
        or predecessor is None
        or predecessor.action is not REQUIRED_PREDECESSOR_ACTION
        or predecessor.transition_id != authorization.confirm_transition_id
    ):
        previous_is_reset = False
        reason_codes.add("P9S_RESET_PREDECESSOR_NOT_CONFIRM_ROLLBACK")
        missing_inputs.append("source_confirm_transition_id")

    binding_ok = chain_ok and source_state_ok and head_is_arm and previous_is_reset
    if head.adoption_id != authorization.adoption_id:
        binding_ok = False
        reason_codes.add("P9S_ADOPTION_BINDING_MISMATCH")
        missing_inputs.append("adoption_id")
    if (
        head.source_gate_id != authorization.source_gate_id
        or head.source_gate_fingerprint != authorization.source_gate_fingerprint
    ):
        binding_ok = False
        reason_codes.add("P9S_SOURCE_GATE_BINDING_MISMATCH")
        missing_inputs.append("source_gate_id")
    if head.policy_fingerprint != authorization.policy_fingerprint:
        binding_ok = False
        reason_codes.add("P9S_POLICY_BINDING_MISMATCH")
        missing_inputs.append("policy_fingerprint")

    if binding_ok:
        reason_codes.add("P9S_ACTIVATION_BINDING_VERIFIED")
        reason_codes.add("P9S_ACTIVATION_DRY_RUN_ARMED_AT_ARM_HEAD")
    return binding_ok, source_state_ok, head_is_arm, previous_is_reset


def _source_gate_verified(
    source_gate: CandidateRankingRolloutGateEvidence | None,
    head: RankingRolloutActivationTransitionEvidence | None,
    authorization: ShadowActivationAuthorizationEvidence,
    *,
    reason_codes: set[str],
    missing_inputs: list[str],
) -> bool:
    if source_gate is None:
        reason_codes.add("P9S_SOURCE_GATE_REQUIRED_FOR_P8U_MACHINE")
        missing_inputs.append("source_gate")
        return False
    try:
        assert_ranking_activation_gate_ready(source_gate)
    except Exception:
        reason_codes.add("P9S_SOURCE_GATE_NOT_READY")
        missing_inputs.append("source_gate")
        return False
    ok = (
        head is not None
        and source_gate.gate_id == authorization.source_gate_id
        and source_gate.gate_id == head.source_gate_id
        and source_gate.output_fingerprint == authorization.source_gate_fingerprint
        and source_gate.output_fingerprint == head.source_gate_fingerprint
        and source_gate.adoption_id == authorization.adoption_id
        and source_gate.adoption_id == head.adoption_id
        and source_gate.policy_fingerprint == authorization.policy_fingerprint
        and source_gate.policy_fingerprint == head.policy_fingerprint
    )
    if ok:
        reason_codes.add("P9S_SOURCE_GATE_VERIFIED")
    else:
        reason_codes.add("P9S_SOURCE_GATE_LINEAGE_MISMATCH")
        missing_inputs.append("source_gate")
    return ok


def _chain_is_intact(
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> bool:
    if [item.sequence_index for item in lineage] != list(range(len(lineage))):
        return False
    if lineage[0].previous_transition_id is not None:
        return False
    for previous, current in zip(lineage, lineage[1:]):
        if current.previous_transition_id != previous.transition_id:
            return False
        if current.from_state is not previous.to_state:
            return False
    for transition in lineage:
        try:
            assert_ranking_activation_transition_safe(transition)
        except Exception:
            return False
    return True


def build_single_operator_proof(
    authorization: ShadowActivationAuthorizationEvidence,
    preflight: ActivateShadowPreflight,
) -> SingleOperatorTwoStepActivationProof:
    """One principal, two separate actions. The shape has no co-operator field."""
    initiate = preflight.initiate_action
    confirm = preflight.confirm_action
    if initiate is None or confirm is None:
        raise CandidateActivateShadowTransitionApplyError(
            "P9S_AUTHORIZATION_ACTION_COUNT_INVALID"
        )
    required = (
        authorization.initiated_at,
        authorization.earliest_confirm_at,
        authorization.confirmed_at,
        authorization.expires_at,
        authorization.observed_activation_head,
        authorization.adoption_id,
        authorization.source_gate_id,
        authorization.source_gate_fingerprint,
        authorization.policy_fingerprint,
    )
    if any(item is None for item in required):
        raise CandidateActivateShadowTransitionApplyError("P9S_PROOF_BINDING_INCOMPLETE")

    payload = {
        "authorization_id": authorization.authorization_id,
        "authorization_fingerprint": authorization.output_fingerprint,
        "designated_operator_principal_id": (
            authorization.designated_operator_principal_id
        ),
        "initiate_action_id": initiate.action_id,
        "initiate_action_fingerprint": initiate.output_fingerprint,
        "confirm_action_id": confirm.action_id,
        "confirm_action_fingerprint": confirm.output_fingerprint,
        "initiated_at": authorization.initiated_at,
        "earliest_confirm_at": authorization.earliest_confirm_at,
        "confirmed_at": authorization.confirmed_at,
        "expires_at": authorization.expires_at,
        "readiness_id": authorization.readiness_id,
        "readiness_fingerprint": authorization.readiness_fingerprint,
        "observed_activation_head": authorization.observed_activation_head,
        "adoption_id": authorization.adoption_id,
        "source_gate_id": authorization.source_gate_id,
        "source_gate_fingerprint": authorization.source_gate_fingerprint,
        "policy_fingerprint": authorization.policy_fingerprint,
    }
    return SingleOperatorTwoStepActivationProof(
        **payload,
        proof_fingerprint=single_operator_two_step_proof_fingerprint(payload),
    )


async def load_stored_readiness(
    session: AsyncSession,
    authorization: ShadowActivationAuthorizationEvidence,
    *,
    activation_lineage: list[RankingRolloutActivationTransitionEvidence],
    now: datetime,
) -> StoredShadowActivationReadiness | None:
    """Load P9Q fresh; its repository re-reads P9O/P9P and re-checks live P8U."""
    return await ShadowActivationReadinessRepository(
        session
    ).get_shadow_activation_readiness(
        authorization.readiness_id,
        now=now,
        live_activation_lineage=activation_lineage,
    )


async def preflight_activate_shadow(
    session: AsyncSession,
    authorization: ShadowActivationAuthorizationEvidence,
    *,
    activation_journal_path: str | Path,
    authorization_journal_path: str | Path,
    source_gate: CandidateRankingRolloutGateEvidence,
    apply_operator_principal_id: str,
    now: datetime,
) -> ActivateShadowPreflight:
    """Full validation with no mutation of any kind."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateActivateShadowTransitionApplyError("P9S_TIME_NOT_AWARE")

    activation_error = False
    try:
        transitions = read_ranking_activation_journal(activation_journal_path)
    except Exception:
        transitions = []
        activation_error = True

    authorization_error = False
    try:
        actions = read_shadow_activation_authorization_journal(
            authorization_journal_path
        )
        authorization_state = derive_shadow_activation_authorization_state(actions)
    except Exception:
        actions = None
        authorization_state = None
        authorization_error = True

    stored_readiness = await load_stored_readiness(
        session, authorization, activation_lineage=transitions, now=now
    )

    return preflight_activate_shadow_transition_apply(
        authorization,
        activation_transitions=transitions,
        authorization_actions=actions,
        authorization_state=authorization_state,
        stored_readiness=stored_readiness,
        source_gate=source_gate,
        apply_operator_principal_id=apply_operator_principal_id,
        now=now,
        authorization_journal_error=authorization_error,
        activation_journal_error=activation_error,
    )


async def apply_activate_shadow_transition(
    session: AsyncSession,
    authorization: ShadowActivationAuthorizationEvidence,
    *,
    activation_journal_path: str | Path,
    authorization_journal_path: str | Path,
    source_gate: CandidateRankingRolloutGateEvidence,
    apply_operator_principal_id: str,
    reason: str,
    now: datetime,
    apply_operator_display_name: str | None = None,
    apply_manifest_path: str | Path | None = None,
    co_operator_requested: bool = False,
    dual_operator_requested: bool = False,
    ranking_replacement_requested: bool = False,
    candidate_selection_replacement_requested: bool = False,
    adopted_ranking_authoritative_requested: bool = False,
    target_weight_replacement_requested: bool = False,
    capture_requested: bool = False,
    order_intent_requested: bool = False,
    oms_submit_requested: bool = False,
    broker_order_requested: bool = False,
    kis_path_requested: bool = False,
    rollback_execution_requested: bool = False,
) -> ShadowActivationTransitionApplyResult:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateActivateShadowTransitionApplyError("P9S_TIME_NOT_AWARE")
    _assert_no_forbidden_requests(
        {
            # There is no second operator in this governance model. Asking for one
            # is a hard error, never a fallback.
            "co_operator_requested": co_operator_requested,
            "dual_operator_requested": dual_operator_requested,
            "ranking_replacement_requested": ranking_replacement_requested,
            "candidate_selection_replacement_requested": (
                candidate_selection_replacement_requested
            ),
            "adopted_ranking_authoritative_requested": (
                adopted_ranking_authoritative_requested
            ),
            "target_weight_replacement_requested": target_weight_replacement_requested,
            "capture_requested": capture_requested,
            "order_intent_requested": order_intent_requested,
            "oms_submit_requested": oms_submit_requested,
            "broker_order_requested": broker_order_requested,
            "kis_path_requested": kis_path_requested,
            "rollback_execution_requested": rollback_execution_requested,
        }
    )

    preflight = await preflight_activate_shadow(
        session,
        authorization,
        activation_journal_path=activation_journal_path,
        authorization_journal_path=authorization_journal_path,
        source_gate=source_gate,
        apply_operator_principal_id=apply_operator_principal_id,
        now=now,
    )

    if preflight.blocked:
        evidence = _build_evidence(
            authorization,
            preflight,
            apply_operator_principal_id=apply_operator_principal_id,
            apply_operator_display_name=apply_operator_display_name,
            now=now,
            transition=None,
            proof=None,
        )
        _record(apply_manifest_path, evidence)
        return ShadowActivationTransitionApplyResult(evidence=evidence, transition=None)

    proof = build_single_operator_proof(authorization, preflight)

    operator_action = make_ranking_activation_operator_action(
        RankingActivationAction.ACTIVATE_SHADOW,
        operator_name=(apply_operator_display_name or apply_operator_principal_id),
        operator_principal_id=apply_operator_principal_id.strip(),
        reason=reason,
        approved_at=now,
    )
    transition = build_ranking_activation_transition(
        RankingActivationAction.ACTIVATE_SHADOW,
        now=now,
        operator_action=operator_action,
        co_operator_action=None,
        previous_transition=preflight.last_transition,
        p8t_gate=source_gate,
        governance_mode=PRODUCTION_GOVERNANCE_MODE,
        governance_proof=proof,
    )
    assert_single_operator_activate_shadow_transition(transition)

    append_ranking_activation_transition(activation_journal_path, transition)
    _verify_post_append(activation_journal_path, transition)

    evidence = _build_evidence(
        authorization,
        preflight,
        apply_operator_principal_id=apply_operator_principal_id,
        apply_operator_display_name=apply_operator_display_name,
        now=now,
        transition=transition,
        proof=proof,
    )
    _record(apply_manifest_path, evidence)
    return ShadowActivationTransitionApplyResult(
        evidence=evidence, transition=transition
    )


def _verify_post_append(
    activation_journal_path: str | Path,
    transition: RankingRolloutActivationTransitionEvidence,
) -> None:
    try:
        transitions = read_ranking_activation_journal(activation_journal_path)
    except Exception as exc:
        raise CandidateActivateShadowTransitionApplyError(
            "P9S_POST_APPEND_VERIFICATION_FAILED"
        ) from exc
    if not transitions or transitions[-1].transition_id != transition.transition_id:
        raise CandidateActivateShadowTransitionApplyError(
            "P9S_POST_APPEND_VERIFICATION_FAILED"
        )
    head = transitions[-1]
    if (
        head.action is not RankingActivationAction.ACTIVATE_SHADOW
        or head.to_state is not RESULTING_STATE
        or head.output_mode is not RESULTING_OUTPUT_MODE
        or head.co_operator_action is not None
    ):
        raise CandidateActivateShadowTransitionApplyError(
            "P9S_POST_APPEND_VERIFICATION_FAILED"
        )
    try:
        assert_single_operator_activate_shadow_transition(head)
    except ShadowActivationTransitionContractError as exc:
        raise CandidateActivateShadowTransitionApplyError(
            "P9S_POST_APPEND_VERIFICATION_FAILED"
        ) from exc


def _build_evidence(
    authorization: ShadowActivationAuthorizationEvidence,
    preflight: ActivateShadowPreflight,
    *,
    apply_operator_principal_id: str,
    apply_operator_display_name: str | None,
    now: datetime,
    transition: RankingRolloutActivationTransitionEvidence | None,
    proof: SingleOperatorTwoStepActivationProof | None,
) -> ShadowActivationTransitionApplyEvidence:
    applied = transition is not None
    reason_codes = set(preflight.reason_codes)
    if applied:
        reason_codes.add("P9S_SHADOW_ACTIVATION_APPLIED")
        reason_codes.add("P9S_SHADOW_ACTIVE_DUAL_WRITE_SHADOW")
        reason_codes.add("P9S_NO_CO_OPERATOR")
        reason_codes.add("P9S_RANKING_REPLACEMENT_BLOCKED")

    display = (apply_operator_display_name or "").strip() or None
    payload: dict[str, Any] = {
        "status": (
            ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED.value
            if applied
            else ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLY_BLOCKED.value
        ),
        "governance_mode": PRODUCTION_GOVERNANCE_MODE.value,
        "required_real_operator_count": 1,
        "required_authorization_action_count": 2,
        "co_operator_required": False,
        "evaluated_at": now,
        "applied_at": now if applied else None,
        "authorization_id": authorization.authorization_id,
        "authorization_fingerprint": authorization.output_fingerprint,
        "initiate_action_id": (
            preflight.initiate_action.action_id if preflight.initiate_action else None
        ),
        "initiate_action_fingerprint": (
            preflight.initiate_action.output_fingerprint
            if preflight.initiate_action
            else None
        ),
        "confirm_action_id": (
            preflight.confirm_action.action_id if preflight.confirm_action else None
        ),
        "confirm_action_fingerprint": (
            preflight.confirm_action.output_fingerprint
            if preflight.confirm_action
            else None
        ),
        "designated_operator_principal_id": (
            authorization.designated_operator_principal_id
        ),
        "apply_operator_principal_id": apply_operator_principal_id.strip(),
        "apply_operator_display_name": display,
        "initiated_at": authorization.initiated_at,
        "earliest_confirm_at": authorization.earliest_confirm_at,
        "confirmed_at": authorization.confirmed_at,
        "expires_at": authorization.expires_at,
        "cooldown_satisfied": preflight.cooldown_satisfied,
        "authorization_within_ttl": preflight.authorization_within_ttl,
        "authorization_journal_replay_verified": (
            preflight.authorization_journal_replay_verified
        ),
        "same_principal_verified": preflight.same_principal_verified,
        "authorization_still_authorized": preflight.authorization_still_authorized,
        "readiness_verified": preflight.readiness_verified,
        "activation_binding_verified": preflight.activation_binding_verified,
        "source_state_ok": preflight.source_state_ok,
        "head_is_arm_dry_run": preflight.head_is_arm_dry_run,
        "previous_is_reset": preflight.previous_is_reset,
        "source_gate_verified": preflight.source_gate_verified,
        "readiness_id": authorization.readiness_id,
        "readiness_fingerprint": authorization.readiness_fingerprint,
        "source_arm_dry_run_transition_id": authorization.arm_dry_run_transition_id,
        "source_reset_transition_id": authorization.reset_transition_id,
        "applied_transition_id": transition.transition_id if applied else None,
        "adoption_id": authorization.adoption_id,
        "source_gate_id": authorization.source_gate_id,
        "source_gate_fingerprint": authorization.source_gate_fingerprint,
        "policy_fingerprint": authorization.policy_fingerprint,
        "governance_proof_fingerprint": proof.proof_fingerprint if proof else None,
        "observed_pre_apply_state": preflight.observed_state.value,
        "observed_pre_apply_output_mode": preflight.observed_output_mode.value,
        "observed_pre_apply_head": preflight.observed_head,
        "resulting_activation_state": transition.to_state.value if applied else None,
        "resulting_output_mode": transition.output_mode.value if applied else None,
        "proposed_action": APPLIED_ACTION,
        "proposed_from_state": APPLIED_FROM_STATE,
        "proposed_to_state": APPLIED_TO_STATE,
        "transition_applied": applied,
        "activate_shadow_applied": applied,
        "shadow_activated": applied,
        "shadow_active": applied,
        "reason_codes": sorted(reason_codes),
        "missing_inputs": sorted(set(preflight.missing_inputs)),
        **_NO_SUBMIT_PINS,
    }
    fingerprint = activate_shadow_transition_apply_fingerprint(payload)
    evidence = ShadowActivationTransitionApplyEvidence(
        apply_id="SATE-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )
    assert_activate_shadow_transition_apply_safe(evidence)
    return evidence


def _record(
    path: str | Path | None,
    evidence: ShadowActivationTransitionApplyEvidence,
) -> None:
    if path is None:
        return
    from backend.portfolio.factor_candidate_activate_shadow_transition_manifest import (
        append_activate_shadow_transition_apply_evidence,
    )

    append_activate_shadow_transition_apply_evidence(path, evidence)


def _assert_no_forbidden_requests(requested_flags: dict[str, bool]) -> None:
    for name, requested in requested_flags.items():
        if requested:
            raise CandidateActivateShadowTransitionApplyError(
                f"P9S_{name.upper()}_FORBIDDEN"
            )
