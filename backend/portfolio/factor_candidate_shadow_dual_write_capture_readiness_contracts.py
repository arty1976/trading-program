"""P9U fail-closed capture-readiness contracts.

Nothing here executes capture. The P8V/P8W capture prerequisites are validated
read-only against the *real* P8V/P8W schema constants and comparison-policy model,
and are bound to the exact P9S ``ACTIVATE_SHADOW`` CRAT that the fresh P9T close and
the live P8U head agree on. A missing or invalid prerequisite returns BLOCKED with
deterministic reasons; it never silently opens an executable capture path.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    PRODUCTION_GOVERNANCE_MODE,
    ShadowActivationTransitionApplyEvidence,
    ShadowActivationTransitionApplyStatus,
)
from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_dualwrite_capture_models import (
    CANDIDATE_DUALWRITE_CAPTURE_SCHEMA_VERSION,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_models import (
    ShadowActivationTransitionPersistenceStatus,
    StoredShadowActivationTransitionApply,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    CAPTURE_READINESS_FALSE_FLAG_KEYS,
    REQUIRED_ACTIVATION_STATE,
    REQUIRED_OUTPUT_MODE,
    SHADOW_DUAL_WRITE_CAPTURE_READINESS_SCHEMA_VERSION,
    DualWriteCapturePrerequisites,
    ShadowDualWriteCaptureReadinessEvidence,
    ShadowDualWriteCaptureReadinessLineageEntry,
    ShadowDualWriteCaptureReadinessLineageType,
    ShadowDualWriteCaptureReadinessObservation,
    ShadowDualWriteCaptureReadinessReview,
    ShadowDualWriteCaptureReadinessStatus,
    shadow_activation_apply_carry_through,
    shadow_dual_write_capture_readiness_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_review_rules import (
    ShadowDualWriteCaptureReadinessReviewPolicy,
    derive_shadow_dual_write_capture_readiness_status,
)


class ShadowDualWriteCaptureReadinessContractError(RuntimeError):
    """Raised when a P9U input or persisted row violates the readiness boundary."""


_FALSE_ONLY_FIELDS = set(CAPTURE_READINESS_FALSE_FLAG_KEYS)

CODE_P9T_MISSING = "P9U_P9T_SOURCE_MISSING"
CODE_P9T_BLOCKED = "P9U_P9T_CLOSE_BLOCKED"
CODE_P9T_DISPUTED = "P9U_P9T_CLOSE_DISPUTED"
CODE_NOT_APPLIED = "P9U_ACTIVATE_SHADOW_NOT_APPLIED"
CODE_LIVE_MISSING = "P9U_LIVE_JOURNAL_MISSING"
CODE_LIVE_NOT_SHADOW_ACTIVE = "P9U_LIVE_STATE_NOT_SHADOW_ACTIVE"
CODE_LIVE_OUTPUT_NOT_DUAL_WRITE = "P9U_LIVE_OUTPUT_NOT_DUAL_WRITE_SHADOW"
CODE_HEAD_NOT_APPLIED_CRAT = "P9U_LIVE_HEAD_NOT_APPLIED_CRAT"
CODE_APPLIED_NOT_CURRENT_HEAD = "P9U_APPLIED_TRANSITION_NOT_CURRENT_HEAD"
CODE_LIVE_FORK = "P9U_LIVE_FORK_DETECTED"
CODE_GOVERNANCE_MISMATCH = "P9U_GOVERNANCE_MISMATCH"
CODE_SOURCE_GATE_MISMATCH = "P9U_SOURCE_GATE_MISMATCH"
CODE_CAPTURE_PREREQ_MISSING = "P9U_CAPTURE_PREREQUISITE_MISSING"
CODE_CAPTURE_CONTRACT_UNAVAILABLE = "P9U_CAPTURE_CONTRACT_UNAVAILABLE"
CODE_CAPTURE_SCHEMA_INVALID = "P9U_CAPTURE_SCHEMA_INVALID"
CODE_CAPTURE_POLICY_INVALID = "P9U_CAPTURE_POLICY_INVALID"
CODE_CAPTURE_BINDING_MISMATCH = "P9U_CAPTURE_BINDING_MISMATCH"
CODE_LINEAGE_INCOMPLETE = "P9U_LINEAGE_INCOMPLETE"
CODE_READY = "P9U_DUAL_WRITE_CAPTURE_READY_CANDIDATE"


def assert_shadow_dual_write_capture_readiness_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise ShadowDualWriteCaptureReadinessContractError(
            "P9U_UNSAFE_PAYLOAD"
        ) from exc


def assert_shadow_dual_write_capture_readiness_persistable(
    evidence: ShadowDualWriteCaptureReadinessEvidence,
) -> None:
    try:
        validated = ShadowDualWriteCaptureReadinessEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_shadow_dual_write_capture_readiness_payload_safe(
            validated.model_dump(mode="json")
        )
    except ShadowDualWriteCaptureReadinessContractError:
        raise
    except Exception as exc:
        raise ShadowDualWriteCaptureReadinessContractError(
            "P9U_EVIDENCE_UNSAFE"
        ) from exc
    if (
        shadow_dual_write_capture_readiness_fingerprint(evidence)
        != evidence.output_fingerprint
    ):
        raise ShadowDualWriteCaptureReadinessContractError(
            "P9U_EVIDENCE_FINGERPRINT_MISMATCH"
        )
    if evidence.network_calls != 0:
        raise ShadowDualWriteCaptureReadinessContractError("P9U_NETWORK_CALLS_NONZERO")
    for key in CAPTURE_READINESS_FALSE_FLAG_KEYS:
        if getattr(evidence, key, False) is not False:
            raise ShadowDualWriteCaptureReadinessContractError(
                "P9U_NO_EXECUTION_VIOLATION"
            )


def validate_capture_prerequisites(
    prerequisites: DualWriteCapturePrerequisites | None,
    *,
    applied_transition_id: str | None,
    source_gate_id: str | None,
    adoption_id: str | None,
    policy_fingerprint: str | None,
) -> tuple[bool, bool, bool, list[str]]:
    """Read-only validation of a future capture plan against the real P8V/P8W contracts.

    Returns ``(contract_verified, schema_verified, policy_verified, codes)``. Performs
    no capture execution, writes no dataset, and appends no manifest.
    """
    codes: list[str] = []
    if prerequisites is None:
        return False, False, False, [CODE_CAPTURE_PREREQ_MISSING]

    # The capture contract is only "available" when the real P8V/P8W schema constants
    # exist. If they were removed, fail closed rather than inventing a capture path.
    if not (
        CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION
        and CANDIDATE_DUALWRITE_CAPTURE_SCHEMA_VERSION
    ):
        return False, False, False, [CODE_CAPTURE_CONTRACT_UNAVAILABLE]
    contract_verified = True

    schema_verified = (
        prerequisites.shadow_output_schema_version
        == CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION
        and prerequisites.comparison_schema_version
        == CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION
        and prerequisites.capture_schema_version
        == CANDIDATE_DUALWRITE_CAPTURE_SCHEMA_VERSION
    )
    if not schema_verified:
        codes.append(CODE_CAPTURE_SCHEMA_INVALID)

    binding_ok = (
        applied_transition_id is not None
        and prerequisites.bound_activation_transition_id == applied_transition_id
        and prerequisites.bound_source_gate_id == source_gate_id
        and prerequisites.bound_adoption_id == adoption_id
        and prerequisites.bound_policy_fingerprint == policy_fingerprint
    )
    if not binding_ok:
        codes.append(CODE_CAPTURE_BINDING_MISMATCH)

    policy_verified = (
        binding_ok
        and prerequisites.minimum_observation_count >= 1
        and bool(prerequisites.capture_policy_fingerprint)
    )
    if not policy_verified and CODE_CAPTURE_BINDING_MISMATCH not in codes:
        codes.append(CODE_CAPTURE_POLICY_INVALID)

    return contract_verified, schema_verified, policy_verified, codes


def build_dual_write_capture_readiness_observation(
    stored_p9t: StoredShadowActivationTransitionApply,
    prerequisites: DualWriteCapturePrerequisites | None,
    *,
    current_source_gate: Any | None = None,
) -> tuple[ShadowDualWriteCaptureReadinessObservation, list[str]]:
    codes: list[str] = []
    sate = stored_p9t.evidence
    live = stored_p9t.live

    close_status = stored_p9t.evidence_status
    p9t_blocked = (
        close_status
        is ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_CLOSE_BLOCKED
    )
    source_disputed = (
        close_status
        is ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_CLOSE_DISPUTED
    )
    p9t_close_verified = not p9t_blocked
    if p9t_blocked:
        codes.append(CODE_P9T_BLOCKED)
    if source_disputed:
        codes.append(CODE_P9T_DISPUTED)

    applied = (
        sate.status
        is ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED
    )
    if not applied:
        codes.append(CODE_NOT_APPLIED)

    # Independent live-state verification -- a clean P9T close alone is insufficient.
    if not live.live_lineage_supplied:
        codes.append(CODE_LIVE_MISSING)
    elif live.live_fork_detected:
        codes.append(CODE_LIVE_FORK)
    else:
        if live.current_activation_state is not REQUIRED_ACTIVATION_STATE:
            codes.append(CODE_LIVE_NOT_SHADOW_ACTIVE)
        if live.current_output_mode is not REQUIRED_OUTPUT_MODE:
            codes.append(CODE_LIVE_OUTPUT_NOT_DUAL_WRITE)
        if (
            sate.applied_transition_id is None
            or live.current_activation_head != sate.applied_transition_id
        ):
            codes.append(CODE_HEAD_NOT_APPLIED_CRAT)
        if not live.applied_transition_is_current_head:
            codes.append(CODE_APPLIED_NOT_CURRENT_HEAD)

    p8u_live_replay_verified = bool(
        live.live_lineage_supplied
        and not live.live_fork_detected
        and live.current_activation_state is REQUIRED_ACTIVATION_STATE
        and live.current_output_mode is REQUIRED_OUTPUT_MODE
        and sate.applied_transition_id is not None
        and live.current_activation_head == sate.applied_transition_id
        and live.applied_transition_is_current_head
        and live.shadow_currently_active
        and live.live_lineage_descends_from_applied_transition
    )

    governance_verified = bool(
        applied
        and stored_p9t.governance_proof is not None
        and sate.governance_mode is PRODUCTION_GOVERNANCE_MODE
        and sate.co_operator_required is False
        and sate.required_real_operator_count == 1
        and sate.same_principal_verified
        and sate.governance_proof_fingerprint is not None
        and stored_p9t.governance_proof.proof_fingerprint
        == sate.governance_proof_fingerprint
        and stored_p9t.governance_proof.designated_operator_principal_id
        == sate.designated_operator_principal_id
    )
    if not governance_verified:
        codes.append(CODE_GOVERNANCE_MISMATCH)

    source_gate_verified = _source_gate_verified(
        stored_p9t, current_source_gate=current_source_gate
    )
    if not source_gate_verified:
        codes.append(CODE_SOURCE_GATE_MISMATCH)

    (
        capture_contract_verified,
        capture_schema_verified,
        capture_policy_verified,
        capture_codes,
    ) = validate_capture_prerequisites(
        prerequisites,
        applied_transition_id=sate.applied_transition_id,
        source_gate_id=sate.source_gate_id,
        adoption_id=sate.adoption_id,
        policy_fingerprint=sate.policy_fingerprint,
    )
    codes.extend(capture_codes)

    lineage_verified = bool(
        applied
        and sate.applied_transition_id is not None
        and stored_p9t.transition_lineage
        and len(stored_p9t.authorization_lineage) >= 2
    )
    if not lineage_verified:
        codes.append(CODE_LINEAGE_INCOMPLETE)

    observation = ShadowDualWriteCaptureReadinessObservation(
        structural_ok=False,
        shadow_activation_close_status=close_status,
        p9t_close_verified=p9t_close_verified,
        p8u_live_replay_verified=p8u_live_replay_verified,
        governance_verified=governance_verified,
        source_gate_verified=source_gate_verified,
        capture_contract_verified=capture_contract_verified,
        capture_schema_verified=capture_schema_verified,
        capture_policy_verified=capture_policy_verified,
        lineage_verified=lineage_verified,
        observed_activation_state=live.current_activation_state,
        observed_output_mode=live.current_output_mode,
        observed_activation_head=live.current_activation_head,
        expected_activation_head=sate.applied_transition_id,
        applied_transition_is_current_head=live.applied_transition_is_current_head,
        shadow_currently_active=live.shadow_currently_active,
        live_lineage_descends_from_transition=(
            live.live_lineage_descends_from_applied_transition
        ),
        live_fork_detected=live.live_fork_detected,
        source_disputed=source_disputed,
    )
    return observation, sorted(set(codes))


def build_dual_write_capture_readiness_evidence(
    stored_p9t: StoredShadowActivationTransitionApply,
    prerequisites: DualWriteCapturePrerequisites | None,
    *,
    evaluated_at: datetime,
    generated_at: datetime,
    current_source_gate: Any | None = None,
    reviews: list[ShadowDualWriteCaptureReadinessReview] | None = None,
    policy: ShadowDualWriteCaptureReadinessReviewPolicy | None = None,
) -> tuple[
    ShadowDualWriteCaptureReadinessEvidence,
    list[ShadowDualWriteCaptureReadinessLineageEntry],
]:
    _aware(evaluated_at, "P9U_EVALUATED_AT_NOT_AWARE")
    _aware(generated_at, "P9U_GENERATED_AT_NOT_AWARE")
    observation, drift_codes = build_dual_write_capture_readiness_observation(
        stored_p9t, prerequisites, current_source_gate=current_source_gate
    )
    status = derive_shadow_dual_write_capture_readiness_status(
        observation, reviews or [], policy=policy
    )
    ready = (
        status
        is ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READY_CANDIDATE
    )
    reason_codes = sorted(set(drift_codes) or {CODE_READY})
    if ready:
        reason_codes = sorted(set(reason_codes) | {CODE_READY})

    sate = stored_p9t.evidence
    carry = shadow_activation_apply_carry_through(sate)
    prereq_present = prerequisites is not None
    payload = {
        "readiness_status": status.value,
        "evaluated_at": evaluated_at,
        **carry,
        "shadow_activation_close_status": stored_p9t.evidence_status.value,
        "observed_activation_state": (
            observation.observed_activation_state.value
            if observation.observed_activation_state is not None
            else None
        ),
        "observed_output_mode": (
            observation.observed_output_mode.value
            if observation.observed_output_mode is not None
            else None
        ),
        "observed_activation_head": observation.observed_activation_head,
        "expected_activation_head": observation.expected_activation_head,
        "applied_transition_is_current_head": (
            observation.applied_transition_is_current_head
        ),
        "shadow_currently_active": observation.shadow_currently_active,
        "live_lineage_descends_from_transition": (
            observation.live_lineage_descends_from_transition
        ),
        "live_fork_detected": observation.live_fork_detected,
        "capture_schema_version": (
            prerequisites.capture_schema_version
            if prereq_present
            else CANDIDATE_DUALWRITE_CAPTURE_SCHEMA_VERSION
        ),
        "shadow_output_schema_version": (
            prerequisites.shadow_output_schema_version
            if prereq_present
            else CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION
        ),
        "comparison_schema_version": (
            prerequisites.comparison_schema_version
            if prereq_present
            else CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION
        ),
        "capture_policy_fingerprint": (
            prerequisites.capture_policy_fingerprint if prereq_present else None
        ),
        "capture_bound_transition_id": (
            prerequisites.bound_activation_transition_id if prereq_present else None
        ),
        "capture_session_key": (
            prerequisites.capture_session_key if prereq_present else None
        ),
        "minimum_observation_count": (
            prerequisites.minimum_observation_count if prereq_present else 0
        ),
        "p9t_close_verified": observation.p9t_close_verified,
        "p8u_live_replay_verified": observation.p8u_live_replay_verified,
        "governance_verified": observation.governance_verified,
        "source_gate_verified": observation.source_gate_verified,
        "capture_contract_verified": observation.capture_contract_verified,
        "capture_schema_verified": observation.capture_schema_verified,
        "capture_policy_verified": observation.capture_policy_verified,
        "lineage_verified": observation.lineage_verified,
        "capture_readiness_candidate": ready,
        "reason_codes": reason_codes,
        "missing_inputs": [] if prereq_present else ["capture_prerequisites"],
        "generated_at": generated_at,
    }
    fingerprint_payload = dict(payload)
    fingerprint_payload["schema_version"] = (
        SHADOW_DUAL_WRITE_CAPTURE_READINESS_SCHEMA_VERSION
    )
    fingerprint_payload["network_calls"] = 0
    for key in CAPTURE_READINESS_FALSE_FLAG_KEYS:
        fingerprint_payload[key] = False
    fingerprint = shadow_dual_write_capture_readiness_fingerprint(fingerprint_payload)
    evidence = ShadowDualWriteCaptureReadinessEvidence(
        readiness_id="DCRE-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        **payload,
    )
    assert_shadow_dual_write_capture_readiness_persistable(evidence)
    lineage = build_dual_write_capture_readiness_lineage(evidence)
    return evidence, lineage


def build_dual_write_capture_readiness_lineage(
    evidence: ShadowDualWriteCaptureReadinessEvidence,
) -> list[ShadowDualWriteCaptureReadinessLineageEntry]:
    T = ShadowDualWriteCaptureReadinessLineageType
    p9x = "p9t.v1"
    p9s = "p9s.v1"
    candidate: list[tuple[T, str | None, str | None, str | None, str]] = [
        (
            T.P9T_TRANSITION_CLOSE,
            evidence.shadow_activation_apply_id,
            evidence.shadow_activation_apply_fingerprint,
            None,
            p9x,
        ),
        (
            T.P9S_ACTIVATE_SHADOW_CRAT,
            evidence.shadow_activation_transition_id,
            None,
            evidence.arm_dry_run_transition_id,
            "p8u.v2",
        ),
        (
            T.P9R_SHAE_AUTHORIZATION,
            evidence.shadow_activation_authorization_id,
            evidence.governance_proof_fingerprint,
            None,
            p9s,
        ),
        (
            T.P9Q_SARE_READINESS,
            evidence.shadow_activation_readiness_id,
            None,
            None,
            "p9q.v1",
        ),
        (
            T.P8U_ARM_DRY_RUN_CRAT,
            evidence.arm_dry_run_transition_id,
            None,
            None,
            "p8u.v1",
        ),
        (
            T.P8T_PROMOTION_GATE,
            evidence.source_gate_id,
            evidence.source_gate_fingerprint,
            None,
            "p8t.v1",
        ),
        (T.ADOPTION, evidence.adoption_id, None, None, "p8s.v1"),
        (
            T.POLICY,
            evidence.policy_fingerprint,
            evidence.policy_fingerprint,
            None,
            "policy.v1",
        ),
        (
            T.P8V_SHADOW_OUTPUT_CONTRACT,
            evidence.shadow_output_schema_version,
            evidence.capture_policy_fingerprint,
            None,
            evidence.shadow_output_schema_version,
        ),
        (
            T.P8W_CAPTURE_CONTRACT,
            evidence.capture_schema_version,
            evidence.capture_policy_fingerprint,
            evidence.capture_bound_transition_id,
            evidence.capture_schema_version,
        ),
    ]
    lineage: list[ShadowDualWriteCaptureReadinessLineageEntry] = []
    index = 0
    for lineage_type, lineage_id, fingerprint, previous, schema in candidate:
        if lineage_id is None:
            continue
        lineage.append(
            ShadowDualWriteCaptureReadinessLineageEntry(
                sequence_index=index,
                lineage_type=lineage_type,
                lineage_id=lineage_id,
                fingerprint=fingerprint,
                previous_lineage_id=previous,
                schema_version=schema,
            )
        )
        index += 1
    return lineage


def assert_dual_write_capture_ready_candidate(
    stored,
) -> None:
    """Downstream guard: accept only a currently READY_CANDIDATE readiness."""
    assert_shadow_dual_write_capture_readiness_persistable(stored.evidence)
    if (
        stored.evidence_status
        is not ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READY_CANDIDATE
    ):
        raise ShadowDualWriteCaptureReadinessContractError("P9U_NOT_READY_CANDIDATE")
    if not stored.evidence.capture_readiness_candidate:
        raise ShadowDualWriteCaptureReadinessContractError(
            "P9U_READINESS_CANDIDATE_FALSE"
        )


def _source_gate_verified(
    stored_p9t: StoredShadowActivationTransitionApply,
    *,
    current_source_gate: Any | None,
) -> bool:
    sate = stored_p9t.evidence
    if sate.status is not ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED:
        return False
    gate = stored_p9t.source_gate
    if gate is None:
        return False
    if not (
        gate.gate_id == sate.source_gate_id
        and gate.output_fingerprint == sate.source_gate_fingerprint
        and gate.adoption_id == sate.adoption_id
        and gate.policy_fingerprint == sate.policy_fingerprint
    ):
        return False
    if current_source_gate is not None:
        try:
            if current_source_gate.model_dump(mode="json") != gate.model_dump(
                mode="json"
            ):
                return False
        except Exception:
            return False
    return True


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P9U permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)


def _aware(value: datetime, code: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ShadowDualWriteCaptureReadinessContractError(code)


# Re-exported for callers that only need the observed-state enums.
__all__ = [
    "ShadowDualWriteCaptureReadinessContractError",
    "assert_dual_write_capture_ready_candidate",
    "assert_shadow_dual_write_capture_readiness_payload_safe",
    "assert_shadow_dual_write_capture_readiness_persistable",
    "build_dual_write_capture_readiness_evidence",
    "build_dual_write_capture_readiness_lineage",
    "build_dual_write_capture_readiness_observation",
    "validate_capture_prerequisites",
    "RankingRolloutActivationState",
    "RankingRolloutOutputMode",
]
