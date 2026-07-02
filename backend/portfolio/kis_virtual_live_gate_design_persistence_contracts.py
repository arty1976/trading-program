"""P8B fail-closed live-gate design persistence contracts."""

from __future__ import annotations

from backend.portfolio.kis_virtual_live_gate_design_contracts import (
    assert_live_gate_design_safe,
)
from backend.portfolio.kis_virtual_live_gate_design_models import (
    KisVirtualLiveGateDesignEvidence,
    LiveGateDesignStatus,
    kis_virtual_live_gate_design_fingerprint,
)
from backend.portfolio.kis_virtual_live_gate_design_persistence_models import (
    LiveGateDesignPersistenceStatus,
    LiveGateDesignReview,
    LiveGateDesignReviewDecision,
    StoredLiveGateDesign,
    live_gate_design_contract_fingerprints,
)


class VirtualLiveGateDesignPersistenceContractError(RuntimeError):
    """Raised when persisted P8B evidence is unsafe or inconsistent."""


def assert_live_gate_design_persistable(
    evidence: KisVirtualLiveGateDesignEvidence,
    *,
    expected_contract_fingerprints: dict[str, str] | None = None,
) -> dict[str, str]:
    try:
        assert_live_gate_design_safe(evidence)
        validated = KisVirtualLiveGateDesignEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise VirtualLiveGateDesignPersistenceContractError(
            "P8B_DESIGN_UNSAFE"
        ) from exc
    if (
        kis_virtual_live_gate_design_fingerprint(validated)
        != validated.output_fingerprint
    ):
        raise VirtualLiveGateDesignPersistenceContractError(
            "P8B_OUTPUT_FINGERPRINT_MISMATCH"
        )
    actual = live_gate_design_contract_fingerprints(validated)
    if expected_contract_fingerprints is not None and (
        actual != dict(expected_contract_fingerprints)
    ):
        raise VirtualLiveGateDesignPersistenceContractError(
            "P8B_CONTRACT_FINGERPRINT_MISMATCH"
        )
    return actual


def evaluate_live_gate_design_persistence_status(
    evidence: KisVirtualLiveGateDesignEvidence,
    reviews: list[LiveGateDesignReview],
    *,
    revoked: bool = False,
    superseded: bool = False,
) -> LiveGateDesignPersistenceStatus:
    if revoked:
        return LiveGateDesignPersistenceStatus.REVOKED
    if superseded:
        return LiveGateDesignPersistenceStatus.SUPERSEDED
    if evidence.status is LiveGateDesignStatus.FAIL or any(
        item.decision is LiveGateDesignReviewDecision.REJECTED for item in reviews
    ):
        return LiveGateDesignPersistenceStatus.FAIL
    if (
        evidence.status is LiveGateDesignStatus.DESIGN_READY
        and any(
            item.decision is LiveGateDesignReviewDecision.APPROVED
            for item in reviews
        )
    ):
        return LiveGateDesignPersistenceStatus.READY_FOR_IMPLEMENTATION
    return LiveGateDesignPersistenceStatus.NOT_READY


def assert_live_gate_design_implementation_ready(
    stored: StoredLiveGateDesign,
) -> None:
    assert_live_gate_design_persistable(
        stored.evidence,
        expected_contract_fingerprints=stored.contract_fingerprints,
    )
    expected = evaluate_live_gate_design_persistence_status(
        stored.evidence,
        stored.reviews,
        revoked=bool(stored.revocations),
        superseded=stored.superseded_by is not None,
    )
    if stored.design_status is not expected:
        raise VirtualLiveGateDesignPersistenceContractError(
            "P8B_LIFECYCLE_STATUS_MISMATCH"
        )
    if expected is not LiveGateDesignPersistenceStatus.READY_FOR_IMPLEMENTATION:
        raise VirtualLiveGateDesignPersistenceContractError(
            "P8B_DOWNSTREAM_NOT_READY"
        )


# Compatibility alias for callers that name the boundary by downstream intent.
assert_live_gate_design_downstream_ready = assert_live_gate_design_implementation_ready
