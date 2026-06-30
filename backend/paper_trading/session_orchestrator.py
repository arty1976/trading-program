"""P6E paper trading day session orchestrator.

Chains P5J → P6A → P6B → P6C → P6D in a single fail-closed pipeline.
No real KRX/DART/KIS/OpenRouter/Telegram/OMS network calls are made.
All stages use fixture/mock inputs.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.paper_trading.ledger_engine import PaperLedgerEngine, PaperLedgerError
from backend.paper_trading.ledger_manifest import (
    build_paper_ledger_manifest,
    write_paper_ledger_manifest,
)
from backend.paper_trading.ledger_models import (
    PaperMarketSnapshot,
    PaperPosition,
)
from backend.paper_trading.persistence_contracts import (
    PaperPersistenceContractError,
    assert_persistence_receipt_pass,
    assert_session_replay_pass,
)
from backend.paper_trading.persistence_repository import (
    PaperLedgerPersistenceRepository,
)
from backend.paper_trading.pnl_engine import PaperPnLEngine, PaperPnLError
from backend.paper_trading.reconciliation_engine import (
    PaperLedgerReconciliationEngine,
)
from backend.paper_trading.reconciliation_manifest import (
    build_reconciliation_manifest,
    write_reconciliation_manifest,
)
from backend.paper_trading.report_contracts import assert_paper_daily_report_pass
from backend.paper_trading.report_engine import (
    PaperDailyReportEngine,
)
from backend.paper_trading.report_manifest import (
    build_paper_report_manifest,
    write_paper_report_manifest,
)
from backend.paper_trading.session_orchestrator_models import (
    OrchestratorStageResult,
    OrchestratorStageStatus,
    PaperDaySessionInput,
    PaperDaySessionManifest,
    build_day_session_manifest,
)
from backend.paper_trading.session_orchestrator_contracts import (
    PaperSessionOrchestratorContractError,
    validate_session_lineage,
)
from backend.paper_trading.session_replay import PaperSessionReplayService
from backend.paper_trading.fill_engine import SimulatedFillEngine


class PaperSessionOrchestratorError(RuntimeError):
    """Raised when a pipeline stage fails and downstream is blocked."""


class PaperTradingDayOrchestrator:
    """Runs a single paper trading day session through all P6A–P6D stages.

    Network calls: 0  |  oms_submit_attempted: False  |  broker identifiers: not stored
    """

    def __init__(
        self,
        *,
        db_session: AsyncSession,
        manifest_dir: str | Path = "paper_manifests",
    ) -> None:
        self.db_session = db_session
        self.manifest_dir = Path(manifest_dir)
        self._repository = PaperLedgerPersistenceRepository(db_session)
        self._replay_service = PaperSessionReplayService(self._repository)
        self._report_engine = PaperDailyReportEngine(self._repository, self._replay_service)

    async def run_day(
        self,
        *,
        session_input: PaperDaySessionInput,
        p5j_manifest: Any,
        market_snapshots: list[PaperMarketSnapshot],
        order_intents: list[dict[str, Any]],
        initial_positions: list[PaperPosition] | None = None,
        now: datetime,
    ) -> PaperDaySessionManifest:
        """Run a complete paper trading day session end-to-end.

        Stages:
          P5J_DRY_RUN → P6A_LEDGER_FILL → P6B_RECONCILIATION →
          P6C_PERSISTENCE → P6D_REPORT

        If any stage is not PASS, all downstream stages are SKIPPED and an error
        is raised.
        """
        if now.tzinfo is None or now.utcoffset() is None:
            raise PaperSessionOrchestratorError(
                "ORCHESTRATOR_TIME_NOT_TIMEZONE_AWARE"
            )
        stages: list[OrchestratorStageResult] = []
        policy = session_input.policy

        # ──────────────────────────────────────────────
        # Stage 1: P5J_DRY_RUN — verify upstream manifest
        # ──────────────────────────────────────────────
        p5j_stage = self._run_p5j_stage(p5j_manifest)
        stages.append(p5j_stage)
        if self._should_abort(p5j_stage, policy):
            stages = self._skip_remaining(stages, remaining=4)
            raise PaperSessionOrchestratorError(
                f"STAGE_ABORTED:{p5j_stage.stage}:{p5j_stage.status}"
            )
        try:
            validate_session_lineage(
                session_input=session_input,
                p5j_manifest=p5j_manifest,
                market_snapshots=market_snapshots,
                order_intents=order_intents,
            )
        except PaperSessionOrchestratorContractError as exc:
            raise PaperSessionOrchestratorError(str(exc)) from exc

        # ──────────────────────────────────────────────
        # Stage 2: P6A_LEDGER_FILL
        # ──────────────────────────────────────────────
        ledger_stage, ledger_engine = self._run_p6a_stage(
            session_input=session_input,
            p5j_manifest=p5j_manifest,
            market_snapshots=market_snapshots,
            order_intents=order_intents,
            initial_positions=initial_positions,
            now=now,
        )
        stages.append(ledger_stage)
        if self._should_abort(ledger_stage, policy):
            stages = self._skip_remaining(stages, remaining=3)
            raise PaperSessionOrchestratorError(
                f"STAGE_ABORTED:{ledger_stage.stage}:{ledger_stage.status}"
            )

        ledger_snapshot = ledger_engine.snapshot(now=now)

        # ──────────────────────────────────────────────
        # Stage 3: P6B_RECONCILIATION
        # ──────────────────────────────────────────────
        pnl_engine = PaperPnLEngine()
        mark_prices = {snap.symbol: snap.reference_price_krw for snap in market_snapshots}
        try:
            pnl_snapshot = pnl_engine.calculate(
                ledger=ledger_snapshot,
                now=now,
                mark_prices=mark_prices,
            )
        except PaperPnLError as exc:
            recon_stage = OrchestratorStageResult(
                stage="P6B_RECONCILIATION",
                status=OrchestratorStageStatus.FAIL,
                reason_codes=["P6A_PNL_CALCULATION_FAILED"],
                detail=str(exc),
            )
            stages.append(recon_stage)
            stages = self._skip_remaining(stages, remaining=2)
            raise PaperSessionOrchestratorError(
                f"STAGE_ABORTED:P6B_RECONCILIATION:FAIL"
            ) from exc

        recon_engine = PaperLedgerReconciliationEngine()
        reconciliation = recon_engine.reconcile(
            ledger=ledger_snapshot,
            pnl=pnl_snapshot,
            now=now,
        )
        recon_stage = self._make_recon_stage(reconciliation)
        stages.append(recon_stage)
        if self._should_abort(recon_stage, policy):
            stages = self._skip_remaining(stages, remaining=2)
            raise PaperSessionOrchestratorError(
                f"STAGE_ABORTED:{recon_stage.stage}:{recon_stage.status}"
            )

        # write reconciliation manifest
        _recon_manifest = build_reconciliation_manifest(
            ledger=ledger_snapshot,
            pnl=pnl_snapshot,
            result=reconciliation,
            created_at=now,
        )
        try:
            write_reconciliation_manifest(
                _recon_manifest,
                self.manifest_dir / f"reconciliation_manifest_{reconciliation.reconciliation_id}.json",
            )
        except FileExistsError:
            if not policy.idempotent_rerun:
                raise

        # ──────────────────────────────────────────────
        # Stage 4: P6C_PERSISTENCE
        # ──────────────────────────────────────────────
        persist_stage, receipt = await self._run_p6c_stage(
            ledger=ledger_snapshot,
            pnl=pnl_snapshot,
            reconciliation=reconciliation,
            now=now,
        )
        stages.append(persist_stage)
        if self._should_abort(persist_stage, policy):
            stages = self._skip_remaining(stages, remaining=1)
            raise PaperSessionOrchestratorError(
                f"STAGE_ABORTED:{persist_stage.stage}:{persist_stage.status}:"
                f"{persist_stage.detail}"
            )

        paper_session_id = receipt.paper_session_id

        # Extract preflight from order intents
        preflight = None
        for intent in order_intents:
            if intent.get("preflight") is not None:
                preflight = intent["preflight"]
                break

        # write ledger manifest
        _ledger_manifest = build_paper_ledger_manifest(
            p5j_manifest=p5j_manifest,
            preflight=preflight,
            ledger=ledger_snapshot,
            pnl=pnl_snapshot,
            created_at=now,
        )
        try:
            write_paper_ledger_manifest(
                _ledger_manifest,
                self.manifest_dir / f"ledger_manifest_{ledger_snapshot.ledger_id}.json",
            )
        except FileExistsError:
            if not policy.idempotent_rerun:
                raise




        # ──────────────────────────────────────────────
        # Stage 5: P6D_REPORT
        # ──────────────────────────────────────────────
        report_stage, report = await self._run_p6d_stage(
            paper_session_id=paper_session_id,
            now=now,
        )
        stages.append(report_stage)
        if self._should_abort(report_stage, policy):
            raise PaperSessionOrchestratorError(
                f"STAGE_ABORTED:{report_stage.stage}:{report_stage.status}:"
                f"{report_stage.detail}"
            )

        _report_manifest = build_paper_report_manifest(
            report=report,
            now=now,
        )
        write_paper_report_manifest(
            self.manifest_dir / "report_manifest.jsonl",
            _report_manifest,
        )

        # ──────────────────────────────────────────────
        # Build final session manifest
        # ──────────────────────────────────────────────
        replay = await self._replay_service.replay_session(paper_session_id, now=now)
        try:
            assert_session_replay_pass(replay)
        except PaperPersistenceContractError as exc:
            raise PaperSessionOrchestratorError(
                "STAGE_ABORTED:P6C_SESSION_REPLAY:FAIL"
            ) from exc
        day_manifest = build_day_session_manifest(
            paper_session_id=paper_session_id,
            session_date=session_input.session_date,
            strategy_id=session_input.strategy_id,
            p5j_run_id=session_input.p5j_run_id,
            stages=stages,
            report_id=report.report_id,
            report_fingerprint=report.output_fingerprint,
            persistence_receipt_fingerprint=receipt.output_fingerprint,
            session_replay_fingerprint=replay.output_fingerprint,
            ledger_output_fingerprint=ledger_snapshot.output_fingerprint,
            now=now,
        )
        return day_manifest

    # ──────────────────────────────────────────────────
    # Private stage helpers
    # ──────────────────────────────────────────────────

    def _run_p5j_stage(self, p5j_manifest: Any) -> OrchestratorStageResult:
        """Verify P5J manifest is in PASS state."""
        from backend.trading.paper_e2e_contracts import assert_paper_e2e_ready

        try:
            assert_paper_e2e_ready(p5j_manifest)
            # Verify safety evidence: external_network_calls and oms_submit_attempted
            safety = getattr(p5j_manifest, "safety", None)
            if safety is not None:
                ext_calls = getattr(safety, "external_network_calls", 0)
                oms_attempted = getattr(safety, "oms_submit_attempted", False)

                if isinstance(ext_calls, dict):
                    ext_call_count = sum(ext_calls.values())
                else:
                    ext_call_count = int(ext_calls)

                if ext_call_count != 0:
                    raise ValueError(f"P5J manifest external_network_calls={ext_calls}")
                if oms_attempted is not False:
                    raise ValueError("P5J manifest oms_submit_attempted is True")
            return OrchestratorStageResult(
                stage="P5J_DRY_RUN",
                status=OrchestratorStageStatus.PASS,
                reason_codes=["P5J_MANIFEST_PASS"],
            )
        except Exception as exc:
            return OrchestratorStageResult(
                stage="P5J_DRY_RUN",
                status=OrchestratorStageStatus.FAIL,
                reason_codes=["P5J_MANIFEST_NOT_PASS"],
                detail=str(exc)[:200],
            )



    def _run_p6a_stage(
        self,
        *,
        session_input: PaperDaySessionInput,
        p5j_manifest: Any,
        market_snapshots: list[PaperMarketSnapshot],
        order_intents: list[dict[str, Any]],
        initial_positions: list[PaperPosition] | None,
        now: datetime,
    ) -> tuple[OrchestratorStageResult, "PaperLedgerEngine"]:
        """Build ledger and simulate fills using RedactedPreflightSummary intents."""
        try:
            engine = PaperLedgerEngine(
                p5j_manifest=p5j_manifest,
                starting_cash_krw=session_input.starting_cash_krw,
                initial_positions=initial_positions or [],
                created_at=now,
                fill_engine=SimulatedFillEngine(),
            )
            market_map: dict[str, PaperMarketSnapshot] = {
                snap.symbol: snap for snap in market_snapshots
            }
            fill_errors: list[str] = []
            fill_now = now
            for intent in order_intents:
                preflight = intent.get("preflight")
                symbol: str = intent.get("symbol", "")
                market = market_map.get(symbol)
                if preflight is None or market is None:
                    fill_errors.append(f"FAIL:{symbol}:no_preflight_or_market")
                    continue
                try:
                    order = engine.create_order(
                        preflight=preflight,
                        market=market,
                        now=now,
                    )
                    engine.activate_order(order.paper_order_id, now=now)
                    engine.fill_order(
                        order.paper_order_id,
                        market=market,
                        now=fill_now,
                    )
                except PaperLedgerError as exc:
                    fill_errors.append(f"FAIL:{symbol}:{exc}")

            if fill_errors:
                return (
                    OrchestratorStageResult(
                        stage="P6A_LEDGER_FILL",
                        status=OrchestratorStageStatus.FAIL,
                        reason_codes=["P6A_LEDGER_FILL_FAILED"],
                        detail="; ".join(fill_errors)[:400],
                    ),
                    engine,
                )
            return (
                OrchestratorStageResult(
                    stage="P6A_LEDGER_FILL",
                    status=OrchestratorStageStatus.PASS,
                    reason_codes=["P6A_LEDGER_FILL_PASS"],
                ),
                engine,
            )
        except Exception as exc:
            dummy_engine = _DummyLedgerEngine()
            return (
                OrchestratorStageResult(
                    stage="P6A_LEDGER_FILL",
                    status=OrchestratorStageStatus.FAIL,
                    reason_codes=["P6A_LEDGER_ENGINE_FAILED"],
                    detail=str(exc)[:400],
                ),
                dummy_engine,  # type: ignore[return-value]
            )


    def _make_recon_stage(self, reconciliation: Any) -> OrchestratorStageResult:
        from backend.paper_trading.reconciliation_models import ReconciliationStatus

        if reconciliation.status is ReconciliationStatus.PASS:
            return OrchestratorStageResult(
                stage="P6B_RECONCILIATION",
                status=OrchestratorStageStatus.PASS,
                reason_codes=["P6B_RECONCILIATION_PASS"],
            )
        findings = [
            f.code.value if hasattr(f, "code") else str(f)
            for f in reconciliation.invariant_audit.findings
        ]
        return OrchestratorStageResult(
            stage="P6B_RECONCILIATION",
            status=OrchestratorStageStatus.FAIL,
            reason_codes=["P6B_RECONCILIATION_FAIL"] + findings,
        )

    async def _run_p6c_stage(
        self,
        *,
        ledger: Any,
        pnl: Any,
        reconciliation: Any,
        now: datetime,
    ) -> tuple[OrchestratorStageResult, Any]:
        try:
            receipt = await self._repository.persist_session(
                ledger=ledger,
                pnl=pnl,
                reconciliation=reconciliation,
                now=now,
            )
            assert_persistence_receipt_pass(receipt)
            return (
                OrchestratorStageResult(
                    stage="P6C_PERSISTENCE",
                    status=OrchestratorStageStatus.PASS,
                    reason_codes=["P6C_PERSISTENCE_PASS"],
                    detail="idempotent" if receipt.idempotent else "",
                ),
                receipt,
            )
        except Exception as exc:
            return (
                OrchestratorStageResult(
                    stage="P6C_PERSISTENCE",
                    status=OrchestratorStageStatus.FAIL,
                    reason_codes=["P6C_PERSISTENCE_FAILED"],
                    detail=str(exc)[:400],
                ),
                None,
            )

    async def _run_p6d_stage(
        self,
        *,
        paper_session_id: str,
        now: datetime,
    ) -> tuple[OrchestratorStageResult, Any]:
        try:
            report = await self._report_engine.build_report(
                paper_session_id,
                now=now,
            )
            assert_paper_daily_report_pass(report)
            return (
                OrchestratorStageResult(
                    stage="P6D_REPORT",
                    status=OrchestratorStageStatus.PASS,
                    reason_codes=["P6D_REPORT_PASS"],
                ),
                report,
            )
        except Exception as exc:
            return (
                OrchestratorStageResult(
                    stage="P6D_REPORT",
                    status=OrchestratorStageStatus.FAIL,
                    reason_codes=["P6D_REPORT_FAILED"],
                    detail=str(exc)[:400],
                ),
                None,
            )

    @staticmethod
    def _should_abort(stage: OrchestratorStageResult, policy: Any) -> bool:
        del policy
        return stage.status is not OrchestratorStageStatus.PASS

    @staticmethod
    def _skip_remaining(
        stages: list[OrchestratorStageResult],
        remaining: int,
    ) -> list[OrchestratorStageResult]:
        del remaining
        stage_names = [
            "P5J_DRY_RUN",
            "P6A_LEDGER_FILL",
            "P6B_RECONCILIATION",
            "P6C_PERSISTENCE",
            "P6D_REPORT",
        ]
        existing_names = {s.stage for s in stages}
        for name in stage_names:
            if name not in existing_names:
                stages.append(
                    OrchestratorStageResult(
                        stage=name,
                        status=OrchestratorStageStatus.SKIPPED,
                        reason_codes=["UPSTREAM_STAGE_FAILED"],
                    )
                )
        return stages


class _DummyLedgerEngine:
    """Placeholder returned when P6A fails — should never be used."""

    def snapshot(self, *, now: datetime) -> None:  # type: ignore[override]
        raise PaperSessionOrchestratorError("P6A_LEDGER_ENGINE_NOT_AVAILABLE")
