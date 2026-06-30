"""Small deterministic builders shared by P6F unit tests."""

from __future__ import annotations

import hashlib
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from backend.paper_trading.promotion_gate import (
    calculate_replay_batch_metrics,
    evaluate_promotion,
)
from backend.paper_trading.replay_batch_models import (
    PaperReplayBatch,
    PaperReplayDayMetrics,
    PaperReplayDayResult,
    PromotionPolicy,
    ReplayDayScenario,
    ReplayDayStatus,
    paper_replay_batch_fingerprint,
)


KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 6, 30, 17, 0, tzinfo=KST)


def fp(label: str) -> str:
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def pass_day(
    session_date: date,
    *,
    pnl: Decimal = Decimal("100000"),
    turnover: Decimal = Decimal("0.10"),
    cost: Decimal = Decimal("1000"),
    slippage: Decimal = Decimal("500"),
    drawdown: Decimal = Decimal("0"),
    risk_blocks: int = 0,
) -> PaperReplayDayResult:
    token = session_date.strftime("%Y%m%d")
    opening = Decimal("100000000")
    closing = opening + pnl
    return PaperReplayDayResult(
        session_date=session_date,
        scenario=ReplayDayScenario.TRADE,
        status=ReplayDayStatus.PASS,
        strategy_id="paper-e2e-v1",
        paper_session_id="PS-" + fp("session-" + token)[:24],
        p6e_manifest_id="PDSM-" + fp("manifest-" + token)[:24],
        p6e_manifest_fingerprint=fp("manifest-fp-" + token),
        report_id="PDR-" + fp("report-" + token)[:24],
        report_fingerprint=fp("report-fp-" + token),
        session_replay_id="PSP-" + fp("replay-" + token)[:24],
        session_replay_fingerprint=fp("replay-fp-" + token),
        reconciliation_pass=True,
        replay_fingerprints_match=True,
        metrics=PaperReplayDayMetrics(
            opening_equity_krw=opening,
            closing_equity_krw=closing,
            net_pnl_krw=pnl,
            total_return_rate=pnl / opening,
            drawdown_rate=drawdown,
            turnover_rate=turnover,
            total_cost_krw=cost,
            slippage_cost_krw=slippage,
            risk_guard_block_count=risk_blocks,
        ),
        reason_codes=["P6E_SESSION_PASS"],
    )


def no_trade_day(session_date: date) -> PaperReplayDayResult:
    return PaperReplayDayResult(
        session_date=session_date,
        scenario=ReplayDayScenario.NO_TRADE,
        status=ReplayDayStatus.NO_TRADE,
        strategy_id="paper-e2e-v1",
        reason_codes=["NO_TRADE_DAY_ACCEPTED"],
    )


def fail_day(session_date: date) -> PaperReplayDayResult:
    return PaperReplayDayResult(
        session_date=session_date,
        scenario=ReplayDayScenario.FAILURE,
        status=ReplayDayStatus.FAIL,
        strategy_id="paper-e2e-v1",
        reason_codes=["DAY_PIPELINE_FAILED", "DOWNSTREAM_BLOCKED"],
    )


def build_batch(
    days: list[PaperReplayDayResult],
    *,
    policy: PromotionPolicy | None = None,
) -> PaperReplayBatch:
    effective_policy = policy or PromotionPolicy()
    metrics = calculate_replay_batch_metrics(days)
    promotion = evaluate_promotion(
        days=days,
        metrics=metrics,
        policy=effective_policy,
        now=NOW,
    )
    payload = {
        "strategy_id": "paper-e2e-v1",
        "start_date": days[0].session_date,
        "end_date": days[-1].session_date,
        "created_at": NOW,
        "status": promotion.status,
        "days": [item.model_dump(mode="json") for item in days],
        "metrics": metrics.model_dump(mode="json"),
        "promotion": promotion.model_dump(mode="json"),
        "network_calls": 0,
        "oms_submit_attempted": False,
        "contains_broker_identifiers": False,
    }
    output_fingerprint = paper_replay_batch_fingerprint(payload)
    return PaperReplayBatch(
        batch_id="PRB-" + output_fingerprint[:24],
        output_fingerprint=output_fingerprint,
        **payload,
    )
