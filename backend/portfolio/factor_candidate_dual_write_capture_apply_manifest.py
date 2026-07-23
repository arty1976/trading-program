"""Append-only P9W apply journal for authorized dual-write capture attempts."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_dual_write_capture_apply_contracts import (
    assert_dual_write_capture_apply_event_safe,
)
from backend.portfolio.factor_candidate_dual_write_capture_apply_models import (
    DualWriteCaptureApplyBinding,
    DualWriteCaptureApplyEventType,
    DualWriteCaptureApplyJournalEvent,
    DualWriteCaptureApplyStatus,
)


class DualWriteCaptureApplyManifestError(RuntimeError):
    """Raised when the P9W apply journal is unsafe, corrupt, or conflicting."""


class DualWriteCaptureApplyJournalState(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: DualWriteCaptureApplyStatus | None = None
    event_count: int = 0
    last_event_id: str | None = None
    attempt_id: str | None = None
    binding: DualWriteCaptureApplyBinding | None = None
    prepared_at: datetime | None = None
    applied_at: datetime | None = None
    blocked_at: datetime | None = None
    capture_id: str | None = None
    capture_fingerprint: str | None = None
    legacy_record_id: str | None = None
    adopted_record_id: str | None = None
    comparison_report_id: str | None = None
    comparison_status: str | None = None
    violations: list[str] = []

    @property
    def is_prepared(self) -> bool:
        return self.prepared_at is not None and self.applied_at is None

    @property
    def is_applied(self) -> bool:
        return (
            self.status is DualWriteCaptureApplyStatus.DUAL_WRITE_CAPTURE_APPLIED
            and self.applied_at is not None
        )


def read_dual_write_capture_apply_journal(
    path: str | Path,
) -> list[DualWriteCaptureApplyJournalEvent]:
    target = Path(path)
    if not target.exists():
        return []
    events: list[DualWriteCaptureApplyJournalEvent] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document["dual_write_capture_apply_event"]
            event = DualWriteCaptureApplyJournalEvent.model_validate(record)
        except Exception as exc:
            raise DualWriteCaptureApplyManifestError("P9W_JOURNAL_CORRUPT") from exc
        try:
            assert_dual_write_capture_apply_event_safe(event)
        except Exception as exc:
            raise DualWriteCaptureApplyManifestError("P9W_JOURNAL_UNSAFE") from exc
        if any(item.event_id == event.event_id for item in events):
            raise DualWriteCaptureApplyManifestError("P9W_JOURNAL_DUPLICATE_EVENT")
        _assert_chain_link(events, event)
        events.append(event)
    return events


def derive_dual_write_capture_apply_state(
    events: list[DualWriteCaptureApplyJournalEvent],
) -> DualWriteCaptureApplyJournalState:
    if not events:
        return DualWriteCaptureApplyJournalState()

    violations: list[str] = []
    binding = events[0].binding
    attempt_id = events[0].attempt_id
    prepared_at: datetime | None = None
    applied_at: datetime | None = None
    blocked_at: datetime | None = None
    capture_id: str | None = None
    capture_fingerprint: str | None = None
    legacy_record_id: str | None = None
    adopted_record_id: str | None = None
    comparison_report_id: str | None = None
    comparison_status: str | None = None

    for event in events:
        if event.attempt_id != attempt_id or event.binding != binding:
            violations.append("P9W_JOURNAL_BINDING_DRIFT")
        if applied_at is not None:
            violations.append("P9W_EVENT_AFTER_APPLIED")
            break
        if blocked_at is not None:
            violations.append("P9W_EVENT_AFTER_BLOCKED")
            break
        if event.event_type is DualWriteCaptureApplyEventType.PREPARED:
            if prepared_at is not None:
                violations.append("P9W_DUPLICATE_PREPARED")
            prepared_at = event.recorded_at
        elif event.event_type is DualWriteCaptureApplyEventType.APPLIED:
            if prepared_at is None:
                violations.append("P9W_APPLIED_WITHOUT_PREPARED")
            applied_at = event.recorded_at
            capture_id = event.capture_id
            capture_fingerprint = event.capture_fingerprint
            legacy_record_id = event.legacy_record_id
            adopted_record_id = event.adopted_record_id
            comparison_report_id = event.comparison_report_id
            comparison_status = (
                event.comparison_status.value if event.comparison_status else None
            )
        else:
            blocked_at = event.recorded_at

    if applied_at is not None:
        status = DualWriteCaptureApplyStatus.DUAL_WRITE_CAPTURE_APPLIED
    elif blocked_at is not None:
        status = DualWriteCaptureApplyStatus.DUAL_WRITE_CAPTURE_APPLY_BLOCKED
    else:
        status = None

    return DualWriteCaptureApplyJournalState(
        status=status,
        event_count=len(events),
        last_event_id=events[-1].event_id,
        attempt_id=attempt_id,
        binding=binding,
        prepared_at=prepared_at,
        applied_at=applied_at,
        blocked_at=blocked_at,
        capture_id=capture_id,
        capture_fingerprint=capture_fingerprint,
        legacy_record_id=legacy_record_id,
        adopted_record_id=adopted_record_id,
        comparison_report_id=comparison_report_id,
        comparison_status=comparison_status,
        violations=sorted(set(violations)),
    )


def replay_dual_write_capture_apply_journal(
    path: str | Path,
) -> DualWriteCaptureApplyJournalState:
    return derive_dual_write_capture_apply_state(
        read_dual_write_capture_apply_journal(path)
    )


def append_dual_write_capture_apply_event(
    path: str | Path,
    event: DualWriteCaptureApplyJournalEvent,
) -> Path:
    try:
        assert_dual_write_capture_apply_event_safe(event)
    except Exception as exc:
        raise DualWriteCaptureApplyManifestError("P9W_JOURNAL_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    events = read_dual_write_capture_apply_journal(target)
    for existing in events:
        if existing.event_id != event.event_id:
            continue
        if existing.output_fingerprint != event.output_fingerprint:
            raise DualWriteCaptureApplyManifestError(
                "P9W_JOURNAL_IDEMPOTENCY_CONFLICT"
            )
        return target
    _assert_chain_link(events, event)
    _assert_step_allowed(events, event)

    from backend.portfolio.factor_candidate_dual_write_capture_apply_export import (
        export_dual_write_capture_apply_event_json,
    )

    entry = export_dual_write_capture_apply_event_json(event)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target


def _assert_chain_link(
    events: list[DualWriteCaptureApplyJournalEvent],
    event: DualWriteCaptureApplyJournalEvent,
) -> None:
    if not events:
        if event.sequence_index != 0 or event.previous_event_id is not None:
            raise DualWriteCaptureApplyManifestError("P9W_JOURNAL_CHAIN_BROKEN")
        return
    last = events[-1]
    if event.sequence_index != last.sequence_index + 1:
        raise DualWriteCaptureApplyManifestError("P9W_JOURNAL_SEQUENCE_GAP")
    if event.previous_event_id != last.event_id:
        raise DualWriteCaptureApplyManifestError("P9W_JOURNAL_CHAIN_BROKEN")
    if event.binding.authorization_id != last.binding.authorization_id:
        raise DualWriteCaptureApplyManifestError("P9W_AUTHORIZATION_ID_DRIFT")
    if event.binding != last.binding or event.attempt_id != last.attempt_id:
        raise DualWriteCaptureApplyManifestError("P9W_JOURNAL_BINDING_DRIFT")


def _assert_step_allowed(
    events: list[DualWriteCaptureApplyJournalEvent],
    event: DualWriteCaptureApplyJournalEvent,
) -> None:
    state = derive_dual_write_capture_apply_state(events)
    if state.violations:
        raise DualWriteCaptureApplyManifestError(state.violations[0])
    if state.is_applied:
        raise DualWriteCaptureApplyManifestError("P9W_ALREADY_APPLIED")
    if state.blocked_at is not None:
        raise DualWriteCaptureApplyManifestError("P9W_ALREADY_BLOCKED")
    if not events:
        if event.event_type not in (
            DualWriteCaptureApplyEventType.PREPARED,
            DualWriteCaptureApplyEventType.BLOCKED,
        ):
            raise DualWriteCaptureApplyManifestError("P9W_PREPARED_REQUIRED")
        return
    if event.event_type is DualWriteCaptureApplyEventType.PREPARED:
        raise DualWriteCaptureApplyManifestError("P9W_DUPLICATE_PREPARED")
    if (
        event.event_type is DualWriteCaptureApplyEventType.APPLIED
        and state.prepared_at is None
    ):
        raise DualWriteCaptureApplyManifestError("P9W_PREPARED_REQUIRED")
