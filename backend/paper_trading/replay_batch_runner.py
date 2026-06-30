"""P6F fixture-only multi-day runner over the P5J-to-P6E paper pipeline."""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from backend.data.collectors.base import CollectorStatus
from backend.data.fixture_providers import DeterministicFixtureProvider
from backend.data.simulated_market_feed import SimulatedMarketFeed
from backend.paper_trading.persistence_repository import (
    PaperLedgerPersistenceRepository,
)
from backend.paper_trading.promotion_gate import (
    calculate_replay_batch_metrics,
    evaluate_promotion,
)
from backend.paper_trading.replay_batch_contracts import (
    assert_replay_batch_safe,
    build_pass_day_result,
)
from backend.paper_trading.replay_batch_manifest import write_replay_batch_manifest
from backend.paper_trading.replay_batch_models import (
    PaperReplayBatch,
    PaperReplayBatchRequest,
    PaperReplayDayResult,
    PaperReplayDaySpec,
    ReplayDayScenario,
    ReplayDayStatus,
    paper_replay_batch_fingerprint,
)
from backend.paper_trading.report_engine import PaperDailyReportEngine
from backend.paper_trading.session_orchestrator import PaperTradingDayOrchestrator
from backend.paper_trading.session_orchestrator_models import PaperDaySessionInput
from backend.paper_trading.session_replay import PaperSessionReplayService
from backend.portfolio.fixture_loader import PortfolioStateProviderResult
from backend.trading.paper_e2e_contracts import assert_paper_e2e_ready
from backend.trading.paper_e2e_models import (
    PaperE2ERunRequest,
    PaperE2EStatus,
)
from backend.trading.paper_e2e_runner import PaperE2ERunner


KST = ZoneInfo("Asia/Seoul")


class PaperReplayBatchRunnerError(RuntimeError):
    """Raised when a P6F replay batch cannot be constructed safely."""


