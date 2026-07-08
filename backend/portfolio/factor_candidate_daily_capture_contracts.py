"""P8X no-replacement and secret-safe monitoring-summary contracts."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_daily_capture_models import (
    DailyCaptureMonitoringSummary,
    daily_capture_monitoring_fingerprint,
)


class CandidateDailyCaptureContractError(RuntimeError):
    """Raised when P8X input or output violates a monitoring boundary."""


_FALSE_ONLY_FIELDS = {
    "ranking_application_allowed",
    "ranking_replacement_allowed",
    "candidate_selection_replacement_allowed",
    "adopted_ranking_authoritative",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "paper_order_allowed",
    "oms_draft_allowed",
    "kis_path_allowed",
    "rollback_execution_allowed",
}


def assert_daily_capture_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise CandidateDailyCaptureContractError("P8X_UNSAFE_PAYLOAD") from exc


def assert_daily_capture_monitoring_safe(
    summary: DailyCaptureMonitoringSummary,
) -> None:
    try:
        validated = DailyCaptureMonitoringSummary.model_validate(
            summary.model_dump(mode="python")
        )
        assert_daily_capture_payload_safe(validated.model_dump(mode="json"))
    except CandidateDailyCaptureContractError:
        raise
    except Exception as exc:
        raise CandidateDailyCaptureContractError("P8X_EVIDENCE_UNSAFE") from exc
    if daily_capture_monitoring_fingerprint(summary) != summary.output_fingerprint:
        raise CandidateDailyCaptureContractError("P8X_OUTPUT_FINGERPRINT_MISMATCH")
    if any(
        (
            summary.network_calls,
            summary.virtual_execution_allowed,
            summary.order_submission_allowed,
            summary.hashkey_allowed,
            summary.signing_allowed,
            summary.cash_order_allowed,
            summary.oms_submit_allowed,
            summary.submitted,
            summary.order_endpoint_called,
            summary.signing_endpoint_called,
            summary.cash_order_endpoint_called,
            summary.oms_submit_attempted,
            summary.live_auto_enabled,
            summary.kis_real_order_enabled,
            summary.kis_path_allowed,
            summary.ranking_application_allowed,
            summary.ranking_replacement_allowed,
            summary.candidate_selection_replacement_allowed,
            summary.adopted_ranking_authoritative,
            summary.target_weight_replacement_allowed,
            summary.order_intent_allowed,
            summary.paper_order_allowed,
            summary.oms_draft_allowed,
            summary.rollback_execution_allowed,
        )
    ):
        raise CandidateDailyCaptureContractError("P8X_NO_SUBMIT_VIOLATION")


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P8X permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
