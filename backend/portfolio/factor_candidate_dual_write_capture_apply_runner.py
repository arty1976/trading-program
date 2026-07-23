"""P9W authorized dual-write capture apply orchestration.

This module is deliberately local-only: it replays P9V/P9U/P8U state, writes a
P9W journal, calls the existing P8W capture boundary, and verifies P8V/P8W
artifacts. It never enables live trading, ranking replacement, or order paths.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from backend.backtest.factor_scoring import (
    FactorScoringPolicy,
    factor_scoring_policy_fingerprint,
)
from backend.portfolio.factor_candidate_dual_write_capture_apply_contracts import (
    assert_dual_write_capture_applied,
    assert_dual_write_capture_apply_binding_safe,
    assert_dual_write_capture_apply_safe,
)
from backend.portfolio.factor_candidate_dual_write_capture_apply_manifest import (
    DualWriteCaptureApplyJournalState,
    append_dual_write_capture_apply_event,
    replay_dual_write_capture_apply_journal,
)
from backend.portfolio.factor_candidate_dual_write_capture_apply_models import (
    DualWriteCaptureApplyBinding,
    DualWriteCaptureApplyEventType,
    DualWriteCaptureApplyEvidence,
    DualWriteCaptureApplyJournalEvent,
    DualWriteCaptureApplyRecoveryMode,
    DualWriteCaptureApplyStatus,
    dual_write_capture_apply_binding_fingerprint,
    dual_write_capture_apply_event_fingerprint,
    dual_write_capture_apply_fingerprint,
    false_flag_payload,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_contracts import (
    assert_dual_write_capture_authorized,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_gate import (
    evaluate_dual_write_capture_authorization,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_manifest import (
    read_dual_write_capture_authorization_journal,
    replay_dual_write_capture_authorization_journal,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_models import (
    DualWriteCaptureAuthorizationActionType,
    DualWriteCaptureAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_dualwrite_capture_manifest import (
    write_dualwrite_capture_manifest,
)
from backend.portfolio.factor_candidate_dualwrite_capture_models import (
    CandidateDualwriteCaptureEvidence,
    LegacyCaptureSource,
    dualwrite_capture_input_fingerprint,
)
from backend.portfolio.factor_candidate_dualwrite_capture_runner import (
    capture_p5c_dualwrite,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    RankingActivationJournalState,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    DualWriteCapturePrerequisites,
    StoredShadowDualWriteCaptureReadiness,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_manifest import (
    find_shadow_ranking_output,
    read_shadow_daily_comparisons,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    RankingOutputSide,
    ShadowComparisonPolicy,
)
from backend.portfolio.factor_engine_validation_models import FactorInputRow


class DualWriteCaptureApplyError(RuntimeError):
    """Raised when a P9W apply attempt must fail closed."""


@dataclass(frozen=True)
class DualWriteCaptureApplyPreflightResult:
    allowed: bool
    binding: DualWriteCaptureApplyBinding | None
    attempt_id: str | None
    authorization: DualWriteCaptureAuthorizationEvidence
    live_state: RankingActivationJournalState
    apply_state: DualWriteCaptureApplyJournalState
    recovery_mode: DualWriteCaptureApplyRecoveryMode
    reason_codes: tuple[str, ...]
    missing_inputs: tuple[str, ...]
    initiate_action_id: str | None = None
    initiate_action_fingerprint: str | None = None
    confirm_action_id: str | None = None
    confirm_action_fingerprint: str | None = None


def preflight_dual_write_capture_apply(
    *,
    stored_readiness: StoredShadowDualWriteCaptureReadiness,
    authorization_evidence: DualWriteCaptureAuthorizationEvidence,
    authorization_journal_path: str | Path,
    prerequisites: DualWriteCapturePrerequisites,
    live_activation_state: RankingActivationJournalState,
    as_of_date: date,
    rows: list[FactorInputRow],
    policy: FactorScoringPolicy,
    now: datetime,
    apply_operator_principal_id: str,
    apply_journal_path: str | Path,
    legacy_scores: dict[str, object] | None = None,
    comparison_policy: ShadowComparisonPolicy | None = None,
    allow_p5c_composite_proxy: bool = False,
    p5c_composite_proxy_reason: str | None = None,
    run_compare: bool = True,
    require_authorization_policy_match: bool = True,
) -> DualWriteCaptureApplyPreflightResult:
    _require_aware(now)
    reason_codes: set[str] = {"P9W_PREFLIGHT_EVALUATED"}
    missing_inputs: set[str] = set()

    actions = read_dual_write_capture_authorization_journal(authorization_journal_path)
    auth_state = replay_dual_write_capture_authorization_journal(
        authorization_journal_path
    )
    replayed = evaluate_dual_write_capture_authorization(
        stored_readiness,
        journal_state=auth_state,
        prerequisites=prerequisites,
        now=authorization_evidence.evaluated_at,
        policy=auth_state.governance_policy,
    )
    try:
        assert_dual_write_capture_authorized(replayed)
    except Exception:
        reason_codes.add("P9W_AUTHORIZATION_NOT_CURRENT")
        missing_inputs.add("authorization_journal")
    if replayed.authorization_id != authorization_evidence.authorization_id or (
        replayed.output_fingerprint != authorization_evidence.output_fingerprint
    ):
        reason_codes.add("P9W_AUTHORIZATION_REPLAY_DRIFT")
        missing_inputs.add("authorization_evidence")
    if auth_state.expires_at is None or now > auth_state.expires_at:
        reason_codes.add("P9W_AUTHORIZATION_EXPIRED_AT_APPLY")
        missing_inputs.add("authorization_window")
    if len(actions) != 2:
        reason_codes.add("P9W_AUTHORIZATION_ACTION_COUNT_INVALID")
        missing_inputs.add("authorization_journal")
    initiate_action = next(
        (
            action
            for action in actions
            if action.operator_action.action
            is DualWriteCaptureAuthorizationActionType.INITIATE
        ),
        None,
    )
    confirm_action = next(
        (
            action
            for action in actions
            if action.operator_action.action
            is DualWriteCaptureAuthorizationActionType.CONFIRM
        ),
        None,
    )
    if initiate_action is None or confirm_action is None:
        reason_codes.add("P9W_AUTHORIZATION_TWO_STEP_REQUIRED")
        missing_inputs.add("authorization_journal")
    if auth_state.violations:
        reason_codes.update(auth_state.violations)
        missing_inputs.add("authorization_journal")
    if apply_operator_principal_id.strip() != replayed.designated_operator_principal_id:
        reason_codes.add("P9W_APPLY_PRINCIPAL_MISMATCH")
        missing_inputs.add("apply_operator_principal_id")

    _verify_live_state(live_activation_state, replayed, reason_codes, missing_inputs)
    _verify_inputs(
        rows=rows,
        as_of_date=as_of_date,
        policy=policy,
        prerequisites=prerequisites,
        authorization=replayed,
        legacy_scores=legacy_scores,
        comparison_policy=comparison_policy,
        allow_p5c_composite_proxy=allow_p5c_composite_proxy,
        p5c_composite_proxy_reason=p5c_composite_proxy_reason,
        run_compare=run_compare,
        require_authorization_policy_match=require_authorization_policy_match,
        reason_codes=reason_codes,
        missing_inputs=missing_inputs,
    )

    legacy_source = (
        LegacyCaptureSource.P5C_ENGINE_OUTPUT
        if legacy_scores is not None
        else LegacyCaptureSource.P5C_COMPOSITE_PROXY
    )
    binding = _make_binding(
        authorization=replayed,
        prerequisites=prerequisites,
        rows=rows,
        as_of_date=as_of_date,
        policy=policy,
        legacy_source=legacy_source,
        apply_operator_principal_id=apply_operator_principal_id,
        proxy_explicitly_allowed=allow_p5c_composite_proxy,
    )
    try:
        assert_dual_write_capture_apply_binding_safe(binding)
    except Exception:
        reason_codes.add("P9W_BINDING_UNSAFE")
        missing_inputs.add("binding")

    apply_state = replay_dual_write_capture_apply_journal(apply_journal_path)
    attempt_id = "DCAP-" + binding.output_fingerprint[:24]
    recovery_mode = DualWriteCaptureApplyRecoveryMode.NEW_ATTEMPT
    if apply_state.binding is not None:
        if apply_state.binding.authorization_id != binding.authorization_id:
            reason_codes.add("P9W_AUTHORIZATION_ID_DRIFT")
            missing_inputs.add("apply_journal")
        elif apply_state.binding != binding:
            reason_codes.add("P9W_APPLY_BINDING_DRIFT")
            missing_inputs.add("apply_journal")
        elif apply_state.is_applied:
            recovery_mode = DualWriteCaptureApplyRecoveryMode.IDEMPOTENT_APPLIED
        elif apply_state.is_prepared:
            recovery_mode = DualWriteCaptureApplyRecoveryMode.PREPARED_RECOVERY
        elif apply_state.blocked_at is not None:
            reason_codes.add("P9W_ATTEMPT_ALREADY_BLOCKED")
            missing_inputs.add("apply_journal")
    if apply_state.violations:
        reason_codes.update(apply_state.violations)
        missing_inputs.add("apply_journal")

    allowed = not missing_inputs
    if allowed:
        reason_codes.add("P9W_PREFLIGHT_READY")
    return DualWriteCaptureApplyPreflightResult(
        allowed=allowed,
        binding=binding,
        attempt_id=attempt_id,
        authorization=replayed,
        live_state=live_activation_state,
        apply_state=apply_state,
        recovery_mode=recovery_mode,
        reason_codes=tuple(sorted(reason_codes)),
        missing_inputs=tuple(sorted(missing_inputs)),
        initiate_action_id=initiate_action.action_id if initiate_action else None,
        initiate_action_fingerprint=(
            initiate_action.output_fingerprint if initiate_action else None
        ),
        confirm_action_id=confirm_action.action_id if confirm_action else None,
        confirm_action_fingerprint=(
            confirm_action.output_fingerprint if confirm_action else None
        ),
    )


def apply_dual_write_capture(
    *,
    stored_readiness: StoredShadowDualWriteCaptureReadiness,
    authorization_evidence: DualWriteCaptureAuthorizationEvidence,
    authorization_journal_path: str | Path,
    prerequisites: DualWriteCapturePrerequisites,
    live_activation_state: RankingActivationJournalState,
    as_of_date: date,
    rows: list[FactorInputRow],
    policy: FactorScoringPolicy,
    now: datetime,
    apply_operator_principal_id: str,
    apply_journal_path: str | Path,
    store_path: str | Path,
    report_path: str | Path,
    capture_manifest_path: str | Path,
    legacy_scores: dict[str, object] | None = None,
    comparison_policy: ShadowComparisonPolicy | None = None,
    allow_p5c_composite_proxy: bool = False,
    p5c_composite_proxy_reason: str | None = None,
    run_compare: bool = True,
    require_authorization_policy_match: bool = True,
) -> DualWriteCaptureApplyEvidence:
    preflight = preflight_dual_write_capture_apply(
        stored_readiness=stored_readiness,
        authorization_evidence=authorization_evidence,
        authorization_journal_path=authorization_journal_path,
        prerequisites=prerequisites,
        live_activation_state=live_activation_state,
        as_of_date=as_of_date,
        rows=rows,
        policy=policy,
        now=now,
        apply_operator_principal_id=apply_operator_principal_id,
        apply_journal_path=apply_journal_path,
        legacy_scores=legacy_scores,
        comparison_policy=comparison_policy,
        allow_p5c_composite_proxy=allow_p5c_composite_proxy,
        p5c_composite_proxy_reason=p5c_composite_proxy_reason,
        run_compare=run_compare,
        require_authorization_policy_match=require_authorization_policy_match,
    )
    if not preflight.allowed or preflight.binding is None or preflight.attempt_id is None:
        evidence = _blocked_evidence(
            preflight=preflight,
            authorization=preflight.authorization,
            now=now,
            as_of_date=as_of_date,
            row_count=len(rows),
            apply_operator_principal_id=apply_operator_principal_id,
        )
        assert_dual_write_capture_apply_safe(evidence)
        return evidence

    lock_path = Path(str(apply_journal_path) + ".lock")
    lock_fd = _acquire_lock(lock_path, preflight.attempt_id)
    try:
        locked_preflight = preflight_dual_write_capture_apply(
            stored_readiness=stored_readiness,
            authorization_evidence=authorization_evidence,
            authorization_journal_path=authorization_journal_path,
            prerequisites=prerequisites,
            live_activation_state=live_activation_state,
            as_of_date=as_of_date,
            rows=rows,
            policy=policy,
            now=now,
            apply_operator_principal_id=apply_operator_principal_id,
            apply_journal_path=apply_journal_path,
            legacy_scores=legacy_scores,
            comparison_policy=comparison_policy,
            allow_p5c_composite_proxy=allow_p5c_composite_proxy,
            p5c_composite_proxy_reason=p5c_composite_proxy_reason,
            run_compare=run_compare,
            require_authorization_policy_match=require_authorization_policy_match,
        )
        if not locked_preflight.allowed or locked_preflight.binding is None:
            raise DualWriteCaptureApplyError("P9W_PREFLIGHT_DRIFT_UNDER_LOCK")
        state = locked_preflight.apply_state
        if state.is_applied:
            capture = _read_matching_capture_manifest(
                capture_manifest_path,
                capture_id=state.capture_id,
                as_of_date=as_of_date,
            )
            comparison_report_fingerprint = _verify_artifacts(
                capture=capture,
                binding=locked_preflight.binding,
                store_path=store_path,
                report_path=report_path,
            )
            evidence = _applied_evidence(
                preflight=locked_preflight,
                capture=capture,
                now=now,
                comparison_report_fingerprint=comparison_report_fingerprint,
                p8w_called_this_invocation=False,
                recovered_existing=True,
            )
            assert_dual_write_capture_applied(evidence)
            return evidence

        if not state.is_prepared:
            prepared = _make_event(
                event_type=DualWriteCaptureApplyEventType.PREPARED,
                binding=locked_preflight.binding,
                state=state,
                now=now,
                reason_codes=["P9W_PREPARED"],
            )
            append_dual_write_capture_apply_event(apply_journal_path, prepared)
            state = replay_dual_write_capture_apply_journal(apply_journal_path)

        capture = _find_prepared_recovery_capture(
            capture_manifest_path,
            attempt_binding=locked_preflight.binding,
            as_of_date=as_of_date,
        )
        called_this_invocation = False
        recovered_existing = capture is not None
        if capture is None:
            capture, report = capture_p5c_dualwrite(
                as_of_date=as_of_date,
                rows=rows,
                policy=policy,
                journal_state=live_activation_state,
                store_path=store_path,
                now=now,
                legacy_scores=legacy_scores,
                expected_policy_fingerprint=locked_preflight.binding.factor_policy_fingerprint,
                report_path=report_path,
                comparison_policy=comparison_policy,
                run_compare=True,
                candidate_selection_replacement_requested=False,
                adopted_ranking_authoritative_requested=False,
                rollback_execution_requested=False,
                target_order_path_requested=False,
            )
            if report is None:
                raise DualWriteCaptureApplyError("P9W_COMPARISON_REQUIRED")
            write_dualwrite_capture_manifest(capture_manifest_path, capture)
            called_this_invocation = True

        comparison_report_fingerprint = _verify_artifacts(
            capture=capture,
            binding=locked_preflight.binding,
            store_path=store_path,
            report_path=report_path,
        )
        state = replay_dual_write_capture_apply_journal(apply_journal_path)
        if not state.is_applied:
            applied = _make_event(
                event_type=DualWriteCaptureApplyEventType.APPLIED,
                binding=locked_preflight.binding,
                state=state,
                now=now,
                capture=capture,
                reason_codes=["P9W_APPLIED", "P9W_P8W_CAPTURE_MANIFEST_VERIFIED"],
            )
            append_dual_write_capture_apply_event(apply_journal_path, applied)

        evidence = _applied_evidence(
            preflight=locked_preflight,
            capture=capture,
            now=now,
            comparison_report_fingerprint=comparison_report_fingerprint,
            p8w_called_this_invocation=called_this_invocation,
            recovered_existing=recovered_existing,
        )
        assert_dual_write_capture_applied(evidence)
        return evidence
    finally:
        os.close(lock_fd)
        lock_path.unlink(missing_ok=True)


def _make_binding(
    *,
    authorization: DualWriteCaptureAuthorizationEvidence,
    prerequisites: DualWriteCapturePrerequisites,
    rows: list[FactorInputRow],
    as_of_date: date,
    policy: FactorScoringPolicy,
    legacy_source: LegacyCaptureSource,
    apply_operator_principal_id: str,
    proxy_explicitly_allowed: bool,
) -> DualWriteCaptureApplyBinding:
    payload = {
        "authorization_id": authorization.authorization_id,
        "authorization_fingerprint": authorization.output_fingerprint,
        "readiness_id": authorization.readiness_id,
        "readiness_fingerprint": authorization.readiness_fingerprint,
        "activation_transition_id": authorization.shadow_activation_transition_id,
        "capture_session_key": prerequisites.capture_session_key,
        "as_of_date": as_of_date,
        "row_count": len(rows),
        "input_fingerprint": dualwrite_capture_input_fingerprint(rows),
        "factor_policy_fingerprint": factor_scoring_policy_fingerprint(policy),
        "capture_policy_fingerprint": prerequisites.capture_policy_fingerprint,
        "legacy_capture_source": legacy_source,
        "apply_operator_principal_id": apply_operator_principal_id,
        "proxy_explicitly_allowed": proxy_explicitly_allowed,
    }
    fingerprint = dual_write_capture_apply_binding_fingerprint(payload)
    return DualWriteCaptureApplyBinding(
        **payload,
        output_fingerprint=fingerprint,
    )


def _make_event(
    *,
    event_type: DualWriteCaptureApplyEventType,
    binding: DualWriteCaptureApplyBinding,
    state: DualWriteCaptureApplyJournalState,
    now: datetime,
    reason_codes: list[str],
    capture: CandidateDualwriteCaptureEvidence | None = None,
) -> DualWriteCaptureApplyJournalEvent:
    payload = {
        "schema_version": "p9w.v1",
        "event_type": event_type,
        "sequence_index": state.event_count,
        "previous_event_id": state.last_event_id,
        "attempt_id": "DCAP-" + binding.output_fingerprint[:24],
        "binding": binding,
        "capture_id": capture.capture_id if capture is not None else None,
        "capture_fingerprint": (
            capture.output_fingerprint if capture is not None else None
        ),
        "legacy_record_id": capture.legacy_record_id if capture is not None else None,
        "adopted_record_id": capture.adopted_record_id if capture is not None else None,
        "comparison_report_id": (
            capture.comparison_report_id if capture is not None else None
        ),
        "comparison_status": (
            capture.comparison_status if capture is not None else None
        ),
        "reason_codes": reason_codes,
        "missing_inputs": [],
        "recorded_at": now,
        "network_calls": 0,
    }
    fingerprint = dual_write_capture_apply_event_fingerprint(payload)
    return DualWriteCaptureApplyJournalEvent(
        event_id="DCAJ-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        **payload,
    )


def _verify_live_state(
    state: RankingActivationJournalState,
    authorization: DualWriteCaptureAuthorizationEvidence,
    reason_codes: set[str],
    missing_inputs: set[str],
) -> None:
    if (
        state.current_state is RankingRolloutActivationState.SHADOW_ACTIVE
        and state.output_mode is RankingRolloutOutputMode.DUAL_WRITE_SHADOW
        and state.last_transition_id == authorization.shadow_activation_transition_id
        and state.source_gate_id == authorization.source_gate_id
        and state.adoption_id == authorization.adoption_id
    ):
        reason_codes.add("P9W_LIVE_P8U_HEAD_VERIFIED")
        return
    reason_codes.add("P9W_LIVE_P8U_HEAD_DRIFT")
    missing_inputs.add("live_activation_state")


def _verify_inputs(
    *,
    rows: list[FactorInputRow],
    as_of_date: date,
    policy: FactorScoringPolicy,
    prerequisites: DualWriteCapturePrerequisites,
    authorization: DualWriteCaptureAuthorizationEvidence,
    legacy_scores: dict[str, object] | None,
    comparison_policy: ShadowComparisonPolicy | None,
    allow_p5c_composite_proxy: bool,
    p5c_composite_proxy_reason: str | None,
    run_compare: bool,
    require_authorization_policy_match: bool,
    reason_codes: set[str],
    missing_inputs: set[str],
) -> None:
    if not run_compare or comparison_policy is None:
        reason_codes.add("P9W_COMPARISON_REQUIRED")
        missing_inputs.add("comparison_policy")
    if len(rows) < max(2, authorization.minimum_observation_count):
        reason_codes.add("P9W_MINIMUM_OBSERVATION_COUNT_NOT_MET")
        missing_inputs.add("rows")
    if any(row.as_of_date != as_of_date for row in rows):
        reason_codes.add("P9W_ROW_DATE_MISMATCH")
        missing_inputs.add("rows")
    symbols = [row.symbol for row in rows]
    if len(set(symbols)) != len(symbols):
        reason_codes.add("P9W_DUPLICATE_SYMBOL")
        missing_inputs.add("rows")
    policy_fingerprint = factor_scoring_policy_fingerprint(policy)
    if policy_fingerprint != authorization.policy_fingerprint:
        reason_codes.add("P9W_FACTOR_POLICY_DRIFT")
        if require_authorization_policy_match:
            missing_inputs.add("policy")
        else:
            reason_codes.add("P9W_FACTOR_POLICY_MATCH_EXPLICITLY_BYPASSED")
    if prerequisites.capture_policy_fingerprint != authorization.capture_policy_fingerprint:
        reason_codes.add("P9W_CAPTURE_POLICY_DRIFT")
        missing_inputs.add("capture_prerequisites")
    if prerequisites.capture_session_key != authorization.capture_session_key:
        reason_codes.add("P9W_CAPTURE_SESSION_DRIFT")
        missing_inputs.add("capture_prerequisites")
    if legacy_scores is None:
        if not allow_p5c_composite_proxy or not (p5c_composite_proxy_reason or "").strip():
            reason_codes.add("P9W_P5C_ENGINE_OUTPUT_REQUIRED")
            missing_inputs.add("legacy_scores")
        else:
            reason_codes.add("P9W_P5C_COMPOSITE_PROXY_EXPLICITLY_ALLOWED")
    elif set(legacy_scores) != set(symbols):
        reason_codes.add("P9W_LEGACY_CAPTURE_INCOMPLETE")
        missing_inputs.add("legacy_scores")


def _verify_artifacts(
    *,
    capture: CandidateDualwriteCaptureEvidence,
    binding: DualWriteCaptureApplyBinding,
    store_path: str | Path,
    report_path: str | Path,
) -> str:
    legacy = find_shadow_ranking_output(
        store_path, as_of_date=binding.as_of_date, side=RankingOutputSide.LEGACY
    )
    adopted = find_shadow_ranking_output(
        store_path,
        as_of_date=binding.as_of_date,
        side=RankingOutputSide.ADOPTED_SHADOW,
    )
    reports = [
        report
        for report in read_shadow_daily_comparisons(report_path)
        if report.as_of_date == binding.as_of_date
    ]
    if legacy is None or adopted is None or len(reports) != 1:
        raise DualWriteCaptureApplyError("P9W_ARTIFACT_REPLAY_MISSING")
    report = reports[0]
    if (
        capture.legacy_record_id != legacy.record_id
        or capture.adopted_record_id != adopted.record_id
        or capture.comparison_report_id != report.report_id
        or capture.activation_transition_id != binding.activation_transition_id
        or capture.policy_fingerprint != binding.factor_policy_fingerprint
        or capture.input_fingerprint != binding.input_fingerprint
        or capture.row_count != binding.row_count
    ):
        raise DualWriteCaptureApplyError("P9W_ARTIFACT_BINDING_DRIFT")
    return report.output_fingerprint


def _applied_evidence(
    *,
    preflight: DualWriteCaptureApplyPreflightResult,
    capture: CandidateDualwriteCaptureEvidence,
    now: datetime,
    comparison_report_fingerprint: str,
    p8w_called_this_invocation: bool,
    recovered_existing: bool,
) -> DualWriteCaptureApplyEvidence:
    assert preflight.binding is not None and preflight.attempt_id is not None
    payload = {
        "apply_id": preflight.attempt_id,
        "status": DualWriteCaptureApplyStatus.DUAL_WRITE_CAPTURE_APPLIED,
        "evaluated_at": now,
        "prepared_at": preflight.apply_state.prepared_at or now,
        "applied_at": now,
        "authorization_id": preflight.authorization.authorization_id,
        "authorization_fingerprint": preflight.authorization.output_fingerprint,
        "initiate_action_id": preflight.initiate_action_id,
        "initiate_action_fingerprint": preflight.initiate_action_fingerprint,
        "confirm_action_id": preflight.confirm_action_id,
        "confirm_action_fingerprint": preflight.confirm_action_fingerprint,
        "designated_operator_principal_id": (
            preflight.authorization.designated_operator_principal_id
        ),
        "apply_operator_principal_id": preflight.binding.apply_operator_principal_id,
        "authorization_expires_at": preflight.authorization.expires_at,
        "authorization_valid_at_apply": True,
        "readiness_id": preflight.authorization.readiness_id,
        "readiness_fingerprint": preflight.authorization.readiness_fingerprint,
        "readiness_status": preflight.authorization.readiness_status,
        "shadow_activation_apply_id": preflight.authorization.shadow_activation_apply_id,
        "activation_transition_id": preflight.binding.activation_transition_id,
        "observed_live_state": preflight.live_state.current_state,
        "observed_output_mode": preflight.live_state.output_mode,
        "observed_live_head": preflight.live_state.last_transition_id,
        "capture_session_key": preflight.binding.capture_session_key,
        "as_of_date": preflight.binding.as_of_date,
        "row_count": preflight.binding.row_count,
        "input_fingerprint": preflight.binding.input_fingerprint,
        "factor_policy_fingerprint": preflight.binding.factor_policy_fingerprint,
        "capture_policy_fingerprint": preflight.binding.capture_policy_fingerprint,
        "source_gate_id": preflight.authorization.source_gate_id,
        "source_gate_fingerprint": preflight.authorization.source_gate_fingerprint,
        "adoption_id": preflight.authorization.adoption_id,
        "legacy_capture_source": preflight.binding.legacy_capture_source,
        "proxy_explicitly_allowed": preflight.binding.proxy_explicitly_allowed,
        "p8w_capture_id": capture.capture_id,
        "p8w_capture_fingerprint": capture.output_fingerprint,
        "legacy_record_id": capture.legacy_record_id,
        "legacy_record_fingerprint": capture.legacy_ranking_fingerprint,
        "adopted_record_id": capture.adopted_record_id,
        "adopted_record_fingerprint": capture.adopted_ranking_fingerprint,
        "comparison_report_id": capture.comparison_report_id,
        "comparison_report_fingerprint": comparison_report_fingerprint,
        "comparison_status": capture.comparison_status,
        "authorization_replay_verified": True,
        "p9u_readiness_verified": True,
        "p9t_close_verified": True,
        "live_activation_verified": True,
        "capture_prerequisites_verified": True,
        "input_verified": True,
        "artifact_replay_verified": True,
        "recovery_mode": preflight.recovery_mode,
        "reason_codes": sorted(set(preflight.reason_codes) | {"P9W_APPLIED"}),
        "missing_inputs": [],
        "capture_applied": True,
        "capture_execution_started": True,
        "capture_execution_completed": True,
        "dual_write_capture_started": True,
        "dual_write_capture_completed": True,
        "p8v_called": True,
        "p8w_called": True,
        "p8w_called_this_invocation": p8w_called_this_invocation,
        "recovered_existing_authorized_capture": recovered_existing,
        "capture_manifest_appended": True,
        "capture_file_written": True,
        "capture_dataset_written": True,
        "comparison_started": True,
        "comparison_completed": True,
        "legacy_selection_unchanged": True,
        "shadow_output_captured": True,
        "generated_at": now,
        **false_flag_payload(),
    }
    fingerprint = dual_write_capture_apply_fingerprint(payload)
    return DualWriteCaptureApplyEvidence(output_fingerprint=fingerprint, **payload)


def _blocked_evidence(
    *,
    preflight: DualWriteCaptureApplyPreflightResult,
    authorization: DualWriteCaptureAuthorizationEvidence,
    now: datetime,
    as_of_date: date,
    row_count: int,
    apply_operator_principal_id: str,
) -> DualWriteCaptureApplyEvidence:
    apply_id = preflight.attempt_id or "DCAP-" + authorization.output_fingerprint[:24]
    payload = {
        "apply_id": apply_id,
        "status": DualWriteCaptureApplyStatus.DUAL_WRITE_CAPTURE_APPLY_BLOCKED,
        "evaluated_at": now,
        "authorization_id": authorization.authorization_id,
        "authorization_fingerprint": authorization.output_fingerprint,
        "designated_operator_principal_id": authorization.designated_operator_principal_id,
        "apply_operator_principal_id": apply_operator_principal_id.strip(),
        "authorization_expires_at": authorization.expires_at,
        "authorization_valid_at_apply": False,
        "readiness_id": authorization.readiness_id,
        "readiness_fingerprint": authorization.readiness_fingerprint,
        "readiness_status": authorization.readiness_status,
        "shadow_activation_apply_id": authorization.shadow_activation_apply_id,
        "observed_live_state": preflight.live_state.current_state,
        "observed_output_mode": preflight.live_state.output_mode,
        "observed_live_head": preflight.live_state.last_transition_id,
        "as_of_date": as_of_date,
        "row_count": row_count,
        "source_gate_id": authorization.source_gate_id,
        "source_gate_fingerprint": authorization.source_gate_fingerprint,
        "adoption_id": authorization.adoption_id,
        "recovery_mode": DualWriteCaptureApplyRecoveryMode.BLOCKED,
        "reason_codes": list(preflight.reason_codes),
        "missing_inputs": list(preflight.missing_inputs),
        "generated_at": now,
        **false_flag_payload(),
    }
    fingerprint = dual_write_capture_apply_fingerprint(payload)
    return DualWriteCaptureApplyEvidence(output_fingerprint=fingerprint, **payload)


def _read_matching_capture_manifest(
    path: str | Path,
    *,
    capture_id: str | None,
    as_of_date: date,
) -> CandidateDualwriteCaptureEvidence:
    for capture in _read_capture_manifest(path):
        if capture_id is not None and capture.capture_id == capture_id:
            return capture
        if capture_id is None and capture.as_of_date == as_of_date:
            return capture
    raise DualWriteCaptureApplyError("P9W_CAPTURE_MANIFEST_MISSING")


def _find_prepared_recovery_capture(
    path: str | Path,
    *,
    attempt_binding: DualWriteCaptureApplyBinding,
    as_of_date: date,
) -> CandidateDualwriteCaptureEvidence | None:
    for capture in _read_capture_manifest(path):
        if capture.as_of_date != as_of_date:
            continue
        if (
            capture.activation_transition_id == attempt_binding.activation_transition_id
            and capture.policy_fingerprint == attempt_binding.factor_policy_fingerprint
            and capture.input_fingerprint == attempt_binding.input_fingerprint
            and capture.row_count == attempt_binding.row_count
        ):
            return capture
        raise DualWriteCaptureApplyError("P9W_PREPARED_RECOVERY_BINDING_DRIFT")
    return None


def _read_capture_manifest(path: str | Path) -> list[CandidateDualwriteCaptureEvidence]:
    target = Path(path)
    if not target.exists():
        return []
    captures: list[CandidateDualwriteCaptureEvidence] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document["p5c_dualwrite_capture"]
            captures.append(CandidateDualwriteCaptureEvidence.model_validate(record))
        except Exception as exc:
            raise DualWriteCaptureApplyError("P9W_CAPTURE_MANIFEST_CORRUPT") from exc
    return captures


def _acquire_lock(path: Path, attempt_id: str) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise DualWriteCaptureApplyError("P9W_LOCK_HELD") from exc
    os.write(fd, attempt_id.encode("ascii"))
    return fd


def _require_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise DualWriteCaptureApplyError("P9W_NOW_MUST_BE_AWARE")
