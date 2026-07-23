"""P9X offline verifier for completed authorized dual-write capture applies."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from backend.portfolio.factor_candidate_dual_write_capture_apply_manifest import (
    derive_dual_write_capture_apply_state,
    read_dual_write_capture_apply_journal,
)
from backend.portfolio.factor_candidate_dual_write_capture_apply_models import (
    DualWriteCaptureApplyEventType,
    DualWriteCaptureApplyJournalEvent,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_contracts import (
    assert_dual_write_capture_authorized,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_gate import (
    evaluate_dual_write_capture_authorization,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_manifest import (
    replay_dual_write_capture_authorization_journal,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_contracts import (
    assert_dual_write_capture_verified,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_export import (
    atomic_write_json,
    atomic_write_text,
    export_dual_write_capture_verification_json,
    render_dual_write_capture_verification_markdown,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_manifest import (
    write_dual_write_capture_verification_manifest,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_models import (
    DualWriteCaptureVerificationEvidence,
    DualWriteCaptureVerificationStatus,
    dual_write_capture_verification_fingerprint,
    dual_write_capture_verification_manifest_fingerprint,
    false_flag_payload,
)
from backend.portfolio.factor_candidate_dualwrite_capture_contracts import (
    assert_dualwrite_capture_safe,
)
from backend.portfolio.factor_candidate_dualwrite_capture_models import (
    CandidateDualwriteCaptureEvidence,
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
)


class DualWriteCaptureVerificationError(RuntimeError):
    """Raised when P9X verification fails closed."""


def verify_dual_write_capture_apply(
    *,
    stored_readiness: StoredShadowDualWriteCaptureReadiness,
    authorization_journal_path: str | Path,
    prerequisites: DualWriteCapturePrerequisites,
    live_activation_state: RankingActivationJournalState,
    apply_journal_path: str | Path,
    capture_manifest_path: str | Path,
    store_path: str | Path,
    report_path: str | Path,
    verified_at: datetime,
) -> DualWriteCaptureVerificationEvidence:
    _require_aware(verified_at)
    try:
        events = read_dual_write_capture_apply_journal(apply_journal_path)
        state = derive_dual_write_capture_apply_state(events)
    except Exception as exc:
        raise DualWriteCaptureVerificationError("P9X_P9W_JOURNAL_REPLAY_FAILED") from exc
    prepared, applied = _terminal_applied_events(events, state)
    binding = applied.binding

    try:
        auth_state = replay_dual_write_capture_authorization_journal(
            authorization_journal_path
        )
    except Exception as exc:
        raise DualWriteCaptureVerificationError(
            "P9X_AUTHORIZATION_REPLAY_FAILED"
        ) from exc
    if auth_state.confirmed_at is None:
        raise DualWriteCaptureVerificationError("P9X_AUTHORIZATION_NOT_CONFIRMED")
    try:
        authorization = evaluate_dual_write_capture_authorization(
            stored_readiness,
            journal_state=auth_state,
            prerequisites=prerequisites,
            now=auth_state.confirmed_at,
            policy=auth_state.governance_policy,
        )
    except Exception as exc:
        raise DualWriteCaptureVerificationError(
            "P9X_AUTHORIZATION_EVALUATION_FAILED"
        ) from exc
    try:
        assert_dual_write_capture_authorized(authorization)
    except Exception as exc:
        raise DualWriteCaptureVerificationError("P9X_AUTHORIZATION_NOT_AUTHORIZED") from exc
    if authorization.authorization_id != binding.authorization_id or (
        authorization.output_fingerprint != binding.authorization_fingerprint
    ):
        raise DualWriteCaptureVerificationError("P9X_AUTHORIZATION_FINGERPRINT_MISMATCH")
    if applied.recorded_at < auth_state.confirmed_at:
        raise DualWriteCaptureVerificationError("P9X_AUTHORIZATION_NOT_YET_VALID")
    if auth_state.expires_at is None or applied.recorded_at > auth_state.expires_at:
        raise DualWriteCaptureVerificationError("P9X_AUTHORIZATION_EXPIRED_AT_APPLY")
    if auth_state.violations:
        raise DualWriteCaptureVerificationError(auth_state.violations[0])

    _verify_readiness_and_live(
        stored_readiness=stored_readiness,
        prerequisites=prerequisites,
        live_activation_state=live_activation_state,
        binding=binding,
    )

    capture = _read_one_capture(capture_manifest_path, capture_id=applied.capture_id)
    try:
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
    except Exception as exc:
        raise DualWriteCaptureVerificationError(
            "P9X_P8V_ARTIFACT_REPLAY_FAILED"
        ) from exc
    if legacy is None or adopted is None or len(reports) != 1:
        raise DualWriteCaptureVerificationError("P9X_P8V_ARTIFACT_MISSING")
    report = reports[0]
    _verify_capture_artifacts(
        applied=applied,
        capture=capture,
        binding=binding,
        source_gate_id=authorization.source_gate_id,
        adoption_id=authorization.adoption_id,
        legacy_record=legacy,
        adopted_record=adopted,
        report=report,
    )
    manifest_fingerprint = dual_write_capture_verification_manifest_fingerprint(
        {
            "prepared_event": prepared.model_dump(mode="python"),
            "applied_event": applied.model_dump(mode="python"),
            "authorization": authorization.model_dump(mode="python"),
            "readiness": stored_readiness.evidence.model_dump(mode="python"),
            "live_activation_state": live_activation_state.model_dump(mode="python"),
            "capture": capture.model_dump(mode="python"),
            "legacy_record": legacy.model_dump(mode="python"),
            "adopted_record": adopted.model_dump(mode="python"),
            "comparison_report": report.model_dump(mode="python"),
        }
    )
    payload = {
        "status": DualWriteCaptureVerificationStatus.VERIFIED,
        "verified_at": verified_at,
        "p9w_apply_id": applied.attempt_id,
        "p9w_apply_fingerprint": binding.output_fingerprint,
        "p9w_prepared_event_id": prepared.event_id,
        "p9w_prepared_event_fingerprint": prepared.output_fingerprint,
        "p9w_applied_event_id": applied.event_id,
        "p9w_applied_event_fingerprint": applied.output_fingerprint,
        "p9w_prepared_at": prepared.recorded_at,
        "p9w_applied_at": applied.recorded_at,
        "authorization_id": authorization.authorization_id,
        "authorization_fingerprint": authorization.output_fingerprint,
        "authorization_confirmed_at": auth_state.confirmed_at,
        "authorization_expires_at": auth_state.expires_at,
        "readiness_id": stored_readiness.evidence.readiness_id,
        "readiness_fingerprint": stored_readiness.evidence.output_fingerprint,
        "activation_transition_id": binding.activation_transition_id,
        "observed_live_state": live_activation_state.current_state,
        "observed_output_mode": live_activation_state.output_mode,
        "observed_live_head": live_activation_state.last_transition_id,
        "source_gate_id": authorization.source_gate_id,
        "source_gate_fingerprint": authorization.source_gate_fingerprint,
        "adoption_id": authorization.adoption_id,
        "capture_session_key": binding.capture_session_key,
        "as_of_date": binding.as_of_date,
        "row_count": binding.row_count,
        "input_fingerprint": binding.input_fingerprint,
        "factor_policy_fingerprint": binding.factor_policy_fingerprint,
        "capture_policy_fingerprint": binding.capture_policy_fingerprint,
        "legacy_capture_source": binding.legacy_capture_source,
        "p8w_capture_id": capture.capture_id,
        "p8w_capture_fingerprint": capture.output_fingerprint,
        "legacy_record_id": legacy.record_id,
        "legacy_record_fingerprint": legacy.output_fingerprint,
        "legacy_ranking_fingerprint": legacy.ranking_fingerprint,
        "adopted_record_id": adopted.record_id,
        "adopted_record_fingerprint": adopted.output_fingerprint,
        "adopted_ranking_fingerprint": adopted.ranking_fingerprint,
        "comparison_report_id": report.report_id,
        "comparison_report_fingerprint": report.output_fingerprint,
        "comparison_status": report.status,
        "manifest_fingerprint": manifest_fingerprint,
        "p9w_journal_replayed": True,
        "p9w_terminal_applied_verified": True,
        "p9v_authorization_replayed": True,
        "authorization_valid_at_applied_at": True,
        "p9u_readiness_verified": True,
        "p8u_live_state_verified": True,
        "p8v_artifacts_verified": True,
        "p8w_capture_verified": True,
        "capture_manifest_verified": True,
        "artifact_replay_verified": True,
        "invariant_codes": [
            "P9X_AUTHORIZATION_VALID_AT_APPLIED_AT",
            "P9X_P8V_DUALWRITE_ARTIFACTS_MATCH",
            "P9X_P8W_CAPTURE_MANIFEST_MATCH",
            "P9X_P9W_TERMINAL_APPLIED_MATCH",
        ],
        "reason_codes": [
            "P9X_VERIFIED",
            "P9X_P9W_APPLIED_REPLAY_VERIFIED",
            "P9X_P9V_AUTHORIZATION_REPLAY_VERIFIED",
            "P9X_CAPTURE_ARTIFACT_REPLAY_VERIFIED",
        ],
        "missing_inputs": [],
        "generated_at": verified_at,
        **false_flag_payload(),
    }
    fingerprint = dual_write_capture_verification_fingerprint(payload)
    evidence = DualWriteCaptureVerificationEvidence(
        verification_id="DCVG-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        **payload,
    )
    assert_dual_write_capture_verified(evidence)
    return evidence


def verify_and_record_dual_write_capture_apply(
    *,
    verification_manifest_path: str | Path,
    export_json_path: str | Path | None = None,
    export_markdown_path: str | Path | None = None,
    **kwargs,
) -> DualWriteCaptureVerificationEvidence:
    lock_path = Path(str(verification_manifest_path) + ".lock")
    fd = _acquire_lock(lock_path)
    try:
        evidence = verify_dual_write_capture_apply(**kwargs)
        write_dual_write_capture_verification_manifest(
            verification_manifest_path, evidence
        )
        if export_json_path is not None:
            atomic_write_json(
                export_json_path, export_dual_write_capture_verification_json(evidence)
            )
        if export_markdown_path is not None:
            atomic_write_text(
                export_markdown_path,
                render_dual_write_capture_verification_markdown(evidence),
            )
        return evidence
    finally:
        os.close(fd)
        lock_path.unlink(missing_ok=True)


def _terminal_applied_events(events, state):
    if state.violations:
        raise DualWriteCaptureVerificationError(state.violations[0])
    prepared = [event for event in events if event.event_type is DualWriteCaptureApplyEventType.PREPARED]
    applied = [event for event in events if event.event_type is DualWriteCaptureApplyEventType.APPLIED]
    if len(prepared) != 1:
        raise DualWriteCaptureVerificationError("P9X_PREPARED_EVENT_REQUIRED")
    if len(applied) != 1:
        raise DualWriteCaptureVerificationError("P9X_SINGLE_APPLIED_EVENT_REQUIRED")
    if events[-1].event_type is not DualWriteCaptureApplyEventType.APPLIED:
        raise DualWriteCaptureVerificationError("P9X_APPLIED_NOT_TERMINAL")
    if not state.is_applied:
        raise DualWriteCaptureVerificationError("P9X_P9W_NOT_APPLIED")
    if prepared[0].sequence_index >= applied[0].sequence_index:
        raise DualWriteCaptureVerificationError("P9X_EVENT_ORDER_INVALID")
    return prepared[0], applied[0]


def _verify_readiness_and_live(
    *,
    stored_readiness: StoredShadowDualWriteCaptureReadiness,
    prerequisites: DualWriteCapturePrerequisites,
    live_activation_state: RankingActivationJournalState,
    binding,
) -> None:
    if stored_readiness.evidence.readiness_id != binding.readiness_id or (
        stored_readiness.evidence.output_fingerprint != binding.readiness_fingerprint
    ):
        raise DualWriteCaptureVerificationError("P9X_P9U_READINESS_MISMATCH")
    if prerequisites.capture_policy_fingerprint != binding.capture_policy_fingerprint:
        raise DualWriteCaptureVerificationError("P9X_CAPTURE_POLICY_MISMATCH")
    if prerequisites.capture_session_key != binding.capture_session_key:
        raise DualWriteCaptureVerificationError("P9X_CAPTURE_SESSION_MISMATCH")
    if (
        live_activation_state.current_state is not RankingRolloutActivationState.SHADOW_ACTIVE
        or live_activation_state.output_mode is not RankingRolloutOutputMode.DUAL_WRITE_SHADOW
        or live_activation_state.last_transition_id != binding.activation_transition_id
    ):
        raise DualWriteCaptureVerificationError("P9X_P8U_LIVE_STATE_MISMATCH")


def _verify_capture_artifacts(
    *,
    applied: DualWriteCaptureApplyJournalEvent,
    capture: CandidateDualwriteCaptureEvidence,
    binding,
    source_gate_id: str,
    adoption_id: str,
    legacy_record,
    adopted_record,
    report,
) -> None:
    try:
        assert_dualwrite_capture_safe(capture)
    except Exception as exc:
        raise DualWriteCaptureVerificationError("P9X_P8W_CAPTURE_UNSAFE") from exc
    checks = (
        capture.capture_id == applied.capture_id,
        capture.output_fingerprint == applied.capture_fingerprint,
        capture.legacy_record_id == applied.legacy_record_id,
        capture.adopted_record_id == applied.adopted_record_id,
        capture.comparison_report_id == applied.comparison_report_id,
        capture.comparison_status == applied.comparison_status,
        capture.activation_transition_id == binding.activation_transition_id,
        capture.source_gate_id == source_gate_id,
        capture.adoption_id == adoption_id,
        capture.policy_fingerprint == binding.factor_policy_fingerprint,
        capture.input_fingerprint == binding.input_fingerprint,
        capture.row_count == binding.row_count,
        capture.legacy_capture_source == binding.legacy_capture_source,
        legacy_record.record_id == capture.legacy_record_id,
        adopted_record.record_id == capture.adopted_record_id,
        legacy_record.ranking_fingerprint == capture.legacy_ranking_fingerprint,
        adopted_record.ranking_fingerprint == capture.adopted_ranking_fingerprint,
        report.report_id == capture.comparison_report_id,
        report.legacy_record_id == legacy_record.record_id,
        report.adopted_record_id == adopted_record.record_id,
        report.legacy_ranking_fingerprint == legacy_record.ranking_fingerprint,
        report.adopted_ranking_fingerprint == adopted_record.ranking_fingerprint,
        report.status == capture.comparison_status,
    )
    if not all(checks):
        raise DualWriteCaptureVerificationError("P9X_CAPTURE_ARTIFACT_MISMATCH")


def _read_one_capture(
    path: str | Path, *, capture_id: str | None
) -> CandidateDualwriteCaptureEvidence:
    if capture_id is None:
        raise DualWriteCaptureVerificationError("P9X_CAPTURE_ID_MISSING")
    target = Path(path)
    if not target.exists():
        raise DualWriteCaptureVerificationError("P9X_CAPTURE_MANIFEST_MISSING")
    matches: list[CandidateDualwriteCaptureEvidence] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document["p5c_dualwrite_capture"]
            capture = CandidateDualwriteCaptureEvidence.model_validate(record)
            assert_dualwrite_capture_safe(capture)
        except Exception as exc:
            raise DualWriteCaptureVerificationError("P9X_CAPTURE_MANIFEST_CORRUPT") from exc
        if capture.capture_id == capture_id:
            matches.append(capture)
    if len(matches) != 1:
        raise DualWriteCaptureVerificationError("P9X_CAPTURE_MANIFEST_MATCH_INVALID")
    return matches[0]


def _acquire_lock(path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        return os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise DualWriteCaptureVerificationError("P9X_LOCK_HELD") from exc


def _require_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise DualWriteCaptureVerificationError("P9X_NOW_MUST_BE_AWARE")
