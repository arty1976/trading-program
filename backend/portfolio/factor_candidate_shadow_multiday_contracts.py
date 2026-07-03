"""P8P fail-closed safety and replay contracts."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_shadow_contracts import (
    assert_candidate_shadow_safe,
)
from backend.portfolio.factor_candidate_shadow_multiday_models import (
    CandidateShadowMultidayEvidence,
    candidate_shadow_multiday_fingerprint,
)


class CandidateShadowMultidayContractError(RuntimeError):
    """Raised when P8P evidence is unsafe or internally inconsistent."""


def assert_candidate_shadow_multiday_payload_safe(value: Any) -> None:
    try:
        assert_candidate_shadow_safe(value, path="p8p")
    except Exception as exc:
        raise CandidateShadowMultidayContractError("P8P_UNSAFE_PAYLOAD") from exc


def assert_candidate_shadow_multiday_safe(
    evidence: CandidateShadowMultidayEvidence,
) -> None:
    try:
        validated = CandidateShadowMultidayEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_candidate_shadow_multiday_payload_safe(validated.model_dump(mode="json"))
    except CandidateShadowMultidayContractError:
        raise
    except Exception as exc:
        raise CandidateShadowMultidayContractError("P8P_EVIDENCE_UNSAFE") from exc
    if candidate_shadow_multiday_fingerprint(evidence) != evidence.output_fingerprint:
        raise CandidateShadowMultidayContractError("P8P_OUTPUT_FINGERPRINT_MISMATCH")
    if any(
        (
            evidence.network_calls,
            evidence.virtual_execution_allowed,
            evidence.order_submission_allowed,
            evidence.hashkey_allowed,
            evidence.signing_allowed,
            evidence.cash_order_allowed,
            evidence.oms_submit_allowed,
            evidence.submitted,
            evidence.order_endpoint_called,
            evidence.signing_endpoint_called,
            evidence.cash_order_endpoint_called,
            evidence.oms_submit_attempted,
            evidence.live_auto_enabled,
            evidence.kis_real_order_enabled,
            evidence.candidate_ranking_apply_allowed,
            evidence.target_weight_generation_allowed,
            evidence.order_intent_generation_allowed,
            evidence.paper_order_generation_allowed,
            evidence.oms_draft_generation_allowed,
        )
    ):
        raise CandidateShadowMultidayContractError("P8P_EXECUTION_FLAG_FORBIDDEN")
