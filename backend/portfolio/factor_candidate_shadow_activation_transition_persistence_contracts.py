"""P9T fail-closed persistence contracts: independent replay of everything.

Nothing here trusts the SATE JSON. The P8U lineage, the P9R SHAA journal, and the
single-operator governance proof are each replayed from their stored rows and
re-fingerprinted; the P9Q/P9O/P9P bindings are re-read through their repositories.

Two distinctions are load-bearing:

* A validly applied ACTIVATE_SHADOW is an **immutable historical fact**. A later
  legitimate descendant (REQUEST_ROLLBACK, CONFIRM_ROLLBACK, RESET, a new cycle)
  extends the chain and must not retroactively invalidate it. Only a *missing or
  altered* stored transition, or a live chain that **forks at or before** it, is a
  replay failure.
* Structural corruption is BLOCKED. Operator judgment and post-apply revocation are
  DISPUTED. They are never conflated.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ACTIVATE_SHADOW_FALSE_FLAG_KEYS,
    PRODUCTION_GOVERNANCE_MODE,
    RESULTING_OUTPUT_MODE,
    RESULTING_STATE,
    ShadowActivationTransitionApplyEvidence,
    ShadowActivationTransitionApplyStatus,
    activate_shadow_transition_apply_fingerprint,
)
from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    CANDIDATE_RANKING_ACTIVATION_SCHEMA_VERSION_V2,
    RankingActivationAction,
    RankingActivationGovernanceMode,
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
    SingleOperatorTwoStepActivationProof,
    ranking_activation_transition_fingerprint,
    single_operator_two_step_proof_fingerprint,
)
from backend.portfolio.factor_candidate_ranking_rollout_contracts import (
    assert_ranking_rollout_gate_ready,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_gate import (
    evaluate_shadow_activation_authorization,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_manifest import (
    derive_shadow_activation_authorization_state,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    ShadowActivationAuthorizationAction,
    ShadowActivationAuthorizationActionType,
    shadow_activation_authorization_action_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
    ShadowActivationReadinessStatus,
    StoredShadowActivationReadiness,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_models import (
    SHADOW_ACTIVATION_CARRY_THROUGH_KEYS,
    TERMINAL_AUTHORIZATION_ACTIONS,
    LiveActivationObservation,
    ShadowActivationTransitionPersistenceStatus,
    StoredShadowActivationTransitionApply,
    authorization_snapshot_prefix_length,
)


class ShadowActivationTransitionPersistenceContractError(RuntimeError):
    """Raised when a P9T input or persisted row violates the audit boundary."""


_FALSE_ONLY_FIELDS = set(ACTIVATE_SHADOW_FALSE_FLAG_KEYS)

_ACTIVATE_SHADOW = RankingActivationAction.ACTIVATE_SHADOW
_ARM_DRY_RUN = RankingActivationAction.ARM_DRY_RUN
_RESET = RankingActivationAction.RESET
_CONFIRM_ROLLBACK = RankingActivationAction.CONFIRM_ROLLBACK


def assert_shadow_activation_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_UNSAFE_PAYLOAD"
        ) from exc


def assert_shadow_activation_transition_persistable(
    evidence: ShadowActivationTransitionApplyEvidence,
) -> None:
    try:
        validated = ShadowActivationTransitionApplyEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_shadow_activation_payload_safe(validated.model_dump(mode="json"))
    except ShadowActivationTransitionPersistenceContractError:
        raise
    except Exception as exc:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_EVIDENCE_UNSAFE"
        ) from exc
    if (
        activate_shadow_transition_apply_fingerprint(evidence)
        != evidence.output_fingerprint
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_EVIDENCE_FINGERPRINT_MISMATCH"
        )
    if evidence.network_calls != 0:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_NETWORK_CALLS_NONZERO"
        )
    for key in ACTIVATE_SHADOW_FALSE_FLAG_KEYS:
        if getattr(evidence, key, False) is not False:
            raise ShadowActivationTransitionPersistenceContractError(
                "P9T_NO_EXECUTION_VIOLATION"
            )
    if evidence.governance_mode is not PRODUCTION_GOVERNANCE_MODE:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_GOVERNANCE_MODE_INVALID"
        )
    # A *blocked* apply may legitimately name a different principal -- a foreign
    # principal attempting the apply is precisely one reason P9S refuses. Only a
    # successful apply must have been performed by the designated operator.
    if (
        evidence.status
        is ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED
        and evidence.apply_operator_principal_id
        != evidence.designated_operator_principal_id
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_APPLY_PRINCIPAL_MISMATCH"
        )


def assert_shadow_activation_carry_through_complete(
    evidence: ShadowActivationTransitionApplyEvidence,
) -> None:
    if evidence.status is not ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED:
        return
    for key in SHADOW_ACTIVATION_CARRY_THROUGH_KEYS:
        if getattr(evidence, key) is None:
            raise ShadowActivationTransitionPersistenceContractError(
                f"P9T_CARRY_THROUGH_INCOMPLETE:{key}"
            )
    if evidence.policy_fingerprint is None:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_CARRY_THROUGH_INCOMPLETE:policy_fingerprint"
        )


def assert_transition_lineage_valid(
    evidence: ShadowActivationTransitionApplyEvidence,
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    """Replay the stored P8U rows: mixed p8u.v1 / p8u.v2, fail closed on any drift."""
    if not lineage:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_TRANSITION_LINEAGE_EMPTY"
        )
    if [item.sequence_index for item in lineage] != list(range(len(lineage))):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_TRANSITION_SEQUENCE_GAP"
        )
    if lineage[0].previous_transition_id is not None:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_TRANSITION_ROOT_MISMATCH"
        )
    if len({item.transition_id for item in lineage}) != len(lineage):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_TRANSITION_ID_DUPLICATE"
        )
    for previous, current in zip(lineage, lineage[1:]):
        if current.previous_transition_id != previous.transition_id:
            raise ShadowActivationTransitionPersistenceContractError(
                "P9T_TRANSITION_CHAIN_BROKEN"
            )
        if current.from_state is not previous.to_state:
            raise ShadowActivationTransitionPersistenceContractError(
                "P9T_TRANSITION_STATE_DISCONTINUITY"
            )

    # Every row must recreate its own fingerprint and CRAT id. p8u.v1 rows omit the
    # null governance fields from the hash input; p8u.v2 rows include them.
    for transition in lineage:
        fingerprint = ranking_activation_transition_fingerprint(transition)
        if fingerprint != transition.output_fingerprint:
            raise ShadowActivationTransitionPersistenceContractError(
                "P9T_TRANSITION_FINGERPRINT_MISMATCH"
            )
        if transition.transition_id != "CRAT-" + fingerprint[:24]:
            raise ShadowActivationTransitionPersistenceContractError(
                "P9T_TRANSITION_ID_MISMATCH"
            )

    if evidence.status is not ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED:
        _assert_blocked_lineage(evidence, lineage)
        return

    _assert_applied_cycle(evidence, lineage)


def _assert_blocked_lineage(
    evidence: ShadowActivationTransitionApplyEvidence,
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    head = lineage[-1]
    if head.to_state.value != evidence.observed_pre_apply_state.value:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_OBSERVED_STATE_MISMATCH"
        )
    if head.output_mode.value != evidence.observed_pre_apply_output_mode.value:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_OBSERVED_OUTPUT_MISMATCH"
        )
    if evidence.applied_transition_id is not None:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_BLOCKED_APPLY_HAS_CRAT"
        )


def _assert_applied_cycle(
    evidence: ShadowActivationTransitionApplyEvidence,
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    """Checks are scoped to the P9S cycle.

    An older rolled-back cycle legitimately contains its own ACTIVATE_SHADOW; that is
    history, not a conflict, so this never scans the whole chain for the action.
    """
    if len(lineage) < 4:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_APPLIED_CYCLE_TOO_SHORT"
        )
    head, arm, reset, confirm = lineage[-1], lineage[-2], lineage[-3], lineage[-4]

    if head.transition_id != evidence.applied_transition_id:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_APPLIED_CRAT_MISMATCH"
        )
    if head.action is not _ACTIVATE_SHADOW:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_APPLIED_ACTION_MISMATCH"
        )
    if head.schema_version != CANDIDATE_RANKING_ACTIVATION_SCHEMA_VERSION_V2:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_APPLIED_SCHEMA_NOT_V2"
        )
    if head.from_state is not RankingRolloutActivationState.DRY_RUN_ARMED:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_APPLIED_FROM_STATE_MISMATCH"
        )
    if head.to_state is not RESULTING_STATE:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_APPLIED_TO_STATE_MISMATCH"
        )
    if head.output_mode is not RESULTING_OUTPUT_MODE:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_APPLIED_OUTPUT_MISMATCH"
        )
    if head.previous_transition_id != evidence.source_arm_dry_run_transition_id:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_APPLIED_PREDECESSOR_MISMATCH"
        )

    if (
        arm.action is not _ARM_DRY_RUN
        or arm.transition_id != evidence.source_arm_dry_run_transition_id
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_SOURCE_ARM_DRY_RUN_MISMATCH"
        )
    if arm.to_state is not RankingRolloutActivationState.DRY_RUN_ARMED:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_SOURCE_ARM_STATE_MISMATCH"
        )
    if arm.output_mode is not RankingRolloutOutputMode.DRY_RUN:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_SOURCE_ARM_OUTPUT_MISMATCH"
        )
    if (
        reset.action is not _RESET
        or reset.transition_id != evidence.source_reset_transition_id
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_SOURCE_RESET_MISMATCH"
        )
    if arm.previous_transition_id != evidence.source_reset_transition_id:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_ARM_RESET_LINK_MISMATCH"
        )
    if confirm.action is not _CONFIRM_ROLLBACK:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_SOURCE_CONFIRM_ROLLBACK_MISMATCH"
        )
    if reset.previous_transition_id != confirm.transition_id:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_RESET_CONFIRM_LINK_MISMATCH"
        )

    for transition in (head, arm):
        if transition.adoption_id != evidence.adoption_id:
            raise ShadowActivationTransitionPersistenceContractError(
                "P9T_ADOPTION_DRIFT"
            )
        if (
            transition.source_gate_id != evidence.source_gate_id
            or transition.source_gate_fingerprint != evidence.source_gate_fingerprint
        ):
            raise ShadowActivationTransitionPersistenceContractError(
                "P9T_SOURCE_GATE_DRIFT"
            )
        if transition.policy_fingerprint != evidence.policy_fingerprint:
            raise ShadowActivationTransitionPersistenceContractError(
                "P9T_POLICY_DRIFT"
            )

    if (
        head.governance_mode
        is not RankingActivationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_APPLIED_GOVERNANCE_MODE_INVALID"
        )
    if head.co_operator_action is not None:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_CO_OPERATOR_PRESENT"
        )
    if head.governance_proof is None:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_APPLIED_GOVERNANCE_PROOF_MISSING"
        )
    if (
        head.operator_action.operator_principal_id
        != evidence.designated_operator_principal_id
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_ACTING_PRINCIPAL_MISMATCH"
        )
    if head.governance_proof.proof_fingerprint != evidence.governance_proof_fingerprint:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_PROOF_FINGERPRINT_MISMATCH"
        )


def assert_authorization_lineage_valid(
    evidence: ShadowActivationTransitionApplyEvidence,
    lineage: list[ShadowActivationAuthorizationAction],
) -> None:
    """Independently replay the stored SHAA rows: one principal, two steps."""
    if not lineage:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_LINEAGE_EMPTY"
        )
    if [item.sequence_index for item in lineage] != list(range(len(lineage))):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_SEQUENCE_GAP"
        )
    if lineage[0].previous_action_id is not None:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_ROOT_MISMATCH"
        )
    if (
        lineage[0].operator_action.action
        is not ShadowActivationAuthorizationActionType.INITIATE
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_MUST_OPEN_WITH_INITIATE"
        )
    if len({item.action_id for item in lineage}) != len(lineage):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_ID_DUPLICATE"
        )
    for previous, current in zip(lineage, lineage[1:]):
        if current.previous_action_id != previous.action_id:
            raise ShadowActivationTransitionPersistenceContractError(
                "P9T_AUTHORIZATION_CHAIN_BROKEN"
            )
    for action in lineage:
        fingerprint = shadow_activation_authorization_action_fingerprint(action)
        if fingerprint != action.output_fingerprint:
            raise ShadowActivationTransitionPersistenceContractError(
                "P9T_AUTHORIZATION_FINGERPRINT_MISMATCH"
            )
        if action.action_id != "SHAA-" + fingerprint[:24]:
            raise ShadowActivationTransitionPersistenceContractError(
                "P9T_AUTHORIZATION_ACTION_ID_MISMATCH"
            )

    terminal_seen = False
    for action in lineage:
        if terminal_seen:
            raise ShadowActivationTransitionPersistenceContractError(
                "P9T_AUTHORIZATION_ACTION_AFTER_TERMINAL"
            )
        if action.operator_action.action in TERMINAL_AUTHORIZATION_ACTIONS:
            terminal_seen = True

    if evidence.status is not ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED:
        return

    prefix = authorization_snapshot_prefix_length(evidence, lineage)
    if prefix == 0:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_SNAPSHOT_MISSING"
        )
    snapshot = lineage[:prefix]

    initiates = [
        item
        for item in snapshot
        if item.operator_action.action
        is ShadowActivationAuthorizationActionType.INITIATE
    ]
    confirms = [
        item
        for item in snapshot
        if item.operator_action.action
        is ShadowActivationAuthorizationActionType.CONFIRM
    ]
    if len(initiates) != 1 or len(confirms) != 1:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_ACTION_COUNT_INVALID"
        )
    if any(
        item.operator_action.action in TERMINAL_AUTHORIZATION_ACTIONS
        for item in snapshot
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_REVOKED_BEFORE_APPLY"
        )

    initiate, confirm = initiates[0], confirms[0]
    if snapshot.index(initiate) >= snapshot.index(confirm):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_INITIATE_MUST_PRECEDE_CONFIRM"
        )
    if initiate.action_id == confirm.action_id:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_ACTIONS_NOT_DISTINCT"
        )
    if initiate.output_fingerprint == confirm.output_fingerprint:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_FINGERPRINTS_NOT_DISTINCT"
        )
    if initiate.operator_action.recorded_at >= confirm.operator_action.recorded_at:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_TIMESTAMPS_NOT_SEPARATED"
        )

    # Identity binds to the principal id only. A display name is audit metadata.
    designated = evidence.designated_operator_principal_id
    policy = initiate.governance_policy
    principals = {
        initiate.operator_action.operator_principal_id,
        confirm.operator_action.operator_principal_id,
        policy.designated_operator_principal_id,
        designated,
        evidence.apply_operator_principal_id,
    }
    if len(principals) != 1:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_PRINCIPAL_MISMATCH"
        )

    earliest = initiate.operator_action.recorded_at + timedelta(
        seconds=policy.minimum_confirmation_delay_seconds
    )
    expires = initiate.operator_action.recorded_at + timedelta(
        seconds=policy.authorization_ttl_seconds
    )
    if confirm.operator_action.recorded_at < earliest:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_COOLDOWN_NOT_SATISFIED"
        )
    if confirm.operator_action.recorded_at > expires:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_CONFIRMATION_OUTSIDE_TTL"
        )

    for action in snapshot:
        if action.binding != initiate.binding:
            raise ShadowActivationTransitionPersistenceContractError(
                "P9T_AUTHORIZATION_BINDING_DRIFT"
            )
        if action.governance_policy != policy:
            raise ShadowActivationTransitionPersistenceContractError(
                "P9T_AUTHORIZATION_POLICY_DRIFT"
            )

    if (
        initiate.action_id != evidence.initiate_action_id
        or confirm.action_id != evidence.confirm_action_id
        or initiate.output_fingerprint != evidence.initiate_action_fingerprint
        or confirm.output_fingerprint != evidence.confirm_action_fingerprint
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_SNAPSHOT_MISMATCH"
        )
    if (
        initiate.binding.readiness_id != evidence.readiness_id
        or initiate.binding.readiness_fingerprint != evidence.readiness_fingerprint
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_READINESS_BINDING_MISMATCH"
        )
    if (
        initiate.binding.observed_activation_head
        != evidence.source_arm_dry_run_transition_id
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_HEAD_BINDING_MISMATCH"
        )
    if (
        initiate.binding.adoption_id != evidence.adoption_id
        or initiate.binding.source_gate_id != evidence.source_gate_id
        or initiate.binding.source_gate_fingerprint != evidence.source_gate_fingerprint
        or initiate.binding.policy_fingerprint != evidence.policy_fingerprint
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_GATE_BINDING_MISMATCH"
        )


def reconstruct_governance_proof(
    evidence: ShadowActivationTransitionApplyEvidence,
    lineage: list[ShadowActivationAuthorizationAction],
) -> SingleOperatorTwoStepActivationProof:
    """Rebuild the proof from the stored SHAA rows and re-derive its fingerprint."""
    prefix = authorization_snapshot_prefix_length(evidence, lineage)
    snapshot = lineage[:prefix]
    initiate = next(
        (
            item
            for item in snapshot
            if item.operator_action.action
            is ShadowActivationAuthorizationActionType.INITIATE
        ),
        None,
    )
    confirm = next(
        (
            item
            for item in snapshot
            if item.operator_action.action
            is ShadowActivationAuthorizationActionType.CONFIRM
        ),
        None,
    )
    if initiate is None or confirm is None:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_PROOF_SNAPSHOT_INCOMPLETE"
        )
    required = (
        evidence.initiated_at,
        evidence.earliest_confirm_at,
        evidence.confirmed_at,
        evidence.expires_at,
        evidence.source_arm_dry_run_transition_id,
        evidence.adoption_id,
        evidence.source_gate_id,
        evidence.source_gate_fingerprint,
        evidence.policy_fingerprint,
    )
    if any(item is None for item in required):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_PROOF_BINDING_INCOMPLETE"
        )
    payload = {
        "authorization_id": evidence.authorization_id,
        "authorization_fingerprint": evidence.authorization_fingerprint,
        "designated_operator_principal_id": (
            evidence.designated_operator_principal_id
        ),
        "initiate_action_id": initiate.action_id,
        "initiate_action_fingerprint": initiate.output_fingerprint,
        "confirm_action_id": confirm.action_id,
        "confirm_action_fingerprint": confirm.output_fingerprint,
        "initiated_at": evidence.initiated_at,
        "earliest_confirm_at": evidence.earliest_confirm_at,
        "confirmed_at": evidence.confirmed_at,
        "expires_at": evidence.expires_at,
        "readiness_id": evidence.readiness_id,
        "readiness_fingerprint": evidence.readiness_fingerprint,
        "observed_activation_head": evidence.source_arm_dry_run_transition_id,
        "adoption_id": evidence.adoption_id,
        "source_gate_id": evidence.source_gate_id,
        "source_gate_fingerprint": evidence.source_gate_fingerprint,
        "policy_fingerprint": evidence.policy_fingerprint,
    }
    try:
        return SingleOperatorTwoStepActivationProof(
            **payload,
            proof_fingerprint=single_operator_two_step_proof_fingerprint(payload),
        )
    except Exception as exc:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_PROOF_RECONSTRUCTION_FAILED"
        ) from exc


def assert_governance_proof_valid(
    evidence: ShadowActivationTransitionApplyEvidence,
    proof: SingleOperatorTwoStepActivationProof,
    transition_lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    """The proof must bind identically to the SATE and to the applied P8U CRAT."""
    if single_operator_two_step_proof_fingerprint(proof) != proof.proof_fingerprint:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_PROOF_FINGERPRINT_MISMATCH"
        )
    if proof.governance_mode != PRODUCTION_GOVERNANCE_MODE.value:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_PROOF_GOVERNANCE_MODE_INVALID"
        )
    if not proof.designated_operator_principal_id.strip():
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_PROOF_PRINCIPAL_MISSING"
        )
    if proof.designated_operator_principal_id != (
        evidence.designated_operator_principal_id
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_PROOF_PRINCIPAL_MISMATCH"
        )
    if proof.proof_fingerprint != evidence.governance_proof_fingerprint:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_PROOF_SATE_BINDING_MISMATCH"
        )
    if (
        proof.readiness_id != evidence.readiness_id
        or proof.readiness_fingerprint != evidence.readiness_fingerprint
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_PROOF_READINESS_MISMATCH"
        )
    if proof.observed_activation_head != evidence.source_arm_dry_run_transition_id:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_PROOF_HEAD_MISMATCH"
        )
    if (
        proof.adoption_id != evidence.adoption_id
        or proof.source_gate_id != evidence.source_gate_id
        or proof.source_gate_fingerprint != evidence.source_gate_fingerprint
        or proof.policy_fingerprint != evidence.policy_fingerprint
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_PROOF_GATE_BINDING_MISMATCH"
        )

    applied = next(
        (
            item
            for item in transition_lineage
            if item.transition_id == evidence.applied_transition_id
        ),
        None,
    )
    if applied is None or applied.governance_proof is None:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_PROOF_CRAT_BINDING_MISSING"
        )
    if applied.governance_proof.proof_fingerprint != proof.proof_fingerprint:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_PROOF_CRAT_BINDING_MISMATCH"
        )
    if applied.governance_proof.model_dump(mode="json") != proof.model_dump(mode="json"):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_PROOF_CRAT_BINDING_MISMATCH"
        )


def assert_source_gate_binding_valid(
    evidence: ShadowActivationTransitionApplyEvidence,
    source_gate: CandidateRankingRolloutGateEvidence | None,
    transition_lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    if evidence.status is not ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED:
        return
    if source_gate is None:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_SOURCE_GATE_MISSING"
        )
    try:
        assert_ranking_rollout_gate_ready(source_gate)
    except Exception as exc:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_SOURCE_GATE_NOT_READY"
        ) from exc
    head = transition_lineage[-1]
    if not (
        source_gate.gate_id == evidence.source_gate_id
        and source_gate.output_fingerprint == evidence.source_gate_fingerprint
        and source_gate.adoption_id == evidence.adoption_id
        and source_gate.policy_fingerprint == evidence.policy_fingerprint
        and source_gate.gate_id == head.source_gate_id
        and source_gate.output_fingerprint == head.source_gate_fingerprint
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_SOURCE_GATE_BINDING_MISMATCH"
        )


def assert_readiness_carry_through_valid(
    evidence: ShadowActivationTransitionApplyEvidence,
    stored_readiness: StoredShadowActivationReadiness | None,
) -> None:
    if stored_readiness is None:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_READINESS_NOT_FOUND"
        )
    readiness = stored_readiness.evidence
    if (
        readiness.readiness_id != evidence.readiness_id
        or readiness.output_fingerprint != evidence.readiness_fingerprint
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_READINESS_FINGERPRINT_MISMATCH"
        )
    if evidence.status is not ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED:
        return
    if readiness.arm_dry_run_transition_id != evidence.source_arm_dry_run_transition_id:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_READINESS_ARM_CRAT_MISMATCH"
        )
    if readiness.reset_transition_id != evidence.source_reset_transition_id:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_READINESS_RESET_CRAT_MISMATCH"
        )
    if (
        readiness.adoption_id != evidence.adoption_id
        or readiness.source_gate_id != evidence.source_gate_id
        or readiness.source_gate_fingerprint != evidence.source_gate_fingerprint
        or readiness.policy_fingerprint != evidence.policy_fingerprint
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_READINESS_GATE_BINDING_MISMATCH"
        )


def assert_authorization_snapshot_valid(
    evidence: ShadowActivationTransitionApplyEvidence,
    readiness_snapshot: StoredShadowActivationReadiness,
    transition_lineage: list[RankingRolloutActivationTransitionEvidence],
    authorization_lineage: list[ShadowActivationAuthorizationAction],
) -> None:
    """Re-derive the P9R SHAE from the stored snapshot and match its fingerprint."""
    if evidence.status is not ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED:
        return
    prefix = authorization_snapshot_prefix_length(evidence, authorization_lineage)
    snapshot = authorization_lineage[:prefix]
    pre_apply = pre_apply_transition_lineage(evidence, transition_lineage)
    try:
        replayed = evaluate_shadow_activation_authorization(
            readiness_snapshot,
            journal_state=derive_shadow_activation_authorization_state(snapshot),
            activation_lineage=pre_apply,
            now=evidence.evaluated_at,
        )
    except Exception as exc:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_REPLAY_FAILED"
        ) from exc
    if (
        replayed.authorization_id != evidence.authorization_id
        or replayed.output_fingerprint != evidence.authorization_fingerprint
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_SHAE_FINGERPRINT_REPLAY_MISMATCH"
        )
    if not replayed.shadow_activation_authorized:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_AUTHORIZATION_INVALID_AT_APPLY"
        )


def pre_apply_transition_lineage(
    evidence: ShadowActivationTransitionApplyEvidence,
    transition_lineage: list[RankingRolloutActivationTransitionEvidence],
) -> list[RankingRolloutActivationTransitionEvidence]:
    """The P8U chain as it stood immediately before the ACTIVATE_SHADOW append."""
    if evidence.transition_applied:
        return transition_lineage[:-1]
    return transition_lineage


def evaluate_live_activation(
    evidence: ShadowActivationTransitionApplyEvidence,
    stored_lineage: list[RankingRolloutActivationTransitionEvidence],
    live_lineage: list[RankingRolloutActivationTransitionEvidence] | None,
) -> tuple[LiveActivationObservation, bool]:
    """Historical fact versus current live state.

    Returns the observation and whether the live journal is *consistent* with the
    stored transition. A legitimate descendant (rollback, reset, a new cycle) is
    consistent: it extends the chain and leaves the historical apply valid. Only a
    missing/altered stored transition or a fork at-or-before it is inconsistent.
    """
    if live_lineage is None:
        return LiveActivationObservation(), True
    if not live_lineage:
        return (
            LiveActivationObservation(live_lineage_supplied=True, live_fork_detected=True),
            False,
        )

    head = live_lineage[-1]
    base = LiveActivationObservation(
        live_lineage_supplied=True,
        current_activation_state=head.to_state,
        current_output_mode=head.output_mode,
        current_activation_head=head.transition_id,
    )
    if not evidence.transition_applied or evidence.applied_transition_id is None:
        # A blocked apply asserts nothing about the live chain.
        return base, True

    if len(live_lineage) < len(stored_lineage):
        return base.model_copy(update={"live_fork_detected": True}), False
    for stored, live in zip(stored_lineage, live_lineage):
        if (
            stored.transition_id != live.transition_id
            or stored.output_fingerprint != live.output_fingerprint
        ):
            return base.model_copy(update={"live_fork_detected": True}), False

    applied_is_head = head.transition_id == evidence.applied_transition_id
    return (
        base.model_copy(
            update={
                "applied_transition_is_current_head": applied_is_head,
                "shadow_currently_active": head.to_state is RESULTING_STATE,
                "live_lineage_descends_from_applied_transition": True,
            }
        ),
        True,
    )


def assert_shadow_activation_transition_closed(
    stored: StoredShadowActivationTransitionApply,
) -> None:
    """Downstream guard: accept only a currently CLOSED historical apply."""
    assert_shadow_activation_transition_persistable(stored.evidence)
    if (
        stored.evidence_status
        is not ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_TRANSITION_CLOSED
    ):
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_NOT_CLOSED"
        )
    if (
        stored.evidence.status
        is not ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED
    ):
        raise ShadowActivationTransitionPersistenceContractError("P9T_NOT_APPLIED")
    if stored.governance_proof is None:
        raise ShadowActivationTransitionPersistenceContractError(
            "P9T_GOVERNANCE_PROOF_MISSING"
        )


def readiness_source_snapshot(
    stored_readiness: StoredShadowActivationReadiness,
) -> StoredShadowActivationReadiness:
    """The readiness as P9S saw it: current reviews are a *current* concern only."""
    return stored_readiness.model_copy(
        update={
            "evidence_status": (
                ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READY_CANDIDATE
            ),
            "reviews": [],
        }
    )


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P9T permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ShadowActivationTransitionPersistenceContractError("P9T_TIME_NOT_AWARE")
