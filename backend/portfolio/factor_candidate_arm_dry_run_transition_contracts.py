"""P9N no-submit and secret-safe ARM_DRY_RUN transition-apply contracts."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_contracts import (
    assert_new_rollout_start_authorization_safe,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_models import (
    ArmDryRunTransitionApplyEvidence,
    ArmDryRunTransitionApplyStatus,
    arm_dry_run_transition_apply_fingerprint,
)


class CandidateArmDryRunTransitionContractError(RuntimeError):
    """Raised when P9N input or output violates a transition-apply boundary."""


# P9N is allowed to set transition_applied / arm_dry_run_applied / dry_run_armed
# only for the one P8U ARM_DRY_RUN CRAT. Every broader rollout, shadow, ranking,
# target-weight, rollback, and order permission remains false.
_FALSE_ONLY_FIELDS = {
    "rollout_started",
    "shadow_activated",
    "activation_applied",
    "ranking_application_allowed",
    "ranking_replacement_allowed",
    "candidate_selection_replacement_allowed",
    "adopted_ranking_authoritative",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "target_order_path_allowed",
    "oms_submit_allowed",
    "broker_order_allowed",
    "kis_path_allowed",
    "rollback_executed",
    "rollback_execution_allowed",
    "virtual_execution_allowed",
    "order_submission_allowed",
    "signing_allowed",
    "cash_order_allowed",
    "submitted",
    "order_endpoint_called",
    "signing_endpoint_called",
    "cash_order_endpoint_called",
    "oms_submit_attempted",
    "live_auto_enabled",
    "kis_real_order_enabled",
    "paper_order_allowed",
    "oms_draft_allowed",
}


def assert_arm_dry_run_transition_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise CandidateArmDryRunTransitionContractError("P9N_UNSAFE_PAYLOAD") from exc


def arm_dry_run_transition_authorization_from_document(
    document: dict[str, Any],
) -> NewRolloutStartAuthorizationEvidence:
    """Parse and safety-check a P9M authorization export as the P9N source.

    Current authorization is intentionally re-derived by P9N preflight from the
    complete NSAA journal and fresh P9L/P8U sources. A PENDING / REJECTED /
    WITHDRAWN / EXPIRED evidence can therefore be parsed safely and then blocked
    without mutating the P8U journal.
    """
    try:
        evidence = NewRolloutStartAuthorizationEvidence.model_validate(
            document.get("new_rollout_start_authorization", document)
        )
    except Exception as exc:
        raise CandidateArmDryRunTransitionContractError(
            "P9N_AUTHORIZATION_SOURCE_UNSAFE"
        ) from exc
    try:
        assert_new_rollout_start_authorization_safe(evidence)
    except Exception as exc:
        raise CandidateArmDryRunTransitionContractError("P9N_AUTHORIZATION_UNSAFE") from exc
    return evidence


def assert_arm_dry_run_transition_apply_safe(
    evidence: ArmDryRunTransitionApplyEvidence,
) -> None:
    try:
        validated = ArmDryRunTransitionApplyEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_arm_dry_run_transition_payload_safe(validated.model_dump(mode="json"))
    except CandidateArmDryRunTransitionContractError:
        raise
    except Exception as exc:
        raise CandidateArmDryRunTransitionContractError("P9N_EVIDENCE_UNSAFE") from exc
    if (
        arm_dry_run_transition_apply_fingerprint(evidence)
        != evidence.output_fingerprint
    ):
        raise CandidateArmDryRunTransitionContractError(
            "P9N_OUTPUT_FINGERPRINT_MISMATCH"
        )
    if evidence.network_calls or any(getattr(evidence, key) for key in _FALSE_ONLY_FIELDS):
        raise CandidateArmDryRunTransitionContractError("P9N_NO_SUBMIT_VIOLATION")


def assert_arm_dry_run_transition_applied(
    evidence: ArmDryRunTransitionApplyEvidence,
) -> None:
    """Downstream guard: the P8U journal really did advance to DRY_RUN_ARMED."""
    assert_arm_dry_run_transition_apply_safe(evidence)
    if evidence.status is not ArmDryRunTransitionApplyStatus.ARM_DRY_RUN_APPLIED:
        raise CandidateArmDryRunTransitionContractError("P9N_TRANSITION_NOT_APPLIED")
    if not (
        evidence.transition_applied
        and evidence.arm_dry_run_applied
        and evidence.dry_run_armed
    ):
        raise CandidateArmDryRunTransitionContractError("P9N_TRANSITION_NOT_APPLIED")
    if evidence.applied_transition_id is None:
        raise CandidateArmDryRunTransitionContractError("P9N_TRANSITION_NOT_APPLIED")


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P9N permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
