"""P9L fail-closed new-rollout-readiness contracts and evidence builder.

The builder reads four already-persisted, self-consistent sources -- P9J RESET
close (``StoredResetTransitionApply``), P9K RESET authorization
(``StoredResetAuthorization``), P9E rollback-chain close
(``StoredConfirmTransitionApply``), and the live P8U activation lineage -- and
produces one immutable ``NewRolloutCycleReadinessEvidence``.

Source structural / carry-through / binding / replay failures, a blocked upstream
close, an ungranted authorization, or an authorization invalid at P9I apply time
downgrade the readiness to ``NEW_ROLLOUT_READINESS_BLOCKED``; an operator DISPUTE, a
disputed upstream close, or a post-evidence RESET authorization REJECT / WITHDRAW
downgrade it to ``NEW_ROLLOUT_READINESS_DISPUTED``. A RESET authorization that
expired only after a valid P9I application is informational, never a block.

P9L never starts a rollout, drives the P8U machine, appends to the P8U journal,
replaces ranking / candidate selection / target weights, creates order intent, or
touches OMS / KIS / broker / network paths. Every such flag stays false.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from backend.portfolio.factor_candidate_confirm_transition_models import (
    ConfirmTransitionApplyEvidence,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_models import (
    ConfirmTransitionPersistenceStatus,
    StoredConfirmTransitionApply,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NEW_ROLLOUT_CARRY_THROUGH_KEYS,
    NEW_ROLLOUT_FALSE_FLAG_KEYS,
    NEW_ROLLOUT_READINESS_SCHEMA_VERSION,
    NewRolloutCycleReadinessEvidence,
    NewRolloutReadinessLineageEntry,
    NewRolloutReadinessObservation,
    NewRolloutReadinessReview,
    NewRolloutReadinessStatus,
    StoredNewRolloutReadiness,
    new_rollout_readiness_fingerprint,
    new_rollout_readiness_lineage_entries,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_review_rules import (
    NewRolloutReadinessReviewPolicy,
    derive_new_rollout_readiness_status,
)
from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    assert_ranking_activation_transition_safe,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    ResetAuthorizationStatus,
)
from backend.portfolio.factor_candidate_reset_authorization_persistence_contracts import (
    assert_reset_authorization_persistable,
)
from backend.portfolio.factor_candidate_reset_authorization_persistence_models import (
    StoredResetAuthorization,
)
from backend.portfolio.factor_candidate_reset_transition_models import (
    ResetTransitionApplyEvidence,
)
from backend.portfolio.factor_candidate_reset_transition_persistence_models import (
    ResetTransitionPersistenceStatus,
    StoredResetTransitionApply,
)


class NewRolloutReadinessContractError(RuntimeError):
    """Raised when a P9L input or output violates a readiness boundary."""


# Reason codes ---------------------------------------------------------------
CODE_RESET_CYCLE_CLOSED = "P9L_RESET_CYCLE_CLOSED"
CODE_ROLLBACK_CHAIN_CLOSED = "P9L_ROLLBACK_CHAIN_CLOSED"
CODE_ACTIVATION_DISABLED_NONE = "P9L_ACTIVATION_DISABLED_NONE"
CODE_READY = "P9L_NEW_ROLLOUT_READY_CANDIDATE"

CODE_RESET_CLOSE_BLOCKED = "P9L_RESET_CLOSE_BLOCKED"
CODE_ROLLBACK_CLOSE_BLOCKED = "P9L_ROLLBACK_CLOSE_BLOCKED"
CODE_AUTH_NOT_GRANTED = "P9L_AUTHORIZATION_NOT_GRANTED"
CODE_AUTH_INVALID_AT_APPLY = "P9L_AUTHORIZATION_INVALID_AT_APPLY"
CODE_AUTH_SNAPSHOT_UNVERIFIED = "P9L_AUTHORIZATION_SNAPSHOT_UNVERIFIED"
CODE_CARRY_THROUGH_MISMATCH = "P9L_CARRY_THROUGH_MISMATCH"
CODE_ACTIVATION_LINEAGE_EMPTY = "P9L_ACTIVATION_LINEAGE_EMPTY"
CODE_LINEAGE_REPLAY_MISMATCH = "P9L_LINEAGE_REPLAY_MISMATCH"
CODE_ACTIVATION_STATE_DRIFT = "P9L_ACTIVATION_STATE_DRIFT"
CODE_ACTIVATION_OUTPUT_DRIFT = "P9L_ACTIVATION_OUTPUT_DRIFT"
CODE_ACTIVATION_HEAD_DRIFT = "P9L_ACTIVATION_HEAD_DRIFT"
CODE_NEW_TRANSITION_PRESENT = "P9L_NEW_TRANSITION_PRESENT"
CODE_RESET_CRAT_MISMATCH = "P9L_RESET_CRAT_MISMATCH"
CODE_CONFIRM_HEAD_MISMATCH = "P9L_CONFIRM_HEAD_MISMATCH"
CODE_ADOPTION_MISMATCH = "P9L_ADOPTION_MISMATCH"
CODE_SOURCE_GATE_MISMATCH = "P9L_SOURCE_GATE_MISMATCH"

CODE_RESET_CLOSE_DISPUTED = "P9L_RESET_CLOSE_DISPUTED"
CODE_ROLLBACK_CLOSE_DISPUTED = "P9L_ROLLBACK_CLOSE_DISPUTED"
CODE_AUTH_REVOKED = "P9L_AUTHORIZATION_REVOKED"


@dataclass(frozen=True)
class _ActivationInspection:
    binding_ok: bool
    reset_replay_ok: bool
    observed_state: RankingRolloutActivationState
    observed_output_mode: RankingRolloutOutputMode
    confirm_transition: RankingRolloutActivationTransitionEvidence | None
    reset_transition: RankingRolloutActivationTransitionEvidence | None
    codes: list[str]


def assert_new_rollout_readiness_persistable(
    evidence: NewRolloutCycleReadinessEvidence,
) -> None:
    try:
        validated = NewRolloutCycleReadinessEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise NewRolloutReadinessContractError("P9L_READINESS_EVIDENCE_UNSAFE") from exc
    if new_rollout_readiness_fingerprint(validated) != validated.output_fingerprint:
        raise NewRolloutReadinessContractError("P9L_READINESS_FINGERPRINT_MISMATCH")
    _assert_no_execution(evidence)


def _assert_no_execution(evidence: NewRolloutCycleReadinessEvidence) -> None:
    if evidence.network_calls:
        raise NewRolloutReadinessContractError("P9L_NETWORK_CALLS_NONZERO")
    for key in NEW_ROLLOUT_FALSE_FLAG_KEYS:
        if getattr(evidence, key) is not False:
            raise NewRolloutReadinessContractError("P9L_NO_EXECUTION_VIOLATION")


def _check_carry_through(
    reset: ResetTransitionApplyEvidence,
    stored_authorization: StoredResetAuthorization,
    close: object,
) -> tuple[bool, list[str]]:
    rsae = stored_authorization.evidence
    codes: list[str] = []
    checks = (
        rsae.authorization_id == reset.authorization_id,
        rsae.output_fingerprint == reset.authorization_fingerprint,
        rsae.close_apply_id == reset.close_apply_id,
        rsae.close_fingerprint == reset.close_fingerprint,
        rsae.confirm_authorization_id == reset.confirm_authorization_id,
        rsae.confirm_candidate_id == reset.confirm_candidate_id,
        rsae.rollback_apply_id == reset.rollback_apply_id,
        rsae.request_authorization_id == reset.request_authorization_id,
        rsae.monitoring_candidate_id == reset.monitoring_candidate_id,
        rsae.summary_id == reset.summary_id,
        rsae.current_activation_transition_id == reset.current_activation_transition_id,
        rsae.adoption_id == reset.adoption_id,
        rsae.source_gate_id == reset.source_gate_id,
    )
    close_checks = (
        close.apply_id == reset.close_apply_id,
        close.output_fingerprint == reset.close_fingerprint,
        close.authorization_id == reset.confirm_authorization_id,
        close.confirm_candidate_id == reset.confirm_candidate_id,
        close.source_apply_id == reset.rollback_apply_id,
        close.request_authorization_id == reset.request_authorization_id,
        close.monitoring_candidate_id == reset.monitoring_candidate_id,
        close.summary_id == reset.summary_id,
        close.applied_transition_id == reset.current_activation_transition_id,
        close.adoption_id == reset.adoption_id,
        close.source_gate_id == reset.source_gate_id,
    )
    ok = all(checks) and all(close_checks)
    if not ok:
        codes.append(CODE_CARRY_THROUGH_MISMATCH)
    return ok, codes


def _inspect_activation(
    reset: ResetTransitionApplyEvidence,
    activation_lineage: list[RankingRolloutActivationTransitionEvidence],
) -> _ActivationInspection:
    codes: list[str] = []
    if not activation_lineage:
        return _ActivationInspection(
            binding_ok=False,
            reset_replay_ok=False,
            observed_state=RankingRolloutActivationState.DISABLED,
            observed_output_mode=RankingRolloutOutputMode.NONE,
            confirm_transition=None,
            reset_transition=None,
            codes=[CODE_ACTIVATION_LINEAGE_EMPTY],
        )

    chain_ok = _chain_is_intact(activation_lineage)
    if not chain_ok:
        codes.append(CODE_LINEAGE_REPLAY_MISMATCH)

    head = activation_lineage[-1]
    observed_state = head.to_state
    observed_output_mode = head.output_mode

    confirm = next(
        (
            t
            for t in activation_lineage
            if t.transition_id == reset.current_activation_transition_id
        ),
        None,
    )
    reset_txn = (
        next(
            (
                t
                for t in activation_lineage
                if t.transition_id == reset.applied_transition_id
            ),
            None,
        )
        if reset.applied_transition_id is not None
        else None
    )

    binding_ok = chain_ok
    reset_replay_ok = chain_ok

    if confirm is None:
        binding_ok = False
        codes.append(CODE_CONFIRM_HEAD_MISMATCH)
    else:
        if confirm.action is not RankingActivationAction.CONFIRM_ROLLBACK:
            binding_ok = False
            codes.append(CODE_CONFIRM_HEAD_MISMATCH)
        if confirm.adoption_id != reset.adoption_id:
            binding_ok = False
            codes.append(CODE_ADOPTION_MISMATCH)
        if confirm.source_gate_id != reset.source_gate_id:
            binding_ok = False
            codes.append(CODE_SOURCE_GATE_MISMATCH)

    if reset.reset_applied:
        if reset_txn is None:
            binding_ok = False
            reset_replay_ok = False
            codes.append(CODE_RESET_CRAT_MISMATCH)
        else:
            if reset_txn is not activation_lineage[-1]:
                binding_ok = False
                codes.append(CODE_NEW_TRANSITION_PRESENT)
            if reset_txn.action is not RankingActivationAction.RESET:
                binding_ok = False
                reset_replay_ok = False
                codes.append(CODE_RESET_CRAT_MISMATCH)
            if reset_txn.previous_transition_id != reset.current_activation_transition_id:
                binding_ok = False
                reset_replay_ok = False
                codes.append(CODE_CONFIRM_HEAD_MISMATCH)
            if reset_txn.to_state is not RankingRolloutActivationState.DISABLED:
                binding_ok = False
                codes.append(CODE_ACTIVATION_STATE_DRIFT)
            if reset_txn.output_mode is not RankingRolloutOutputMode.NONE:
                binding_ok = False
                codes.append(CODE_ACTIVATION_OUTPUT_DRIFT)
        if head.transition_id != reset.applied_transition_id:
            binding_ok = False
            codes.append(CODE_ACTIVATION_HEAD_DRIFT)
        if observed_state is not RankingRolloutActivationState.DISABLED:
            binding_ok = False
            codes.append(CODE_ACTIVATION_STATE_DRIFT)
        if observed_output_mode is not RankingRolloutOutputMode.NONE:
            binding_ok = False
            codes.append(CODE_ACTIVATION_OUTPUT_DRIFT)
    else:
        # RESET was never applied: the live head must still be the confirm CRAT.
        if head.transition_id != reset.current_activation_transition_id:
            binding_ok = False
            codes.append(CODE_ACTIVATION_HEAD_DRIFT)

    return _ActivationInspection(
        binding_ok=binding_ok,
        reset_replay_ok=reset_replay_ok,
        observed_state=observed_state,
        observed_output_mode=observed_output_mode,
        confirm_transition=confirm,
        reset_transition=reset_txn,
        codes=sorted(set(codes)),
    )


def _chain_is_intact(
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> bool:
    if [t.sequence_index for t in lineage] != list(range(len(lineage))):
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


def build_new_rollout_readiness_observation(
    stored_reset: StoredResetTransitionApply,
    stored_authorization: StoredResetAuthorization,
    stored_close: StoredConfirmTransitionApply,
    activation_lineage: list[RankingRolloutActivationTransitionEvidence] | None,
    *,
    fallback_evidence: NewRolloutCycleReadinessEvidence | None = None,
) -> tuple[
    NewRolloutReadinessObservation,
    list[str],
    RankingRolloutActivationTransitionEvidence | None,
    RankingRolloutActivationTransitionEvidence | None,
]:
    """Build the fresh readiness observation.

    ``activation_lineage`` is the live P8U CRAT chain. When it is ``None`` the live
    journal was not re-read (a pure-DB status query): the activation binding facts
    are taken from ``fallback_evidence`` (the stored record-time snapshot) so that
    fresh P9J / P9K / P9E source drift is still caught, while live P8U drift
    detection requires the caller to pass the journal.
    """

    reset = stored_reset.evidence
    rsae = stored_authorization.evidence
    snapshot = stored_authorization.snapshot

    # Re-verify the P9K authorization is self-consistent (belt-and-suspenders on
    # top of the P9K repository replay that already produced ``stored``).
    try:
        assert_reset_authorization_persistable(rsae)
        authorization_snapshot_verified = True
    except Exception:
        authorization_snapshot_verified = False

    # Structural replay of the P9E close is independent of its review verdict: a
    # DISPUTED or BLOCKED close is still structurally valid (the P9E repository
    # already replayed it to produce ``stored_close``). The block/dispute verdict
    # flows separately through ``rollback_chain_close_status``.
    close = stored_close.evidence
    try:
        ConfirmTransitionApplyEvidence.model_validate(close.model_dump(mode="python"))
        rollback_close_replay_ok = True
    except Exception:
        rollback_close_replay_ok = False

    carry_ok, carry_codes = _check_carry_through(reset, stored_authorization, close)

    if activation_lineage is not None:
        inspection = _inspect_activation(reset, activation_lineage)
        activation_binding_verified = inspection.binding_ok
        reset_replay_verified = inspection.reset_replay_ok
        observed_state = inspection.observed_state
        observed_output_mode = inspection.observed_output_mode
        confirm_transition = inspection.confirm_transition
        reset_transition = inspection.reset_transition
        activation_codes = inspection.codes
    elif fallback_evidence is not None:
        activation_binding_verified = fallback_evidence.activation_binding_verified
        reset_replay_verified = fallback_evidence.reset_replay_verified
        observed_state = fallback_evidence.observed_activation_state
        observed_output_mode = fallback_evidence.observed_output_mode
        confirm_transition = None
        reset_transition = None
        activation_codes = []
    else:
        raise NewRolloutReadinessContractError(
            "P9L_ACTIVATION_LINEAGE_OR_FALLBACK_REQUIRED"
        )

    authorization_granted = rsae.status is ResetAuthorizationStatus.RESET_AUTHORIZED
    authorization_valid_at_apply = bool(
        reset.transition_applied
        and reset.authorization_within_ttl
        and reset.authorization_still_authorized
    )
    authorization_currently_expired = (
        stored_authorization.evidence_status.value == "AUTHORIZATION_EXPIRED"
    )
    revoked = snapshot.revoked_after_evidence

    observation = NewRolloutReadinessObservation(
        structural_ok=carry_ok,
        reset_cycle_status=stored_reset.evidence_status,
        rollback_chain_close_status=stored_close.evidence_status,
        authorization_granted=authorization_granted,
        authorization_snapshot_verified=authorization_snapshot_verified,
        authorization_valid_at_apply=authorization_valid_at_apply,
        authorization_currently_expired=authorization_currently_expired,
        authorization_revoked_after_evidence=revoked,
        revoking_action_id=snapshot.revoking_action_id if revoked else None,
        revoking_action_type=(
            snapshot.revoking_action.value if revoked and snapshot.revoking_action else None
        ),
        activation_binding_verified=activation_binding_verified,
        reset_replay_verified=reset_replay_verified,
        rollback_close_replay_verified=rollback_close_replay_ok,
        observed_activation_state=observed_state,
        observed_output_mode=observed_output_mode,
    )
    codes = list(carry_codes) + list(activation_codes)
    if not rollback_close_replay_ok:
        codes.append("P9L_ROLLBACK_CLOSE_REPLAY_MISMATCH")
    return observation, codes, confirm_transition, reset_transition


def _status_reason_codes(
    observation: NewRolloutReadinessObservation,
    status: NewRolloutReadinessStatus,
    drift_codes: list[str],
) -> list[str]:
    codes: list[str] = list(drift_codes)
    if status is NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE:
        codes.extend(
            [
                CODE_RESET_CYCLE_CLOSED,
                CODE_ROLLBACK_CHAIN_CLOSED,
                CODE_ACTIVATION_DISABLED_NONE,
                CODE_READY,
            ]
        )
        return sorted(set(codes))

    if status is NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_BLOCKED:
        if (
            observation.reset_cycle_status
            is ResetTransitionPersistenceStatus.RESET_CLOSE_BLOCKED
        ):
            codes.append(CODE_RESET_CLOSE_BLOCKED)
        if (
            observation.rollback_chain_close_status
            is ConfirmTransitionPersistenceStatus.CLOSE_BLOCKED
        ):
            codes.append(CODE_ROLLBACK_CLOSE_BLOCKED)
        if not observation.authorization_granted:
            codes.append(CODE_AUTH_NOT_GRANTED)
        if not observation.authorization_valid_at_apply:
            codes.append(CODE_AUTH_INVALID_AT_APPLY)
        if not observation.authorization_snapshot_verified:
            codes.append(CODE_AUTH_SNAPSHOT_UNVERIFIED)
    else:  # DISPUTED
        if observation.authorization_revoked_after_evidence:
            codes.append(CODE_AUTH_REVOKED)
        if (
            observation.reset_cycle_status
            is ResetTransitionPersistenceStatus.RESET_CLOSE_DISPUTED
        ):
            codes.append(CODE_RESET_CLOSE_DISPUTED)
        if (
            observation.rollback_chain_close_status
            is ConfirmTransitionPersistenceStatus.CLOSE_DISPUTED
        ):
            codes.append(CODE_ROLLBACK_CLOSE_DISPUTED)
        if not codes:
            codes.append("P9L_OPERATOR_DISPUTE")
    if not codes:
        codes.append("P9L_READINESS_BLOCKED")
    return sorted(set(codes))


def build_new_rollout_readiness_evidence(
    stored_reset: StoredResetTransitionApply,
    stored_authorization: StoredResetAuthorization,
    stored_close: StoredConfirmTransitionApply,
    activation_lineage: list[RankingRolloutActivationTransitionEvidence],
    *,
    evaluated_at: datetime,
    generated_at: datetime,
    reviews: list[NewRolloutReadinessReview] | None = None,
    policy: NewRolloutReadinessReviewPolicy | None = None,
) -> tuple[
    NewRolloutCycleReadinessEvidence,
    RankingRolloutActivationTransitionEvidence | None,
    RankingRolloutActivationTransitionEvidence | None,
]:
    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        raise NewRolloutReadinessContractError("P9L_EVALUATED_AT_NOT_AWARE")
    (
        observation,
        drift_codes,
        confirm_transition,
        reset_transition,
    ) = build_new_rollout_readiness_observation(
        stored_reset, stored_authorization, stored_close, activation_lineage
    )
    status = derive_new_rollout_readiness_status(
        observation, reviews or [], policy=policy
    )
    reason_codes = _status_reason_codes(observation, status, drift_codes)
    reset = stored_reset.evidence

    payload = {
        "readiness_status": status.value,
        "evaluated_at": evaluated_at,
        "reset_apply_id": reset.apply_id,
        "reset_authorization_id": reset.authorization_id,
        "rollback_close_id": reset.close_apply_id,
        "confirm_authorization_id": reset.confirm_authorization_id,
        "confirm_candidate_id": reset.confirm_candidate_id,
        "rollback_apply_id": reset.rollback_apply_id,
        "request_authorization_id": reset.request_authorization_id,
        "monitoring_candidate_id": reset.monitoring_candidate_id,
        "summary_id": reset.summary_id,
        "reset_transition_id": reset.applied_transition_id,
        "confirm_transition_id": reset.current_activation_transition_id,
        "source_transition_id": reset.source_activation_transition_id,
        "adoption_id": reset.adoption_id,
        "source_gate_id": reset.source_gate_id,
        "observed_activation_state": observation.observed_activation_state.value,
        "observed_output_mode": observation.observed_output_mode.value,
        "reset_cycle_status": observation.reset_cycle_status.value,
        "rollback_chain_close_status": observation.rollback_chain_close_status.value,
        "authorization_snapshot_verified": observation.authorization_snapshot_verified,
        "authorization_valid_at_apply": observation.authorization_valid_at_apply,
        "authorization_currently_expired": observation.authorization_currently_expired,
        "authorization_revoked_after_evidence": (
            observation.authorization_revoked_after_evidence
        ),
        "revoking_action_id": observation.revoking_action_id,
        "revoking_action_type": observation.revoking_action_type,
        "activation_binding_verified": observation.activation_binding_verified,
        "reset_replay_verified": observation.reset_replay_verified,
        "rollback_close_replay_verified": observation.rollback_close_replay_verified,
        "new_rollout_ready_candidate": (
            status is NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE
        ),
        "readiness_reason_codes": reason_codes,
        "missing_inputs": [],
        "generated_at": generated_at,
    }
    # Fingerprint over the complete field set (defaults included) so the value
    # matches the one the model validator recomputes from its own dump.
    fingerprint_payload = dict(payload)
    fingerprint_payload["schema_version"] = NEW_ROLLOUT_READINESS_SCHEMA_VERSION
    fingerprint_payload["network_calls"] = 0
    for key in NEW_ROLLOUT_FALSE_FLAG_KEYS:
        fingerprint_payload[key] = False
    fingerprint = new_rollout_readiness_fingerprint(fingerprint_payload)
    evidence = NewRolloutCycleReadinessEvidence(
        readiness_id="NRRE-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        **payload,
    )
    assert_new_rollout_readiness_persistable(evidence)
    return evidence, confirm_transition, reset_transition


def build_new_rollout_readiness_lineage(
    evidence: NewRolloutCycleReadinessEvidence,
    confirm_transition: RankingRolloutActivationTransitionEvidence | None,
    reset_transition: RankingRolloutActivationTransitionEvidence | None,
) -> list[NewRolloutReadinessLineageEntry]:
    """Build the normalized source lineage rows for one readiness evidence."""
    evidence_ids = {key: getattr(evidence, key) for key in NEW_ROLLOUT_CARRY_THROUGH_KEYS}
    return new_rollout_readiness_lineage_entries(
        evidence_ids=evidence_ids,
        confirm_transition=confirm_transition,
        reset_transition=reset_transition,
    )


def assert_new_rollout_ready_candidate(
    stored: StoredNewRolloutReadiness,
) -> None:
    """Downstream guard: a readiness candidate only, never a rollout authorization."""
    assert_new_rollout_readiness_persistable(stored.evidence)
    if (
        stored.evidence_status
        is not NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE
    ):
        raise NewRolloutReadinessContractError("P9L_NOT_READY_CANDIDATE")
    if not stored.evidence.new_rollout_ready_candidate:
        raise NewRolloutReadinessContractError("P9L_NOT_READY_CANDIDATE")
