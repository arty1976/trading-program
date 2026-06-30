from __future__ import annotations

from datetime import date, datetime

import pytest

from backend.paper_trading.promotion_evidence_builder import (
    PromotionEvidenceError,
    build_promotion_evidence_pack,
)
from backend.paper_trading.promotion_evidence_models import (
    EvidenceWarning,
    WarningSeverity,
)
from backend.paper_trading.replay_batch_models import ReplayDayStatus
from backend.tests.p6f_fixtures import (
    NOW,
    build_batch,
    fail_day,
    no_trade_day,
    pass_day,
)


def _pass_batch():
    return build_batch(
        [
            pass_day(date(2026, 6, 22)),
            no_trade_day(date(2026, 6, 23)),
            pass_day(date(2026, 6, 24)),
        ]
    )


def test_builder_packages_pass_batch():
    batch = _pass_batch()
    pack = build_promotion_evidence_pack(batch, now=NOW)
    assert pack.batch_id == batch.batch_id
    assert pack.batch_fingerprint == batch.output_fingerprint
    assert pack.promotion_decision_id == batch.promotion.decision_id
    assert pack.policy_fingerprint == batch.promotion.policy_fingerprint
    assert len(pack.day_evidence) == 3
    codes = {item.code for item in pack.criteria}
    assert {
        "PROMOTION_GATE_PASS",
        "RECONCILIATION_PASS",
        "REPLAY_FINGERPRINT_MATCH",
        "NETWORK_ISOLATION",
        "OMS_NOT_SUBMITTED",
        "NO_BROKER_IDENTIFIERS",
        "LIVE_FLAGS_DISABLED",
    } <= codes
    assert all(item.passed for item in pack.criteria)


def test_builder_is_deterministic():
    batch = _pass_batch()
    first = build_promotion_evidence_pack(batch, now=NOW)
    second = build_promotion_evidence_pack(batch, now=NOW)
    assert first.output_fingerprint == second.output_fingerprint
    assert first.pack_id == second.pack_id


def test_builder_redacts_day_lineage():
    pack = build_promotion_evidence_pack(_pass_batch(), now=NOW)
    by_status = {item.status: item for item in pack.day_evidence}
    pass_ref = by_status[ReplayDayStatus.PASS]
    assert pass_ref.paper_session_id is not None
    assert pass_ref.report_fingerprint is not None
    assert pass_ref.reconciliation_pass is True
    no_trade_ref = by_status[ReplayDayStatus.NO_TRADE]
    assert no_trade_ref.paper_session_id is None
    assert no_trade_ref.reconciliation_pass is False


def test_builder_rejects_failed_batch():
    batch = build_batch(
        [
            pass_day(date(2026, 6, 22)),
            fail_day(date(2026, 6, 23)),
        ]
    )
    with pytest.raises(PromotionEvidenceError) as exc:
        build_promotion_evidence_pack(batch, now=NOW)
    assert "NOT_PASS" in str(exc.value)


def test_builder_rejects_naive_now():
    with pytest.raises(PromotionEvidenceError):
        build_promotion_evidence_pack(_pass_batch(), now=datetime(2026, 6, 24, 18, 0))


def test_builder_normalizes_and_dedupes_warnings():
    pack = build_promotion_evidence_pack(
        _pass_batch(),
        now=NOW,
        warnings=[
            EvidenceWarning(code="manual_review", severity=WarningSeverity.REVIEW),
        ],
    )
    assert [w.code for w in pack.warnings] == ["MANUAL_REVIEW"]

    with pytest.raises(PromotionEvidenceError):
        build_promotion_evidence_pack(
            _pass_batch(),
            now=NOW,
            warnings=[
                EvidenceWarning(code="dup"),
                EvidenceWarning(code="DUP"),
            ],
        )
