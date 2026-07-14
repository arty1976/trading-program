"""P9Q fail-closed contracts and evidence builder.

The builder consumes already-replayed P9O and P9P repository objects plus the
live P8U activation lineage. It validates that the current head is exactly the
linked ``ARM_DRY_RUN`` CRAT at ``DRY_RUN_ARMED`` / ``DRY_RUN`` and that the
stored P8T/adoption/policy binding still matches. The output is readiness
evidence only; no transition is applied here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from backend.portfolio.factor_candidate_arm_dry_run_transition_models import (
    ArmDryRunTransitionApplyStatus,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_models import (
    ArmDryRunTransitionPersistenceStatus,
    StoredArmDryRunTransitionApply,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessStatus,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationStatus,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_persistence_models import (
    StoredNewRolloutStartAuthorization,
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
from backend.portfolio.factor_candidate_ranking_rollout_contracts import (
    assert_ranking_rollout_gate_ready,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
    PROPOSED_ACTION,
    PROPOSED_OUTPUT_MODE,
    PROPOSED_TO_STATE,
    REQUIRED_ACTIVATION_STATE,
    REQUIRED_OUTPUT_MODE,
    SHADOW_ACTIVATION_LINEAGE_SEQUENCE,
    SHADOW_ACTIVATION_FALSE_FLAG_KEYS,
    SHADOW_ACTIVATION_READINESS_SCHEMA_VERSION,
    ShadowActivationReadinessEvidence,
    ShadowActivationReadinessLineageEntry,
    ShadowActivationReadinessLineageType,
    ShadowActivationReadinessObservation,
    ShadowActivationReadinessReview,
    ShadowActivationReadinessStatus,
    StoredShadowActivationReadiness,
    shadow_activation_readiness_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_review_rules import (
    ShadowActivationReadinessReviewPolicy,
    derive_shadow_activation_readiness_status,
)


class ShadowActivationReadinessContractError(RuntimeError):
    """Raised when a P9Q input or output violates readiness boundaries."""


CODE_READY = "P9Q_SHADOW_ACTIVATION_READY_CANDIDATE"
CODE_P9O_CLOSED = "P9Q_ARM_DRY_RUN_TRANSITION_CLOSED"
CODE_P9P_VALID_AT_APPLY = "P9Q_AUTHORIZATION_VALID_AT_APPLY"
CODE_LIVE_DRY_RUN_ARMED = "P9Q_LIVE_DRY_RUN_ARMED"
CODE_SOURCE_GATE_VERIFIED = "P9Q_SOURCE_GATE_VERIFIED"

CODE_P9O_BLOCKED = "P9Q_P9O_BLOCKED"
CODE_P9O_MISSING = "P9Q_P9O_MISSING"
CODE_P9O_NOT_APPLIED = "P9Q_P9O_NOT_APPLIED"
CODE_P9P_NOT_GRANTED = "P9Q_P9P_AUTHORIZATION_NOT_GRANTED"
CODE_P9P_INVALID_AT_APPLY = "P9Q_P9P_AUTHORIZATION_INVALID_AT_APPLY"
CODE_P9P_CONSUMPTION_MISMATCH = "P9Q_P9P_CONSUMPTION_MISMATCH"
CODE_AUTH_REVOKED_BEFORE_APPLY = "P9Q_AUTHORIZATION_REVOKED_BEFORE_APPLY"
CODE_LIVE_LINEAGE_EMPTY = "P9Q_LIVE_LINEAGE_EMPTY"
CODE_LIVE_REPLAY_MISMATCH = "P9Q_LIVE_REPLAY_MISMATCH"
CODE_LIVE_HEAD_DRIFT = "P9Q_LIVE_HEAD_DRIFT"
CODE_LIVE_STATE_DRIFT = "P9Q_LIVE_STATE_DRIFT"
CODE_ARM_CRAT_MISMATCH = "P9Q_ARM_DRY_RUN_CRAT_MISMATCH"
CODE_RESET_CRAT_MISMATCH = "P9Q_RESET_CRAT_MISMATCH"
CODE_CONFIRM_CRAT_MISMATCH = "P9Q_CONFIRM_CRAT_MISMATCH"
CODE_ADOPTION_MISMATCH = "P9Q_ADOPTION_MISMATCH"
CODE_SOURCE_GATE_MISMATCH = "P9Q_SOURCE_GATE_MISMATCH"
CODE_POLICY_MISMATCH = "P9Q_POLICY_MISMATCH"
CODE_P8T_GATE_INVALID = "P9Q_P8T_GATE_INVALID"
CODE_P8T_EXTERNAL_MISMATCH = "P9Q_P8T_EXTERNAL_MISMATCH"
CODE_HISTORICAL_READINESS_BLOCKED = "P9Q_HISTORICAL_READINESS_BLOCKED"

CODE_P9O_DISPUTED = "P9Q_P9O_DISPUTED"
CODE_P9P_REVOKED_AFTER_APPLY = "P9Q_AUTHORIZATION_REVOKED_AFTER_APPLY"
CODE_P9L_DISPUTED = "P9Q_P9L_DISPUTED"
CODE_OPERATOR_DISPUTE = "P9Q_OPERATOR_DISPUTE"


@dataclass(frozen=True)
class _LiveInspection:
    replay_ok: bool
    activation_binding_verified: bool
    observed_state: RankingRolloutActivationState
    observed_output_mode: RankingRolloutOutputMode
    observed_head: str | None
    policy_fingerprint: str | None
    arm_transition: RankingRolloutActivationTransitionEvidence | None
    reset_transition: RankingRolloutActivationTransitionEvidence | None
    confirm_transition: RankingRolloutActivationTransitionEvidence | None
    codes: list[str]


def assert_shadow_activation_readiness_persistable(
    evidence: ShadowActivationReadinessEvidence,
) -> None:
    try:
        validated = ShadowActivationReadinessEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise ShadowActivationReadinessContractError(
            "P9Q_READINESS_EVIDENCE_UNSAFE"
        ) from exc
    if shadow_activation_readiness_fingerprint(validated) != validated.output_fingerprint:
        raise ShadowActivationReadinessContractError(
            "P9Q_READINESS_FINGERPRINT_MISMATCH"
        )
    if evidence.network_calls != 0:
        raise ShadowActivationReadinessContractError("P9Q_NETWORK_CALLS_NONZERO")
    for key in SHADOW_ACTIVATION_FALSE_FLAG_KEYS:
        if getattr(evidence, key) is not False:
            raise ShadowActivationReadinessContractError(
                "P9Q_NO_EXECUTION_VIOLATION"
            )


def build_shadow_activation_readiness_observation(
    stored_arm: StoredArmDryRunTransitionApply | None,
    stored_authorization: StoredNewRolloutStartAuthorization | None,
    live_activation_lineage: list[RankingRolloutActivationTransitionEvidence],
    *,
    current_source_gate: CandidateRankingRolloutGateEvidence | None = None,
) -> tuple[ShadowActivationReadinessObservation, list[str], _LiveInspection]:
    codes: list[str] = []
    if stored_arm is None:
        codes.append(CODE_P9O_MISSING)
        inspection = _inspect_live_activation(None, [], live_activation_lineage)
        return (
            ShadowActivationReadinessObservation(
                structural_ok=False,
                arm_dry_run_close_status=None,
                p9p_authorization_status=None,
                p9l_current_status=None,
                arm_dry_run_transition_closed=False,
                arm_dry_run_replay_verified=False,
                authorization_audit_verified=False,
                authorization_valid_at_apply=False,
                authorization_currently_expired=False,
                authorization_expired_after_apply=False,
                authorization_revoked_before_apply=False,
                authorization_revoked_after_apply=False,
                historical_readiness_verified=False,
                activation_binding_verified=False,
                source_gate_verified=False,
                lineage_verified=False,
                p9o_p9p_consumption_match=False,
                observed_activation_state=inspection.observed_state,
                observed_output_mode=inspection.observed_output_mode,
                observed_activation_head=inspection.observed_head,
            ),
            codes + inspection.codes,
            inspection,
        )

    arm = stored_arm.evidence
    inspection = _inspect_live_activation(arm.applied_transition_id, stored_arm.transition_lineage, live_activation_lineage)
    arm_closed = (
        stored_arm.evidence_status
        is ArmDryRunTransitionPersistenceStatus.ARM_DRY_RUN_TRANSITION_CLOSED
    )
    arm_replay_verified = _p9o_apply_facts_ok(stored_arm)
    if not arm_closed:
        if (
            stored_arm.evidence_status
            is ArmDryRunTransitionPersistenceStatus.ARM_DRY_RUN_CLOSE_DISPUTED
        ):
            codes.append(CODE_P9O_DISPUTED)
        else:
            codes.append(CODE_P9O_BLOCKED)
    if not arm_replay_verified:
        codes.append(CODE_P9O_NOT_APPLIED)

    p9p_verified = False
    p9p_valid_at_apply = False
    p9p_consumption_match = False
    p9p_status = None
    currently_expired = False
    expired_after_apply = False
    revoked_before = False
    revoked_after = False
    p9l_status = stored_arm.readiness_current_status
    if stored_authorization is None:
        codes.append(CODE_P9P_NOT_GRANTED)
    else:
        p9p_status = stored_authorization.evidence_status
        consumption = stored_authorization.consumption
        p9p_verified = (
            stored_authorization.evidence.status
            is NewRolloutStartAuthorizationStatus.NEW_ROLLOUT_START_AUTHORIZED
        )
        p9p_valid_at_apply = bool(consumption.authorization_valid_at_apply)
        currently_expired = (
            stored_authorization.evidence_status.value == "AUTHORIZATION_EXPIRED"
        )
        expired_after_apply = bool(consumption.authorization_expired_after_apply)
        revoked_before = bool(consumption.authorization_revoked_before_apply)
        revoked_after = bool(consumption.authorization_revoked_after_apply)
        p9p_consumption_match = _consumption_matches(stored_arm, stored_authorization)
        if stored_authorization.readiness_current_status:
            try:
                p9l_status = NewRolloutReadinessStatus(
                    stored_authorization.readiness_current_status
                )
            except Exception:
                p9l_status = stored_arm.readiness_current_status
        if not p9p_verified:
            codes.append(CODE_P9P_NOT_GRANTED)
        if not p9p_valid_at_apply:
            codes.append(CODE_P9P_INVALID_AT_APPLY)
        if not p9p_consumption_match:
            codes.append(CODE_P9P_CONSUMPTION_MISMATCH)
        if revoked_before:
            codes.append(CODE_AUTH_REVOKED_BEFORE_APPLY)
        if revoked_after:
            codes.append(CODE_P9P_REVOKED_AFTER_APPLY)

    historical_readiness_verified = p9l_status in (
        NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE,
        NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_DISPUTED,
    )
    if p9l_status is NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_BLOCKED:
        codes.append(CODE_HISTORICAL_READINESS_BLOCKED)
    if p9l_status is NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_DISPUTED:
        codes.append(CODE_P9L_DISPUTED)

    source_gate_verified, gate_codes = _source_gate_verified(
        stored_arm, current_source_gate=current_source_gate
    )
    codes.extend(gate_codes)

    structural_ok = all(
        (
            arm_replay_verified,
            inspection.replay_ok,
            p9p_verified,
            p9p_consumption_match,
        )
    )
    observation = ShadowActivationReadinessObservation(
        structural_ok=structural_ok,
        arm_dry_run_close_status=stored_arm.evidence_status,
        p9p_authorization_status=p9p_status,
        p9l_current_status=p9l_status,
        arm_dry_run_transition_closed=arm_closed,
        arm_dry_run_replay_verified=arm_replay_verified and inspection.replay_ok,
        authorization_audit_verified=p9p_verified,
        authorization_valid_at_apply=p9p_valid_at_apply,
        authorization_currently_expired=currently_expired,
        authorization_expired_after_apply=expired_after_apply,
        authorization_revoked_before_apply=revoked_before,
        authorization_revoked_after_apply=revoked_after,
        historical_readiness_verified=historical_readiness_verified,
        activation_binding_verified=inspection.activation_binding_verified,
        source_gate_verified=source_gate_verified,
        lineage_verified=structural_ok and inspection.activation_binding_verified,
        p9o_p9p_consumption_match=p9p_consumption_match,
        observed_activation_state=inspection.observed_state,
        observed_output_mode=inspection.observed_output_mode,
        observed_activation_head=inspection.observed_head,
    )
    return observation, sorted(set(codes)), inspection


def build_shadow_activation_readiness_evidence(
    stored_arm: StoredArmDryRunTransitionApply,
    stored_authorization: StoredNewRolloutStartAuthorization,
    live_activation_lineage: list[RankingRolloutActivationTransitionEvidence],
    *,
    evaluated_at: datetime,
    generated_at: datetime,
    current_source_gate: CandidateRankingRolloutGateEvidence | None = None,
    reviews: list[ShadowActivationReadinessReview] | None = None,
    policy: ShadowActivationReadinessReviewPolicy | None = None,
) -> tuple[ShadowActivationReadinessEvidence, list[ShadowActivationReadinessLineageEntry]]:
    _aware(evaluated_at, "P9Q_EVALUATED_AT_NOT_AWARE")
    _aware(generated_at, "P9Q_GENERATED_AT_NOT_AWARE")
    observation, drift_codes, inspection = build_shadow_activation_readiness_observation(
        stored_arm,
        stored_authorization,
        live_activation_lineage,
        current_source_gate=current_source_gate,
    )
    status = derive_shadow_activation_readiness_status(
        observation, reviews or [], policy=policy
    )
    reason_codes = _status_reason_codes(observation, status, drift_codes)
    arm = stored_arm.evidence
    payload = {
        "readiness_status": status.value,
        "evaluated_at": evaluated_at,
        "arm_dry_run_apply_id": arm.apply_id,
        "arm_dry_run_apply_fingerprint": arm.output_fingerprint,
        "arm_dry_run_close_status": stored_arm.evidence_status.value,
        "new_rollout_start_authorization_id": arm.authorization_id,
        "authorization_fingerprint": arm.authorization_fingerprint,
        "new_rollout_readiness_id": arm.readiness_id,
        "new_rollout_readiness_fingerprint": arm.readiness_fingerprint,
        "reset_apply_id": arm.reset_apply_id,
        "reset_authorization_id": arm.reset_authorization_id,
        "rollback_close_id": arm.rollback_close_id,
        "confirm_authorization_id": arm.confirm_authorization_id,
        "confirm_candidate_id": arm.confirm_candidate_id,
        "rollback_apply_id": arm.rollback_apply_id,
        "request_authorization_id": arm.request_authorization_id,
        "monitoring_candidate_id": arm.monitoring_candidate_id,
        "summary_id": arm.summary_id,
        "confirm_transition_id": arm.source_confirm_transition_id,
        "reset_transition_id": arm.source_reset_transition_id,
        "arm_dry_run_transition_id": arm.applied_transition_id,
        "adoption_id": arm.adoption_id,
        "source_gate_id": arm.source_gate_id,
        "source_gate_fingerprint": arm.source_gate_fingerprint,
        "policy_fingerprint": inspection.policy_fingerprint,
        "observed_activation_state": observation.observed_activation_state.value,
        "observed_output_mode": observation.observed_output_mode.value,
        "observed_activation_head": observation.observed_activation_head,
        "proposed_action": PROPOSED_ACTION.value,
        "proposed_from_state": REQUIRED_ACTIVATION_STATE.value,
        "proposed_to_state": PROPOSED_TO_STATE.value,
        "proposed_output_mode": PROPOSED_OUTPUT_MODE.value,
        "dual_operator_required": True,
        "required_transition_operators": 2,
        "arm_dry_run_transition_closed": observation.arm_dry_run_transition_closed,
        "arm_dry_run_replay_verified": observation.arm_dry_run_replay_verified,
        "authorization_audit_verified": observation.authorization_audit_verified,
        "authorization_valid_at_apply": observation.authorization_valid_at_apply,
        "authorization_currently_expired": observation.authorization_currently_expired,
        "authorization_expired_after_apply": observation.authorization_expired_after_apply,
        "authorization_revoked_before_apply": (
            observation.authorization_revoked_before_apply
        ),
        "authorization_revoked_after_apply": (
            observation.authorization_revoked_after_apply
        ),
        "historical_readiness_verified": observation.historical_readiness_verified,
        "activation_binding_verified": observation.activation_binding_verified,
        "source_gate_verified": observation.source_gate_verified,
        "lineage_verified": observation.lineage_verified,
        "shadow_activation_ready_candidate": (
            status
            is ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READY_CANDIDATE
        ),
        "reason_codes": reason_codes,
        "missing_inputs": [],
        "generated_at": generated_at,
    }
    fingerprint_payload = dict(payload)
    fingerprint_payload["schema_version"] = SHADOW_ACTIVATION_READINESS_SCHEMA_VERSION
    fingerprint_payload["network_calls"] = 0
    for key in SHADOW_ACTIVATION_FALSE_FLAG_KEYS:
        fingerprint_payload[key] = False
    fingerprint = shadow_activation_readiness_fingerprint(fingerprint_payload)
    evidence = ShadowActivationReadinessEvidence(
        readiness_id="SARE-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        **payload,
    )
    assert_shadow_activation_readiness_persistable(evidence)
    lineage = build_shadow_activation_readiness_lineage(
        evidence,
        stored_arm=stored_arm,
        stored_authorization=stored_authorization,
        inspection=inspection,
    )
    return evidence, lineage


def build_shadow_activation_readiness_lineage(
    evidence: ShadowActivationReadinessEvidence,
    *,
    stored_arm: StoredArmDryRunTransitionApply,
    stored_authorization: StoredNewRolloutStartAuthorization,
    inspection: _LiveInspection | None = None,
) -> list[ShadowActivationReadinessLineageEntry]:
    fingerprint_by_type: dict[ShadowActivationReadinessLineageType, str | None] = {
        ShadowActivationReadinessLineageType.P9O_ARM_DRY_RUN_CLOSE: (
            evidence.arm_dry_run_apply_fingerprint
        ),
        ShadowActivationReadinessLineageType.P9N_ARM_DRY_RUN_APPLY: (
            evidence.arm_dry_run_apply_fingerprint
        ),
        ShadowActivationReadinessLineageType.P9P_START_AUTHORIZATION_AUDIT: (
            stored_authorization.evidence.output_fingerprint
        ),
        ShadowActivationReadinessLineageType.P9M_START_AUTHORIZATION: (
            evidence.authorization_fingerprint
        ),
        ShadowActivationReadinessLineageType.P9L_NEW_ROLLOUT_READINESS: (
            evidence.new_rollout_readiness_fingerprint
        ),
        ShadowActivationReadinessLineageType.P8T_PROMOTION_GATE: (
            evidence.source_gate_fingerprint
        ),
    }
    previous_by_type: dict[ShadowActivationReadinessLineageType, str | None] = {}
    if inspection is not None:
        if inspection.confirm_transition is not None:
            fingerprint_by_type[
                ShadowActivationReadinessLineageType.P8U_CONFIRM_TRANSITION
            ] = inspection.confirm_transition.output_fingerprint
            previous_by_type[
                ShadowActivationReadinessLineageType.P8U_CONFIRM_TRANSITION
            ] = inspection.confirm_transition.previous_transition_id
        if inspection.reset_transition is not None:
            fingerprint_by_type[
                ShadowActivationReadinessLineageType.P8U_RESET_TRANSITION
            ] = inspection.reset_transition.output_fingerprint
            previous_by_type[
                ShadowActivationReadinessLineageType.P8U_RESET_TRANSITION
            ] = inspection.reset_transition.previous_transition_id
        if inspection.arm_transition is not None:
            fingerprint_by_type[
                ShadowActivationReadinessLineageType.P8U_ARM_DRY_RUN_TRANSITION
            ] = inspection.arm_transition.output_fingerprint
            previous_by_type[
                ShadowActivationReadinessLineageType.P8U_ARM_DRY_RUN_TRANSITION
            ] = inspection.arm_transition.previous_transition_id
    id_by_type = {
        ShadowActivationReadinessLineageType.P9O_ARM_DRY_RUN_CLOSE: (
            evidence.arm_dry_run_apply_id
        ),
        ShadowActivationReadinessLineageType.P9N_ARM_DRY_RUN_APPLY: (
            evidence.arm_dry_run_apply_id
        ),
        ShadowActivationReadinessLineageType.P9P_START_AUTHORIZATION_AUDIT: (
            evidence.new_rollout_start_authorization_id
        ),
        ShadowActivationReadinessLineageType.P9M_START_AUTHORIZATION: (
            evidence.new_rollout_start_authorization_id
        ),
        ShadowActivationReadinessLineageType.P9L_NEW_ROLLOUT_READINESS: (
            evidence.new_rollout_readiness_id
        ),
        ShadowActivationReadinessLineageType.P9J_RESET_CLOSE: evidence.reset_apply_id,
        ShadowActivationReadinessLineageType.P9I_RESET_APPLY: evidence.reset_apply_id,
        ShadowActivationReadinessLineageType.P9K_RESET_AUTHORIZATION: (
            evidence.reset_authorization_id
        ),
        ShadowActivationReadinessLineageType.P9E_ROLLBACK_CLOSE: (
            evidence.rollback_close_id
        ),
        ShadowActivationReadinessLineageType.P9C_CONFIRM_AUTHORIZATION: (
            evidence.confirm_authorization_id
        ),
        ShadowActivationReadinessLineageType.P9B_CONFIRM_CANDIDATE: (
            evidence.confirm_candidate_id
        ),
        ShadowActivationReadinessLineageType.P9A_ROLLBACK_APPLY: (
            evidence.rollback_apply_id
        ),
        ShadowActivationReadinessLineageType.P8Z_REQUEST_AUTHORIZATION: (
            evidence.request_authorization_id
        ),
        ShadowActivationReadinessLineageType.P8Y_MONITORING_CANDIDATE: (
            evidence.monitoring_candidate_id
        ),
        ShadowActivationReadinessLineageType.P8X_MONITORING_SUMMARY: (
            evidence.summary_id
        ),
        ShadowActivationReadinessLineageType.P8U_CONFIRM_TRANSITION: (
            evidence.confirm_transition_id
        ),
        ShadowActivationReadinessLineageType.P8U_RESET_TRANSITION: (
            evidence.reset_transition_id
        ),
        ShadowActivationReadinessLineageType.P8U_ARM_DRY_RUN_TRANSITION: (
            evidence.arm_dry_run_transition_id
        ),
        ShadowActivationReadinessLineageType.P8T_PROMOTION_GATE: evidence.source_gate_id,
        ShadowActivationReadinessLineageType.P8S_ADOPTION: evidence.adoption_id,
        ShadowActivationReadinessLineageType.P8R_SOURCE_GATE: evidence.source_gate_id,
    }
    entries: list[ShadowActivationReadinessLineageEntry] = []
    for lineage_type in SHADOW_ACTIVATION_LINEAGE_SEQUENCE:
        lineage_id = id_by_type[lineage_type]
        if lineage_id is None:
            continue
        entries.append(
            ShadowActivationReadinessLineageEntry(
                sequence_index=len(entries),
                lineage_type=lineage_type,
                lineage_id=lineage_id,
                fingerprint=fingerprint_by_type.get(lineage_type),
                previous_lineage_id=previous_by_type.get(lineage_type),
            )
        )
    return entries


def assert_shadow_activation_ready_candidate(
    stored: StoredShadowActivationReadiness,
) -> None:
    assert_shadow_activation_readiness_persistable(stored.evidence)
    if (
        stored.evidence_status
        is not ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READY_CANDIDATE
    ):
        raise ShadowActivationReadinessContractError("P9Q_NOT_READY_CANDIDATE")
    if not stored.evidence.shadow_activation_ready_candidate:
        raise ShadowActivationReadinessContractError("P9Q_NOT_READY_CANDIDATE")


def _inspect_live_activation(
    expected_arm_transition_id: str | None,
    stored_transition_lineage: list[RankingRolloutActivationTransitionEvidence],
    live_activation_lineage: list[RankingRolloutActivationTransitionEvidence],
) -> _LiveInspection:
    codes: list[str] = []
    if not live_activation_lineage:
        return _LiveInspection(
            replay_ok=False,
            activation_binding_verified=False,
            observed_state=RankingRolloutActivationState.DISABLED,
            observed_output_mode=RankingRolloutOutputMode.NONE,
            observed_head=None,
            policy_fingerprint=None,
            arm_transition=None,
            reset_transition=None,
            confirm_transition=None,
            codes=[CODE_LIVE_LINEAGE_EMPTY],
        )
    replay_ok = _chain_is_intact(live_activation_lineage)
    if not replay_ok:
        codes.append(CODE_LIVE_REPLAY_MISMATCH)
    head = live_activation_lineage[-1]
    observed_state = head.to_state
    observed_output = head.output_mode
    arm = (
        next(
            (item for item in live_activation_lineage if item.transition_id == expected_arm_transition_id),
            None,
        )
        if expected_arm_transition_id is not None
        else None
    )
    stored_arm = (
        next(
            (item for item in stored_transition_lineage if item.transition_id == expected_arm_transition_id),
            None,
        )
        if expected_arm_transition_id is not None
        else None
    )
    reset_id = stored_arm.previous_transition_id if stored_arm is not None else None
    reset = (
        next((item for item in live_activation_lineage if item.transition_id == reset_id), None)
        if reset_id is not None
        else None
    )
    confirm_id = reset.previous_transition_id if reset is not None else None
    confirm = (
        next((item for item in live_activation_lineage if item.transition_id == confirm_id), None)
        if confirm_id is not None
        else None
    )
    binding = replay_ok
    if head.transition_id != expected_arm_transition_id:
        binding = False
        codes.append(CODE_LIVE_HEAD_DRIFT)
    if observed_state is not RankingRolloutActivationState.DRY_RUN_ARMED:
        binding = False
        codes.append(CODE_LIVE_STATE_DRIFT)
    if observed_output is not RankingRolloutOutputMode.DRY_RUN:
        binding = False
        codes.append(CODE_LIVE_STATE_DRIFT)
    if arm is None or arm is not head:
        binding = False
        codes.append(CODE_ARM_CRAT_MISMATCH)
    elif (
        arm.action is not RankingActivationAction.ARM_DRY_RUN
        or arm.from_state is not RankingRolloutActivationState.DISABLED
        or arm.to_state is not RankingRolloutActivationState.DRY_RUN_ARMED
        or arm.output_mode is not RankingRolloutOutputMode.DRY_RUN
    ):
        binding = False
        codes.append(CODE_ARM_CRAT_MISMATCH)
    if reset is None:
        binding = False
        codes.append(CODE_RESET_CRAT_MISMATCH)
    elif (
        reset.action is not RankingActivationAction.RESET
        or reset.to_state is not RankingRolloutActivationState.DISABLED
        or reset.output_mode is not RankingRolloutOutputMode.NONE
    ):
        binding = False
        codes.append(CODE_RESET_CRAT_MISMATCH)
    if confirm is None:
        binding = False
        codes.append(CODE_CONFIRM_CRAT_MISMATCH)
    elif confirm.action is not RankingActivationAction.CONFIRM_ROLLBACK:
        binding = False
        codes.append(CODE_CONFIRM_CRAT_MISMATCH)
    if stored_arm is not None and arm is not None:
        if arm.adoption_id != stored_arm.adoption_id:
            binding = False
            codes.append(CODE_ADOPTION_MISMATCH)
        if arm.source_gate_id != stored_arm.source_gate_id:
            binding = False
            codes.append(CODE_SOURCE_GATE_MISMATCH)
        if arm.source_gate_fingerprint != stored_arm.source_gate_fingerprint:
            binding = False
            codes.append(CODE_SOURCE_GATE_MISMATCH)
        if arm.policy_fingerprint != stored_arm.policy_fingerprint:
            binding = False
            codes.append(CODE_POLICY_MISMATCH)
    return _LiveInspection(
        replay_ok=replay_ok,
        activation_binding_verified=binding,
        observed_state=observed_state,
        observed_output_mode=observed_output,
        observed_head=head.transition_id,
        policy_fingerprint=head.policy_fingerprint,
        arm_transition=arm,
        reset_transition=reset,
        confirm_transition=confirm,
        codes=sorted(set(codes)),
    )


def _source_gate_verified(
    stored_arm: StoredArmDryRunTransitionApply,
    *,
    current_source_gate: CandidateRankingRolloutGateEvidence | None,
) -> tuple[bool, list[str]]:
    source_gate = stored_arm.source_gate
    if source_gate is None:
        return False, [CODE_P8T_GATE_INVALID]
    codes: list[str] = []
    ok = True
    try:
        assert_ranking_rollout_gate_ready(source_gate)
    except Exception:
        ok = False
        codes.append(CODE_P8T_GATE_INVALID)
    arm = stored_arm.evidence
    if not (
        source_gate.gate_id == arm.source_gate_id
        and source_gate.output_fingerprint == arm.source_gate_fingerprint
        and source_gate.adoption_id == arm.adoption_id
    ):
        ok = False
        codes.append(CODE_SOURCE_GATE_MISMATCH)
    if current_source_gate is not None:
        if current_source_gate.model_dump(mode="json") != source_gate.model_dump(
            mode="json"
        ):
            ok = False
            codes.append(CODE_P8T_EXTERNAL_MISMATCH)
    return ok, sorted(set(codes))


def _p9o_apply_facts_ok(stored_arm: StoredArmDryRunTransitionApply) -> bool:
    evidence = stored_arm.evidence
    return all(
        (
            evidence.status is ArmDryRunTransitionApplyStatus.ARM_DRY_RUN_APPLIED,
            evidence.transition_applied,
            evidence.arm_dry_run_applied,
            evidence.dry_run_armed,
            evidence.applied_transition_id is not None,
            evidence.resulting_activation_state
            is RankingRolloutActivationState.DRY_RUN_ARMED,
            evidence.resulting_output_mode is RankingRolloutOutputMode.DRY_RUN,
            bool(stored_arm.transition_lineage),
        )
    )


def _consumption_matches(
    stored_arm: StoredArmDryRunTransitionApply,
    stored_authorization: StoredNewRolloutStartAuthorization,
) -> bool:
    consumption = stored_authorization.consumption
    arm = stored_arm.evidence
    return all(
        (
            consumption.consumed_by_arm_dry_run_apply,
            consumption.authorization_valid_at_apply,
            consumption.consumed_apply_id == arm.apply_id,
            consumption.consumed_transition_id == arm.applied_transition_id,
            arm.authorization_id == stored_authorization.evidence.authorization_id,
            arm.authorization_fingerprint
            == stored_authorization.evidence.output_fingerprint,
            arm.readiness_id == stored_authorization.evidence.readiness_id,
            arm.readiness_fingerprint
            == stored_authorization.evidence.readiness_fingerprint,
        )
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


def _status_reason_codes(
    observation: ShadowActivationReadinessObservation,
    status: ShadowActivationReadinessStatus,
    drift_codes: list[str],
) -> list[str]:
    codes = list(drift_codes)
    if status is ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READY_CANDIDATE:
        codes.extend(
            [
                CODE_P9O_CLOSED,
                CODE_P9P_VALID_AT_APPLY,
                CODE_LIVE_DRY_RUN_ARMED,
                CODE_SOURCE_GATE_VERIFIED,
                CODE_READY,
            ]
        )
    elif status is ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READINESS_DISPUTED:
        if (
            observation.arm_dry_run_close_status
            is ArmDryRunTransitionPersistenceStatus.ARM_DRY_RUN_CLOSE_DISPUTED
        ):
            codes.append(CODE_P9O_DISPUTED)
        if observation.authorization_revoked_after_apply:
            codes.append(CODE_P9P_REVOKED_AFTER_APPLY)
        if (
            observation.p9l_current_status
            is NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_DISPUTED
        ):
            codes.append(CODE_P9L_DISPUTED)
        if not codes:
            codes.append(CODE_OPERATOR_DISPUTE)
    else:
        if not observation.authorization_valid_at_apply:
            codes.append(CODE_P9P_INVALID_AT_APPLY)
        if observation.authorization_revoked_before_apply:
            codes.append(CODE_AUTH_REVOKED_BEFORE_APPLY)
        if not observation.p9o_p9p_consumption_match:
            codes.append(CODE_P9P_CONSUMPTION_MISMATCH)
        if not codes:
            codes.append("P9Q_SHADOW_ACTIVATION_READINESS_BLOCKED")
    return sorted(set(codes))


def _aware(value: datetime, code: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ShadowActivationReadinessContractError(code)
