"""P9N applier: drive the P8U ARM_DRY_RUN transition, and nothing else.

Preconditions, all re-derived from live sources at apply time:

* the P9M evidence is a valid ``NEW_ROLLOUT_START_AUTHORIZED`` payload
* ``now`` is still inside the P9M authorization TTL
* the P9M ``NSAA`` journal still replays to the same authorized readiness source
* P9L fresh-read still resolves to ``NEW_ROLLOUT_READY_CANDIDATE``
* the P8U journal currently sits at the P9I ``RESET`` head, ``DISABLED`` / ``NONE``
* the applying operator is one of the P9M approvers
* the P8T gate supplied to the existing P8U machine matches the live CRAT lineage

Only when every precondition holds does this module build the P8U ``ARM_DRY_RUN``
transition via ``build_ranking_activation_transition`` and append it to the P8U
journal. It never starts rollout/shadow dual-write, replaces ranking output, or
touches an order / OMS / KIS / broker path.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.portfolio.factor_candidate_arm_dry_run_transition_contracts import (
    arm_dry_run_transition_authorization_from_document as parse_arm_dry_run_authorization,
    assert_arm_dry_run_transition_apply_safe,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_models import (
    APPLIED_ACTION,
    APPLIED_FROM_STATE,
    APPLIED_TO_STATE,
    REQUIRED_PREVIOUS_ACTION,
    REQUIRED_SOURCE_ACTION,
    REQUIRED_SOURCE_OUTPUT_MODE,
    REQUIRED_SOURCE_STATE,
    ArmDryRunTransitionApplyEvidence,
    ArmDryRunTransitionApplyResult,
    ArmDryRunTransitionApplyStatus,
    arm_dry_run_transition_apply_fingerprint,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_contracts import (
    assert_new_rollout_ready_candidate,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessLineageType,
    NewRolloutReadinessStatus,
    StoredNewRolloutReadiness,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_repository import (
    NewRolloutReadinessRepository,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_gate import (
    evaluate_new_rollout_start_authorization,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    NewRolloutStartAuthorizationJournalState,
    replay_new_rollout_start_authorization_journal,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationEvidence,
    NewRolloutStartAuthorizationLifecycle,
    NewRolloutStartAuthorizationStatus,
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
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)


class CandidateArmDryRunTransitionApplyError(RuntimeError):
    """Raised when a P9N apply cannot even be attempted safely."""


_NO_SUBMIT_PINS = {
    "network_calls": 0,
    "rollout_started": False,
    "shadow_activated": False,
    "activation_applied": False,
    "ranking_application_allowed": False,
    "ranking_replacement_allowed": False,
    "candidate_selection_replacement_allowed": False,
    "adopted_ranking_authoritative": False,
    "target_weight_replacement_allowed": False,
    "order_intent_allowed": False,
    "target_order_path_allowed": False,
    "oms_submit_allowed": False,
    "broker_order_allowed": False,
    "kis_path_allowed": False,
    "rollback_executed": False,
    "rollback_execution_allowed": False,
    "virtual_execution_allowed": False,
    "order_submission_allowed": False,
    "signing_allowed": False,
    "cash_order_allowed": False,
    "submitted": False,
    "order_endpoint_called": False,
    "signing_endpoint_called": False,
    "cash_order_endpoint_called": False,
    "oms_submit_attempted": False,
    "live_auto_enabled": False,
    "kis_real_order_enabled": False,
    "paper_order_allowed": False,
    "oms_draft_allowed": False,
}


class ArmDryRunTransitionPreflight:
    """Precondition outcome, shared by preflight and apply."""

    def __init__(
        self,
        *,
        last_transition: RankingRolloutActivationTransitionEvidence | None,
        reason_codes: set[str],
        missing_inputs: list[str],
        authorization_still_authorized: bool,
        authorization_within_ttl: bool,
        authorization_journal_replay_verified: bool,
        readiness_verified: bool,
        activation_binding_verified: bool,
        lineage_verified: bool,
        source_state_ok: bool,
        head_is_reset: bool,
        previous_is_confirm_rollback: bool,
        source_gate_verified: bool,
        applier_is_approver: bool,
    ) -> None:
        self.last_transition = last_transition
        self.reason_codes = reason_codes
        self.missing_inputs = missing_inputs
        self.authorization_still_authorized = authorization_still_authorized
        self.authorization_within_ttl = authorization_within_ttl
        self.authorization_journal_replay_verified = (
            authorization_journal_replay_verified
        )
        self.readiness_verified = readiness_verified
        self.activation_binding_verified = activation_binding_verified
        self.lineage_verified = lineage_verified
        self.source_state_ok = source_state_ok
        self.head_is_reset = head_is_reset
        self.previous_is_confirm_rollback = previous_is_confirm_rollback
        self.source_gate_verified = source_gate_verified
        self.applier_is_approver = applier_is_approver

    @property
    def blocked(self) -> bool:
        return not (
            self.authorization_still_authorized
            and self.authorization_within_ttl
            and self.authorization_journal_replay_verified
            and self.readiness_verified
            and self.activation_binding_verified
            and self.lineage_verified
            and self.source_state_ok
            and self.head_is_reset
            and self.previous_is_confirm_rollback
            and self.source_gate_verified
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

    @property
    def observed_head(self) -> str | None:
        return self.last_transition.transition_id if self.last_transition else None


def preflight_arm_dry_run_transition_apply(
    authorization: NewRolloutStartAuthorizationEvidence,
    *,
    activation_transitions: list[RankingRolloutActivationTransitionEvidence],
    authorization_state: NewRolloutStartAuthorizationJournalState | None,
    stored_readiness: StoredNewRolloutReadiness | None,
    source_gate: CandidateRankingRolloutGateEvidence | None,
    applier_operator_name: str,
    now: datetime,
    authorization_journal_error: bool = False,
    activation_journal_error: bool = False,
) -> ArmDryRunTransitionPreflight:
    reason_codes: set[str] = {"P9N_APPLY_EVALUATED"}
    missing_inputs: list[str] = []
    last = activation_transitions[-1] if activation_transitions else None

    authorization_within_ttl = (
        authorization.expires_at is not None and now <= authorization.expires_at
    )
    if not authorization_within_ttl:
        reason_codes.add("P9N_AUTHORIZATION_EXPIRED_AT_APPLY")

    if authorization_journal_error:
        reason_codes.add("P9N_AUTHORIZATION_JOURNAL_REPLAY_FAILED")
        missing_inputs.append("new_rollout_start_authorization_journal")
    if activation_journal_error:
        reason_codes.add("P9N_ACTIVATION_JOURNAL_REPLAY_FAILED")
        missing_inputs.append("activation_journal")

    (
        authorization_journal_replay_verified,
        authorization_still_authorized,
    ) = _authorization_still_clean(
        authorization,
        stored_readiness=stored_readiness,
        authorization_state=authorization_state,
        activation_transitions=activation_transitions,
        now=now,
        reason_codes=reason_codes,
        missing_inputs=missing_inputs,
    )

    readiness_verified = _readiness_still_ready(
        authorization,
        stored_readiness,
        reason_codes=reason_codes,
        missing_inputs=missing_inputs,
    )
    lineage_verified = _lineage_verified(
        authorization,
        stored_readiness,
        reason_codes=reason_codes,
        missing_inputs=missing_inputs,
    )
    (
        activation_binding_verified,
        source_state_ok,
        head_is_reset,
        previous_is_confirm_rollback,
    ) = _activation_still_at_reset_head(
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
    applier_is_approver = applier_operator_name.strip() in authorization.approver_ids
    if not applier_is_approver:
        reason_codes.add("P9N_APPLIER_NOT_APPROVER")

    preflight = ArmDryRunTransitionPreflight(
        last_transition=last,
        reason_codes=reason_codes,
        missing_inputs=missing_inputs,
        authorization_still_authorized=authorization_still_authorized,
        authorization_within_ttl=authorization_within_ttl,
        authorization_journal_replay_verified=authorization_journal_replay_verified,
        readiness_verified=readiness_verified,
        activation_binding_verified=activation_binding_verified,
        lineage_verified=lineage_verified,
        source_state_ok=source_state_ok,
        head_is_reset=head_is_reset,
        previous_is_confirm_rollback=previous_is_confirm_rollback,
        source_gate_verified=source_gate_verified,
        applier_is_approver=applier_is_approver,
    )
    if preflight.blocked:
        reason_codes.add("P9N_ARM_DRY_RUN_APPLY_BLOCKED")
    else:
        reason_codes.add("P9N_ARM_DRY_RUN_PRECONDITIONS_MET")
    return preflight


def _authorization_still_clean(
    authorization: NewRolloutStartAuthorizationEvidence,
    *,
    stored_readiness: StoredNewRolloutReadiness | None,
    authorization_state: NewRolloutStartAuthorizationJournalState | None,
    activation_transitions: list[RankingRolloutActivationTransitionEvidence],
    now: datetime,
    reason_codes: set[str],
    missing_inputs: list[str],
) -> tuple[bool, bool]:
    if authorization_state is None or stored_readiness is None:
        missing_inputs.append("authorization_replay")
        reason_codes.add("P9N_AUTHORIZATION_REPLAY_UNAVAILABLE")
        return False, False

    approvers = sorted(set(authorization_state.approver_names))
    journal_bound = (
        authorization_state.readiness_id == authorization.readiness_id
        and authorization_state.readiness_fingerprint == authorization.readiness_fingerprint
    )
    source_snapshot_match = False
    current_authorized = False
    try:
        replayed_at_source_time = evaluate_new_rollout_start_authorization(
            stored_readiness,
            journal_state=authorization_state,
            activation_lineage=activation_transitions,
            now=authorization.evaluated_at,
        )
        source_snapshot_match = (
            replayed_at_source_time.authorization_id == authorization.authorization_id
            and replayed_at_source_time.output_fingerprint
            == authorization.output_fingerprint
        )
        current = evaluate_new_rollout_start_authorization(
            stored_readiness,
            journal_state=authorization_state,
            activation_lineage=activation_transitions,
            now=now,
        )
        current_authorized = (
            current.status
            is NewRolloutStartAuthorizationStatus.NEW_ROLLOUT_START_AUTHORIZED
        )
        if not current_authorized:
            reason_codes.add(f"P9N_AUTHORIZATION_STATUS_{current.status.value}")
    except Exception:
        reason_codes.add("P9N_AUTHORIZATION_REPLAY_MISMATCH")
        missing_inputs.append("authorization_replay")

    quorum_ok = (
        authorization_state.lifecycle is NewRolloutStartAuthorizationLifecycle.AUTHORIZED
        and len(approvers) >= authorization.required_approvals
        and approvers == authorization.approver_ids
    )
    if not quorum_ok:
        reason_codes.add("P9N_AUTHORIZATION_QUORUM_MISSING_OR_CHANGED")
    if not journal_bound:
        reason_codes.add("P9N_AUTHORIZATION_READINESS_BINDING_MISMATCH")
        missing_inputs.append("readiness_id")
    if not source_snapshot_match:
        reason_codes.add("P9N_NSAE_FINGERPRINT_REPLAY_MISMATCH")
        missing_inputs.append("authorization_fingerprint")

    replay_verified = journal_bound and source_snapshot_match and quorum_ok
    still_authorized = replay_verified and current_authorized
    if replay_verified:
        reason_codes.add("P9N_AUTHORIZATION_JOURNAL_REPLAY_VERIFIED")
    if still_authorized:
        reason_codes.add("P9N_AUTHORIZATION_STILL_AUTHORIZED")
    else:
        reason_codes.add("P9N_AUTHORIZATION_NOT_CURRENTLY_AUTHORIZED")
    return replay_verified, still_authorized


def _readiness_still_ready(
    authorization: NewRolloutStartAuthorizationEvidence,
    stored_readiness: StoredNewRolloutReadiness | None,
    *,
    reason_codes: set[str],
    missing_inputs: list[str],
) -> bool:
    if stored_readiness is None:
        reason_codes.add("P9N_READINESS_NOT_FOUND")
        missing_inputs.append("readiness_id")
        return False
    try:
        assert_new_rollout_ready_candidate(stored_readiness)
    except Exception:
        reason_codes.add(f"P9N_READINESS_STATUS_{stored_readiness.evidence_status.value}")
        missing_inputs.append("readiness_id")
        return False
    evidence = stored_readiness.evidence
    ok = (
        evidence.readiness_id == authorization.readiness_id
        and evidence.output_fingerprint == authorization.readiness_fingerprint
        and stored_readiness.evidence_status
        is NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE
    )
    if ok:
        reason_codes.add("P9N_READINESS_VERIFIED")
    else:
        reason_codes.add("P9N_READINESS_FINGERPRINT_MISMATCH")
        missing_inputs.append("readiness_fingerprint")
    return ok


def _lineage_verified(
    authorization: NewRolloutStartAuthorizationEvidence,
    stored_readiness: StoredNewRolloutReadiness | None,
    *,
    reason_codes: set[str],
    missing_inputs: list[str],
) -> bool:
    if stored_readiness is None:
        return False
    readiness = stored_readiness.evidence
    checks = (
        readiness.reset_apply_id == authorization.reset_apply_id,
        readiness.reset_authorization_id == authorization.reset_authorization_id,
        readiness.rollback_close_id == authorization.rollback_close_id,
        readiness.confirm_authorization_id == authorization.confirm_authorization_id,
        readiness.confirm_candidate_id == authorization.confirm_candidate_id,
        readiness.rollback_apply_id == authorization.rollback_apply_id,
        readiness.request_authorization_id == authorization.request_authorization_id,
        readiness.monitoring_candidate_id == authorization.monitoring_candidate_id,
        readiness.summary_id == authorization.summary_id,
        readiness.reset_transition_id == authorization.reset_transition_id,
        readiness.confirm_transition_id == authorization.confirm_transition_id,
        readiness.adoption_id == authorization.adoption_id,
        readiness.source_gate_id == authorization.source_gate_id,
    )
    found = {entry.lineage_type: entry.lineage_id for entry in stored_readiness.lineage}
    lineage_rows_ok = (
        found.get(NewRolloutReadinessLineageType.P9J_RESET_CLOSE)
        == authorization.reset_apply_id
        and found.get(NewRolloutReadinessLineageType.P9I_RESET_APPLY)
        == authorization.reset_apply_id
        and found.get(NewRolloutReadinessLineageType.P9K_RESET_AUTHORIZATION)
        == authorization.reset_authorization_id
        and found.get(NewRolloutReadinessLineageType.P9E_ROLLBACK_CLOSE)
        == authorization.rollback_close_id
        and found.get(NewRolloutReadinessLineageType.P8U_CONFIRM_TRANSITION)
        == authorization.confirm_transition_id
        and found.get(NewRolloutReadinessLineageType.P8U_RESET_TRANSITION)
        == authorization.reset_transition_id
    )
    ok = all(checks) and lineage_rows_ok and authorization.reset_transition_id is not None
    if ok:
        reason_codes.add("P9N_LINEAGE_VERIFIED")
    else:
        reason_codes.add("P9N_LINEAGE_MISMATCH")
        missing_inputs.append("p9l_lineage")
    return ok


def _activation_still_at_reset_head(
    authorization: NewRolloutStartAuthorizationEvidence,
    activation_transitions: list[RankingRolloutActivationTransitionEvidence],
    *,
    reason_codes: set[str],
    missing_inputs: list[str],
) -> tuple[bool, bool, bool, bool]:
    if not activation_transitions:
        reason_codes.add("P9N_ACTIVATION_LINEAGE_EMPTY")
        missing_inputs.append("activation_lineage")
        return False, False, False, False
    chain_ok = _chain_is_intact(activation_transitions)
    if not chain_ok:
        reason_codes.add("P9N_ACTIVATION_LINEAGE_REPLAY_MISMATCH")
        missing_inputs.append("activation_lineage")
    head = activation_transitions[-1]
    reset_txn = next(
        (
            item
            for item in activation_transitions
            if item.transition_id == authorization.reset_transition_id
        ),
        None,
    )
    confirm_txn = next(
        (
            item
            for item in activation_transitions
            if item.transition_id == authorization.confirm_transition_id
        ),
        None,
    )
    source_state_ok = (
        head.to_state is REQUIRED_SOURCE_STATE
        and head.output_mode is REQUIRED_SOURCE_OUTPUT_MODE
    )
    if not source_state_ok:
        reason_codes.add("P9N_ACTIVATION_NOT_DISABLED_NONE")

    head_is_reset = (
        reset_txn is not None
        and reset_txn is head
        and head.action is REQUIRED_SOURCE_ACTION
        and head.transition_id == authorization.reset_transition_id
    )
    if not head_is_reset:
        reason_codes.add("P9N_HEAD_NOT_P9I_RESET")
        missing_inputs.append("source_reset_transition_id")

    previous_is_confirm = (
        confirm_txn is not None
        and confirm_txn.action is REQUIRED_PREVIOUS_ACTION
        and head.previous_transition_id == authorization.confirm_transition_id
    )
    if not previous_is_confirm:
        reason_codes.add("P9N_PREVIOUS_NOT_P9D_CONFIRM_ROLLBACK")
        missing_inputs.append("source_confirm_transition_id")

    if reset_txn is not None:
        index = activation_transitions.index(reset_txn)
        later = activation_transitions[index + 1 :]
        if later:
            reason_codes.add("P9N_TRANSITION_AFTER_RESET_HEAD")
            missing_inputs.append("activation_head")
        if any(item.action is RankingActivationAction.ARM_DRY_RUN for item in later):
            reason_codes.add("P9N_ARM_DRY_RUN_ALREADY_APPLIED")
        if any(item.action is RankingActivationAction.ACTIVATE_SHADOW for item in later):
            reason_codes.add("P9N_ACTIVATE_SHADOW_ALREADY_APPLIED")
        if reset_txn.previous_transition_id != authorization.confirm_transition_id:
            reason_codes.add("P9N_RESET_CONFIRM_LINK_MISMATCH")
        if reset_txn.adoption_id != authorization.adoption_id:
            reason_codes.add("P9N_ADOPTION_BINDING_MISMATCH")
            missing_inputs.append("adoption_id")
        if reset_txn.source_gate_id != authorization.source_gate_id:
            reason_codes.add("P9N_SOURCE_GATE_BINDING_MISMATCH")
            missing_inputs.append("source_gate_id")

    binding_verified = (
        chain_ok
        and source_state_ok
        and head_is_reset
        and previous_is_confirm
        and reset_txn is not None
        and reset_txn.previous_transition_id == authorization.confirm_transition_id
        and reset_txn.adoption_id == authorization.adoption_id
        and reset_txn.source_gate_id == authorization.source_gate_id
    )
    if binding_verified:
        reason_codes.add("P9N_ACTIVATION_BINDING_VERIFIED")
        reason_codes.add("P9N_ACTIVATION_DISABLED_NONE_AT_RESET_HEAD")
    return binding_verified, source_state_ok, head_is_reset, previous_is_confirm


def _source_gate_verified(
    source_gate: CandidateRankingRolloutGateEvidence | None,
    head: RankingRolloutActivationTransitionEvidence | None,
    authorization: NewRolloutStartAuthorizationEvidence,
    *,
    reason_codes: set[str],
    missing_inputs: list[str],
) -> bool:
    if source_gate is None:
        reason_codes.add("P9N_SOURCE_GATE_REQUIRED_FOR_P8U_MACHINE")
        missing_inputs.append("source_gate")
        return False
    try:
        assert_ranking_activation_gate_ready(source_gate)
    except Exception:
        reason_codes.add("P9N_SOURCE_GATE_NOT_READY")
        missing_inputs.append("source_gate")
        return False
    ok = (
        head is not None
        and source_gate.gate_id == authorization.source_gate_id
        and source_gate.gate_id == head.source_gate_id
        and source_gate.output_fingerprint == head.source_gate_fingerprint
        and source_gate.adoption_id == authorization.adoption_id
        and source_gate.adoption_id == head.adoption_id
        and source_gate.policy_fingerprint == head.policy_fingerprint
    )
    if ok:
        reason_codes.add("P9N_SOURCE_GATE_VERIFIED")
    else:
        reason_codes.add("P9N_SOURCE_GATE_LINEAGE_MISMATCH")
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


async def load_stored_readiness(
    session: AsyncSession,
    authorization: NewRolloutStartAuthorizationEvidence,
    *,
    activation_lineage: list[RankingRolloutActivationTransitionEvidence],
    now: datetime,
) -> StoredNewRolloutReadiness | None:
    """Load P9L fresh; its repository re-checks P9J/P9K/P9E and live P8U drift."""
    return await NewRolloutReadinessRepository(session).get_readiness(
        authorization.readiness_id,
        now=now,
        live_activation_lineage=activation_lineage,
    )


async def apply_arm_dry_run_transition(
    session: AsyncSession,
    authorization: NewRolloutStartAuthorizationEvidence,
    *,
    activation_journal_path: str | Path,
    authorization_journal_path: str | Path,
    source_gate: CandidateRankingRolloutGateEvidence,
    applier_operator_name: str,
    reason: str,
    now: datetime,
    apply_manifest_path: str | Path | None = None,
    rollout_start_requested: bool = False,
    activate_shadow_requested: bool = False,
    shadow_dualwrite_requested: bool = False,
    candidate_selection_replacement_requested: bool = False,
    ranking_replacement_requested: bool = False,
    target_weight_replacement_requested: bool = False,
    order_intent_requested: bool = False,
    oms_submit_requested: bool = False,
    broker_order_requested: bool = False,
    kis_path_requested: bool = False,
    rollback_execution_requested: bool = False,
) -> ArmDryRunTransitionApplyResult:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateArmDryRunTransitionApplyError("P9N_TIME_NOT_AWARE")
    _assert_no_forbidden_requests(
        {
            "rollout_start_requested": rollout_start_requested,
            "activate_shadow_requested": activate_shadow_requested,
            "shadow_dualwrite_requested": shadow_dualwrite_requested,
            "candidate_selection_replacement_requested": (
                candidate_selection_replacement_requested
            ),
            "ranking_replacement_requested": ranking_replacement_requested,
            "target_weight_replacement_requested": target_weight_replacement_requested,
            "order_intent_requested": order_intent_requested,
            "oms_submit_requested": oms_submit_requested,
            "broker_order_requested": broker_order_requested,
            "kis_path_requested": kis_path_requested,
            "rollback_execution_requested": rollback_execution_requested,
        }
    )

    try:
        parse_arm_dry_run_authorization(
            {"new_rollout_start_authorization": authorization.model_dump(mode="python")}
        )
    except Exception as exc:
        raise CandidateArmDryRunTransitionApplyError("P9N_NOT_AUTHORIZED") from exc

    activation_error = False
    try:
        transitions = read_ranking_activation_journal(activation_journal_path)
    except Exception:
        transitions = []
        activation_error = True

    authorization_error = False
    try:
        authorization_state = replay_new_rollout_start_authorization_journal(
            authorization_journal_path
        )
    except Exception:
        authorization_state = None
        authorization_error = True

    stored_readiness = await load_stored_readiness(
        session, authorization, activation_lineage=transitions, now=now
    )

    preflight = preflight_arm_dry_run_transition_apply(
        authorization,
        activation_transitions=transitions,
        authorization_state=authorization_state,
        stored_readiness=stored_readiness,
        source_gate=source_gate,
        applier_operator_name=applier_operator_name,
        now=now,
        authorization_journal_error=authorization_error,
        activation_journal_error=activation_error,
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
        return ArmDryRunTransitionApplyResult(evidence=evidence, transition=None)

    operator_action = make_ranking_activation_operator_action(
        RankingActivationAction.ARM_DRY_RUN,
        operator_name=applier_operator_name,
        reason=reason,
        approved_at=now,
    )
    transition = build_ranking_activation_transition(
        RankingActivationAction.ARM_DRY_RUN,
        now=now,
        operator_action=operator_action,
        previous_transition=preflight.last_transition,
        p8t_gate=source_gate,
    )
    append_ranking_activation_transition(activation_journal_path, transition)
    _verify_post_append(activation_journal_path, transition)

    evidence = _build_evidence(
        authorization,
        preflight,
        applier_operator_name=applier_operator_name,
        now=now,
        transition=transition,
    )
    _record(apply_manifest_path, evidence)
    return ArmDryRunTransitionApplyResult(evidence=evidence, transition=transition)


def _verify_post_append(
    activation_journal_path: str | Path,
    transition: RankingRolloutActivationTransitionEvidence,
) -> None:
    try:
        transitions = read_ranking_activation_journal(activation_journal_path)
    except Exception as exc:
        raise CandidateArmDryRunTransitionApplyError(
            "P9N_POST_APPEND_VERIFICATION_FAILED"
        ) from exc
    if not transitions or transitions[-1].transition_id != transition.transition_id:
        raise CandidateArmDryRunTransitionApplyError(
            "P9N_POST_APPEND_VERIFICATION_FAILED"
        )
    head = transitions[-1]
    if (
        head.action is not RankingActivationAction.ARM_DRY_RUN
        or head.to_state.value != APPLIED_TO_STATE
        or head.output_mode != ACTIVATION_OUTPUT_MODES[head.to_state]
    ):
        raise CandidateArmDryRunTransitionApplyError(
            "P9N_POST_APPEND_VERIFICATION_FAILED"
        )


def _build_evidence(
    authorization: NewRolloutStartAuthorizationEvidence,
    preflight: ArmDryRunTransitionPreflight,
    *,
    applier_operator_name: str,
    now: datetime,
    transition: RankingRolloutActivationTransitionEvidence | None,
) -> ArmDryRunTransitionApplyEvidence:
    applied = transition is not None
    reason_codes = set(preflight.reason_codes)
    if applied:
        reason_codes.add("P9N_ARM_DRY_RUN_APPLIED")
        reason_codes.add("P9N_DRY_RUN_ARMED_ONLY")
        reason_codes.add("P9N_SHADOW_AND_RANKING_REPLACEMENT_BLOCKED")

    payload: dict[str, Any] = {
        "status": (
            ArmDryRunTransitionApplyStatus.ARM_DRY_RUN_APPLIED.value
            if applied
            else ArmDryRunTransitionApplyStatus.ARM_DRY_RUN_APPLY_BLOCKED.value
        ),
        "evaluated_at": now,
        "applied_at": now if applied else None,
        "applier_operator_name": applier_operator_name.strip(),
        "authorization_id": authorization.authorization_id,
        "authorization_fingerprint": authorization.output_fingerprint,
        "readiness_id": authorization.readiness_id,
        "readiness_fingerprint": authorization.readiness_fingerprint,
        "reset_apply_id": authorization.reset_apply_id,
        "reset_authorization_id": authorization.reset_authorization_id,
        "rollback_close_id": authorization.rollback_close_id,
        "confirm_authorization_id": authorization.confirm_authorization_id,
        "confirm_candidate_id": authorization.confirm_candidate_id,
        "rollback_apply_id": authorization.rollback_apply_id,
        "request_authorization_id": authorization.request_authorization_id,
        "monitoring_candidate_id": authorization.monitoring_candidate_id,
        "summary_id": authorization.summary_id,
        "source_reset_transition_id": authorization.reset_transition_id,
        "source_confirm_transition_id": authorization.confirm_transition_id,
        "observed_pre_apply_head": preflight.observed_head,
        "applied_transition_id": transition.transition_id if applied else None,
        "adoption_id": authorization.adoption_id,
        "source_gate_id": authorization.source_gate_id,
        "source_gate_fingerprint": (
            preflight.last_transition.source_gate_fingerprint
            if preflight.last_transition is not None
            else None
        ),
        "observed_pre_apply_state": preflight.observed_state.value,
        "observed_pre_apply_output_mode": preflight.observed_output_mode.value,
        "resulting_activation_state": transition.to_state.value if applied else None,
        "resulting_output_mode": transition.output_mode.value if applied else None,
        "proposed_action": APPLIED_ACTION,
        "proposed_from_state": APPLIED_FROM_STATE,
        "proposed_to_state": APPLIED_TO_STATE,
        "authorization_still_authorized": preflight.authorization_still_authorized,
        "authorization_within_ttl": preflight.authorization_within_ttl,
        "authorization_journal_replay_verified": (
            preflight.authorization_journal_replay_verified
        ),
        "readiness_verified": preflight.readiness_verified,
        "activation_binding_verified": preflight.activation_binding_verified,
        "lineage_verified": preflight.lineage_verified,
        "source_state_ok": preflight.source_state_ok,
        "head_is_reset": preflight.head_is_reset,
        "previous_is_confirm_rollback": preflight.previous_is_confirm_rollback,
        "source_gate_verified": preflight.source_gate_verified,
        "applier_is_approver": preflight.applier_is_approver,
        "transition_applied": applied,
        "arm_dry_run_applied": applied,
        "dry_run_armed": applied,
        "approver_ids": list(authorization.approver_ids),
        "reason_codes": sorted(reason_codes),
        "missing_inputs": sorted(set(preflight.missing_inputs)),
        **_NO_SUBMIT_PINS,
    }
    fingerprint = arm_dry_run_transition_apply_fingerprint(payload)
    evidence = ArmDryRunTransitionApplyEvidence(
        apply_id="ADTE-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )
    assert_arm_dry_run_transition_apply_safe(evidence)
    return evidence


def _record(
    path: str | Path | None,
    evidence: ArmDryRunTransitionApplyEvidence,
) -> None:
    if path is None:
        return
    from backend.portfolio.factor_candidate_arm_dry_run_transition_manifest import (
        append_arm_dry_run_transition_apply_evidence,
    )

    append_arm_dry_run_transition_apply_evidence(path, evidence)


def _assert_no_forbidden_requests(requested_flags: dict[str, bool]) -> None:
    for name, requested in requested_flags.items():
        if requested:
            raise CandidateArmDryRunTransitionApplyError(
                f"P9N_{name.upper()}_FORBIDDEN"
            )
