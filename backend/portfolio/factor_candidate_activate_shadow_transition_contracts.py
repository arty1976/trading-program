"""P9S single-operator apply contracts and secret-safe boundaries."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ACTIVATE_SHADOW_FALSE_FLAG_KEYS,
    PRODUCTION_GOVERNANCE_MODE,
    RESULTING_OUTPUT_MODE,
    RESULTING_STATE,
    ShadowActivationTransitionApplyEvidence,
    ShadowActivationTransitionApplyStatus,
    activate_shadow_transition_apply_fingerprint,
)
from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingActivationGovernanceMode,
    RankingRolloutActivationTransitionEvidence,
    SingleOperatorTwoStepActivationProof,
    single_operator_two_step_proof_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_contracts import (
    assert_shadow_activation_authorized,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    ShadowActivationAuthorizationEvidence,
)


class ShadowActivationTransitionContractError(RuntimeError):
    """Raised when P9S input or output violates the apply boundary."""


_FALSE_ONLY_FIELDS = set(ACTIVATE_SHADOW_FALSE_FLAG_KEYS)


def assert_activate_shadow_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise ShadowActivationTransitionContractError("P9S_UNSAFE_PAYLOAD") from exc


def assert_activate_shadow_transition_apply_safe(
    evidence: ShadowActivationTransitionApplyEvidence,
) -> None:
    try:
        validated = ShadowActivationTransitionApplyEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_activate_shadow_payload_safe(validated.model_dump(mode="json"))
    except ShadowActivationTransitionContractError:
        raise
    except Exception as exc:
        raise ShadowActivationTransitionContractError("P9S_EVIDENCE_UNSAFE") from exc
    if (
        activate_shadow_transition_apply_fingerprint(evidence)
        != evidence.output_fingerprint
    ):
        raise ShadowActivationTransitionContractError("P9S_OUTPUT_FINGERPRINT_MISMATCH")
    if evidence.network_calls or any(
        getattr(evidence, key) for key in ACTIVATE_SHADOW_FALSE_FLAG_KEYS
    ):
        raise ShadowActivationTransitionContractError("P9S_NO_SUBMIT_VIOLATION")


def assert_shadow_activation_applied(
    evidence: ShadowActivationTransitionApplyEvidence,
) -> None:
    """Downstream guard: SHADOW_ACTIVE, applied by one principal in two steps."""
    assert_activate_shadow_transition_apply_safe(evidence)
    if (
        evidence.status
        is not ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED
    ):
        raise ShadowActivationTransitionContractError("P9S_NOT_APPLIED")
    if evidence.governance_mode is not PRODUCTION_GOVERNANCE_MODE:
        raise ShadowActivationTransitionContractError("P9S_GOVERNANCE_MODE_INVALID")
    if evidence.apply_operator_principal_id != evidence.designated_operator_principal_id:
        raise ShadowActivationTransitionContractError("P9S_PRINCIPAL_MISMATCH")
    if evidence.applied_transition_id is None:
        raise ShadowActivationTransitionContractError("P9S_APPLIED_CRAT_MISSING")
    if evidence.resulting_activation_state is not RESULTING_STATE:
        raise ShadowActivationTransitionContractError("P9S_RESULTING_STATE_INVALID")
    if evidence.resulting_output_mode is not RESULTING_OUTPUT_MODE:
        raise ShadowActivationTransitionContractError("P9S_RESULTING_OUTPUT_INVALID")


def assert_single_operator_activate_shadow_transition(
    transition: RankingRolloutActivationTransitionEvidence,
) -> None:
    """The P8U row P9S appended must be single-operator, co-operator-free v2."""
    if transition.action is not RankingActivationAction.ACTIVATE_SHADOW:
        raise ShadowActivationTransitionContractError("P9S_TRANSITION_ACTION_INVALID")
    if transition.schema_version != "p8u.v2":
        raise ShadowActivationTransitionContractError("P9S_TRANSITION_SCHEMA_INVALID")
    if (
        transition.governance_mode
        is not RankingActivationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
    ):
        raise ShadowActivationTransitionContractError("P9S_TRANSITION_GOVERNANCE_INVALID")
    if transition.co_operator_action is not None:
        raise ShadowActivationTransitionContractError("P9S_CO_OPERATOR_FORBIDDEN")
    if transition.governance_proof is None:
        raise ShadowActivationTransitionContractError("P9S_GOVERNANCE_PROOF_MISSING")
    if not transition.operator_action.operator_principal_id:
        raise ShadowActivationTransitionContractError("P9S_OPERATOR_PRINCIPAL_MISSING")
    assert_single_operator_two_step_proof_safe(transition.governance_proof)
    if (
        transition.operator_action.operator_principal_id
        != transition.governance_proof.designated_operator_principal_id
    ):
        raise ShadowActivationTransitionContractError("P9S_PRINCIPAL_MISMATCH")


def assert_single_operator_two_step_proof_safe(
    proof: SingleOperatorTwoStepActivationProof,
) -> None:
    try:
        validated = SingleOperatorTwoStepActivationProof.model_validate(
            proof.model_dump(mode="python")
        )
    except Exception as exc:
        raise ShadowActivationTransitionContractError("P9S_PROOF_UNSAFE") from exc
    if single_operator_two_step_proof_fingerprint(validated) != proof.proof_fingerprint:
        raise ShadowActivationTransitionContractError("P9S_PROOF_FINGERPRINT_MISMATCH")
    if proof.initiate_action_id == proof.confirm_action_id:
        raise ShadowActivationTransitionContractError("P9S_PROOF_ACTIONS_NOT_DISTINCT")
    if not proof.designated_operator_principal_id.strip():
        raise ShadowActivationTransitionContractError("P9S_PROOF_PRINCIPAL_MISSING")


def activate_shadow_authorization_from_document(
    document: dict[str, Any],
) -> ShadowActivationAuthorizationEvidence:
    """Accept only a currently authorized P9R SHAE evidence as the P9S source."""
    try:
        assert_activate_shadow_payload_safe(document)
        evidence = ShadowActivationAuthorizationEvidence.model_validate(
            document.get("shadow_activation_authorization", document)
        )
        assert_shadow_activation_authorized(evidence)
        return evidence
    except ShadowActivationTransitionContractError:
        raise
    except Exception as exc:
        raise ShadowActivationTransitionContractError("P9S_NOT_AUTHORIZED") from exc


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P9S permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
