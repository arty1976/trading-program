"""P6G fail-closed KIS virtual readiness gate.

Consumes a :class:`PromotionEvidencePack` and emits a
:class:`VirtualReadinessDecision`.  The decision never enables a live flag and
never performs a KIS virtual call; READY means an operator may *review* virtual
provisioning, nothing more.
"""

from __future__ import annotations

from datetime import datetime

from backend.paper_trading.replay_batch_models import PromotionStatus
from backend.paper_trading.promotion_evidence_models import (
    KIS_VIRTUAL_NEXT_STEP,
    PromotionEvidencePack,
    ReadinessStatus,
    VirtualReadinessDecision,
    WarningSeverity,
    virtual_readiness_decision_fingerprint,
)


class VirtualReadinessGateError(RuntimeError):
    """Raised when readiness cannot be evaluated against a safe pack."""


def evaluate_virtual_readiness(
    pack: PromotionEvidencePack,
    *,
    now: datetime,
) -> VirtualReadinessDecision:
    if now.tzinfo is None or now.utcoffset() is None:
        raise VirtualReadinessGateError("VIRTUAL_READINESS_TIME_NOT_TIMEZONE_AWARE")

    blocking: list[str] = []
    review: list[str] = []

    # Defense in depth: a constructed pack is already invariant-checked, but the
    # gate re-derives the fail-closed conditions so a tampered payload blocks.
    if pack.promotion_status is not PromotionStatus.PASS:
        blocking.append("PROMOTION_NOT_PASS")
    if any(not item.passed for item in pack.criteria):
        blocking.append("EVIDENCE_CRITERION_FAILED")
    if pack.network_calls != 0:
        blocking.append("EXTERNAL_NETWORK_CALL_DETECTED")
    if pack.oms_submit_attempted:
        blocking.append("OMS_SUBMIT_ATTEMPT_DETECTED")
    if pack.contains_broker_identifiers:
        blocking.append("BROKER_IDENTIFIER_DETECTED")
    if pack.live_auto_enabled or pack.kis_real_order_enabled:
        blocking.append("LIVE_FLAG_ENABLED")
    if pack.metrics_summary.failure_day_count or pack.metrics_summary.skipped_day_count:
        blocking.append("UNPROMOTABLE_DAY_PRESENT")

    for warning in pack.unresolved_warnings():
        if warning.severity is WarningSeverity.BLOCKING:
            blocking.append("BLOCKING_WARNING_" + warning.code)
        else:
            review.append("REVIEW_WARNING_" + warning.code)

    if blocking:
        status = ReadinessStatus.BLOCKED
        reason_codes = sorted(set(blocking + review))
    elif review:
        status = ReadinessStatus.REVIEW_REQUIRED
        reason_codes = sorted(set(review))
    else:
        status = ReadinessStatus.READY
        reason_codes = ["VIRTUAL_READINESS_READY"]

    payload = {
        "pack_id": pack.pack_id,
        "pack_fingerprint": pack.output_fingerprint,
        "status": status,
        "kis_virtual_allowed": status is ReadinessStatus.READY,
        "evaluated_at": now,
        "reason_codes": reason_codes,
        "next_step": KIS_VIRTUAL_NEXT_STEP,
        "network_calls": 0,
        "oms_submit_attempted": False,
        "kis_virtual_call_attempted": False,
        "contains_broker_identifiers": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
    output_fingerprint = virtual_readiness_decision_fingerprint(payload)
    return VirtualReadinessDecision(
        decision_id="PVR-" + output_fingerprint[:24],
        output_fingerprint=output_fingerprint,
        **payload,
    )