class PaperReplayBatchRunner:
    def __init__(
        self,
        *,
        db_session: AsyncSession,
        manifest_dir: str | Path = "paper_replay_manifests",
    ) -> None:
        self.db_session = db_session
        self.manifest_dir = Path(manifest_dir)
        self.repository = PaperLedgerPersistenceRepository(db_session)
        self.replay_service = PaperSessionReplayService(self.repository)
        self.report_engine = PaperDailyReportEngine(
            self.repository,
            self.replay_service,
        )

    async def run(
        self,
        request: PaperReplayBatchRequest,
        *,
        now: datetime,
    ) -> PaperReplayBatch:
        if now.tzinfo is None or now.utcoffset() is None:
            raise PaperReplayBatchRunnerError("REPLAY_BATCH_TIME_NOT_TIMEZONE_AWARE")

        days: list[PaperReplayDayResult] = []
        downstream_blocked = False
        for spec in request.days:
            if downstream_blocked:
                days.append(self._skipped_day(request, spec))
                continue
            result = await self._run_day(request=request, spec=spec)
            days.append(result)
            if result.status is ReplayDayStatus.FAIL:
                downstream_blocked = True

        metrics = calculate_replay_batch_metrics(days)
        promotion = evaluate_promotion(
            days=days,
            metrics=metrics,
            policy=request.policy,
            now=now,
        )
        payload = {
            "strategy_id": request.strategy_id,
            "start_date": request.days[0].session_date,
            "end_date": request.days[-1].session_date,
            "created_at": now,
            "status": promotion.status,
            "days": [item.model_dump(mode="json") for item in days],
            "metrics": metrics.model_dump(mode="json"),
            "promotion": promotion.model_dump(mode="json"),
            "network_calls": 0,
            "oms_submit_attempted": False,
            "contains_broker_identifiers": False,
        }
        output_fingerprint = paper_replay_batch_fingerprint(payload)
        batch = PaperReplayBatch(
            batch_id="PRB-" + output_fingerprint[:24],
            output_fingerprint=output_fingerprint,
            **payload,
        )
        assert_replay_batch_safe(batch)
        write_replay_batch_manifest(
            self.manifest_dir / "replay_batch_manifest.jsonl",
            batch,
        )
        return batch

    async def _run_day(
        self,
        *,
        request: PaperReplayBatchRequest,
        spec: PaperReplayDaySpec,
    ) -> PaperReplayDayResult:
        day_now = datetime.combine(spec.session_date, time(16, 30), tzinfo=KST)
        volatility = (
            Decimal("0.10")
            if spec.scenario is ReplayDayScenario.NO_TRADE
            else Decimal("0.015")
        )
        p5j_result = _RebasedPaperE2ERunner().run(
            PaperE2ERunRequest(
                as_of_date=spec.session_date,
                now=day_now,
                strategy_id=request.strategy_id,
                market_volatility=volatility,
            )
        )
        _assert_p5j_safety(p5j_result.manifest)

        if spec.scenario is ReplayDayScenario.NO_TRADE:
            if p5j_result.manifest.status is PaperE2EStatus.PASS:
                return self._failed_day(
                    request=request,
                    spec=spec,
                    reason="NO_TRADE_SCENARIO_UNEXPECTEDLY_PASSED",
                )
            return PaperReplayDayResult(
                session_date=spec.session_date,
                scenario=spec.scenario,
                status=ReplayDayStatus.NO_TRADE,
                strategy_id=request.strategy_id,
                reason_codes=[
                    *spec.reason_codes,
                    "UPSTREAM_NO_TRADE",
                    "NO_TRADE_DAY_ACCEPTED",
                ],
            )

        try:
            assert_paper_e2e_ready(p5j_result.manifest)
            if p5j_result.redacted_preflight is None:
                raise PaperReplayBatchRunnerError("P5J_PREFLIGHT_MISSING")
            preflight = p5j_result.redacted_preflight
            order_intents = [{"symbol": preflight.symbol, "preflight": preflight}]
            market_record = DeterministicFixtureProvider(
                symbol=preflight.symbol
            ).provide_ohlcv_record(as_of_date=spec.session_date)
            market_snapshots = SimulatedMarketFeed().create_snapshot_from_ohlcv(
                symbol=preflight.symbol,
                as_of_date=spec.session_date,
                ohlcv_record=market_record,
                available_quantity=1000,
                observed_at=day_now,
            )
            if spec.scenario is ReplayDayScenario.FAILURE:
                market_inputs = []
            else:
                market_inputs = [market_snapshots]

            orchestrator = PaperTradingDayOrchestrator(
                db_session=self.db_session,
                manifest_dir=self.manifest_dir / spec.session_date.isoformat(),
            )
            day_manifest = await orchestrator.run_day(
                session_input=PaperDaySessionInput(
                    session_date=spec.session_date,
                    strategy_id=request.strategy_id,
                    starting_cash_krw=request.starting_cash_krw,
                    p5j_run_id=p5j_result.manifest.run_id,
                ),
                p5j_manifest=p5j_result.manifest,
                market_snapshots=market_inputs,
                order_intents=order_intents,
                now=day_now,
            )
            if spec.scenario is ReplayDayScenario.FAILURE:
                return self._failed_day(
                    request=request,
                    spec=spec,
                    reason="FAILURE_SCENARIO_UNEXPECTEDLY_PASSED",
                )

            report = await self.report_engine.build_report(
                day_manifest.paper_session_id,
                now=day_now + timedelta(minutes=1),
            )
            replay = await self.replay_service.replay_session(
                day_manifest.paper_session_id,
                now=day_now + timedelta(minutes=1),
            )
            return build_pass_day_result(
                manifest=day_manifest,
                report=report,
                replay=replay,
            )
        except Exception as exc:
            return self._failed_day(
                request=request,
                spec=spec,
                reason=f"DAY_PIPELINE_FAILED_{type(exc).__name__.upper()}",
            )

    @staticmethod
    def _failed_day(
        *,
        request: PaperReplayBatchRequest,
        spec: PaperReplayDaySpec,
        reason: str,
    ) -> PaperReplayDayResult:
        return PaperReplayDayResult(
            session_date=spec.session_date,
            scenario=spec.scenario,
            status=ReplayDayStatus.FAIL,
            strategy_id=request.strategy_id,
            reason_codes=[*spec.reason_codes, reason, "DOWNSTREAM_BLOCKED"],
        )

    @staticmethod
    def _skipped_day(
        request: PaperReplayBatchRequest,
        spec: PaperReplayDaySpec,
    ) -> PaperReplayDayResult:
        return PaperReplayDayResult(
            session_date=spec.session_date,
            scenario=spec.scenario,
            status=ReplayDayStatus.SKIPPED,
            strategy_id=request.strategy_id,
            reason_codes=["UPSTREAM_FAILURE_DAY", "DOWNSTREAM_BLOCKED"],
        )


