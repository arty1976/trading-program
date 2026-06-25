"""Fail-closed validation contracts for evidence assembly.

Provides boundary checks ensuring evidence is usable by downstream
Target Weight and AI Decision Bridge stages.
"""

from __future__ import annotations

from backend.utils.evidence.models import (
    CandidateEvidence,
    EvidenceAssemblyResult,
    EvidenceLineage,
    EvidenceReasonCode,
    EvidenceSignal,
    EvidenceStatus,
)


class EvidenceUnusableError(RuntimeError):
    """Raised when evidence cannot be used by a downstream consumer."""


def assert_evidence_usable_for_target_weight(
    result: EvidenceAssemblyResult,
    *,
    trading_mode: str = "dry_run",
) -> None:
    """Assert evidence is usable for the Target Weight stage.

    Fail-closed: raises EvidenceUnusableError if evidence signal is
    not VALID, status is not PASS, errors are present, network calls
    are non-zero, no candidates exist, or lineage is incomplete.
    """
    if result.signal is not EvidenceSignal.VALID:
        raise EvidenceUnusableError(
            f"Evidence signal is {result.signal.value}, not VALID"
        )
    if result.status is not EvidenceStatus.PASS:
        raise EvidenceUnusableError(
            f"Evidence status is {result.status.value}, not PASS"
        )
    if result.errors:
        raise EvidenceUnusableError("Evidence contains errors")
    if result.network_calls != 0:
        raise EvidenceUnusableError(
            EvidenceReasonCode.UPSTREAM_NETWORK_CALLS_NOT_ZERO.value
        )
    if not result.candidates:
        raise EvidenceUnusableError(EvidenceReasonCode.NO_CANDIDATES.value)
    if result.lineage is None:
        raise EvidenceUnusableError(EvidenceReasonCode.LINEAGE_MISSING.value)
    _assert_lineage_complete(result.lineage)
    if result.warnings and trading_mode in {"live_approval", "live_auto"}:
        raise EvidenceUnusableError(
            f"Evidence warnings are blocked in {trading_mode}"
        )


def assert_evidence_usable_for_ai_decision_bridge(
    result: EvidenceAssemblyResult,
    *,
    trading_mode: str = "dry_run",
) -> None:
    """Assert evidence is usable for the AI Decision Bridge stage.

    Currently delegates to the same checks as Target Weight since both
    require VALID signal, PASS status, complete lineage, and candidates.
    """
    assert_evidence_usable_for_target_weight(result, trading_mode=trading_mode)


def assert_candidate_evidence_has_lineage(
    candidate: CandidateEvidence,
) -> None:
    """Assert a candidate evidence item has complete lineage.

    Fail-closed: raises EvidenceUnusableError if any required lineage
    field is missing.
    """
    _assert_lineage_complete(candidate.lineage)


def _assert_lineage_complete(lineage: EvidenceLineage) -> None:
    """Validate that all required lineage fields are present."""
    if not lineage.universe_snapshot_id:
        raise EvidenceUnusableError(
            f"{EvidenceReasonCode.LINEAGE_MISSING.value}: universe_snapshot_id"
        )
    if not lineage.universe_output_fingerprint:
        raise EvidenceUnusableError(
            f"{EvidenceReasonCode.LINEAGE_MISSING.value}: universe_output_fingerprint"
        )
    if not lineage.factor_snapshot_id:
        raise EvidenceUnusableError(
            f"{EvidenceReasonCode.LINEAGE_MISSING.value}: factor_snapshot_id"
        )
    if not lineage.factor_output_fingerprint:
        raise EvidenceUnusableError(
            f"{EvidenceReasonCode.LINEAGE_MISSING.value}: factor_output_fingerprint"
        )
