"""P9Y runner for authorized dual-write capture closeout."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from backend.portfolio.factor_candidate_dual_write_capture_apply_manifest import (
    derive_dual_write_capture_apply_state,
    read_dual_write_capture_apply_journal,
)
from backend.portfolio.factor_candidate_dual_write_capture_apply_models import (
    DualWriteCaptureApplyEventType,
)
from backend.portfolio.factor_candidate_dual_write_capture_closeout_contracts import (
    assert_dual_write_capture_closed,
)
from backend.portfolio.factor_candidate_dual_write_capture_closeout_export import (
    atomic_write_json,
    atomic_write_text,
    export_dual_write_capture_closeout_json,
    render_dual_write_capture_closeout_markdown,
)
from backend.portfolio.factor_candidate_dual_write_capture_closeout_journal import (
    DualWriteCaptureCloseoutJournalError,
    append_dual_write_capture_closeout_event,
    derive_dual_write_capture_closeout_state,
    read_dual_write_capture_closeout_journal,
)
from backend.portfolio.factor_candidate_dual_write_capture_closeout_manifest import (
    DualWriteCaptureCloseoutManifestError,
    read_dual_write_capture_closeout_manifest,
    write_dual_write_capture_closeout_manifest,
)
from backend.portfolio.factor_candidate_dual_write_capture_closeout_models import (
    DualWriteCaptureCloseoutBinding,
    DualWriteCaptureCloseoutEventType,
    DualWriteCaptureCloseoutEvidence,
    DualWriteCaptureCloseoutJournalEvent,
    DualWriteCaptureCloseoutStatus,
    dual_write_capture_closeout_binding_fingerprint,
    dual_write_capture_closeout_event_fingerprint,
    dual_write_capture_closeout_fingerprint,
    dual_write_capture_closeout_manifest_fingerprint,
    false_flag_payload,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_contracts import (
    assert_dual_write_capture_verified,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_manifest import (
    read_dual_write_capture_verification_manifest,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_runner import (
    verify_dual_write_capture_apply,
)


class DualWriteCaptureCloseoutError(RuntimeError):
    """Raised when P9Y closeout fails closed."""


def build_dual_write_capture_closeout_binding(
    *,
    p9x_manifest_path: str | Path,
    p9x_verified_at: datetime,
    **p9x_verify_kwargs,
) -> DualWriteCaptureCloseoutBinding:
    _require_aware(p9x_verified_at)
    try:
        p9x_records = read_dual_write_capture_verification_manifest(p9x_manifest_path)
    except Exception as exc:
        raise DualWriteCaptureCloseoutError("P9Y_P9X_MANIFEST_REPLAY_FAILED") from exc
    if not p9x_records:
        raise DualWriteCaptureCloseoutError("P9Y_P9X_VERIFICATION_MISSING")
    p9x_inputs = dict(p9x_verify_kwargs)
    p9x_inputs.pop("verified_at", None)
    try:
        fresh_p9x = verify_dual_write_capture_apply(
            verified_at=p9x_verified_at,
            **p9x_inputs,
        )
        assert_dual_write_capture_verified(fresh_p9x)
    except Exception as exc:
        raise DualWriteCaptureCloseoutError("P9Y_P9X_FRESH_REPLAY_FAILED") from exc

    matching_apply = [
        record for record in p9x_records if record.p9w_apply_id == fresh_p9x.p9w_apply_id
    ]
    if len(matching_apply) != 1:
        raise DualWriteCaptureCloseoutError("P9Y_P9X_VERIFICATION_CARDINALITY")
    authoritative_p9x = matching_apply[0]
    _assert_same_p9x_record(authoritative_p9x, fresh_p9x)
    _assert_authorization_not_reused(p9x_records, fresh_p9x)
    _verify_p9w_again(
        p9x_inputs["apply_journal_path"],
        p9x=fresh_p9x,
    )

    manifest_fingerprint = dual_write_capture_closeout_manifest_fingerprint(
        [record.model_dump(mode="python") for record in p9x_records]
    )
    payload = {
        "p9x_verification_id": fresh_p9x.verification_id,
        "p9x_verification_fingerprint": fresh_p9x.output_fingerprint,
        "p9x_manifest_fingerprint": manifest_fingerprint,
        "p9w_apply_id": fresh_p9x.p9w_apply_id,
        "p9w_apply_fingerprint": fresh_p9x.p9w_apply_fingerprint,
        "p9w_prepared_event_id": fresh_p9x.p9w_prepared_event_id,
        "p9w_applied_event_id": fresh_p9x.p9w_applied_event_id,
        "p9v_authorization_id": fresh_p9x.authorization_id,
        "p9v_authorization_fingerprint": fresh_p9x.authorization_fingerprint,
        "p9u_readiness_id": fresh_p9x.readiness_id,
        "p9u_readiness_fingerprint": fresh_p9x.readiness_fingerprint,
        "p8u_activation_transition_id": fresh_p9x.activation_transition_id,
        "observed_live_state": fresh_p9x.observed_live_state,
        "observed_output_mode": fresh_p9x.observed_output_mode,
        "observed_live_head": fresh_p9x.observed_live_head,
        "source_gate_id": fresh_p9x.source_gate_id,
        "source_gate_fingerprint": fresh_p9x.source_gate_fingerprint,
        "adoption_id": fresh_p9x.adoption_id,
        "capture_session_key": fresh_p9x.capture_session_key,
        "as_of_date": fresh_p9x.as_of_date,
        "row_count": fresh_p9x.row_count,
        "input_fingerprint": fresh_p9x.input_fingerprint,
        "factor_policy_fingerprint": fresh_p9x.factor_policy_fingerprint,
        "capture_policy_fingerprint": fresh_p9x.capture_policy_fingerprint,
        "legacy_capture_source": fresh_p9x.legacy_capture_source,
        "p8w_capture_id": fresh_p9x.p8w_capture_id,
        "p8w_capture_fingerprint": fresh_p9x.p8w_capture_fingerprint,
        "legacy_record_id": fresh_p9x.legacy_record_id,
        "legacy_record_fingerprint": fresh_p9x.legacy_record_fingerprint,
        "legacy_ranking_fingerprint": fresh_p9x.legacy_ranking_fingerprint,
        "adopted_record_id": fresh_p9x.adopted_record_id,
        "adopted_record_fingerprint": fresh_p9x.adopted_record_fingerprint,
        "adopted_ranking_fingerprint": fresh_p9x.adopted_ranking_fingerprint,
        "comparison_report_id": fresh_p9x.comparison_report_id,
        "comparison_report_fingerprint": fresh_p9x.comparison_report_fingerprint,
        "comparison_status": fresh_p9x.comparison_status,
        "lineage_fingerprint": fresh_p9x.manifest_fingerprint,
        "authorization_reuse_check_scope": (
            f"p9x_manifest:{Path(p9x_manifest_path).name}"
        ),
        "authorization_reuse_checked": True,
        "authorization_reuse_conflict_detected": False,
        "authorization_reuse_limitations": [
            "global authorization reuse outside supplied P9X manifest not proven"
        ],
    }
    fingerprint = dual_write_capture_closeout_binding_fingerprint(payload)
    return DualWriteCaptureCloseoutBinding(
        output_fingerprint=fingerprint,
        **payload,
    )


def close_dual_write_capture(
    *,
    closeout_journal_path: str | Path,
    closeout_manifest_path: str | Path,
    p9x_manifest_path: str | Path,
    now: datetime,
    p9x_verified_at: datetime | None = None,
    export_json_path: str | Path | None = None,
    export_markdown_path: str | Path | None = None,
    **p9x_verify_kwargs,
) -> DualWriteCaptureCloseoutEvidence:
    _require_aware(now)
    verified_at = now if p9x_verified_at is None else p9x_verified_at
    lock_path = Path(str(closeout_journal_path) + ".lock")
    fd = _acquire_lock(lock_path)
    try:
        binding = build_dual_write_capture_closeout_binding(
            p9x_manifest_path=p9x_manifest_path,
            p9x_verified_at=verified_at,
            **p9x_verify_kwargs,
        )
        try:
            events = read_dual_write_capture_closeout_journal(closeout_journal_path)
        except Exception as exc:
            raise DualWriteCaptureCloseoutError("P9Y_JOURNAL_REPLAY_FAILED") from exc
        events = _ensure_closed_journal(closeout_journal_path, events, binding, now)
        evidence = _evidence_from_closed_events(events, binding, now)
        _write_manifest_and_exports(
            evidence=evidence,
            closeout_manifest_path=closeout_manifest_path,
            export_json_path=export_json_path,
            export_markdown_path=export_markdown_path,
        )
        return _existing_manifest_or(evidence, closeout_manifest_path)
    finally:
        os.close(fd)
        lock_path.unlink(missing_ok=True)


def _assert_same_p9x_record(authoritative, fresh) -> None:
    try:
        assert_dual_write_capture_verified(authoritative)
    except Exception as exc:
        raise DualWriteCaptureCloseoutError("P9Y_P9X_NOT_VERIFIED") from exc
    compared = (
        authoritative.verification_id == fresh.verification_id,
        authoritative.output_fingerprint == fresh.output_fingerprint,
        authoritative.manifest_fingerprint == fresh.manifest_fingerprint,
        authoritative.p9w_apply_id == fresh.p9w_apply_id,
        authoritative.p9w_apply_fingerprint == fresh.p9w_apply_fingerprint,
        authoritative.authorization_id == fresh.authorization_id,
        authoritative.authorization_fingerprint == fresh.authorization_fingerprint,
        authoritative.readiness_id == fresh.readiness_id,
        authoritative.readiness_fingerprint == fresh.readiness_fingerprint,
        authoritative.p8w_capture_id == fresh.p8w_capture_id,
        authoritative.p8w_capture_fingerprint == fresh.p8w_capture_fingerprint,
        authoritative.legacy_record_id == fresh.legacy_record_id,
        authoritative.adopted_record_id == fresh.adopted_record_id,
        authoritative.comparison_report_id == fresh.comparison_report_id,
        authoritative.comparison_report_fingerprint == fresh.comparison_report_fingerprint,
        authoritative.row_count == fresh.row_count,
        authoritative.input_fingerprint == fresh.input_fingerprint,
    )
    if not all(compared):
        raise DualWriteCaptureCloseoutError("P9Y_P9X_FRESH_REPLAY_MISMATCH")


def _assert_authorization_not_reused(records, fresh) -> None:
    same_authorization = [
        record for record in records if record.authorization_id == fresh.authorization_id
    ]
    for record in same_authorization:
        if (
            record.p9w_apply_id != fresh.p9w_apply_id
            or record.p8w_capture_id != fresh.p8w_capture_id
            or record.output_fingerprint != fresh.output_fingerprint
        ):
            raise DualWriteCaptureCloseoutError("P9Y_AUTHORIZATION_REUSE_CONFLICT")


def _verify_p9w_again(path: str | Path, *, p9x) -> None:
    try:
        events = read_dual_write_capture_apply_journal(path)
        state = derive_dual_write_capture_apply_state(events)
    except Exception as exc:
        raise DualWriteCaptureCloseoutError("P9Y_P9W_JOURNAL_REPLAY_FAILED") from exc
    prepared = [
        event for event in events if event.event_type is DualWriteCaptureApplyEventType.PREPARED
    ]
    applied = [
        event for event in events if event.event_type is DualWriteCaptureApplyEventType.APPLIED
    ]
    if state.violations:
        raise DualWriteCaptureCloseoutError(state.violations[0])
    if len(prepared) != 1 or len(applied) != 1:
        raise DualWriteCaptureCloseoutError("P9Y_P9W_APPLIED_CARDINALITY")
    if events[-1].event_type is not DualWriteCaptureApplyEventType.APPLIED:
        raise DualWriteCaptureCloseoutError("P9Y_P9W_APPLIED_NOT_TERMINAL")
    if not state.is_applied:
        raise DualWriteCaptureCloseoutError("P9Y_P9W_NOT_APPLIED")
    if prepared[0].event_id != p9x.p9w_prepared_event_id:
        raise DualWriteCaptureCloseoutError("P9Y_P9W_PREPARED_MISMATCH")
    if applied[0].event_id != p9x.p9w_applied_event_id:
        raise DualWriteCaptureCloseoutError("P9Y_P9W_APPLIED_MISMATCH")
    if applied[0].attempt_id != p9x.p9w_apply_id:
        raise DualWriteCaptureCloseoutError("P9Y_P9W_APPLY_ID_MISMATCH")
    if applied[0].binding.output_fingerprint != p9x.p9w_apply_fingerprint:
        raise DualWriteCaptureCloseoutError("P9Y_P9W_APPLY_FINGERPRINT_MISMATCH")


def _ensure_closed_journal(
    path: str | Path,
    events: list[DualWriteCaptureCloseoutJournalEvent],
    binding: DualWriteCaptureCloseoutBinding,
    now: datetime,
) -> list[DualWriteCaptureCloseoutJournalEvent]:
    if not events:
        prepared = _make_event(
            event_type=DualWriteCaptureCloseoutEventType.PREPARED,
            binding=binding,
            recorded_at=now,
            previous=None,
        )
        append_dual_write_capture_closeout_event(path, prepared)
        events = read_dual_write_capture_closeout_journal(path)
    state = derive_dual_write_capture_closeout_state(events)
    if state.violations:
        raise DualWriteCaptureCloseoutError(state.violations[0])
    if state.binding != binding:
        raise DualWriteCaptureCloseoutError("P9Y_CLOSEOUT_BINDING_CONFLICT")
    if state.is_closed:
        if len(events) != 2:
            raise DualWriteCaptureCloseoutError("P9Y_CLOSED_CARDINALITY")
        return events
    if not state.is_prepared or len(events) != 1:
        raise DualWriteCaptureCloseoutError("P9Y_PREPARED_RECOVERY_INVALID")
    closed = _make_event(
        event_type=DualWriteCaptureCloseoutEventType.CLOSED,
        binding=binding,
        recorded_at=now,
        previous=events[-1],
    )
    append_dual_write_capture_closeout_event(path, closed)
    events = read_dual_write_capture_closeout_journal(path)
    state = derive_dual_write_capture_closeout_state(events)
    if not state.is_closed or state.violations:
        raise DualWriteCaptureCloseoutError("P9Y_CLOSEOUT_NOT_TERMINAL")
    return events


def _make_event(
    *,
    event_type: DualWriteCaptureCloseoutEventType,
    binding: DualWriteCaptureCloseoutBinding,
    recorded_at: datetime,
    previous: DualWriteCaptureCloseoutJournalEvent | None,
) -> DualWriteCaptureCloseoutJournalEvent:
    sequence_index = 0 if previous is None else previous.sequence_index + 1
    payload = {
        "event_type": event_type,
        "sequence_index": sequence_index,
        "previous_event_id": None if previous is None else previous.event_id,
        "closeout_id": "DCYC-" + binding.output_fingerprint[:24],
        "binding": binding,
        "reason_codes": [
            "P9Y_CLOSEOUT_PREPARED"
            if event_type is DualWriteCaptureCloseoutEventType.PREPARED
            else "P9Y_CLOSED"
        ],
        "missing_inputs": [],
        "recorded_at": recorded_at,
        "network_calls": 0,
    }
    fingerprint = dual_write_capture_closeout_event_fingerprint(payload)
    return DualWriteCaptureCloseoutJournalEvent(
        event_id="DCYJ-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        **payload,
    )


def _evidence_from_closed_events(
    events: list[DualWriteCaptureCloseoutJournalEvent],
    binding: DualWriteCaptureCloseoutBinding,
    generated_at: datetime,
) -> DualWriteCaptureCloseoutEvidence:
    if len(events) != 2:
        raise DualWriteCaptureCloseoutError("P9Y_CLOSEOUT_EVENTS_REQUIRED")
    prepared, closed = events
    if prepared.binding != binding or closed.binding != binding:
        raise DualWriteCaptureCloseoutError("P9Y_CLOSEOUT_BINDING_DRIFT")
    manifest_fingerprint = dual_write_capture_closeout_manifest_fingerprint(
        {
            "prepared_event": prepared.model_dump(mode="python"),
            "closed_event": closed.model_dump(mode="python"),
            "binding": binding.model_dump(mode="python"),
        }
    )
    payload = {
        "status": DualWriteCaptureCloseoutStatus.CLOSED,
        "prepared_at": prepared.recorded_at,
        "closed_at": closed.recorded_at,
        "prepared_event_id": prepared.event_id,
        "prepared_event_fingerprint": prepared.output_fingerprint,
        "closed_event_id": closed.event_id,
        "closed_event_fingerprint": closed.output_fingerprint,
        "p9x_verification_id": binding.p9x_verification_id,
        "p9x_verification_fingerprint": binding.p9x_verification_fingerprint,
        "p9x_manifest_fingerprint": binding.p9x_manifest_fingerprint,
        "p9w_apply_id": binding.p9w_apply_id,
        "p9w_apply_fingerprint": binding.p9w_apply_fingerprint,
        "p9v_authorization_id": binding.p9v_authorization_id,
        "p9v_authorization_fingerprint": binding.p9v_authorization_fingerprint,
        "p9u_readiness_id": binding.p9u_readiness_id,
        "p9u_readiness_fingerprint": binding.p9u_readiness_fingerprint,
        "p8u_activation_transition_id": binding.p8u_activation_transition_id,
        "p8u_live_state": binding.observed_live_state,
        "p8u_output_mode": binding.observed_output_mode,
        "p8u_live_head": binding.observed_live_head,
        "p8v_lineage_fingerprint": binding.lineage_fingerprint,
        "p8w_capture_id": binding.p8w_capture_id,
        "p8w_capture_fingerprint": binding.p8w_capture_fingerprint,
        "p5c_capture_identity": (
            f"{binding.capture_session_key}:{binding.p8w_capture_id}"
        ),
        "capture_artifact_fingerprint": binding.p8w_capture_fingerprint,
        "legacy_record_id": binding.legacy_record_id,
        "adopted_record_id": binding.adopted_record_id,
        "comparison_report_id": binding.comparison_report_id,
        "comparison_status": binding.comparison_status,
        "row_count": binding.row_count,
        "input_fingerprint": binding.input_fingerprint,
        "as_of_date": binding.as_of_date,
        "lineage_fingerprint": binding.lineage_fingerprint,
        "closeout_binding_fingerprint": binding.output_fingerprint,
        "closeout_manifest_fingerprint": manifest_fingerprint,
        "authorization_valid_at_applied_at": True,
        "p9x_verified_replayed": True,
        "p9w_applied_replayed": True,
        "p9v_authorization_replayed": True,
        "p9u_readiness_replayed": True,
        "p8u_live_state_replayed": True,
        "p8v_artifacts_replayed": True,
        "p8w_capture_manifest_replayed": True,
        "p5c_capture_identity_replayed": True,
        "authorization_reuse_checked": True,
        "authorization_reuse_conflict_detected": False,
        "authorization_reuse_check_scope": binding.authorization_reuse_check_scope,
        "authorization_reuse_limitations": binding.authorization_reuse_limitations,
        "invariant_codes": [
            "P9Y_AUTHORIZATION_VALID_AT_APPLIED_AT",
            "P9Y_EXACTLY_ONE_P9X_VERIFIED",
            "P9Y_EXACTLY_ONE_P9W_APPLIED",
            "P9Y_P8V_P8W_P5C_LINEAGE_MATCH",
            "P9Y_PREPARED_CLOSED_HASH_CHAIN",
        ],
        "reason_codes": [
            "P9Y_CLOSED",
            "P9Y_P9X_VERIFIED_REPLAYED",
            "P9Y_P9W_APPLIED_REPLAYED",
            "P9Y_AUTHORIZATION_REUSE_SCOPE_CHECKED",
        ],
        "missing_inputs": [],
        "generated_at": generated_at,
        **false_flag_payload(),
    }
    fingerprint = dual_write_capture_closeout_fingerprint(payload)
    evidence = DualWriteCaptureCloseoutEvidence(
        closeout_id="DCYC-" + binding.output_fingerprint[:24],
        output_fingerprint=fingerprint,
        **payload,
    )
    assert_dual_write_capture_closed(evidence)
    return evidence


def _write_manifest_and_exports(
    *,
    evidence: DualWriteCaptureCloseoutEvidence,
    closeout_manifest_path: str | Path,
    export_json_path: str | Path | None,
    export_markdown_path: str | Path | None,
) -> None:
    try:
        write_dual_write_capture_closeout_manifest(closeout_manifest_path, evidence)
    except DualWriteCaptureCloseoutManifestError:
        raise
    except Exception as exc:
        raise DualWriteCaptureCloseoutError("P9Y_MANIFEST_WRITE_FAILED") from exc
    if export_json_path is not None:
        atomic_write_json(export_json_path, export_dual_write_capture_closeout_json(evidence))
    if export_markdown_path is not None:
        atomic_write_text(
            export_markdown_path,
            render_dual_write_capture_closeout_markdown(evidence),
        )


def _existing_manifest_or(
    evidence: DualWriteCaptureCloseoutEvidence,
    closeout_manifest_path: str | Path,
) -> DualWriteCaptureCloseoutEvidence:
    records = read_dual_write_capture_closeout_manifest(closeout_manifest_path)
    for record in records:
        if record.closeout_id != evidence.closeout_id:
            continue
        if record.output_fingerprint != evidence.output_fingerprint:
            raise DualWriteCaptureCloseoutError("P9Y_MANIFEST_IDEMPOTENCY_CONFLICT")
        return record
    return evidence


def _acquire_lock(path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        return os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise DualWriteCaptureCloseoutError("P9Y_LOCK_HELD") from exc


def _require_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise DualWriteCaptureCloseoutError("P9Y_NOW_MUST_BE_AWARE")
