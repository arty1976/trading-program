"""Append-only P9Y closeout journal."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_dual_write_capture_closeout_contracts import (
    assert_dual_write_capture_closeout_event_safe,
)
from backend.portfolio.factor_candidate_dual_write_capture_closeout_models import (
    DualWriteCaptureCloseoutBinding,
    DualWriteCaptureCloseoutEventType,
    DualWriteCaptureCloseoutJournalEvent,
)


class DualWriteCaptureCloseoutJournalError(RuntimeError):
    """Raised when the P9Y journal is corrupt, unsafe, or conflicting."""


class DualWriteCaptureCloseoutJournalState(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_count: int = 0
    last_event_id: str | None = None
    closeout_id: str | None = None
    binding: DualWriteCaptureCloseoutBinding | None = None
    prepared_at: datetime | None = None
    closed_at: datetime | None = None
    violations: list[str] = []

    @property
    def is_prepared(self) -> bool:
        return self.prepared_at is not None and self.closed_at is None

    @property
    def is_closed(self) -> bool:
        return self.closed_at is not None and not self.violations


def read_dual_write_capture_closeout_journal(
    path: str | Path,
) -> list[DualWriteCaptureCloseoutJournalEvent]:
    target = Path(path)
    if not target.exists():
        return []
    events: list[DualWriteCaptureCloseoutJournalEvent] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document["dual_write_capture_closeout_event"]
            event = DualWriteCaptureCloseoutJournalEvent.model_validate(record)
        except Exception as exc:
            raise DualWriteCaptureCloseoutJournalError("P9Y_JOURNAL_CORRUPT") from exc
        try:
            assert_dual_write_capture_closeout_event_safe(event)
        except Exception as exc:
            raise DualWriteCaptureCloseoutJournalError("P9Y_JOURNAL_UNSAFE") from exc
        if any(item.event_id == event.event_id for item in events):
            raise DualWriteCaptureCloseoutJournalError("P9Y_JOURNAL_DUPLICATE_EVENT")
        _assert_chain_link(events, event)
        events.append(event)
    return events


def derive_dual_write_capture_closeout_state(
    events: list[DualWriteCaptureCloseoutJournalEvent],
) -> DualWriteCaptureCloseoutJournalState:
    if not events:
        return DualWriteCaptureCloseoutJournalState()
    violations: list[str] = []
    binding = events[0].binding
    closeout_id = events[0].closeout_id
    prepared_at: datetime | None = None
    closed_at: datetime | None = None
    for event in events:
        if event.closeout_id != closeout_id or event.binding != binding:
            violations.append("P9Y_JOURNAL_BINDING_DRIFT")
        if closed_at is not None:
            violations.append("P9Y_EVENT_AFTER_CLOSED")
            break
        if event.event_type is DualWriteCaptureCloseoutEventType.PREPARED:
            if prepared_at is not None:
                violations.append("P9Y_DUPLICATE_PREPARED")
            prepared_at = event.recorded_at
        elif event.event_type is DualWriteCaptureCloseoutEventType.CLOSED:
            if prepared_at is None:
                violations.append("P9Y_CLOSED_WITHOUT_PREPARED")
            closed_at = event.recorded_at
    return DualWriteCaptureCloseoutJournalState(
        event_count=len(events),
        last_event_id=events[-1].event_id,
        closeout_id=closeout_id,
        binding=binding,
        prepared_at=prepared_at,
        closed_at=closed_at,
        violations=sorted(set(violations)),
    )


def append_dual_write_capture_closeout_event(
    path: str | Path,
    event: DualWriteCaptureCloseoutJournalEvent,
) -> Path:
    try:
        assert_dual_write_capture_closeout_event_safe(event)
    except Exception as exc:
        raise DualWriteCaptureCloseoutJournalError("P9Y_JOURNAL_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    events = read_dual_write_capture_closeout_journal(target)
    for existing in events:
        if existing.event_id != event.event_id:
            continue
        if existing.output_fingerprint != event.output_fingerprint:
            raise DualWriteCaptureCloseoutJournalError(
                "P9Y_JOURNAL_IDEMPOTENCY_CONFLICT"
            )
        return target
    _assert_chain_link(events, event)
    _assert_step_allowed(events, event)

    from backend.portfolio.factor_candidate_dual_write_capture_closeout_export import (
        export_dual_write_capture_closeout_event_json,
    )

    entry = export_dual_write_capture_closeout_event_json(event)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
        handle.flush()
        try:
            import os

            os.fsync(handle.fileno())
        except OSError:
            pass
    return target


def _assert_chain_link(
    events: list[DualWriteCaptureCloseoutJournalEvent],
    event: DualWriteCaptureCloseoutJournalEvent,
) -> None:
    if not events:
        if event.sequence_index != 0 or event.previous_event_id is not None:
            raise DualWriteCaptureCloseoutJournalError("P9Y_JOURNAL_CHAIN_BROKEN")
        return
    last = events[-1]
    if event.sequence_index != last.sequence_index + 1:
        raise DualWriteCaptureCloseoutJournalError("P9Y_JOURNAL_SEQUENCE_GAP")
    if event.previous_event_id != last.event_id:
        raise DualWriteCaptureCloseoutJournalError("P9Y_JOURNAL_CHAIN_BROKEN")
    if event.closeout_id != last.closeout_id or event.binding != last.binding:
        raise DualWriteCaptureCloseoutJournalError("P9Y_JOURNAL_BINDING_DRIFT")


def _assert_step_allowed(
    events: list[DualWriteCaptureCloseoutJournalEvent],
    event: DualWriteCaptureCloseoutJournalEvent,
) -> None:
    if not events:
        if event.event_type is not DualWriteCaptureCloseoutEventType.PREPARED:
            raise DualWriteCaptureCloseoutJournalError("P9Y_ORPHAN_CLOSED")
        return
    state = derive_dual_write_capture_closeout_state(events)
    if state.violations:
        raise DualWriteCaptureCloseoutJournalError(state.violations[0])
    if state.closed_at is not None:
        raise DualWriteCaptureCloseoutJournalError("P9Y_EVENT_AFTER_CLOSED")
    if event.event_type is not DualWriteCaptureCloseoutEventType.CLOSED:
        raise DualWriteCaptureCloseoutJournalError("P9Y_CLOSED_REQUIRED")
