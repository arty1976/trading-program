from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.paper_trading.replay_batch_models import (
    PaperReplayBatch,
    PaperReplayBatchRequest,
    PaperReplayDayResult,
    PaperReplayDaySpec,
    PromotionPolicy,
    PromotionStatus,
    ReplayDayScenario,
    ReplayDayStatus,
)
from backend.tests.p6f_fixtures import build_batch, no_trade_day, pass_day


def test_batch_request_requires_ordered_unique_days():
    with pytest.raises(ValidationError, match="ordered"):
        PaperReplayBatchRequest(
            strategy_id="paper-e2e-v1",
            starting_cash_krw=Decimal("100000000"),
            days=[
                PaperReplayDaySpec(session_date=date(2026, 6, 23)),
                PaperReplayDaySpec(session_date=date(2026, 6, 22)),
            ],
        )


def test_promotion_policy_cannot_enable_live_flags():
    with pytest.raises(ValidationError):
        PromotionPolicy(live_auto_enabled=True)
    with pytest.raises(ValidationError):
        PromotionPolicy(kis_real_order_enabled=True)
    with pytest.raises(ValidationError):
        PromotionPolicy(oms_submit_allowed=True)


def test_pass_day_requires_complete_session_evidence():
    with pytest.raises(ValidationError, match="complete session evidence"):
        PaperReplayDayResult(
            session_date=date(2026, 6, 22),
            scenario=ReplayDayScenario.TRADE,
            status=ReplayDayStatus.PASS,
            strategy_id="paper-e2e-v1",
            reconciliation_pass=True,
            replay_fingerprints_match=True,
            reason_codes=["PASS"],
        )


def test_no_trade_day_rejects_session_evidence():
    payload = no_trade_day(date(2026, 6, 23)).model_dump(mode="python")
    payload["paper_session_id"] = "PS-" + "a" * 24
    with pytest.raises(ValidationError, match="cannot contain session evidence"):
        PaperReplayDayResult.model_validate(payload)


def test_batch_model_is_typed_and_fingerprint_valid():
    batch = build_batch(
        [
            pass_day(date(2026, 6, 22)),
            no_trade_day(date(2026, 6, 23)),
            pass_day(date(2026, 6, 24)),
        ]
    )
    assert batch.status is PromotionStatus.PASS
    assert PaperReplayBatch.model_validate(batch.model_dump(mode="python")) == batch
    assert batch.promotion.promotion_target == "PAPER_TRADING_ONLY"


def test_batch_rejects_output_fingerprint_tamper():
    batch = build_batch(
        [pass_day(date(2026, 6, 22)), pass_day(date(2026, 6, 23))]
    )
    payload = batch.model_dump(mode="python")
    payload["output_fingerprint"] = "0" * 64
    with pytest.raises(ValidationError, match="fingerprint mismatch"):
        PaperReplayBatch.model_validate(payload)
