from __future__ import annotations

from datetime import date, datetime

import pytest

from backend.paper_trading.promotion_evidence_builder import (
    build_promotion_evidence_pack,
)
from backend.paper_trading.promotion_evidence_models import (
    EvidenceWarning,
    ReadinessStatus,
    WarningSeverity,
)
from backend.paper_trading.virtual_readiness_gate import (
    VirtualReadinessGateError,
    evaluate_virtual_readiness,
)
from backend.tests.p6f_fixtures import NOW, build_batch, no_trade_day, pass_day


def _pack(warnings=None):
    batch = build_batch(
        [
            pass_day(date(2026, 6, 22)),
            no_trade_day(date(2026, 6, 23)),
            pass_day(date(2026, 6, 24)),
        ]
    )
    return build_promotion_evidence_pack(batch, now=NOW, warnings=warnings)


def test_clean_pack_is_ready():
    decision = evaluate_virtual_readiness(_pack(), now=NOW)
    assert decision.status is ReadinessStatus.READY
    assert decision.kis_virtual_allowed is True
    assert decision.reason_codes == ["VIRTUAL_READINESS_READY"]
    assert decision.network_calls == 0
    assert decision.oms_submit_attempted is False
    assert decision.kis_virtual_call_attempted is False


def test_unresolved_review_warning_requires_review():
    pack = _pack(warnings=[EvidenceWarning(code="manual_review")])
    decision = evaluate_virtual_readiness(pack, now=NOW)
    assert decision.status is ReadinessStatus.REVIEW_REQUIRED
    assert decision.kis_virtual_allowed is False
    assert decision.reason_codes == ["REVIEW_WARNING_MANUAL_REVIEW"]


def test_unresolved_blocking_warning_is_blocked():
    pack = _pack(
        warnings=[EvidenceWarning(code="risk_breach", severity=WarningSeverity.BLOCKING)]
    )
    decision = evaluate_virtual_readiness(pack, now=NOW)
    assert decision.status is ReadinessStatus.BLOCKED
    assert decision.kis_virtual_allowed is False
    assert "BLOCKING_WARNING_RISK_BREACH" in decision.reason_codes


def test_resolved_warning_does_not_block_ready():
    pack = _pack(
        warnings=[
            EvidenceWarning(
                code="manual_review",
                severity=WarningSeverity.REVIEW,
                resolved=True,
            )
        ]
    )
    decision = evaluate_virtual_readiness(pack, now=NOW)
    assert decision.status is ReadinessStatus.READY
    assert decision.kis_virtual_allowed is True


def test_blocking_dominates_review():
    pack = _pack(
        warnings=[
            EvidenceWarning(code="soft", severity=WarningSeverity.REVIEW),
            EvidenceWarning(code="hard", severity=WarningSeverity.BLOCKING),
        ]
    )
    decision = evaluate_virtual_readiness(pack, now=NOW)
    assert decision.status is ReadinessStatus.BLOCKED
    assert decision.kis_virtual_allowed is False


def test_gate_requires_timezone_aware_now():
    with pytest.raises(VirtualReadinessGateError):
        evaluate_virtual_readiness(_pack(), now=datetime(2026, 6, 24, 18, 0))


def test_gate_is_deterministic():
    pack = _pack()
    first = evaluate_virtual_readiness(pack, now=NOW)
    second = evaluate_virtual_readiness(pack, now=NOW)
    assert first.output_fingerprint == second.output_fingerprint
    assert first.decision_id == second.decision_id
