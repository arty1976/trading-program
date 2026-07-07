"""P8U source-parsing, no-replacement, and secret-safe activation contracts."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationTransitionEvidence,
    ranking_activation_transition_fingerprint,
)
from backend.portfolio.factor_candidate_ranking_rollout_contracts import (
    assert_ranking_rollout_gate_safe,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
    CandidateRankingRolloutStatus,
)


class CandidateRankingActivationContractError(RuntimeError):
    """Raised when P8U input or output violates an activation boundary."""


# The activation machine never authorises replacing the production candidate
# selection, making the adopted ranking authoritative, or any downstream submit
# path. These permission fields must remain false everywhere in a payload,
# including inside the embedded P8T promotion-gate source document.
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


def assert_ranking_activation_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise CandidateRankingActivationContractError("P8U_UNSAFE_PAYLOAD") from exc


def ranking_activation_p8t_gate_from_document(
    document: dict[str, Any],
) -> CandidateRankingRolloutGateEvidence:
    try:
        assert_ranking_activation_payload_safe(document)
        gate = CandidateRankingRolloutGateEvidence.model_validate(
            document.get("candidate_ranking_rollout_gate", document)
        )
        assert_ranking_rollout_gate_safe(gate)
        return gate
    except CandidateRankingActivationContractError:
        raise
    except Exception as exc:
        raise CandidateRankingActivationContractError("P8U_P8T_SOURCE_UNSAFE") from exc


def assert_ranking_activation_gate_ready(
    gate: CandidateRankingRolloutGateEvidence,
) -> None:
    assert_ranking_rollout_gate_safe(gate)
    if gate.status is not CandidateRankingRolloutStatus.RANKING_ROLLOUT_READY_CANDIDATE:
        raise CandidateRankingActivationContractError("P8U_SOURCE_GATE_NOT_READY")


def assert_ranking_activation_transition_safe(
    evidence: RankingRolloutActivationTransitionEvidence,
) -> None:
    try:
        validated = RankingRolloutActivationTransitionEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_ranking_activation_payload_safe(validated.model_dump(mode="json"))
    except CandidateRankingActivationContractError:
        raise
    except Exception as exc:
        raise CandidateRankingActivationContractError("P8U_EVIDENCE_UNSAFE") from exc
    if ranking_activation_transition_fingerprint(evidence) != evidence.output_fingerprint:
        raise CandidateRankingActivationContractError("P8U_OUTPUT_FINGERPRINT_MISMATCH")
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
            evidence.ranking_application_allowed,
            evidence.ranking_replacement_allowed,
            evidence.candidate_selection_replacement_allowed,
            evidence.adopted_ranking_authoritative,
            evidence.target_weight_replacement_allowed,
            evidence.order_intent_allowed,
            evidence.paper_order_allowed,
            evidence.oms_draft_allowed,
            evidence.rollback_execution_allowed,
        )
    ):
        raise CandidateRankingActivationContractError("P8U_NO_SUBMIT_VIOLATION")


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P8U permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
