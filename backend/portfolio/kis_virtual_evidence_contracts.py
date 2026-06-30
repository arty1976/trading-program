"""P6I fail-closed contracts for KIS virtual read-only evidence + audit."""

from __future__ import annotations

from datetime import datetime, timedelta

from backend.portfolio.models import (
    PortfolioStateSnapshot,
    PortfolioStateStatus,
    assert_portfolio_state_safe,
)
from backend.portfolio.kis_virtual_readonly_contracts import (
    assert_kis_virtual_readonly_safe,
)
from backend.portfolio.kis_virtual_state_models import (
    KisVirtualReadonlySmokeResult,
    KisVirtualReadonlyStatus,
    KisVirtualSmokeMode,
)
from backend.portfolio.kis_virtual_evidence_models import (
    KisVirtualReadinessOutcome,
    StoredKisVirtualEvidence,
)


REAL_MAX_NETWORK_CALLS = 16
DEFAULT_MAX_SNAPSHOT_AGE_MINUTES = 120


class KisVirtualEvidenceContractError(RuntimeError):
    """Raised when P6I evidence is unsafe, stale, or self-inconsistent."""


def assert_kis_virtual_readonly_evidence_safe(
    smoke_result: KisVirtualReadonlySmokeResult,
    portfolio_snapshot: PortfolioStateSnapshot | None = None,
    *,
    now: datetime | None = None,
    max_snapshot_age_minutes: int = DEFAULT_MAX_SNAPSHOT_AGE_MINUTES,
) -> None:
    """Fail-closed safety gate before any smoke evidence is persisted."""
    try:
        assert_kis_virtual_readonly_safe(smoke_result)
    except Exception as exc:
        raise KisVirtualEvidenceContractError("KIS_VIRTUAL_EVIDENCE_SMOKE_UNSAFE") from exc

    if smoke_result.status is not KisVirtualReadonlyStatus.PASS:
        raise KisVirtualEvidenceContractError("KIS_VIRTUAL_EVIDENCE_SMOKE_NOT_PASS")
    if "KIS_VIRTUAL_READONLY_PASS" not in smoke_result.reason_codes:
        raise KisVirtualEvidenceContractError("KIS_VIRTUAL_EVIDENCE_READINESS_NOT_PASS")
    if smoke_result.order_endpoint_called or smoke_result.signing_endpoint_called:
        raise KisVirtualEvidenceContractError("KIS_VIRTUAL_EVIDENCE_ORDER_OR_SIGNING_CALLED")
    if smoke_result.oms_submit_attempted:
        raise KisVirtualEvidenceContractError("KIS_VIRTUAL_EVIDENCE_OMS_SUBMIT_ATTEMPTED")
    if smoke_result.live_auto_enabled or smoke_result.kis_real_order_enabled:
        raise KisVirtualEvidenceContractError("KIS_VIRTUAL_EVIDENCE_LIVE_FLAG_ENABLED")

    _assert_network_calls_in_range(smoke_result)

    if smoke_result.mode is KisVirtualSmokeMode.REAL and portfolio_snapshot is not None:
        raise KisVirtualEvidenceContractError("KIS_VIRTUAL_EVIDENCE_REAL_CARRIES_SNAPSHOT")

    if portfolio_snapshot is not None:
        _assert_snapshot_safe(
            smoke_result=smoke_result,
            snapshot=portfolio_snapshot,
            now=now,
            max_snapshot_age_minutes=max_snapshot_age_minutes,
        )


def _assert_network_calls_in_range(smoke_result: KisVirtualReadonlySmokeResult) -> None:
    if smoke_result.mode is KisVirtualSmokeMode.FIXTURE:
        if smoke_result.network_calls != 0:
            raise KisVirtualEvidenceContractError(
                "KIS_VIRTUAL_EVIDENCE_UNEXPECTED_NETWORK_CALLS"
            )
        return
    if not (1 <= smoke_result.network_calls <= REAL_MAX_NETWORK_CALLS):
        raise KisVirtualEvidenceContractError(
            "KIS_VIRTUAL_EVIDENCE_UNEXPECTED_NETWORK_CALLS"
        )


def _assert_snapshot_safe(
    *,
    smoke_result: KisVirtualReadonlySmokeResult,
    snapshot: PortfolioStateSnapshot,
    now: datetime | None,
    max_snapshot_age_minutes: int,
) -> None:
    try:
        assert_portfolio_state_safe(snapshot.model_dump(mode="json"))
    except ValueError as exc:
        raise KisVirtualEvidenceContractError(
            "KIS_VIRTUAL_EVIDENCE_SNAPSHOT_UNSAFE"
        ) from exc
    if snapshot.status is not PortfolioStateStatus.PASS:
        raise KisVirtualEvidenceContractError("KIS_VIRTUAL_EVIDENCE_SNAPSHOT_NOT_PASS")
    if smoke_result.portfolio_state_fingerprint is None:
        raise KisVirtualEvidenceContractError(
            "KIS_VIRTUAL_EVIDENCE_SMOKE_MISSING_FINGERPRINT"
        )
    if snapshot.output_fingerprint != smoke_result.portfolio_state_fingerprint:
        raise KisVirtualEvidenceContractError(
            "KIS_VIRTUAL_EVIDENCE_FINGERPRINT_MISMATCH"
        )
    if now is not None:
        if now.tzinfo is None or now.utcoffset() is None:
            raise KisVirtualEvidenceContractError("KIS_VIRTUAL_EVIDENCE_TIME_NOT_AWARE")
        if now - snapshot.state_timestamp > timedelta(minutes=max_snapshot_age_minutes):
            raise KisVirtualEvidenceContractError("KIS_VIRTUAL_EVIDENCE_SNAPSHOT_STALE")


def evaluate_kis_virtual_readiness(
    stored: StoredKisVirtualEvidence,
) -> KisVirtualReadinessOutcome:
    """Non-raising readiness verdict used to drive exit codes."""
    try:
        assert_portfolio_state_safe(stored.model_dump(mode="json"))
    except ValueError:
        return KisVirtualReadinessOutcome.UNSAFE
    if stored.status != KisVirtualReadonlyStatus.PASS.value:
        return KisVirtualReadinessOutcome.UNSAFE
    if stored.rejected_reviews():
        return KisVirtualReadinessOutcome.REJECTED
    if not stored.approved_reviews():
        return KisVirtualReadinessOutcome.MISSING_REVIEW
    return KisVirtualReadinessOutcome.READY


def assert_kis_virtual_operator_review_approved(
    stored: StoredKisVirtualEvidence,
) -> None:
    if stored.rejected_reviews():
        raise KisVirtualEvidenceContractError("KIS_VIRTUAL_EVIDENCE_REVIEW_REJECTED")
    if not stored.approved_reviews():
        raise KisVirtualEvidenceContractError("KIS_VIRTUAL_EVIDENCE_REVIEW_MISSING")


def assert_kis_virtual_evidence_ready(stored: StoredKisVirtualEvidence) -> None:
    outcome = evaluate_kis_virtual_readiness(stored)
    if outcome is not KisVirtualReadinessOutcome.READY:
        raise KisVirtualEvidenceContractError(
            f"KIS_VIRTUAL_EVIDENCE_NOT_READY:{outcome.value}"
        )
