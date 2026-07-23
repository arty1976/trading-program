"""P9V deterministic single-operator dual-write capture authorization gate.

P9V records permission for a future P9W capture attempt only. It consumes a freshly
re-read P9U readiness row, validates that the live P8U head and P8V/P8W prerequisite
bindings still agree with that row, and derives append-only authorization evidence.
It never calls P8V/P8W, never consumes shadow output, never writes capture artifacts,
never replaces ranking, and never opens order paths.
"""

from __future__ import annotations

from datetime import datetime

from backend.portfolio.factor_candidate_dual_write_capture_authorization_contracts import (
    readiness_source_from_stored,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_manifest import (
    DualWriteCaptureAuthorizationJournalState,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_models import (
    REQUIRED_ACTIVATION_STATE,
    REQUIRED_OUTPUT_MODE,
    TERMINAL_LIFECYCLES,
    DualWriteCaptureAuthorizationAction,
    DualWriteCaptureAuthorizationActionType,
    DualWriteCaptureAuthorizationBinding,
    DualWriteCaptureAuthorizationEvidence,
    DualWriteCaptureAuthorizationGovernanceMode,
    DualWriteCaptureAuthorizationLifecycle,
    DualWriteCaptureAuthorizationOperatorAction,
    DualWriteCaptureAuthorizationPolicy,
    DualWriteCaptureAuthorizationStatus,
    dual_write_capture_authorization_action_fingerprint,
    dual_write_capture_authorization_fingerprint,
    dual_write_capture_authorization_operator_fingerprint,
    false_flag_payload,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_contracts import (
    validate_capture_prerequisites,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    DualWriteCapturePrerequisites,
    ShadowDualWriteCaptureReadinessStatus,
    StoredShadowDualWriteCaptureReadiness,
)


class DualWriteCaptureAuthorizationBuildError(RuntimeError):
    """Raised when a P9V authorization action cannot be built safely."""


CODE_EVALUATED = "P9V_AUTHORIZATION_EVALUATED"
CODE_ACTION_RECORDED = "P9V_AUTHORIZATION_ACTION_RECORDED"
CODE_AUTHORIZED = "P9V_DUAL_WRITE_CAPTURE_AUTHORIZED"
CODE_FUTURE_P9W = "P9V_FUTURE_P9W_MAY_ATTEMPT_CAPTURE"
CODE_AWAITING_CONFIRMATION = "P9V_AWAITING_CONFIRMATION"
CODE_AWAITING_INITIATE = "P9V_AWAITING_INITIATE"
CODE_BLOCKED = "P9V_AUTHORIZATION_BLOCKED"
CODE_REJECTED = "P9V_OPERATOR_REJECTED"
CODE_WITHDRAWN = "P9V_OPERATOR_WITHDRAWN"
CODE_EXPIRED = "P9V_AUTHORIZATION_WINDOW_EXPIRED"
CODE_READINESS_VERIFIED = "P9V_READINESS_VERIFIED"
CODE_READINESS_NOT_READY = "P9V_READINESS_NOT_READY"
CODE_LIVE_VERIFIED = "P9V_LIVE_P8U_HEAD_VERIFIED"
CODE_LIVE_DRIFT = "P9V_LIVE_P8U_HEAD_DRIFT"
CODE_CAPTURE_PREREQ_VERIFIED = "P9V_P8V_P8W_PREREQUISITES_VERIFIED"
CODE_CAPTURE_PREREQ_DRIFT = "P9V_P8V_P8W_PREREQUISITE_DRIFT"
CODE_SOURCE_GATE_VERIFIED = "P9V_SOURCE_GATE_VERIFIED"
CODE_SOURCE_GATE_DRIFT = "P9V_SOURCE_GATE_DRIFT"
CODE_JOURNAL_READINESS_MISMATCH = "P9V_JOURNAL_READINESS_MISMATCH"
CODE_JOURNAL_BINDING_DRIFT = "P9V_JOURNAL_BINDING_DRIFT"
CODE_LINEAGE_VERIFIED = "P9V_LINEAGE_VERIFIED"
CODE_POLICY_CONFLICT = "P9V_POLICY_CONFLICT"
CODE_COOLDOWN_NOT_ELAPSED = "P9V_COOLDOWN_NOT_ELAPSED"
CODE_SAME_PRINCIPAL_VERIFIED = "P9V_SAME_PRINCIPAL_VERIFIED"
CODE_PRINCIPAL_MISMATCH = "P9V_PRINCIPAL_MISMATCH"
CODE_SINGLE_OPERATOR_TWO_STEP = "P9V_SINGLE_OPERATOR_TWO_STEP"


def make_dual_write_capture_authorization_operator_action(
    action: DualWriteCaptureAuthorizationActionType,
    *,
    operator_principal_id: str,
    operator_display_name: str | None,
    reason: str,
    recorded_at: datetime,
) -> DualWriteCaptureAuthorizationOperatorAction:
    display = (operator_display_name or "").strip() or None
    base = {
        "action": action,
        "operator_principal_id": operator_principal_id.strip(),
        "operator_display_name": display,
        "reason": reason.strip(),
        "recorded_at": recorded_at,
    }
    return DualWriteCaptureAuthorizationOperatorAction(
        **base,
        action_fingerprint=dual_write_capture_authorization_operator_fingerprint(base),
    )


def make_dual_write_capture_authorization_action(
    stored_readiness: StoredShadowDualWriteCaptureReadiness,
    action: DualWriteCaptureAuthorizationActionType,
    *,
    now: datetime,
    operator_principal_id: str,
    reason: str,
    policy: DualWriteCaptureAuthorizationPolicy,
    journal_state: DualWriteCaptureAuthorizationJournalState,
    prerequisites: DualWriteCapturePrerequisites | None,
    operator_display_name: str | None = None,
    **forbidden_requests: bool,
) -> DualWriteCaptureAuthorizationAction:
    """Build exactly one journal row. INITIATE and CONFIRM are separate calls."""
    _require_aware(now)
    _assert_no_forbidden_requests(forbidden_requests)

    principal = (operator_principal_id or "").strip()
    if not principal:
        raise DualWriteCaptureAuthorizationBuildError("P9V_OPERATOR_PRINCIPAL_REQUIRED")
    if principal != policy.designated_operator_principal_id:
        raise DualWriteCaptureAuthorizationBuildError("P9V_PRINCIPAL_MISMATCH")

    if (
        journal_state.governance_policy is not None
        and journal_state.governance_policy != policy
    ):
        raise DualWriteCaptureAuthorizationBuildError("P9V_POLICY_DRIFT")
    if journal_state.violations:
        raise DualWriteCaptureAuthorizationBuildError(journal_state.violations[0])
    if journal_state.lifecycle in TERMINAL_LIFECYCLES:
        raise DualWriteCaptureAuthorizationBuildError("P9V_AUTHORIZATION_CLOSED")

    if action in (
        DualWriteCaptureAuthorizationActionType.INITIATE,
        DualWriteCaptureAuthorizationActionType.CONFIRM,
    ):
        binding = _fresh_binding(stored_readiness, prerequisites)
    else:
        if journal_state.binding is None:
            raise DualWriteCaptureAuthorizationBuildError("P9V_INITIATE_REQUIRED")
        binding = journal_state.binding

    if action is DualWriteCaptureAuthorizationActionType.INITIATE:
        if journal_state.initiated_at is not None:
            raise DualWriteCaptureAuthorizationBuildError("P9V_DUPLICATE_INITIATE")
    elif action is DualWriteCaptureAuthorizationActionType.CONFIRM:
        if journal_state.initiated_at is None:
            raise DualWriteCaptureAuthorizationBuildError("P9V_CONFIRM_WITHOUT_INITIATE")
        if journal_state.confirmed_at is not None:
            raise DualWriteCaptureAuthorizationBuildError("P9V_ALREADY_AUTHORIZED")
        if journal_state.binding != binding:
            raise DualWriteCaptureAuthorizationBuildError("P9V_SOURCE_DRIFT")
        if principal != journal_state.initiated_by_principal_id:
            raise DualWriteCaptureAuthorizationBuildError("P9V_PRINCIPAL_MISMATCH")
        if now <= journal_state.initiated_at:
            raise DualWriteCaptureAuthorizationBuildError("P9V_TIMESTAMP_NOT_SEPARATED")
        if (
            journal_state.earliest_confirm_at is not None
            and now < journal_state.earliest_confirm_at
        ):
            raise DualWriteCaptureAuthorizationBuildError("P9V_COOLDOWN_NOT_ELAPSED")
        if journal_state.expires_at is not None and now > journal_state.expires_at:
            raise DualWriteCaptureAuthorizationBuildError("P9V_AUTHORIZATION_EXPIRED")
    elif journal_state.lifecycle is DualWriteCaptureAuthorizationLifecycle.AUTHORIZED:
        raise DualWriteCaptureAuthorizationBuildError("P9V_ACTION_AFTER_AUTHORIZATION")

    operator_action = make_dual_write_capture_authorization_operator_action(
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
        "operator_action": operator_action,
        "reason_codes": sorted(
            {
                CODE_ACTION_RECORDED,
                CODE_SINGLE_OPERATOR_TWO_STEP,
                f"P9V_{action.value}",
            }
        ),
        "missing_inputs": [],
        **false_flag_payload(),
    }
    fingerprint = dual_write_capture_authorization_action_fingerprint(payload)
    return DualWriteCaptureAuthorizationAction(
        action_id="DCAA-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def evaluate_dual_write_capture_authorization(
    stored_readiness: StoredShadowDualWriteCaptureReadiness,
    *,
    journal_state: DualWriteCaptureAuthorizationJournalState,
    prerequisites: DualWriteCapturePrerequisites | None,
    now: datetime,
    policy: DualWriteCaptureAuthorizationPolicy | None = None,
    **forbidden_requests: bool,
) -> DualWriteCaptureAuthorizationEvidence:
    _require_aware(now)
    _assert_no_forbidden_requests(forbidden_requests)

    effective_policy = journal_state.governance_policy or policy
    if effective_policy is None:
        raise DualWriteCaptureAuthorizationBuildError("P9V_POLICY_REQUIRED")

    reason_codes: set[str] = {CODE_EVALUATED, CODE_SINGLE_OPERATOR_TWO_STEP}
    missing_inputs: list[str] = []
    source = stored_readiness.evidence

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
        is ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READY_CANDIDATE
        and source.capture_readiness_candidate
    )
    if readiness_verified:
        reason_codes.add(CODE_READINESS_VERIFIED)
    else:
        reason_codes.add(CODE_READINESS_NOT_READY)
        reason_codes.add(f"P9V_P9U_{stored_readiness.evidence_status.value}")
        missing_inputs.append("readiness_id")

    live_verified = (
        source.applied_transition_is_current_head
        and source.shadow_currently_active
        and source.live_lineage_descends_from_transition
        and not source.live_fork_detected
        and source.observed_activation_state is REQUIRED_ACTIVATION_STATE
        and source.observed_output_mode is REQUIRED_OUTPUT_MODE
        and source.observed_activation_head == source.shadow_activation_transition_id
    )
    if live_verified:
        reason_codes.add(CODE_LIVE_VERIFIED)
    else:
        reason_codes.add(CODE_LIVE_DRIFT)
        missing_inputs.append("live_activation_head")

    capture_ok, schema_ok, policy_ok, capture_codes = validate_capture_prerequisites(
        prerequisites,
        applied_transition_id=source.shadow_activation_transition_id,
        source_gate_id=source.source_gate_id,
        adoption_id=source.adoption_id,
        policy_fingerprint=source.policy_fingerprint,
    )
    capture_verified = (
        capture_ok
        and schema_ok
        and policy_ok
        and _capture_prerequisites_match_source(source, prerequisites)
    )
    if capture_verified:
        reason_codes.add(CODE_CAPTURE_PREREQ_VERIFIED)
    else:
        reason_codes.add(CODE_CAPTURE_PREREQ_DRIFT)
        reason_codes.update(f"P9V_{code}" for code in capture_codes)
        missing_inputs.append("capture_prerequisites")

    source_gate_verified = bool(source.source_gate_verified and source.source_gate_id)
    if source_gate_verified:
        reason_codes.add(CODE_SOURCE_GATE_VERIFIED)
    else:
        reason_codes.add(CODE_SOURCE_GATE_DRIFT)
        missing_inputs.append("source_gate_id")

    current_binding = None
    if readiness_verified and live_verified and capture_verified and source_gate_verified:
        try:
            current_binding = _fresh_binding(stored_readiness, prerequisites)
        except Exception:
            current_binding = None

    journal_bound = journal_state.binding is None or (
        journal_state.binding.readiness_id == source.readiness_id
        and journal_state.binding.readiness_fingerprint == source.output_fingerprint
    )
    if not journal_bound:
        reason_codes.add(CODE_JOURNAL_READINESS_MISMATCH)
        missing_inputs.append("authorization_journal")

    binding_stable = True
    if journal_state.binding is not None:
        binding_stable = current_binding is not None and journal_state.binding == current_binding
        if not binding_stable:
            reason_codes.add(CODE_JOURNAL_BINDING_DRIFT)
            missing_inputs.append("authorization_binding")

    lineage_verified = (
        journal_bound and binding_stable and source.lineage_verified and not journal_state.violations
    )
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
        and live_verified
        and capture_verified
        and source_gate_verified
        and lineage_verified
        and journal_bound
        and same_principal_verified
        and cooldown_satisfied
        and not policy_conflict
    )

    lifecycle = journal_state.lifecycle
    if blocked:
        status = DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_BLOCKED
        reason_codes.add(CODE_BLOCKED)
    elif lifecycle is DualWriteCaptureAuthorizationLifecycle.REJECTED:
        status = DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_REJECTED
        reason_codes.add(CODE_REJECTED)
    elif lifecycle is DualWriteCaptureAuthorizationLifecycle.WITHDRAWN:
        status = DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_WITHDRAWN
        reason_codes.add(CODE_WITHDRAWN)
    elif not authorization_within_ttl:
        status = DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_EXPIRED
        reason_codes.add(CODE_EXPIRED)
    elif (
        lifecycle is DualWriteCaptureAuthorizationLifecycle.AUTHORIZED
        and journal_state.completed_confirmation_count
        == effective_policy.required_confirmation_count
    ):
        status = DualWriteCaptureAuthorizationStatus.DUAL_WRITE_CAPTURE_AUTHORIZED
        reason_codes.add(CODE_AUTHORIZED)
        reason_codes.add(CODE_FUTURE_P9W)
    elif lifecycle is DualWriteCaptureAuthorizationLifecycle.INITIATED:
        status = (
            DualWriteCaptureAuthorizationStatus.
            CAPTURE_AUTHORIZATION_AWAITING_CONFIRMATION
        )
        reason_codes.add(CODE_AWAITING_CONFIRMATION)
    else:
        status = DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_PENDING
        reason_codes.add(CODE_AWAITING_INITIATE)

    authorized = (
        status is DualWriteCaptureAuthorizationStatus.DUAL_WRITE_CAPTURE_AUTHORIZED
    )

    payload = {
        "status": status.value,
        "lifecycle": lifecycle.value,
        "evaluated_at": now,
        "governance_mode": (
            DualWriteCaptureAuthorizationGovernanceMode.SINGLE_OPERATOR_TWO_STEP.value
        ),
        "designated_operator_principal_id": (
            effective_policy.designated_operator_principal_id
        ),
        "required_operator_count": effective_policy.required_operator_count,
        "required_confirmation_count": effective_policy.required_confirmation_count,
        "completed_confirmation_count": journal_state.completed_confirmation_count,
        "readiness_id": source.readiness_id,
        "readiness_fingerprint": source.output_fingerprint,
        "readiness_status": stored_readiness.evidence_status.value,
        "shadow_activation_apply_id": source.shadow_activation_apply_id,
        "shadow_activation_apply_fingerprint": source.shadow_activation_apply_fingerprint,
        "shadow_activation_close_status": source.shadow_activation_close_status,
        "shadow_activation_transition_id": source.shadow_activation_transition_id,
        "shadow_activation_authorization_id": source.shadow_activation_authorization_id,
        "shadow_activation_readiness_id": source.shadow_activation_readiness_id,
        "arm_dry_run_transition_id": source.arm_dry_run_transition_id,
        "governance_proof_fingerprint": source.governance_proof_fingerprint,
        "adoption_id": source.adoption_id,
        "source_gate_id": source.source_gate_id,
        "source_gate_fingerprint": source.source_gate_fingerprint,
        "policy_fingerprint": source.policy_fingerprint,
        "observed_activation_state": source.observed_activation_state,
        "observed_output_mode": source.observed_output_mode,
        "observed_activation_head": source.observed_activation_head,
        "capture_schema_version": source.capture_schema_version,
        "shadow_output_schema_version": source.shadow_output_schema_version,
        "comparison_schema_version": source.comparison_schema_version,
        "capture_policy_fingerprint": source.capture_policy_fingerprint,
        "capture_bound_transition_id": source.capture_bound_transition_id,
        "capture_session_key": source.capture_session_key,
        "minimum_observation_count": source.minimum_observation_count,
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
        "live_activation_verified": live_verified,
        "capture_prerequisite_verified": capture_verified,
        "source_gate_verified": source_gate_verified,
        "lineage_verified": lineage_verified,
        "dual_write_capture_authorized": authorized,
        "reason_codes": sorted(reason_codes),
        "missing_inputs": sorted(set(missing_inputs)),
        **false_flag_payload(),
    }
    payload["dual_write_capture_authorized"] = authorized
    fingerprint = dual_write_capture_authorization_fingerprint(payload)
    return DualWriteCaptureAuthorizationEvidence(
        authorization_id="DCAE-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def _fresh_binding(
    stored_readiness: StoredShadowDualWriteCaptureReadiness,
    prerequisites: DualWriteCapturePrerequisites | None,
) -> DualWriteCaptureAuthorizationBinding:
    try:
        source = readiness_source_from_stored(stored_readiness)
    except Exception as exc:
        raise DualWriteCaptureAuthorizationBuildError("P9V_READINESS_NOT_READY") from exc

    capture_ok, schema_ok, policy_ok, _codes = validate_capture_prerequisites(
        prerequisites,
        applied_transition_id=source.shadow_activation_transition_id,
        source_gate_id=source.source_gate_id,
        adoption_id=source.adoption_id,
        policy_fingerprint=source.policy_fingerprint,
    )
    if not (
        capture_ok
        and schema_ok
        and policy_ok
        and _capture_prerequisites_match_source(source, prerequisites)
    ):
        raise DualWriteCaptureAuthorizationBuildError("P9V_CAPTURE_PREREQUISITE_DRIFT")
    if not (
        source.applied_transition_is_current_head
        and source.shadow_currently_active
        and source.live_lineage_descends_from_transition
        and not source.live_fork_detected
        and source.observed_activation_state is REQUIRED_ACTIVATION_STATE
        and source.observed_output_mode is REQUIRED_OUTPUT_MODE
        and source.observed_activation_head == source.shadow_activation_transition_id
    ):
        raise DualWriteCaptureAuthorizationBuildError("P9V_LIVE_P8U_HEAD_DRIFT")
    if not source.source_gate_verified:
        raise DualWriteCaptureAuthorizationBuildError("P9V_SOURCE_GATE_DRIFT")

    return DualWriteCaptureAuthorizationBinding(
        readiness_id=source.readiness_id,
        readiness_fingerprint=source.output_fingerprint,
        readiness_status=stored_readiness.evidence_status.value,
        shadow_activation_apply_id=source.shadow_activation_apply_id,
        shadow_activation_apply_fingerprint=source.shadow_activation_apply_fingerprint,
        shadow_activation_transition_id=source.shadow_activation_transition_id,
        shadow_activation_authorization_id=source.shadow_activation_authorization_id,
        shadow_activation_readiness_id=source.shadow_activation_readiness_id,
        arm_dry_run_transition_id=source.arm_dry_run_transition_id,
        designated_operator_principal_id=source.designated_operator_principal_id,
        governance_mode=source.governance_mode,
        governance_proof_fingerprint=source.governance_proof_fingerprint,
        adoption_id=source.adoption_id,
        source_gate_id=source.source_gate_id,
        source_gate_fingerprint=source.source_gate_fingerprint,
        policy_fingerprint=source.policy_fingerprint,
        observed_activation_state=source.observed_activation_state,
        observed_output_mode=source.observed_output_mode,
        observed_activation_head=source.observed_activation_head,
        capture_schema_version=source.capture_schema_version,
        shadow_output_schema_version=source.shadow_output_schema_version,
        comparison_schema_version=source.comparison_schema_version,
        capture_policy_fingerprint=source.capture_policy_fingerprint,
        capture_bound_transition_id=source.capture_bound_transition_id,
        capture_session_key=source.capture_session_key,
        minimum_observation_count=source.minimum_observation_count,
    )


def _assert_no_forbidden_requests(flags: dict[str, bool]) -> None:
    for key, value in flags.items():
        if value:
            raise DualWriteCaptureAuthorizationBuildError(f"P9V_FORBIDDEN_{key.upper()}")


def _capture_prerequisites_match_source(
    source,
    prerequisites: DualWriteCapturePrerequisites | None,
) -> bool:
    return prerequisites is not None and (
        prerequisites.shadow_output_schema_version == source.shadow_output_schema_version
        and prerequisites.capture_schema_version == source.capture_schema_version
        and prerequisites.comparison_schema_version == source.comparison_schema_version
        and prerequisites.capture_policy_fingerprint == source.capture_policy_fingerprint
        and prerequisites.bound_activation_transition_id
        == source.shadow_activation_transition_id
        and prerequisites.bound_source_gate_id == source.source_gate_id
        and prerequisites.bound_adoption_id == source.adoption_id
        and prerequisites.bound_policy_fingerprint == source.policy_fingerprint
        and prerequisites.minimum_observation_count == source.minimum_observation_count
        and prerequisites.capture_session_key == source.capture_session_key
    )


def _require_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise DualWriteCaptureAuthorizationBuildError("P9V_NOW_MUST_BE_AWARE")
