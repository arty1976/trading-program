"""P9R deterministic single-operator shadow-activation authorization gate.

``make_shadow_activation_authorization_action`` records one INITIATE / CONFIRM /
REJECT / WITHDRAW journal row. ``evaluate_shadow_activation_authorization`` replays
the SHAA journal against a freshly re-read P9Q candidate (which itself re-reads P9O
and P9P and applies current reviews), the live P8U activation journal, and the
current P8T source gate, then derives the current status.

Governance is SINGLE_OPERATOR_TWO_STEP: the same designated operator principal must
INITIATE and then, after the cooldown and inside the TTL, CONFIRM -- in a separate
call. There is no second person, no co-operator, and no automatic confirmation.

P9R never applies ``ACTIVATE_SHADOW`` and never appends to the P8U journal.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    assert_ranking_activation_transition_safe,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_ranking_rollout_contracts import (
    assert_ranking_rollout_gate_ready,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_contracts import (
    readiness_source_from_stored,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_manifest import (
    ShadowActivationAuthorizationJournalState,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    PROPOSED_ACTION,
    PROPOSED_FROM_STATE,
    PROPOSED_OUTPUT_MODE,
    PROPOSED_TO_STATE,
    REQUIRED_ACTIVATION_STATE,
    REQUIRED_HEAD_ACTION,
    REQUIRED_OUTPUT_MODE,
    REQUIRED_PREVIOUS_ACTION,
    TERMINAL_LIFECYCLES,
    ShadowActivationAuthorizationAction,
    ShadowActivationAuthorizationActionType,
    ShadowActivationAuthorizationBinding,
    ShadowActivationAuthorizationEvidence,
    ShadowActivationAuthorizationGovernanceMode,
    ShadowActivationAuthorizationLifecycle,
    ShadowActivationAuthorizationOperatorAction,
    ShadowActivationAuthorizationPolicy,
    ShadowActivationAuthorizationStatus,
    shadow_activation_authorization_action_fingerprint,
    shadow_activation_authorization_fingerprint,
    shadow_activation_authorization_operator_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
    ShadowActivationReadinessEvidence,
    ShadowActivationReadinessStatus,
    StoredShadowActivationReadiness,
)


class ShadowActivationAuthorizationBuildError(RuntimeError):
    """Raised when a P9R authorization action cannot be built safely."""


CODE_EVALUATED = "P9R_AUTHORIZATION_EVALUATED"
CODE_ACTION_RECORDED = "P9R_AUTHORIZATION_ACTION_RECORDED"
CODE_AUTHORIZED = "P9R_SHADOW_ACTIVATION_AUTHORIZED"
CODE_FUTURE_P9S = "P9R_FUTURE_P9S_MAY_ATTEMPT_ACTIVATE_SHADOW"
CODE_AWAITING_CONFIRMATION = "P9R_AWAITING_CONFIRMATION"
CODE_AWAITING_INITIATE = "P9R_AWAITING_INITIATE"
CODE_BLOCKED = "P9R_AUTHORIZATION_BLOCKED"
CODE_REJECTED = "P9R_OPERATOR_REJECTED"
CODE_WITHDRAWN = "P9R_OPERATOR_WITHDRAWN"
CODE_EXPIRED = "P9R_AUTHORIZATION_WINDOW_EXPIRED"
CODE_READINESS_VERIFIED = "P9R_READINESS_VERIFIED"
CODE_READINESS_NOT_READY = "P9R_READINESS_NOT_READY"
CODE_LIVE_LINEAGE_EMPTY = "P9R_LIVE_LINEAGE_EMPTY"
CODE_LIVE_REPLAY_MISMATCH = "P9R_LIVE_REPLAY_MISMATCH"
CODE_LIVE_HEAD_DRIFT = "P9R_LIVE_HEAD_DRIFT"
CODE_LIVE_STATE_DRIFT = "P9R_LIVE_STATE_DRIFT"
CODE_LIVE_OUTPUT_DRIFT = "P9R_LIVE_OUTPUT_DRIFT"
CODE_ARM_CRAT_MISMATCH = "P9R_ARM_DRY_RUN_CRAT_MISMATCH"
CODE_RESET_CRAT_MISMATCH = "P9R_RESET_CRAT_MISMATCH"
CODE_CONFIRM_CRAT_MISMATCH = "P9R_CONFIRM_ROLLBACK_CRAT_MISMATCH"
CODE_ACTIVATE_SHADOW_ALREADY_APPLIED = "P9R_ACTIVATE_SHADOW_ALREADY_APPLIED"
CODE_DISARM_HEAD = "P9R_DISARM_HEAD"
CODE_ADOPTION_MISMATCH = "P9R_ADOPTION_MISMATCH"
CODE_SOURCE_GATE_MISMATCH = "P9R_SOURCE_GATE_MISMATCH"
CODE_SOURCE_GATE_VERIFIED = "P9R_SOURCE_GATE_VERIFIED"
CODE_P8T_GATE_INVALID = "P9R_P8T_GATE_INVALID"
CODE_P8T_EXTERNAL_MISMATCH = "P9R_P8T_EXTERNAL_MISMATCH"
CODE_POLICY_FINGERPRINT_MISMATCH = "P9R_POLICY_FINGERPRINT_MISMATCH"
CODE_ACTIVATION_BINDING_VERIFIED = "P9R_ACTIVATION_BINDING_VERIFIED"
CODE_JOURNAL_READINESS_MISMATCH = "P9R_JOURNAL_READINESS_MISMATCH"
CODE_JOURNAL_BINDING_DRIFT = "P9R_JOURNAL_BINDING_DRIFT"
CODE_LINEAGE_VERIFIED = "P9R_LINEAGE_VERIFIED"
CODE_POLICY_CONFLICT = "P9R_POLICY_CONFLICT"
CODE_COOLDOWN_NOT_ELAPSED = "P9R_COOLDOWN_NOT_ELAPSED"
CODE_SAME_PRINCIPAL_VERIFIED = "P9R_SAME_PRINCIPAL_VERIFIED"
CODE_PRINCIPAL_MISMATCH = "P9R_PRINCIPAL_MISMATCH"
CODE_SINGLE_OPERATOR_TWO_STEP = "P9R_SINGLE_OPERATOR_TWO_STEP"


@dataclass(frozen=True)
class _ActivationInspection:
    binding_verified: bool
    observed_state: RankingRolloutActivationState
    observed_output_mode: RankingRolloutOutputMode
    observed_head: str | None
    reason_codes: list[str]
    missing_inputs: list[str]


def make_shadow_activation_authorization_operator_action(
    action: ShadowActivationAuthorizationActionType,
    *,
    operator_principal_id: str,
    operator_display_name: str | None,
    reason: str,
    recorded_at: datetime,
) -> ShadowActivationAuthorizationOperatorAction:
    display = (operator_display_name or "").strip() or None
    base = {
        "action": action,
        "operator_principal_id": operator_principal_id.strip(),
        "operator_display_name": display,
        "reason": reason.strip(),
        "recorded_at": recorded_at,
    }
    return ShadowActivationAuthorizationOperatorAction(
        **base,
        action_fingerprint=shadow_activation_authorization_operator_fingerprint(base),
    )


def make_shadow_activation_authorization_action(
    stored_readiness: StoredShadowActivationReadiness,
    action: ShadowActivationAuthorizationActionType,
    *,
    now: datetime,
    operator_principal_id: str,
    reason: str,
    policy: ShadowActivationAuthorizationPolicy,
    journal_state: ShadowActivationAuthorizationJournalState,
    live_activation_lineage: list[RankingRolloutActivationTransitionEvidence],
    operator_display_name: str | None = None,
    current_source_gate: CandidateRankingRolloutGateEvidence | None = None,
    **forbidden_requests: bool,
) -> ShadowActivationAuthorizationAction:
    """Build exactly one journal row. Never confirms in the same call as INITIATE."""
    _require_aware(now)
    _assert_no_forbidden_requests(forbidden_requests)

    principal = (operator_principal_id or "").strip()
    if not principal:
        raise ShadowActivationAuthorizationBuildError("P9R_OPERATOR_PRINCIPAL_REQUIRED")
    if principal != policy.designated_operator_principal_id:
        raise ShadowActivationAuthorizationBuildError("P9R_PRINCIPAL_MISMATCH")

    if (
        journal_state.governance_policy is not None
        and journal_state.governance_policy != policy
    ):
        raise ShadowActivationAuthorizationBuildError("P9R_POLICY_DRIFT")
    if journal_state.violations:
        raise ShadowActivationAuthorizationBuildError(journal_state.violations[0])
    if journal_state.lifecycle in TERMINAL_LIFECYCLES:
        raise ShadowActivationAuthorizationBuildError("P9R_AUTHORIZATION_CLOSED")

    if action in (
        ShadowActivationAuthorizationActionType.INITIATE,
        ShadowActivationAuthorizationActionType.CONFIRM,
    ):
        binding = _fresh_binding(
            stored_readiness,
            live_activation_lineage,
            current_source_gate=current_source_gate,
        )
        readiness_status = stored_readiness.evidence_status.value
    else:
        # REJECT / WITHDRAW must stay available exactly when sources have drifted,
        # so they re-use the binding already committed to this journal.
        if journal_state.binding is None:
            raise ShadowActivationAuthorizationBuildError("P9R_INITIATE_REQUIRED")
        binding = journal_state.binding
        readiness_status = journal_state.readiness_status or (
            stored_readiness.evidence_status.value
        )

    if action is ShadowActivationAuthorizationActionType.INITIATE:
        if journal_state.initiated_at is not None:
            raise ShadowActivationAuthorizationBuildError("P9R_DUPLICATE_INITIATE")
    elif action is ShadowActivationAuthorizationActionType.CONFIRM:
        if journal_state.initiated_at is None:
            raise ShadowActivationAuthorizationBuildError("P9R_CONFIRM_WITHOUT_INITIATE")
        if journal_state.confirmed_at is not None:
            raise ShadowActivationAuthorizationBuildError("P9R_ALREADY_AUTHORIZED")
        if journal_state.binding != binding:
            raise ShadowActivationAuthorizationBuildError("P9R_SOURCE_DRIFT")
        if principal != journal_state.initiated_by_principal_id:
            raise ShadowActivationAuthorizationBuildError("P9R_PRINCIPAL_MISMATCH")
        if now <= journal_state.initiated_at:
            raise ShadowActivationAuthorizationBuildError("P9R_TIMESTAMP_NOT_SEPARATED")
        if (
            journal_state.earliest_confirm_at is not None
            and now < journal_state.earliest_confirm_at
        ):
            raise ShadowActivationAuthorizationBuildError("P9R_COOLDOWN_NOT_ELAPSED")
        if journal_state.expires_at is not None and now > journal_state.expires_at:
            raise ShadowActivationAuthorizationBuildError("P9R_AUTHORIZATION_EXPIRED")
    elif (
        action is ShadowActivationAuthorizationActionType.REJECT
        and journal_state.lifecycle is ShadowActivationAuthorizationLifecycle.AUTHORIZED
    ):
        raise ShadowActivationAuthorizationBuildError(
            "P9R_REJECT_AFTER_AUTHORIZATION_FORBIDDEN"
        )

    operator_action = make_shadow_activation_authorization_operator_action(
        action,
        operator_principal_id=principal,
        operator_display_name=operator_display_name,
        reason=reason,
        recorded_at=now,
    )
    payload = {
        "sequence_index": journal_state.action_count,
        "previous_action_id": journal_state.last_action_id,
        "governance_policy": policy,
        "binding": binding,
        "readiness_status": readiness_status,
        "operator_action": operator_action,
        "reason_codes": sorted(
            {
                CODE_ACTION_RECORDED,
                CODE_SINGLE_OPERATOR_TWO_STEP,
                f"P9R_{action.value}",
            }
        ),
        "missing_inputs": [],
        # A journal row never grants anything; only derived evidence can.
        "shadow_activation_authorized": False,
        **_false_flag_payload(),
    }
    fingerprint = shadow_activation_authorization_action_fingerprint(payload)
    return ShadowActivationAuthorizationAction(
        action_id="SHAA-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def evaluate_shadow_activation_authorization(
    stored_readiness: StoredShadowActivationReadiness,
    *,
    journal_state: ShadowActivationAuthorizationJournalState,
    activation_lineage: list[RankingRolloutActivationTransitionEvidence],
    now: datetime,
    policy: ShadowActivationAuthorizationPolicy | None = None,
    current_source_gate: CandidateRankingRolloutGateEvidence | None = None,
    **forbidden_requests: bool,
) -> ShadowActivationAuthorizationEvidence:
    _require_aware(now)
    _assert_no_forbidden_requests(forbidden_requests)

    effective_policy = journal_state.governance_policy or policy
    if effective_policy is None:
        raise ShadowActivationAuthorizationBuildError("P9R_POLICY_REQUIRED")

    reason_codes: set[str] = {CODE_EVALUATED, CODE_SINGLE_OPERATOR_TWO_STEP}
    missing_inputs: list[str] = []
    readiness = stored_readiness.evidence

    policy_conflict = (
        journal_state.governance_policy is not None
        and policy is not None
        and journal_state.governance_policy != policy
    )
    if policy_conflict:
        reason_codes.add(CODE_POLICY_CONFLICT)
        missing_inputs.append("governance_policy")

    readiness_verified = (
        stored_readiness.evidence_status
        is ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READY_CANDIDATE
        and readiness.shadow_activation_ready_candidate
    )
    if readiness_verified:
        reason_codes.add(CODE_READINESS_VERIFIED)
    else:
        reason_codes.add(CODE_READINESS_NOT_READY)
        reason_codes.add(f"P9R_P9Q_{stored_readiness.evidence_status.value}")
        missing_inputs.append("readiness_id")

    inspection = _inspect_activation(readiness, activation_lineage)
    reason_codes.update(inspection.reason_codes)
    missing_inputs.extend(inspection.missing_inputs)
    activation_binding_verified = inspection.binding_verified

    source_gate_verified, gate_codes = _source_gate_verified(
        readiness,
        activation_lineage,
        current_source_gate=current_source_gate,
    )
    reason_codes.update(gate_codes)
    if not source_gate_verified:
        missing_inputs.append("source_gate_id")

    journal_bound = journal_state.binding is None or (
        journal_state.binding.readiness_id == readiness.readiness_id
        and journal_state.binding.readiness_fingerprint == readiness.output_fingerprint
    )
    if not journal_bound:
        reason_codes.add(CODE_JOURNAL_READINESS_MISMATCH)
        missing_inputs.append("authorization_journal")

    binding_stable = True
    if journal_state.binding is not None and activation_binding_verified:
        committed = journal_state.binding
        binding_stable = (
            committed.readiness_fingerprint == readiness.output_fingerprint
            and committed.arm_dry_run_transition_id == readiness.arm_dry_run_transition_id
            and committed.observed_activation_head == inspection.observed_head
            and committed.adoption_id == readiness.adoption_id
            and committed.source_gate_id == readiness.source_gate_id
            and committed.source_gate_fingerprint == readiness.source_gate_fingerprint
            and committed.policy_fingerprint == readiness.policy_fingerprint
        )
        if not binding_stable:
            reason_codes.add(CODE_JOURNAL_BINDING_DRIFT)
            missing_inputs.append("authorization_binding")

    lineage_verified = journal_bound and binding_stable and not journal_state.violations
    if lineage_verified:
        reason_codes.add(CODE_LINEAGE_VERIFIED)
    reason_codes.update(journal_state.violations)

    initiated_at = journal_state.initiated_at
    confirmed_at = journal_state.confirmed_at
    confirm_at_boundary = journal_state.earliest_confirm_at
    expires_at = journal_state.expires_at

    cooldown_satisfied = confirmed_at is None or (
        confirm_at_boundary is not None and confirmed_at >= confirm_at_boundary
    )
    if not cooldown_satisfied:
        reason_codes.add(CODE_COOLDOWN_NOT_ELAPSED)

    if confirmed_at is not None:
        authorization_within_ttl = journal_state.confirm_within_ttl
    elif initiated_at is not None and expires_at is not None:
        authorization_within_ttl = now <= expires_at
    else:
        authorization_within_ttl = True

    if initiated_at is None:
        same_principal_verified = True
    else:
        same_principal_verified = (
            journal_state.initiated_by_principal_id
            == effective_policy.designated_operator_principal_id
        ) and (
            confirmed_at is None
            or journal_state.confirmed_by_principal_id
            == journal_state.initiated_by_principal_id
        )
    if not same_principal_verified:
        reason_codes.add(CODE_PRINCIPAL_MISMATCH)
        missing_inputs.append("operator_principal_id")
    elif initiated_at is not None:
        reason_codes.add(CODE_SAME_PRINCIPAL_VERIFIED)

    blocked = not (
        readiness_verified
        and activation_binding_verified
        and source_gate_verified
        and lineage_verified
        and journal_bound
        and same_principal_verified
        and cooldown_satisfied
        and not policy_conflict
    )

    lifecycle = journal_state.lifecycle
    if blocked:
        status = ShadowActivationAuthorizationStatus.AUTHORIZATION_BLOCKED
        reason_codes.add(CODE_BLOCKED)
    elif lifecycle is ShadowActivationAuthorizationLifecycle.REJECTED:
        status = ShadowActivationAuthorizationStatus.AUTHORIZATION_REJECTED
        reason_codes.add(CODE_REJECTED)
    elif lifecycle is ShadowActivationAuthorizationLifecycle.WITHDRAWN:
        status = ShadowActivationAuthorizationStatus.AUTHORIZATION_WITHDRAWN
        reason_codes.add(CODE_WITHDRAWN)
    elif not authorization_within_ttl:
        status = ShadowActivationAuthorizationStatus.AUTHORIZATION_EXPIRED
        reason_codes.add(CODE_EXPIRED)
    elif (
        lifecycle is ShadowActivationAuthorizationLifecycle.AUTHORIZED
        and journal_state.completed_confirmation_count
        == effective_policy.required_confirmation_count
    ):
        status = ShadowActivationAuthorizationStatus.SHADOW_ACTIVATION_AUTHORIZED
        reason_codes.add(CODE_AUTHORIZED)
        reason_codes.add(CODE_FUTURE_P9S)
    elif lifecycle is ShadowActivationAuthorizationLifecycle.INITIATED:
        status = ShadowActivationAuthorizationStatus.AUTHORIZATION_AWAITING_CONFIRMATION
        reason_codes.add(CODE_AWAITING_CONFIRMATION)
    else:
        status = ShadowActivationAuthorizationStatus.AUTHORIZATION_PENDING
        reason_codes.add(CODE_AWAITING_INITIATE)

    authorized = (
        status is ShadowActivationAuthorizationStatus.SHADOW_ACTIVATION_AUTHORIZED
    )

    payload = {
        "status": status.value,
        "lifecycle": lifecycle.value,
        "evaluated_at": now,
        "governance_mode": (
            ShadowActivationAuthorizationGovernanceMode.SINGLE_OPERATOR_TWO_STEP.value
        ),
        "designated_operator_principal_id": (
            effective_policy.designated_operator_principal_id
        ),
        "readiness_id": readiness.readiness_id,
        "readiness_fingerprint": readiness.output_fingerprint,
        "readiness_status": stored_readiness.evidence_status.value,
        "arm_dry_run_apply_id": readiness.arm_dry_run_apply_id,
        "arm_dry_run_apply_fingerprint": readiness.arm_dry_run_apply_fingerprint,
        "new_rollout_start_authorization_id": (
            readiness.new_rollout_start_authorization_id
        ),
        "new_rollout_readiness_id": readiness.new_rollout_readiness_id,
        "confirm_transition_id": readiness.confirm_transition_id,
        "reset_transition_id": readiness.reset_transition_id,
        "arm_dry_run_transition_id": readiness.arm_dry_run_transition_id,
        "adoption_id": readiness.adoption_id,
        "source_gate_id": readiness.source_gate_id,
        "source_gate_fingerprint": readiness.source_gate_fingerprint,
        "policy_fingerprint": readiness.policy_fingerprint,
        "observed_activation_state": inspection.observed_state.value,
        "observed_output_mode": inspection.observed_output_mode.value,
        "observed_activation_head": inspection.observed_head,
        "proposed_action": PROPOSED_ACTION.value,
        "proposed_from_state": PROPOSED_FROM_STATE.value,
        "proposed_to_state": PROPOSED_TO_STATE.value,
        "proposed_output_mode": PROPOSED_OUTPUT_MODE.value,
        "required_operator_count": effective_policy.required_operator_count,
        "required_confirmation_count": effective_policy.required_confirmation_count,
        "completed_confirmation_count": journal_state.completed_confirmation_count,
        "initiated_by_principal_id": journal_state.initiated_by_principal_id,
        "confirmed_by_principal_id": journal_state.confirmed_by_principal_id,
        "initiated_at": initiated_at,
        "earliest_confirm_at": confirm_at_boundary,
        "confirmed_at": confirmed_at,
        "expires_at": expires_at,
        "rejected_by_principal_id": journal_state.rejected_by_principal_id,
        "withdrawn_by_principal_id": journal_state.withdrawn_by_principal_id,
        "cooldown_satisfied": cooldown_satisfied,
        "authorization_within_ttl": authorization_within_ttl,
        "same_principal_verified": same_principal_verified,
        "readiness_verified": readiness_verified,
        "activation_binding_verified": activation_binding_verified,
        "source_gate_verified": source_gate_verified,
        "lineage_verified": lineage_verified,
        "shadow_activation_authorized": authorized,
        "reason_codes": sorted(reason_codes),
        "missing_inputs": sorted(set(missing_inputs)),
        **_false_flag_payload(),
    }
    fingerprint = shadow_activation_authorization_fingerprint(payload)
    return ShadowActivationAuthorizationEvidence(
        authorization_id="SHAE-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def _fresh_binding(
    stored_readiness: StoredShadowActivationReadiness,
    live_activation_lineage: list[RankingRolloutActivationTransitionEvidence],
    *,
    current_source_gate: CandidateRankingRolloutGateEvidence | None,
) -> ShadowActivationAuthorizationBinding:
    """Fail closed unless P9Q is READY_CANDIDATE and live P8U/P8T still agree."""
    try:
        readiness = readiness_source_from_stored(stored_readiness)
    except Exception as exc:
        raise ShadowActivationAuthorizationBuildError("P9R_READINESS_NOT_READY") from exc

    inspection = _inspect_activation(readiness, live_activation_lineage)
    if not inspection.binding_verified:
        raise ShadowActivationAuthorizationBuildError("P9R_ACTIVATION_BINDING_DRIFT")

    gate_ok, _codes = _source_gate_verified(
        readiness, live_activation_lineage, current_source_gate=current_source_gate
    )
    if not gate_ok:
        raise ShadowActivationAuthorizationBuildError("P9R_SOURCE_GATE_DRIFT")

    if readiness.arm_dry_run_transition_id is None:
        raise ShadowActivationAuthorizationBuildError("P9R_ARM_DRY_RUN_CRAT_MISSING")

    return ShadowActivationAuthorizationBinding(
        readiness_id=readiness.readiness_id,
        readiness_fingerprint=readiness.output_fingerprint,
        arm_dry_run_apply_id=readiness.arm_dry_run_apply_id,
        arm_dry_run_apply_fingerprint=readiness.arm_dry_run_apply_fingerprint,
        new_rollout_start_authorization_id=(
            readiness.new_rollout_start_authorization_id
        ),
        new_rollout_readiness_id=readiness.new_rollout_readiness_id,
        confirm_transition_id=readiness.confirm_transition_id,
        reset_transition_id=readiness.reset_transition_id,
        arm_dry_run_transition_id=readiness.arm_dry_run_transition_id,
        adoption_id=readiness.adoption_id,
        source_gate_id=readiness.source_gate_id,
        source_gate_fingerprint=readiness.source_gate_fingerprint,
        policy_fingerprint=readiness.policy_fingerprint,
        observed_activation_state=inspection.observed_state,
        observed_output_mode=inspection.observed_output_mode,
        observed_activation_head=inspection.observed_head,
    )


def _inspect_activation(
    readiness: ShadowActivationReadinessEvidence,
    activation_lineage: list[RankingRolloutActivationTransitionEvidence],
) -> _ActivationInspection:
    """Replay the live P8U journal and require the linked ARM_DRY_RUN head."""
    codes: set[str] = set()
    missing: list[str] = []
    if not activation_lineage:
        return _ActivationInspection(
            binding_verified=False,
            observed_state=RankingRolloutActivationState.DISABLED,
            observed_output_mode=RankingRolloutOutputMode.NONE,
            observed_head=None,
            reason_codes=[CODE_LIVE_LINEAGE_EMPTY],
            missing_inputs=["activation_lineage"],
        )

    binding_ok = _chain_is_intact(activation_lineage)
    if not binding_ok:
        codes.add(CODE_LIVE_REPLAY_MISMATCH)
        missing.append("activation_lineage")

    head = activation_lineage[-1]
    observed_state = head.to_state
    observed_output_mode = head.output_mode
    observed_head = head.transition_id

    if head.action is RankingActivationAction.ACTIVATE_SHADOW:
        binding_ok = False
        codes.add(CODE_ACTIVATE_SHADOW_ALREADY_APPLIED)
    elif head.action is RankingActivationAction.DISARM:
        binding_ok = False
        codes.add(CODE_DISARM_HEAD)
    elif head.action is not REQUIRED_HEAD_ACTION:
        binding_ok = False
        codes.add(CODE_LIVE_HEAD_DRIFT)

    if head.transition_id != readiness.arm_dry_run_transition_id:
        binding_ok = False
        codes.add(CODE_ARM_CRAT_MISMATCH)
        missing.append("arm_dry_run_transition_id")
    if observed_state is not REQUIRED_ACTIVATION_STATE:
        binding_ok = False
        codes.add(CODE_LIVE_STATE_DRIFT)
    if observed_output_mode is not REQUIRED_OUTPUT_MODE:
        binding_ok = False
        codes.add(CODE_LIVE_OUTPUT_DRIFT)

    previous = activation_lineage[-2] if len(activation_lineage) >= 2 else None
    if (
        previous is None
        or previous.action is not REQUIRED_PREVIOUS_ACTION
        or previous.transition_id != readiness.reset_transition_id
        or head.previous_transition_id != readiness.reset_transition_id
    ):
        binding_ok = False
        codes.add(CODE_RESET_CRAT_MISMATCH)
        missing.append("reset_transition_id")
    elif previous.previous_transition_id != readiness.confirm_transition_id:
        binding_ok = False
        codes.add(CODE_CONFIRM_CRAT_MISMATCH)
        missing.append("confirm_transition_id")

    if head.adoption_id != readiness.adoption_id:
        binding_ok = False
        codes.add(CODE_ADOPTION_MISMATCH)
        missing.append("adoption_id")
    if head.policy_fingerprint != readiness.policy_fingerprint:
        binding_ok = False
        codes.add(CODE_POLICY_FINGERPRINT_MISMATCH)
        missing.append("policy_fingerprint")

    if binding_ok:
        codes.add(CODE_ACTIVATION_BINDING_VERIFIED)

    return _ActivationInspection(
        binding_verified=binding_ok,
        observed_state=observed_state,
        observed_output_mode=observed_output_mode,
        observed_head=observed_head,
        reason_codes=sorted(codes),
        missing_inputs=sorted(set(missing)),
    )


def _source_gate_verified(
    readiness: ShadowActivationReadinessEvidence,
    activation_lineage: list[RankingRolloutActivationTransitionEvidence],
    *,
    current_source_gate: CandidateRankingRolloutGateEvidence | None,
) -> tuple[bool, list[str]]:
    codes: set[str] = set()
    ok = True
    if readiness.source_gate_id is None or readiness.source_gate_fingerprint is None:
        return False, [CODE_P8T_GATE_INVALID]

    head = activation_lineage[-1] if activation_lineage else None
    if head is None or (
        head.source_gate_id != readiness.source_gate_id
        or head.source_gate_fingerprint != readiness.source_gate_fingerprint
    ):
        ok = False
        codes.add(CODE_SOURCE_GATE_MISMATCH)

    if current_source_gate is not None:
        try:
            assert_ranking_rollout_gate_ready(current_source_gate)
        except Exception:
            ok = False
            codes.add(CODE_P8T_GATE_INVALID)
        if not (
            current_source_gate.gate_id == readiness.source_gate_id
            and current_source_gate.output_fingerprint
            == readiness.source_gate_fingerprint
            and current_source_gate.adoption_id == readiness.adoption_id
        ):
            ok = False
            codes.add(CODE_P8T_EXTERNAL_MISMATCH)

    if ok:
        codes.add(CODE_SOURCE_GATE_VERIFIED)
    return ok, sorted(codes)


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


def _false_flag_payload() -> dict[str, object]:
    return {
        "network_calls": 0,
        "transition_applied": False,
        "arm_dry_run_applied": False,
        "activate_shadow_applied": False,
        "shadow_activated": False,
        "rollout_started": False,
        "dual_write_started": False,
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


def _require_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ShadowActivationAuthorizationBuildError("P9R_TIME_NOT_AWARE")


def _assert_no_forbidden_requests(requested_flags: dict[str, bool]) -> None:
    for name, requested in requested_flags.items():
        if requested:
            raise ShadowActivationAuthorizationBuildError(
                f"P9R_{name.upper()}_FORBIDDEN"
            )
