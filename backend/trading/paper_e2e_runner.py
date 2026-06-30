"""Fixture-only P5A-P5I paper trading end-to-end dry-run runner."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from backend.ai.candidate_evidence_builder import CandidateEvidenceBuilder
from backend.ai.decision_bridge import validate_ai_decision_against_target
from backend.data.collectors.fixture_loader import replay_collector_fixture
from backend.data.factor_engine import FactorEngine
from backend.data.universe_builder import UniverseBuilder
from backend.portfolio.fixture_loader import load_portfolio_state_fixture
from backend.portfolio.state_builder import PortfolioStateBuilder
from backend.strategy.target_weight_builder import TargetWeightBuilder
from backend.strategy.target_weight_models import StrategyPolicy
from backend.trading.candidate_order_preflight import CandidateOrderRiskPreflightBuilder
from backend.trading.candidate_order_preflight_models import (
    CandidateOrderPreflightMarketInput,
)
from backend.trading.paper_e2e_contracts import assert_paper_e2e_ready
from backend.trading.paper_e2e_manifest import (
    build_paper_e2e_manifest,
    canonical_fingerprint,
)
from backend.trading.paper_e2e_models import (
    ALL_STAGE_ORDER,
    PaperE2ERunRequest,
    PaperE2ERunResult,
    PaperE2ESafetyEvidence,
    PaperE2EStatus,
    PaperE2EStepEvidence,
    PaperE2EStepName,
    PaperE2EStepStatus,
    RedactedPreflightSummary,
    redacted_preflight_fingerprint,
)
from backend.trading.trade_intent_builder import TradeIntentDeltaBuilder


class PaperE2ERunner:
    """Run existing P5A-P5I builders without opening approval or OMS boundaries."""

    def __init__(
        self,
        *,
        repository_root: str | Path | None = None,
        universe_builder: UniverseBuilder | None = None,
        factor_engine: FactorEngine | None = None,
        portfolio_builder: PortfolioStateBuilder | None = None,
        trade_intent_builder: TradeIntentDeltaBuilder | None = None,
        preflight_builder: CandidateOrderRiskPreflightBuilder | None = None,
        collector_replay: Callable[..., Any] = replay_collector_fixture,
    ) -> None:
        self.repository_root = Path(repository_root or Path(__file__).resolve().parents[2])
        self.collector_fixture_root = self.repository_root / "tests/fixtures/collectors"
        self.portfolio_fixture = (
            self.repository_root / "tests/fixtures/portfolio/portfolio_state_pass.json"
        )
        self.universe_builder = universe_builder or UniverseBuilder()
        self.factor_engine = factor_engine or FactorEngine()
        self.portfolio_builder = portfolio_builder or PortfolioStateBuilder()
        self.trade_intent_builder = trade_intent_builder or TradeIntentDeltaBuilder()
        self.preflight_builder = preflight_builder or CandidateOrderRiskPreflightBuilder()
        self.collector_replay = collector_replay

    def run(self, request: PaperE2ERunRequest | None = None) -> PaperE2ERunResult:
        request = request or PaperE2ERunRequest()
        run_id = f"P5J-{request.as_of_date:%Y%m%d}-{canonical_fingerprint(request)[:16]}"
        safety = PaperE2ESafetyEvidence()
        steps: list[PaperE2EStepEvidence] = []
        current_stage = PaperE2EStepName.COLLECTORS
        current_inputs: dict[str, str] = {}

        try:
            collectors = self._collectors(request)
            collector_inputs = {
                name: result.input_fingerprint for name, result in collectors.items()
            }
            collector_outputs = {
                name: result.output_fingerprint for name, result in collectors.items()
            }
            collector_fingerprint = canonical_fingerprint(collector_outputs)
            collector_network_calls = sum(
                result.network_calls for result in collectors.values()
            )
            collector_statuses = {result.status.value for result in collectors.values()}
            collector_status = (
                PaperE2EStepStatus.FAIL
                if "FAIL" in collector_statuses or collector_network_calls
                else PaperE2EStepStatus.WARN
                if "WARN" in collector_statuses
                else PaperE2EStepStatus.PASS
            )
            steps.append(
                _step(
                    stage=current_stage,
                    status=collector_status,
                    inputs=collector_inputs,
                    output=collector_fingerprint,
                    network_calls=collector_network_calls,
                    reason_codes=[f"COLLECTORS_{collector_status.value}"],
                    warning_count=sum(len(result.warnings) for result in collectors.values()),
                    error_count=sum(len(result.errors) for result in collectors.values()),
                )
            )
            if collector_status is not PaperE2EStepStatus.PASS:
                return self._blocked_result(
                    request=request,
                    run_id=run_id,
                    safety=safety,
                    steps=steps,
                    reason=f"P5A_{collector_status.value}",
                )

            current_stage = PaperE2EStepName.UNIVERSE
            current_inputs = {**collector_outputs, "collectors": collector_fingerprint}
            universe = self.universe_builder.build(
                listed_stocks=collectors["krx-listed"],
                daily_prices=collectors["krx-daily"],
                disclosures=collectors["dart-disclosures"],
                financials=collectors["dart-financials"],
                as_of_date=request.as_of_date,
                now=request.now,
            )
            universe_status = PaperE2EStepStatus(universe.quality_status.value)
            steps.append(
                _step(
                    stage=current_stage,
                    status=universe_status,
                    inputs=current_inputs,
                    output=universe.output_fingerprint,
                    network_calls=universe.manifest.network_calls,
                    reason_codes=[f"UNIVERSE_{universe_status.value}"],
                    warning_count=len(universe.warnings),
                    error_count=len(universe.errors),
                )
            )
            if (
                universe_status is not PaperE2EStepStatus.PASS
                or universe.manifest.network_calls != 0
            ):
                return self._blocked_result(
                    request=request,
                    run_id=run_id,
                    safety=safety,
                    steps=steps,
                    reason=f"P5B_{universe_status.value}",
                )

            current_stage = PaperE2EStepName.FACTOR_REGIME
            current_inputs = {
                "universe": universe.output_fingerprint,
                "daily_prices": collectors["krx-daily"].output_fingerprint,
                "financials": collectors["dart-financials"].output_fingerprint,
            }
            factor = self.factor_engine.build(
                universe=universe,
                daily_prices=collectors["krx-daily"],
                financials=collectors["dart-financials"],
                price_history=_price_history(request.as_of_date),
                factor_inputs=_factor_inputs(request.as_of_date),
                market_regime_inputs=_market_regime_inputs(request),
                as_of_date=request.as_of_date,
                now=request.now,
            )
            factor_status = PaperE2EStepStatus(factor.quality_status.value)
            steps.append(
                _step(
                    stage=current_stage,
                    status=factor_status,
                    inputs=current_inputs,
                    output=factor.output_fingerprint,
                    network_calls=factor.manifest.network_calls,
                    reason_codes=[
                        f"FACTOR_{factor_status.value}",
                        f"MARKET_REGIME_{factor.market_regime.regime.value}",
                    ],
                    warning_count=len(factor.warnings),
                    error_count=len(factor.errors),
                )
            )
            if (
                factor_status is not PaperE2EStepStatus.PASS
                or factor.manifest.network_calls != 0
            ):
                return self._blocked_result(
                    request=request,
                    run_id=run_id,
                    safety=safety,
                    steps=steps,
                    reason=f"P5C_{factor_status.value}",
                )

            current_stage = PaperE2EStepName.CANDIDATE_EVIDENCE
            current_inputs = {
                "universe": universe.output_fingerprint,
                "factor": factor.output_fingerprint,
            }
            candidates = CandidateEvidenceBuilder(
                strategy_id=request.strategy_id
            ).build(
                universe=universe,
                factor_snapshot=factor,
                as_of_date=request.as_of_date,
                now=request.now,
            )
            candidate_status = PaperE2EStepStatus(candidates.status.value)
            steps.append(
                _step(
                    stage=current_stage,
                    status=candidate_status,
                    inputs=current_inputs,
                    output=candidates.output_fingerprint,
                    network_calls=candidates.manifest.network_calls,
                    reason_codes=[f"CANDIDATE_EVIDENCE_{candidate_status.value}"],
                    warning_count=len(candidates.warnings),
                    error_count=len(candidates.errors),
                )
            )
            if (
                candidate_status is not PaperE2EStepStatus.PASS
                or candidates.manifest.network_calls != 0
            ):
                return self._blocked_result(
                    request=request,
                    run_id=run_id,
                    safety=safety,
                    steps=steps,
                    reason=f"P5D_{candidate_status.value}",
                )

            current_stage = PaperE2EStepName.TARGET_WEIGHT
            current_inputs = {"candidate_evidence": candidates.output_fingerprint}
            target = TargetWeightBuilder(
                StrategyPolicy(strategy_id=request.strategy_id)
            ).build(
                packet=candidates,
                as_of_date=request.as_of_date,
                now=request.now,
            )
            target_status = PaperE2EStepStatus(target.status.value)
            steps.append(
                _step(
                    stage=current_stage,
                    status=target_status,
                    inputs=current_inputs,
                    output=target.output_fingerprint,
                    network_calls=target.manifest.network_calls,
                    reason_codes=[f"TARGET_WEIGHT_{target_status.value}"],
                    warning_count=len(target.warnings),
                    error_count=len(target.errors),
                )
            )
            if (
                target_status is not PaperE2EStepStatus.PASS
                or target.manifest.network_calls != 0
            ):
                return self._blocked_result(
                    request=request,
                    run_id=run_id,
                    safety=safety,
                    steps=steps,
                    reason=f"P5E_{target_status.value}",
                )

            current_stage = PaperE2EStepName.AI_DECISION_BRIDGE
            current_inputs = {"target_weight": target.output_fingerprint}
            bridge = validate_ai_decision_against_target(
                _mock_ai_decision(target=target, now=request.now),
                target,
            )
            bridge_fingerprint = canonical_fingerprint(bridge)
            bridge_status = PaperE2EStepStatus(bridge.status.value)
            steps.append(
                _step(
                    stage=current_stage,
                    status=bridge_status,
                    inputs=current_inputs,
                    output=bridge_fingerprint,
                    network_calls=bridge.network_calls,
                    reason_codes=[code.value for code in bridge.reason_codes],
                    warning_count=len(bridge.warnings),
                    error_count=len(bridge.errors),
                )
            )
            if (
                bridge_status is not PaperE2EStepStatus.PASS
                or bridge.network_calls != 0
            ):
                return self._blocked_result(
                    request=request,
                    run_id=run_id,
                    safety=safety,
                    steps=steps,
                    reason=f"P5F_{bridge_status.value}",
                )

            current_stage = PaperE2EStepName.PORTFOLIO_STATE
            provider_result = self._portfolio_provider(request)
            current_inputs = {
                "target_weight": target.output_fingerprint,
                "ai_decision_bridge": bridge_fingerprint,
                "portfolio_fixture": provider_result.input_fingerprint,
            }
            portfolio = self.portfolio_builder.build(
                provider_result=provider_result,
                as_of_date=request.as_of_date,
                now=request.now,
            )
            portfolio_status = PaperE2EStepStatus(portfolio.status.value)
            steps.append(
                _step(
                    stage=current_stage,
                    status=portfolio_status,
                    inputs=current_inputs,
                    output=portfolio.output_fingerprint,
                    network_calls=portfolio.manifest.network_calls,
                    reason_codes=[f"PORTFOLIO_STATE_{portfolio_status.value}"],
                    warning_count=len(portfolio.warnings),
                    error_count=len(portfolio.errors),
                )
            )
            if (
                portfolio_status is not PaperE2EStepStatus.PASS
                or portfolio.manifest.network_calls != 0
            ):
                return self._blocked_result(
                    request=request,
                    run_id=run_id,
                    safety=safety,
                    steps=steps,
                    reason=f"P5G_{portfolio_status.value}",
                )

            current_stage = PaperE2EStepName.TRADE_INTENT
            current_inputs = {
                "target_weight": target.output_fingerprint,
                "ai_decision_bridge": bridge_fingerprint,
                "portfolio_state": portfolio.output_fingerprint,
            }
            trade_intent = self.trade_intent_builder.build(
                target_snapshot=target,
                bridge_result=bridge,
                portfolio_state=portfolio,
                now=request.now,
            )
            intent_status = PaperE2EStepStatus(trade_intent.status.value)
            steps.append(
                _step(
                    stage=current_stage,
                    status=intent_status,
                    inputs=current_inputs,
                    output=trade_intent.output_fingerprint,
                    network_calls=trade_intent.manifest.network_calls,
                    reason_codes=[f"TRADE_INTENT_{intent_status.value}"],
                    warning_count=len(trade_intent.warnings),
                    error_count=len(trade_intent.errors),
                )
            )
            if (
                intent_status is not PaperE2EStepStatus.PASS
                or trade_intent.manifest.network_calls != 0
            ):
                return self._blocked_result(
                    request=request,
                    run_id=run_id,
                    safety=safety,
                    steps=steps,
                    reason=f"P5H_{intent_status.value}",
                )

            current_stage = PaperE2EStepName.CANDIDATE_ORDER_PREFLIGHT
            current_inputs = {
                "target_weight": target.output_fingerprint,
                "ai_decision_bridge": bridge_fingerprint,
                "portfolio_state": portfolio.output_fingerprint,
                "trade_intent": trade_intent.output_fingerprint,
            }
            symbol = trade_intent.deltas[0].symbol
            price_record = next(
                row for row in collectors["krx-daily"].records if row["symbol"] == symbol
            )
            preflight = self.preflight_builder.build(
                trade_intent=trade_intent,
                target_snapshot=target,
                bridge_result=bridge,
                portfolio_state=portfolio,
                market_input=CandidateOrderPreflightMarketInput(
                    symbol=symbol,
                    close_price_krw=price_record["close_price"],
                    avg_trading_value_20d_krw=price_record["trading_value"],
                    bid_ask_spread_pct=request.bid_ask_spread_pct,
                    volatility_20d=Decimal("0.01"),
                    market_regime=factor.market_regime.regime.value,
                ),
                trading_mode=request.trading_mode,
                run_id=run_id,
                now=request.now,
            )
            preflight_status = PaperE2EStepStatus(preflight.status.value)
            steps.append(
                _step(
                    stage=current_stage,
                    status=preflight_status,
                    inputs=current_inputs,
                    output=preflight.output_fingerprint,
                    network_calls=preflight.manifest.network_calls,
                    reason_codes=[
                        code.value for code in preflight.evidence[0].reason_codes
                    ],
                    warning_count=len(preflight.warnings),
                    error_count=len(preflight.errors),
                    downstream_allowed=False,
                )
            )
            if (
                preflight_status is not PaperE2EStepStatus.PASS
                or preflight.manifest.network_calls != 0
            ):
                return self._blocked_result(
                    request=request,
                    run_id=run_id,
                    safety=safety,
                    steps=steps,
                    reason=f"P5I_{preflight_status.value}",
                )
        except Exception as exc:
            if not steps or steps[-1].stage is not current_stage:
                steps.append(
                    PaperE2EStepEvidence(
                        stage=current_stage,
                        status=PaperE2EStepStatus.FAIL,
                        executed=True,
                        input_fingerprints=current_inputs,
                        output_fingerprint=None,
                        network_calls=0,
                        downstream_allowed=False,
                        reason_codes=[f"{current_stage.value}_EXCEPTION"],
                        error_count=1,
                    )
                )
            return self._blocked_result(
                request=request,
                run_id=run_id,
                safety=safety,
                steps=steps,
                reason=f"{current_stage.value}:{type(exc).__name__}",
                failed=True,
            )

        _append_terminal_boundaries(steps, preflight.output_fingerprint)
        manifest = build_paper_e2e_manifest(
            run_id=run_id,
            as_of_date=request.as_of_date,
            created_at=request.now,
            status=PaperE2EStatus.PASS,
            steps=steps,
            safety=safety,
        )
        assert_paper_e2e_ready(manifest)
        evidence = preflight.evidence[0]
        preflight_summary = {
            "symbol": evidence.symbol,
            "strategy_id": evidence.strategy_id,
            "side_hint": evidence.side_hint.value,
            "risk_guard_status": str(evidence.risk_guard_status),
            "risk_guard_allowed": evidence.risk_guard_allowed,
            "risk_guard_score": evidence.risk_guard_score,
            "builder_notional_hint_krw": evidence.builder_notional_hint_krw,
            "preflight_output_fingerprint": preflight.output_fingerprint,
            "reason_codes": [code.value for code in evidence.reason_codes],
            "builder_output_redacted": True,
            "executable_order_fields_present": False,
        }
        return PaperE2ERunResult(
            manifest=manifest,
            redacted_preflight=RedactedPreflightSummary(
                **preflight_summary,
                summary_fingerprint=redacted_preflight_fingerprint(preflight_summary),
            ),
        )

    def _collectors(self, request: PaperE2ERunRequest) -> dict[str, Any]:
        target_date = request.daily_target_date or request.as_of_date
        return {
            "krx-listed": self.collector_replay(
                "krx-listed",
                self.collector_fixture_root / "krx_listed_stocks_sample.json",
                now=request.now,
            ),
            "krx-daily": self.collector_replay(
                "krx-daily",
                self.collector_fixture_root / "krx_daily_prices_sample.json",
                target_date=target_date,
                now=request.now,
            ),
            "dart-disclosures": self.collector_replay(
                "dart-disclosures",
                self.collector_fixture_root / "dart_disclosures_sample.json",
                now=request.now,
            ),
            "dart-financials": self.collector_replay(
                "dart-financials",
                self.collector_fixture_root / "dart_financials_sample.json",
                now=request.now,
            ),
        }

    def _portfolio_provider(self, request: PaperE2ERunRequest) -> Any:
        """Load fixture portfolio state; P6F overrides this for date rebasing."""
        del request
        return load_portfolio_state_fixture(self.portfolio_fixture)

    def _blocked_result(
        self,
        *,
        request: PaperE2ERunRequest,
        run_id: str,
        safety: PaperE2ESafetyEvidence,
        steps: list[PaperE2EStepEvidence],
        reason: str,
        failed: bool = False,
    ) -> PaperE2ERunResult:
        completed = {step.stage for step in steps}
        for stage in ALL_STAGE_ORDER:
            if stage not in completed:
                steps.append(
                    PaperE2EStepEvidence(
                        stage=stage,
                        status=PaperE2EStepStatus.BLOCKED,
                        executed=False,
                        downstream_allowed=False,
                        reason_codes=["UPSTREAM_NOT_PASS"],
                    )
                )
        status = PaperE2EStatus.FAIL if failed else PaperE2EStatus.BLOCKED
        manifest = build_paper_e2e_manifest(
            run_id=run_id,
            as_of_date=request.as_of_date,
            created_at=request.now,
            status=status,
            steps=steps,
            safety=safety,
            warnings=[] if failed else [reason],
            errors=[reason] if failed else [],
        )
        return PaperE2ERunResult(manifest=manifest)


def run_paper_e2e_dry_run(
    request: PaperE2ERunRequest | None = None,
) -> PaperE2ERunResult:
    return PaperE2ERunner().run(request)


def _step(
    *,
    stage: PaperE2EStepName,
    status: PaperE2EStepStatus,
    inputs: dict[str, str],
    output: str,
    network_calls: int,
    reason_codes: list[str],
    warning_count: int = 0,
    error_count: int = 0,
    downstream_allowed: bool | None = None,
) -> PaperE2EStepEvidence:
    allowed = status is PaperE2EStepStatus.PASS and network_calls == 0
    return PaperE2EStepEvidence(
        stage=stage,
        status=status,
        executed=True,
        input_fingerprints=inputs,
        output_fingerprint=output,
        network_calls=network_calls,
        downstream_allowed=allowed if downstream_allowed is None else downstream_allowed,
        reason_codes=reason_codes,
        warning_count=warning_count,
        error_count=error_count,
    )


def _append_terminal_boundaries(steps: list[PaperE2EStepEvidence], preflight_fp: str) -> None:
    steps.extend(
        [
            PaperE2EStepEvidence(
                stage=PaperE2EStepName.APPROVAL_GATE,
                status=PaperE2EStepStatus.BLOCKED,
                executed=False,
                input_fingerprints={"candidate_order_preflight": preflight_fp},
                downstream_allowed=False,
                reason_codes=["DRY_RUN_APPROVAL_GATE_NOT_CALLED"],
            ),
            PaperE2EStepEvidence(
                stage=PaperE2EStepName.OMS_SUBMIT,
                status=PaperE2EStepStatus.BLOCKED,
                executed=False,
                input_fingerprints={"candidate_order_preflight": preflight_fp},
                downstream_allowed=False,
                reason_codes=["DRY_RUN_OMS_SUBMIT_FORBIDDEN"],
            ),
        ]
    )


def _price_history(as_of_date) -> list[dict[str, Any]]:
    return [
        {
            "symbol": "005930",
            "trade_date": (as_of_date - timedelta(days=4)).isoformat(),
            "close_price": "68000",
            "volume": 11_000_000,
            "trading_value": "748000000000",
        },
        {
            "symbol": "005930",
            "trade_date": (as_of_date - timedelta(days=3)).isoformat(),
            "close_price": "69000",
            "volume": 11_800_000,
            "trading_value": "814200000000",
        },
        {
            "symbol": "005930",
            "trade_date": as_of_date.isoformat(),
            "close_price": "71000",
            "volume": 12_500_000,
            "trading_value": "884000000000",
        },
    ]


def _factor_inputs(as_of_date) -> list[dict[str, Any]]:
    return [
        {
            "symbol": "005930",
            "as_of_date": as_of_date.isoformat(),
            "market_cap": "420000000000000",
            "foreign_net_buy": "4000000000",
            "institution_net_buy": "3000000000",
        }
    ]


def _market_regime_inputs(request: PaperE2ERunRequest) -> dict[str, Any]:
    return {
        "as_of_date": request.as_of_date.isoformat(),
        "index_close": "3200",
        "index_ma20": "3150",
        "index_ma60": "3000",
        "advancers": 600,
        "decliners": 300,
        "market_volatility": str(request.market_volatility),
        "crisis_indicator": False,
    }


def _mock_ai_decision(*, target, now) -> dict[str, Any]:
    proposal = target.proposals[0]
    return {
        "symbol": proposal.symbol,
        "name": proposal.name,
        "strategy_id": target.strategy_id,
        "decision": "BUY",
        "confidence": 0.95,
        "target_weight": float(proposal.target_weight),
        "max_order_value": 0,
        "valid_until": (now + timedelta(minutes=10)).isoformat(),
        "reason_codes": [proposal.source_reason_codes[0]],
        "risk_notes": [proposal.risk_notes[0]],
        "invalidate_if": ["DATA_QUALITY_FAILURE"],
        "reason_text": "Deterministic P5J mock decision; no model network call.",
        "lineage": target.lineage.model_dump(mode="json"),
    }
