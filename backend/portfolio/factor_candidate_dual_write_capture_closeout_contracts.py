"""P9Y closeout contracts for terminal dual-write capture evidence."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_dual_write_capture_closeout_models import (
    DUAL_WRITE_CAPTURE_CLOSEOUT_FALSE_FLAG_KEYS,
    DualWriteCaptureCloseoutEvidence,
    DualWriteCaptureCloseoutEventType,
    DualWriteCaptureCloseoutJournalEvent,
    DualWriteCaptureCloseoutStatus,
    dual_write_capture_closeout_event_fingerprint,
    dual_write_capture_closeout_fingerprint,
)


class DualWriteCaptureCloseoutContractError(RuntimeError):
    """Raised when P9Y evidence or journal events break the safe boundary."""


_FALSE_ONLY_FIELDS = set(DUAL_WRITE_CAPTURE_CLOSEOUT_FALSE_FLAG_KEYS)


def assert_dual_write_capture_closeout_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise DualWriteCaptureCloseoutContractError("P9Y_UNSAFE_PAYLOAD") from exc


def assert_dual_write_capture_closeout_event_safe(
    event: DualWriteCaptureCloseoutJournalEvent,
) -> None:
    try:
        validated = DualWriteCaptureCloseoutJournalEvent.model_validate(
            event.model_dump(mode="python")
        )
        assert_dual_write_capture_closeout_payload_safe(
            validated.model_dump(mode="json")
        )
    except DualWriteCaptureCloseoutContractError:
        raise
    except Exception as exc:
        raise DualWriteCaptureCloseoutContractError("P9Y_EVENT_UNSAFE") from exc
    if dual_write_capture_closeout_event_fingerprint(event) != event.output_fingerprint:
        raise DualWriteCaptureCloseoutContractError(
            "P9Y_EVENT_FINGERPRINT_MISMATCH"
        )
    if event.network_calls != 0:
        raise DualWriteCaptureCloseoutContractError("P9Y_NETWORK_CALL_VIOLATION")


def assert_dual_write_capture_closeout_safe(
    evidence: DualWriteCaptureCloseoutEvidence,
) -> None:
    try:
        validated = DualWriteCaptureCloseoutEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_dual_write_capture_closeout_payload_safe(
            validated.model_dump(mode="json")
        )
    except DualWriteCaptureCloseoutContractError:
        raise
    except Exception as exc:
        raise DualWriteCaptureCloseoutContractError("P9Y_EVIDENCE_UNSAFE") from exc
    if dual_write_capture_closeout_fingerprint(evidence) != evidence.output_fingerprint:
        raise DualWriteCaptureCloseoutContractError(
            "P9Y_OUTPUT_FINGERPRINT_MISMATCH"
        )
    if evidence.network_calls or any(
        getattr(evidence, key) for key in DUAL_WRITE_CAPTURE_CLOSEOUT_FALSE_FLAG_KEYS
    ):
        raise DualWriteCaptureCloseoutContractError("P9Y_MUTATION_PATH_VIOLATION")


def assert_dual_write_capture_closed(
    evidence: DualWriteCaptureCloseoutEvidence,
) -> None:
    assert_dual_write_capture_closeout_safe(evidence)
    if evidence.status is not DualWriteCaptureCloseoutStatus.CLOSED:
        raise DualWriteCaptureCloseoutContractError("P9Y_NOT_CLOSED")
    required = (
        evidence.authorization_valid_at_applied_at,
        evidence.p9x_verified_replayed,
        evidence.p9w_applied_replayed,
        evidence.p9v_authorization_replayed,
        evidence.p9u_readiness_replayed,
        evidence.p8u_live_state_replayed,
        evidence.p8v_artifacts_replayed,
        evidence.p8w_capture_manifest_replayed,
        evidence.p5c_capture_identity_replayed,
        evidence.authorization_reuse_checked,
    )
    if not all(required):
        raise DualWriteCaptureCloseoutContractError("P9Y_CLOSEOUT_INCOMPLETE")
    if evidence.authorization_reuse_conflict_detected:
        raise DualWriteCaptureCloseoutContractError("P9Y_AUTHORIZATION_REUSE_CONFLICT")


def assert_dual_write_capture_closeout_journal_closed(
    events: list[DualWriteCaptureCloseoutJournalEvent],
) -> None:
    if len(events) != 2:
        raise DualWriteCaptureCloseoutContractError("P9Y_JOURNAL_REQUIRES_TWO_EVENTS")
    if events[0].event_type is not DualWriteCaptureCloseoutEventType.PREPARED:
        raise DualWriteCaptureCloseoutContractError("P9Y_PREPARED_REQUIRED")
    if events[1].event_type is not DualWriteCaptureCloseoutEventType.CLOSED:
        raise DualWriteCaptureCloseoutContractError("P9Y_CLOSED_REQUIRED")
    if events[0].closeout_id != events[1].closeout_id:
        raise DualWriteCaptureCloseoutContractError("P9Y_CLOSEOUT_ID_DRIFT")
    if events[0].binding != events[1].binding:
        raise DualWriteCaptureCloseoutContractError("P9Y_CLOSEOUT_BINDING_DRIFT")
    if events[1].previous_event_id != events[0].event_id:
        raise DualWriteCaptureCloseoutContractError("P9Y_JOURNAL_CHAIN_BROKEN")


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P9Y permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