class _RebasedPaperE2ERunner(PaperE2ERunner):
    """P5J fixture runner that explicitly rebases date-bearing fixture fields."""

    def _collectors(self, request: PaperE2ERunRequest) -> dict[str, Any]:
        results = super()._collectors(request)
        results["krx-daily"] = _rebase_daily_collector(
            results["krx-daily"],
            target_date=request.daily_target_date or request.as_of_date,
            now=request.now,
        )
        return results

    def _portfolio_provider(
        self,
        request: PaperE2ERunRequest,
    ) -> PortfolioStateProviderResult:
        base = super()._portfolio_provider(request)
        payload = copy.deepcopy(base.payload)
        state_time = request.now - timedelta(minutes=5)
        payload["as_of_date"] = request.as_of_date.isoformat()
        payload["state_timestamp"] = state_time.isoformat()
        payload["cash"]["updated_at"] = state_time.isoformat()
        for position in payload.get("positions", []):
            position["updated_at"] = state_time.isoformat()
        for pending in payload.get("pending_orders", []):
            pending["created_at"] = state_time.isoformat()
            if pending.get("valid_until") is not None:
                pending["valid_until"] = (request.now + timedelta(minutes=10)).isoformat()
        payload["exposures"]["updated_at"] = state_time.isoformat()
        payload["daily_usage"]["as_of_date"] = request.as_of_date.isoformat()
        return PortfolioStateProviderResult(
            payload=payload,
            input_fingerprint=_fingerprint(payload),
            network_calls=0,
        )


def _rebase_daily_collector(result: Any, *, target_date: date, now: datetime) -> Any:
    records: list[dict[str, Any]] = []
    for source in result.records:
        record = dict(source)
        record["trade_date"] = target_date.isoformat()
        record["collected_at"] = now.isoformat()
        record["quality_status"] = "PASS"
        records.append(record)
    output_fingerprint = _fingerprint(records)
    manifest = result.manifest.model_copy(
        update={
            "started_at": now,
            "completed_at": now,
            "status": CollectorStatus.PASS.value,
            "warning_count": 0,
            "error_count": 0,
            "output_fingerprint": output_fingerprint,
        }
    )
    return result.model_copy(
        update={
            "status": CollectorStatus.PASS,
            "collected_at": now,
            "records": records,
            "warnings": [],
            "errors": [],
            "output_fingerprint": output_fingerprint,
            "manifest": manifest,
            "is_stale": False,
            "network_calls": 0,
        }
    )


def _assert_p5j_safety(manifest: Any) -> None:
    safety = manifest.safety
    if sum(safety.external_network_calls.values()) != 0:
        raise PaperReplayBatchRunnerError("P5J_EXTERNAL_NETWORK_CALLS_NONZERO")
    if safety.oms_submit_attempted:
        raise PaperReplayBatchRunnerError("P5J_OMS_SUBMIT_ATTEMPTED")
    if safety.live_auto_enabled or safety.kis_real_order_enabled:
        raise PaperReplayBatchRunnerError("P5J_LIVE_FLAG_ENABLED")


def _fingerprint(payload: Any) -> str:
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
