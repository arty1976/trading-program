"""P8V no-replacement and secret-safe dual-write contracts."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    ShadowDailyComparisonReport,
    ShadowRankingOutputRecord,
    shadow_daily_comparison_fingerprint,
    shadow_ranking_output_fingerprint,
)


class CandidateShadowDualwriteContractError(RuntimeError):
    """Raised when P8V input or output violates a dual-write boundary."""


# Dual-write records and comparison reports never authorise replacing the
# production candidate selection or any downstream submit path. These fields
# must remain false everywhere in a payload.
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


def assert_shadow_dualwrite_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise CandidateShadowDualwriteContractError("P8V_UNSAFE_PAYLOAD") from exc


def assert_shadow_ranking_output_safe(record: ShadowRankingOutputRecord) -> None:
    _revalidate(ShadowRankingOutputRecord, record)
    if shadow_ranking_output_fingerprint(record) != record.output_fingerprint:
        raise CandidateShadowDualwriteContractError("P8V_OUTPUT_FINGERPRINT_MISMATCH")
    _assert_flags_false(record)


def assert_shadow_daily_comparison_safe(report: ShadowDailyComparisonReport) -> None:
    _revalidate(ShadowDailyComparisonReport, report)
    if shadow_daily_comparison_fingerprint(report) != report.output_fingerprint:
        raise CandidateShadowDualwriteContractError("P8V_OUTPUT_FINGERPRINT_MISMATCH")
    _assert_flags_false(report)


def _revalidate(model_type, instance) -> None:
    try:
        validated = model_type.model_validate(instance.model_dump(mode="python"))
        assert_shadow_dualwrite_payload_safe(validated.model_dump(mode="json"))
    except CandidateShadowDualwriteContractError:
        raise
    except Exception as exc:
        raise CandidateShadowDualwriteContractError("P8V_EVIDENCE_UNSAFE") from exc


def _assert_flags_false(instance) -> None:
    if any(
        (
            instance.network_calls,
            instance.virtual_execution_allowed,
            instance.order_submission_allowed,
            instance.hashkey_allowed,
            instance.signing_allowed,
            instance.cash_order_allowed,
            instance.oms_submit_allowed,
            instance.submitted,
            instance.order_endpoint_called,
            instance.signing_endpoint_called,
            instance.cash_order_endpoint_called,
            instance.oms_submit_attempted,
            instance.live_auto_enabled,
            instance.kis_real_order_enabled,
            instance.ranking_application_allowed,
            instance.ranking_replacement_allowed,
            instance.candidate_selection_replacement_allowed,
            instance.adopted_ranking_authoritative,
            instance.target_weight_replacement_allowed,
            instance.order_intent_allowed,
            instance.paper_order_allowed,
            instance.oms_draft_allowed,
            instance.rollback_execution_allowed,
        )
    ):
        raise CandidateShadowDualwriteContractError("P8V_NO_SUBMIT_VIOLATION")


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P8V permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
