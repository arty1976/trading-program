"""P6F fail-closed contracts for session evidence and promotion output."""

from __future__ import annotations

from backend.paper_trading.ledger_models import assert_paper_ledger_safe
from backend.paper_trading.persistence_contracts import assert_session_replay_pass
from backend.paper_trading.persistence_models import PaperSessionReplayResult
from backend.paper_trading.replay_batch_models import (
    PaperReplayBatch,
    PaperReplayDayMetrics,
    PaperReplayDayResult,
    PromotionStatus,
    ReplayDayScenario,
    ReplayDayStatus,
)
from backend.paper_trading.report_contracts import assert_paper_daily_report_pass
from backend.paper_trading.report_models import PaperDailyReport
from backend.paper_trading.session_orchestrator_contracts import (
    assert_day_session_manifest_pass,
)
from backend.paper_trading.session_orchestrator_models import PaperDaySessionManifest


class PaperReplayBatchContractError(RuntimeError):
    """Raised when P6F evidence is incomplete, unsafe, or mismatched."""


def build_pass_day_result(
    *,
    manifest: PaperDaySessionManifest,
    report: PaperDailyReport,
    replay: PaperSessionReplayResult,
) -> PaperReplayDayResult:
    """Validate full P6E/P6D/P6C evidence and emit a redacted P6F day result."""
    try:
        assert_day_session_manifest_pass(manifest)
        assert_paper_daily_report_pass(report)
        assert_session_replay_pass(replay)
        assert_paper_ledger_safe(manifest.model_dump(mode="json"))
        assert_paper_ledger_safe(report.model_dump(mode="json"))
        assert_paper_ledger_safe(replay.model_dump(mode="json"))
    except Exception as exc:
        raise PaperReplayBatchContractError("REPLAY_DAY_EVIDENCE_INVALID") from exc

    if not (
        manifest.paper_session_id
        == report.paper_session_id
        == replay.paper_session_id
    ):
        raise PaperReplayBatchContractError("REPLAY_DAY_SESSION_LINEAGE_MISMATCH")
    if manifest.session_date != report.as_of_date:
        raise PaperReplayBatchContractError("REPLAY_DAY_DATE_LINEAGE_MISMATCH")
    if manifest.report_id != report.report_id:
        raise PaperReplayBatchContractError("REPLAY_DAY_REPORT_ID_MISMATCH")
    if manifest.report_fingerprint != report.output_fingerprint:
        raise PaperReplayBatchContractError("REPLAY_DAY_REPORT_FINGERPRINT_MISMATCH")
    if manifest.ledger_output_fingerprint != report.ledger_output_fingerprint:
        raise PaperReplayBatchContractError("REPLAY_DAY_LEDGER_FINGERPRINT_MISMATCH")
    if not (
        manifest.session_replay_fingerprint
        == report.session_replay_fingerprint
        == replay.output_fingerprint
    ):
        raise PaperReplayBatchContractError("REPLAY_DAY_REPLAY_LINEAGE_MISMATCH")
    replay_matches = (
        replay.source_ledger_fingerprint == replay.replay_ledger_fingerprint
        and replay.source_pnl_fingerprint == replay.replay_pnl_fingerprint
        and replay.source_reconciliation_fingerprint
        == replay.replay_reconciliation_fingerprint
    )
    if not replay_matches:
        raise PaperReplayBatchContractError("REPLAY_DAY_REPLAY_FINGERPRINT_MISMATCH")

    metrics = report.metrics
    return PaperReplayDayResult(
        session_date=manifest.session_date,
        scenario=ReplayDayScenario.TRADE,
        status=ReplayDayStatus.PASS,
        strategy_id=manifest.strategy_id,
        paper_session_id=manifest.paper_session_id,
        p6e_manifest_id=manifest.manifest_id,
        p6e_manifest_fingerprint=manifest.output_fingerprint,
        report_id=report.report_id,
        report_fingerprint=report.output_fingerprint,
        session_replay_id=replay.replay_id,
        session_replay_fingerprint=replay.output_fingerprint,
        reconciliation_pass=report.reconciliation_status == "PASS",
        replay_fingerprints_match=True,
        metrics=PaperReplayDayMetrics(
            opening_equity_krw=metrics.opening_equity_krw,
            closing_equity_krw=metrics.closing_equity_krw,
            net_pnl_krw=metrics.net_pnl_krw,
            total_return_rate=metrics.total_return_rate,
            drawdown_rate=metrics.drawdown_rate,
            turnover_rate=metrics.turnover_rate,
            total_cost_krw=metrics.total_cost_krw,
            slippage_cost_krw=metrics.slippage_cost_krw,
            risk_guard_block_count=metrics.risk_guard_block_count,
        ),
        reason_codes=[
            "P6E_SESSION_PASS",
            "P6B_RECONCILIATION_PASS",
            "P6C_SESSION_REPLAY_PASS",
            "P6D_DAILY_REPORT_PASS",
        ],
    )


def assert_replay_batch_safe(batch: PaperReplayBatch) -> None:
    try:
        validated = PaperReplayBatch.model_validate(batch.model_dump(mode="python"))
        assert_paper_ledger_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise PaperReplayBatchContractError("REPLAY_BATCH_INVALID") from exc
    if batch.network_calls != 0:
        raise PaperReplayBatchContractError("REPLAY_BATCH_NETWORK_CALLS_NONZERO")
    if batch.oms_submit_attempted:
        raise PaperReplayBatchContractError("REPLAY_BATCH_OMS_SUBMIT_ATTEMPTED")
    if batch.contains_broker_identifiers:
        raise PaperReplayBatchContractError("REPLAY_BATCH_BROKER_IDENTIFIER_PRESENT")
    if batch.promotion.promotion_target != "PAPER_TRADING_ONLY":
        raise PaperReplayBatchContractError("REPLAY_BATCH_PROMOTION_TARGET_UNSAFE")
    if batch.promotion.live_auto_enabled or batch.promotion.kis_real_order_enabled:
        raise PaperReplayBatchContractError("REPLAY_BATCH_LIVE_FLAG_ENABLED")
    if batch.status is PromotionStatus.PASS:
        if any(
            item.status in {ReplayDayStatus.FAIL, ReplayDayStatus.SKIPPED}
            for item in batch.days
        ):
            raise PaperReplayBatchContractError("PASS_REPLAY_BATCH_HAS_FAILED_DAY")
        if batch.promotion.status is not PromotionStatus.PASS:
            raise PaperReplayBatchContractError("PASS_REPLAY_BATCH_PROMOTION_MISMATCH")
