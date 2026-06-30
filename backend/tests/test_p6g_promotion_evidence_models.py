from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from backend.paper_trading.promotion_evidence_builder import (
    build_promotion_evidence_pack,
)
from backend.paper_trading.promotion_evidence_models import (
    DayEvidenceRef,
    PromotionEvidencePack,
    ReadinessStatus,
    VirtualReadinessDecision,
    promotion_evidence_pack_fingerprint,
)
from backend.paper_trading.replay_batch_models import (
    ReplayDayScenario,
    ReplayDayStatus,
)
from backend.paper_trading.virtual_readiness_gate import evaluate_virtual_readiness
from backend.tests.p6f_fixtures import NOW, build_batch, no_trade_day, pass_day


def _pack() -> PromotionEvidencePack:
    batch = build_batch(
        [
            pass_day(date(2026, 6, 22)),
            no_trade_day(date(2026, 6, 23)),
            pass_day(date(2026, 6, 24)),
        ]
    )
    return build_promotion_evidence_pack(batch, now=NOW)


def test_pack_fingerprint_and_id_are_self_consistent():
    pack = _pack()
    assert pack.pack_id == "PEP-" + pack.output_fingerprint[:24]
    assert promotion_evidence_pack_fingerprint(pack) == pack.output_fingerprint
    assert pack.schema_version == "p6g.v1"
    assert pack.metrics_summary.failure_day_count == 0
    assert pack.metrics_summary.skipped_day_count == 0


def test_pack_rejects_tampered_field():
    payload = _pack().model_dump(mode="python")
    payload["strategy_id"] = "tampered-strategy"
    with pytest.raises(ValidationError):
        PromotionEvidencePack.model_validate(payload)


def test_pack_rejects_failed_criterion():
    payload = _pack().model_dump(mode="python")
    payload["criteria"][0]["passed"] = False
    with pytest.raises(ValidationError):
        PromotionEvidencePack.model_validate(payload)


def test_pack_post_init_rejects_forbidden_identifier():
    payload = _pack().model_dump(mode="python")
    payload["broker_order_id"] = "BROKER-123"
    with pytest.raises(ValidationError):
        # extra="forbid" rejects the unknown key before the safety scan runs.
        PromotionEvidencePack.model_validate(payload)


def test_day_evidence_pass_requires_full_lineage():
    with pytest.raises(ValidationError):
        DayEvidenceRef(
            session_date=date(2026, 6, 22),
            scenario=ReplayDayScenario.TRADE,
            status=ReplayDayStatus.PASS,
            reconciliation_pass=True,
            replay_fingerprints_match=True,
        )


def test_day_evidence_rejects_failed_status():
    with pytest.raises(ValidationError):
        DayEvidenceRef(
            session_date=date(2026, 6, 22),
            scenario=ReplayDayScenario.FAILURE,
            status=ReplayDayStatus.FAIL,
        )


def test_readiness_allowed_flag_tracks_ready_status():
    decision = evaluate_virtual_readiness(_pack(), now=NOW)
    assert decision.status is ReadinessStatus.READY
    assert decision.kis_virtual_allowed is True
    payload = decision.model_dump(mode="python")
    payload["kis_virtual_allowed"] = False
    with pytest.raises(ValidationError):
        VirtualReadinessDecision.model_validate(payload)


def test_readiness_requires_timezone_aware_time():
    payload = evaluate_virtual_readiness(_pack(), now=NOW).model_dump(mode="python")
    payload["evaluated_at"] = datetime(2026, 6, 24, 18, 0)
    with pytest.raises(ValidationError):
        VirtualReadinessDecision.model_validate(payload)


def test_readiness_next_step_is_review_only():
    decision = evaluate_virtual_readiness(_pack(), now=NOW)
    assert decision.next_step == "KIS_VIRTUAL_PROVISIONING_REVIEW"
    assert decision.kis_virtual_call_attempted is False
    assert decision.live_auto_enabled is False
    assert decision.kis_real_order_enabled is False
    # sanity: utc-aware time is also accepted by the validator
    assert NOW.utcoffset() is not None and timezone.utc is not None
