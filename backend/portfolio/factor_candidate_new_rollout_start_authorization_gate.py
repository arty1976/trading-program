"""P9M deterministic new-rollout start authorization gate.

``build_new_rollout_start_authorization_action`` records APPROVE / REJECT /
WITHDRAW journal rows. ``evaluate_new_rollout_start_authorization`` replays the
journal against a currently ready P9L source and the live P8U RESET head to decide
whether a future P9N apply path may run ``ARM_DRY_RUN``. P9M never applies that
transition and never appends to the P8U journal.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessLineageType,
    NewRolloutReadinessStatus,
    StoredNewRolloutReadiness,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_contracts import (
    NewRolloutStartAuthorizationContractError,
    readiness_source_from_stored,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    NewRolloutStartAuthorizationJournalState,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    AUTHORIZED_ACTION,
    AUTHORIZED_FROM_STATE,
    AUTHORIZED_TO_STATE,
    DEFAULT_APPROVAL_TTL_HOURS,
    REQUIRED_ACTIVATION_STATE,
    REQUIRED_APPROVAL_COUNT,
    REQUIRED_OUTPUT_MODE,
    TERMINAL_LIFECYCLES,
    NewRolloutStartAuthorizationAction,
    NewRolloutStartAuthorizationActionEvidence,
    NewRolloutStartAuthorizationEvidence,
    NewRolloutStartAuthorizationLifecycle,
    NewRolloutStartAuthorizationOperatorAction,
    NewRolloutStartAuthorizationStatus,
    approval_expires_at,
    new_rollout_start_authorization_action_fingerprint,
    new_rollout_start_authorization_fingerprint,
    new_rollout_start_authorization_operator_fingerprint,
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


class NewRolloutStartAuthorizationBuildError(RuntimeError):
    """Raised when a P9M authorization action cannot be built safely."""


class NewRolloutStartAuthorizationPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    required_approval_count: int = Field(default=REQUIRED_APPROVAL_COUNT, ge=2)
    approval_ttl_hours: int = Field(default=DEFAULT_APPROVAL_TTL_HOURS, ge=1)


@dataclass(frozen=True)
class _ActivationInspection:
    binding_verified: bool
    observed_state: RankingRolloutActivationState
    observed_output_mode: RankingRolloutOutputMode
    reason_codes: list[str]
    missing_inputs: list[str]


def default_new_rollout_start_authorization_policy() -> (
    NewRolloutStartAuthorizationPolicy
):
    return NewRolloutStartAuthorizationPolicy()


def make_new_rollout_start_authorization_operator_action(
    action: NewRolloutStartAuthorizationAction,
    *,
    operator_name: str,
    reason: str,
    recorded_at: datetime,
) -> NewRolloutStartAuthorizationOperatorAction:
    base = {
        "action": action,
        "operator_name": operator_name.strip(),
        "reason": reason.strip(),
        "recorded_at": recorded_at,
    }
    return NewRolloutStartAuthorizationOperatorAction(
        **base,
        action_fingerprint=new_rollout_start_authorization_operator_fingerprint(base),
    )


def build_new_rollout_start_authorization_action(
    stored_readiness: StoredNewRolloutReadiness,
    action: NewRolloutStartAuthorizationAction,
    *,
    now: datetime,
    operator_name: str,
    reason: str,
    journal_state: NewRolloutStartAuthorizationJournalState,
    policy: NewRolloutStartAuthorizationPolicy | None = None,
    live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
    | None = None,
    **forbidden_requests: bool,
) -> NewRolloutStartAuthorizationActionEvidence:
    _require_aware(now)
    _assert_no_forbidden_requests(forbidden_requests)
    policy = policy or default_new_rollout_start_authorization_policy()

    try:
        readiness = readiness_source_from_stored(stored_readiness)
    except Exception as exc:
        raise NewRolloutStartAuthorizationBuildError("P9M_READINESS_NOT_READY") from exc

    if live_activation_lineage is not None:
        inspection = _inspect_activation(stored_readiness, live_activation_lineage)
        if not inspection.binding_verified:
            raise NewRolloutStartAuthorizationBuildError("P9M_ACTIVATION_BINDING_DRIFT")

    if journal_state.readiness_id is not None and (
        journal_state.readiness_id != readiness.readiness_id
        or journal_state.readiness_fingerprint != readiness.output_fingerprint
    ):
        raise NewRolloutStartAuthorizationBuildError("P9M_JOURNAL_READINESS_MISMATCH")
    if journal_state.lifecycle in TERMINAL_LIFECYCLES:
        raise NewRolloutStartAuthorizationBuildError("P9M_AUTHORIZATION_CLOSED")

    normalized_operator = operator_name.strip()
    if action is NewRolloutStartAuthorizationAction.APPROVE:
        if (
            journal_state.lifecycle
            is NewRolloutStartAuthorizationLifecycle.AUTHORIZED
        ):
            raise NewRolloutStartAuthorizationBuildError("P9M_ALREADY_AUTHORIZED")
        if normalized_operator in journal_state.approver_names:
            raise NewRolloutStartAuthorizationBuildError("P9M_DUPLICATE_APPROVER")
        if _is_expired(journal_state, now=now, policy=policy):
            raise NewRolloutStartAuthorizationBuildError("P9M_AUTHORIZATION_EXPIRED")
    elif (
        action is NewRolloutStartAuthorizationAction.REJECT
        and journal_state.lifecycle is NewRolloutStartAuthorizationLifecycle.AUTHORIZED
    ):
        raise NewRolloutStartAuthorizationBuildError(
            "P9M_REJECT_AFTER_AUTHORIZATION_FORBIDDEN"
        )

    operator_action = make_new_rollout_start_authorization_operator_action(
        action, operator_name=normalized_operator, reason=reason, recorded_at=now
    )
    payload = {
        "sequence_index": journal_state.action_count,
        "previous_action_id": journal_state.last_action_id,
        "readiness_id": readiness.readiness_id,
        "readiness_fingerprint": readiness.output_fingerprint,
        "operator_action": operator_action,
        "reason_codes": sorted(
            {"P9M_AUTHORIZATION_ACTION_RECORDED", f"P9M_{action.value}"}
        ),
        "missing_inputs": [],
        **_false_flag_payload(),
    }
    fingerprint = new_rollout_start_authorization_action_fingerprint(payload)
    return NewRolloutStartAuthorizationActionEvidence(
        action_id="NSAA-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def evaluate_new_rollout_start_authorization(
    stored_readiness: StoredNewRolloutReadiness,
    *,
    journal_state: NewRolloutStartAuthorizationJournalState,
    activation_lineage: list[RankingRolloutActivationTransitionEvidence],
    now: datetime,
    policy: NewRolloutStartAuthorizationPolicy | None = None,
    **forbidden_requests: bool,
) -> NewRolloutStartAuthorizationEvidence:
    _require_aware(now)
    _assert_no_forbidden_requests(forbidden_requests)
    policy = policy or default_new_rollout_start_authorization_policy()

    reason_codes: set[str] = {"P9M_AUTHORIZATION_EVALUATED"}
    missing_inputs: list[str] = []
    readiness = stored_readiness.evidence

    try:
        readiness_source_from_stored(stored_readiness)
        readiness_verified = True
        reason_codes.add("P9M_READINESS_VERIFIED")
    except Exception:
        readiness_verified = False
        reason_codes.add("P9M_READINESS_NOT_READY")
        missing_inputs.append("readiness_id")

    journal_bound = journal_state.readiness_id is None or (
        journal_state.readiness_id == readiness.readiness_id
        and journal_state.readiness_fingerprint == readiness.output_fingerprint
    )
    if not journal_bound:
        reason_codes.add("P9M_JOURNAL_READINESS_MISMATCH")
        missing_inputs.append("authorization_journal")

    lineage_verified = _lineage_verified(stored_readiness)
    if lineage_verified:
        reason_codes.add("P9M_LINEAGE_VERIFIED")
    else:
        reason_codes.add("P9M_LINEAGE_MISMATCH")
        missing_inputs.append("p9l_lineage")

    inspection = _inspect_activation(stored_readiness, activation_lineage)
    reason_codes.update(inspection.reason_codes)
    missing_inputs.extend(inspection.missing_inputs)
    activation_binding_verified = inspection.binding_verified

    approvers = sorted(set(journal_state.approver_names))
    approval_count = len(approvers)
    first_approved_at = journal_state.first_approved_at
    expires_at = (
        approval_expires_at(first_approved_at, policy.approval_ttl_hours)
        if first_approved_at is not None
        else None
    )
    expired = expires_at is not None and now > expires_at

    blocked = not (
        readiness_verified
        and journal_bound
        and lineage_verified
        and activation_binding_verified
    )
    if blocked:
        status = NewRolloutStartAuthorizationStatus.AUTHORIZATION_BLOCKED
        reason_codes.add("P9M_AUTHORIZATION_BLOCKED")
    elif journal_state.lifecycle is NewRolloutStartAuthorizationLifecycle.REJECTED:
        status = NewRolloutStartAuthorizationStatus.AUTHORIZATION_REJECTED
        reason_codes.add("P9M_OPERATOR_REJECTED")
    elif journal_state.lifecycle is NewRolloutStartAuthorizationLifecycle.WITHDRAWN:
        status = NewRolloutStartAuthorizationStatus.AUTHORIZATION_WITHDRAWN
        reason_codes.add("P9M_OPERATOR_WITHDRAWN")
    elif expired:
        status = NewRolloutStartAuthorizationStatus.AUTHORIZATION_EXPIRED
        reason_codes.add("P9M_APPROVAL_WINDOW_EXPIRED")
    elif (
        journal_state.lifecycle is NewRolloutStartAuthorizationLifecycle.AUTHORIZED
        and approval_count >= policy.required_approval_count
    ):
        status = NewRolloutStartAuthorizationStatus.NEW_ROLLOUT_START_AUTHORIZED
        reason_codes.add("P9M_NEW_ROLLOUT_START_AUTHORIZED")
        reason_codes.add("P9M_FUTURE_P9N_MAY_APPLY_ARM_DRY_RUN")
    elif approval_count > 0:
        status = NewRolloutStartAuthorizationStatus.AUTHORIZATION_PARTIALLY_APPROVED
        reason_codes.add("P9M_APPROVAL_QUORUM_PENDING")
    else:
        status = NewRolloutStartAuthorizationStatus.AUTHORIZATION_PENDING
        reason_codes.add("P9M_AWAITING_FIRST_APPROVAL")

    start_authorized = (
        status
        is NewRolloutStartAuthorizationStatus.NEW_ROLLOUT_START_AUTHORIZED
    )

    payload = {
        "status": status.value,
        "lifecycle": journal_state.lifecycle.value,
        "evaluated_at": now,
        "readiness_id": readiness.readiness_id,
        "readiness_fingerprint": readiness.output_fingerprint,
        "reset_close_id": readiness.reset_apply_id,
        "reset_apply_id": readiness.reset_apply_id,
        "reset_authorization_id": readiness.reset_authorization_id,
        "rollback_close_id": readiness.rollback_close_id,
        "confirm_authorization_id": readiness.confirm_authorization_id,
        "confirm_candidate_id": readiness.confirm_candidate_id,
        "rollback_apply_id": readiness.rollback_apply_id,
        "request_authorization_id": readiness.request_authorization_id,
        "monitoring_candidate_id": readiness.monitoring_candidate_id,
        "summary_id": readiness.summary_id,
        "reset_transition_id": readiness.reset_transition_id,
        "confirm_transition_id": readiness.confirm_transition_id,
        "adoption_id": readiness.adoption_id,
        "source_gate_id": readiness.source_gate_id,
        "observed_activation_state": inspection.observed_state.value,
        "observed_output_mode": inspection.observed_output_mode.value,
        "proposed_action": AUTHORIZED_ACTION,
        "proposed_from_state": AUTHORIZED_FROM_STATE,
        "proposed_to_state": AUTHORIZED_TO_STATE,
        "approval_count": approval_count,
        "required_approvals": policy.required_approval_count,
        "approver_ids": approvers,
        "first_approved_at": first_approved_at,
        "expires_at": expires_at,
        "rejected_by": journal_state.rejected_by,
        "withdrawn_by": journal_state.withdrawn_by,
        "readiness_verified": readiness_verified,
        "activation_binding_verified": activation_binding_verified,
        "lineage_verified": lineage_verified,
        "start_authorized": start_authorized,
        "reason_codes": sorted(reason_codes),
        "missing_inputs": sorted(set(missing_inputs)),
        **_false_flag_payload(),
    }
    fingerprint = new_rollout_start_authorization_fingerprint(payload)
    return NewRolloutStartAuthorizationEvidence(
        authorization_id="NSAE-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def _inspect_activation(
    stored_readiness: StoredNewRolloutReadiness,
    activation_lineage: list[RankingRolloutActivationTransitionEvidence],
) -> _ActivationInspection:
    readiness = stored_readiness.evidence
    codes: set[str] = set()
    missing: list[str] = []
    if not activation_lineage:
        codes.add("P9M_ACTIVATION_LINEAGE_EMPTY")
        return _ActivationInspection(
            binding_verified=False,
            observed_state=RankingRolloutActivationState.DISABLED,
            observed_output_mode=RankingRolloutOutputMode.NONE,
            reason_codes=sorted(codes),
            missing_inputs=["activation_lineage"],
        )

    chain_ok = _chain_is_intact(activation_lineage)
    if not chain_ok:
        codes.add("P9M_LINEAGE_REPLAY_MISMATCH")
        missing.append("activation_lineage")

    head = activation_lineage[-1]
    observed_state = head.to_state
    observed_output_mode = head.output_mode
    binding_ok = chain_ok

    reset_txn = next(
        (
            item
            for item in activation_lineage
            if item.transition_id == readiness.reset_transition_id
        ),
        None,
    )
    confirm_txn = next(
        (
            item
            for item in activation_lineage
            if item.transition_id == readiness.confirm_transition_id
        ),
        None,
    )

    if confirm_txn is None or confirm_txn.action is not RankingActivationAction.CONFIRM_ROLLBACK:
        binding_ok = False
        codes.add("P9M_CONFIRM_TRANSITION_MISMATCH")
        missing.append("confirm_transition_id")
    if reset_txn is None or reset_txn.action is not RankingActivationAction.RESET:
        binding_ok = False
        codes.add("P9M_RESET_TRANSITION_MISMATCH")
        missing.append("reset_transition_id")
    elif reset_txn is not head:
        binding_ok = False
        codes.add("P9M_NEW_TRANSITION_PRESENT")
        missing.append("activation_head")

    if reset_txn is not None:
        if reset_txn.previous_transition_id != readiness.confirm_transition_id:
            binding_ok = False
            codes.add("P9M_CONFIRM_RESET_LINK_MISMATCH")
        if reset_txn.to_state is not REQUIRED_ACTIVATION_STATE:
            binding_ok = False
            codes.add("P9M_ACTIVATION_STATE_DRIFT")
        if reset_txn.output_mode is not REQUIRED_OUTPUT_MODE:
            binding_ok = False
            codes.add("P9M_ACTIVATION_OUTPUT_DRIFT")
        if reset_txn.adoption_id != readiness.adoption_id:
            binding_ok = False
            codes.add("P9M_ADOPTION_BINDING_MISMATCH")
            missing.append("adoption_id")
        if reset_txn.source_gate_id != readiness.source_gate_id:
            binding_ok = False
            codes.add("P9M_SOURCE_GATE_BINDING_MISMATCH")
            missing.append("source_gate_id")

    if head.transition_id != readiness.reset_transition_id:
        binding_ok = False
        codes.add("P9M_ACTIVATION_HEAD_DRIFT")
    if head.action is RankingActivationAction.ARM_DRY_RUN:
        binding_ok = False
        codes.add("P9M_ARM_DRY_RUN_ALREADY_APPLIED")
    if observed_state is not REQUIRED_ACTIVATION_STATE:
        binding_ok = False
        codes.add("P9M_ACTIVATION_STATE_DRIFT")
    if observed_output_mode is not REQUIRED_OUTPUT_MODE:
        binding_ok = False
        codes.add("P9M_ACTIVATION_OUTPUT_DRIFT")

    if binding_ok:
        codes.add("P9M_ACTIVATION_BINDING_VERIFIED")
        codes.add("P9M_ACTIVATION_DISABLED_NONE")

    return _ActivationInspection(
        binding_verified=binding_ok,
        observed_state=observed_state,
        observed_output_mode=observed_output_mode,
        reason_codes=sorted(codes),
        missing_inputs=sorted(set(missing)),
    )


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


def _lineage_verified(stored: StoredNewRolloutReadiness) -> bool:
    readiness = stored.evidence
    if (
        stored.evidence_status
        is not NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE
    ):
        return False
    expected = {
        NewRolloutReadinessLineageType.P9J_RESET_CLOSE: readiness.reset_apply_id,
        NewRolloutReadinessLineageType.P9I_RESET_APPLY: readiness.reset_apply_id,
        NewRolloutReadinessLineageType.P9K_RESET_AUTHORIZATION: (
            readiness.reset_authorization_id
        ),
        NewRolloutReadinessLineageType.P9E_ROLLBACK_CLOSE: readiness.rollback_close_id,
        NewRolloutReadinessLineageType.P8U_CONFIRM_TRANSITION: (
            readiness.confirm_transition_id
        ),
        NewRolloutReadinessLineageType.P8U_RESET_TRANSITION: (
            readiness.reset_transition_id
        ),
    }
    if readiness.reset_transition_id is None:
        return False
    found = {entry.lineage_type: entry.lineage_id for entry in stored.lineage}
    return all(found.get(kind) == value for kind, value in expected.items())


def _false_flag_payload() -> dict[str, object]:
    return {
        "network_calls": 0,
        "rollout_started": False,
        "transition_applied": False,
        "arm_dry_run_applied": False,
        "dry_run_armed": False,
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
    }


def _is_expired(
    journal_state: NewRolloutStartAuthorizationJournalState,
    *,
    now: datetime,
    policy: NewRolloutStartAuthorizationPolicy,
) -> bool:
    if journal_state.first_approved_at is None:
        return False
    return now > approval_expires_at(
        journal_state.first_approved_at, policy.approval_ttl_hours
    )


def _require_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise NewRolloutStartAuthorizationBuildError("P9M_TIME_NOT_AWARE")


def _assert_no_forbidden_requests(requested_flags: dict[str, bool]) -> None:
    for name, requested in requested_flags.items():
        if requested:
            raise NewRolloutStartAuthorizationBuildError(
                f"P9M_{name.upper()}_FORBIDDEN"
            )
