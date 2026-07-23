"""P9W apply contracts for authorized local dual-write capture."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_dual_write_capture_apply_models import (
    DUAL_WRITE_CAPTURE_APPLY_FALSE_FLAG_KEYS,
    DualWriteCaptureApplyBinding,
    DualWriteCaptureApplyEvidence,
    DualWriteCaptureApplyEventType,
    DualWriteCaptureApplyJournalEvent,
    DualWriteCaptureApplyStatus,
    dual_write_capture_apply_binding_fingerprint,
    dual_write_capture_apply_event_fingerprint,
    dual_write_capture_apply_fingerprint,
)


class DualWriteCaptureApplyContractError(RuntimeError):
    """Raised when P9W apply data violates the safety boundary."""


_FALSE_ONLY_FIELDS = set(DUAL_WRITE_CAPTURE_APPLY_FALSE_FLAG_KEYS)


def assert_dual_write_capture_apply_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise DualWriteCaptureApplyContractError("P9W_UNSAFE_PAYLOAD") from exc


def assert_dual_write_capture_apply_binding_safe(
    binding: DualWriteCaptureApplyBinding,
) -> None:
    try:
        validated = DualWriteCaptureApplyBinding.model_validate(
            binding.model_dump(mode="python")
        )
        assert_dual_write_capture_apply_payload_safe(validated.model_dump(mode="json"))
    except DualWriteCaptureApplyContractError:
        raise
    except Exception as exc:
        raise DualWriteCaptureApplyContractError("P9W_BINDING_UNSAFE") from exc
    if dual_write_capture_apply_binding_fingerprint(binding) != binding.output_fingerprint:
        raise DualWriteCaptureApplyContractError("P9W_BINDING_FINGERPRINT_MISMATCH")


def assert_dual_write_capture_apply_event_safe(
    event: DualWriteCaptureApplyJournalEvent,
) -> None:
    try:
        validated = DualWriteCaptureApplyJournalEvent.model_validate(
            event.model_dump(mode="python")
        )
        assert_dual_write_capture_apply_payload_safe(validated.model_dump(mode="json"))
    except DualWriteCaptureApplyContractError:
        raise
    except Exception as exc:
        raise DualWriteCaptureApplyContractError("P9W_EVENT_UNSAFE") from exc
    if dual_write_capture_apply_event_fingerprint(event) != event.output_fingerprint:
        raise DualWriteCaptureApplyContractError("P9W_EVENT_FINGERPRINT_MISMATCH")
    if event.network_calls != 0:
        raise DualWriteCaptureApplyContractError("P9W_NETWORK_CALLS_NONZERO")
    if event.event_type is DualWriteCaptureApplyEventType.APPLIED:
        if event.capture_id is None or event.comparison_report_id is None:
            raise DualWriteCaptureApplyContractError("P9W_APPLIED_EVENT_INCOMPLETE")


def assert_dual_write_capture_apply_safe(
    evidence: DualWriteCaptureApplyEvidence,
) -> None:
    try:
        validated = DualWriteCaptureApplyEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_dual_write_capture_apply_payload_safe(validated.model_dump(mode="json"))
    except DualWriteCaptureApplyContractError:
        raise
    except Exception as exc:
        raise DualWriteCaptureApplyContractError("P9W_EVIDENCE_UNSAFE") from exc
    if dual_write_capture_apply_fingerprint(evidence) != evidence.output_fingerprint:
        raise DualWriteCaptureApplyContractError("P9W_OUTPUT_FINGERPRINT_MISMATCH")
    if evidence.network_calls or any(
        getattr(evidence, key) for key in DUAL_WRITE_CAPTURE_APPLY_FALSE_FLAG_KEYS
    ):
        raise DualWriteCaptureApplyContractError("P9W_ORDER_PATH_VIOLATION")


def assert_dual_write_capture_applied(
    evidence: DualWriteCaptureApplyEvidence,
) -> None:
    assert_dual_write_capture_apply_safe(evidence)
    if evidence.status is not DualWriteCaptureApplyStatus.DUAL_WRITE_CAPTURE_APPLIED:
        raise DualWriteCaptureApplyContractError("P9W_NOT_APPLIED")
    required = (
        evidence.authorization_valid_at_apply,
        evidence.authorization_replay_verified,
        evidence.p9u_readiness_verified,
        evidence.p9t_close_verified,
        evidence.live_activation_verified,
        evidence.capture_prerequisites_verified,
        evidence.input_verified,
        evidence.artifact_replay_verified,
        evidence.capture_applied,
        evidence.dual_write_capture_completed,
        evidence.legacy_selection_unchanged,
    )
    if not all(required):
        raise DualWriteCaptureApplyContractError("P9W_APPLY_NOT_VERIFIED")
    if evidence.apply_operator_principal_id != evidence.designated_operator_principal_id:
        raise DualWriteCaptureApplyContractError("P9W_PRINCIPAL_MISMATCH")


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P9W permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
