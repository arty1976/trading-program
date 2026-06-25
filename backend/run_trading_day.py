"""P5J End-to-End Dry Run Orchestrator.

Chains P5A through P5I in sequence using fixture/mock inputs.
Generates a single end-to-end manifest with:
1. Step-by-step lineage fingerprints with hash chain validation
2. network_calls=0 verification for every step
3. Fail-closed policy enforcement checks
4. Secret-safe manifest (no API keys, no order quantity/price in clear text)
5. oms_submit_attempted=false confirmation
6. LIVE_AUTO_ENABLED=false and KIS_REAL_ORDER_ENABLED=false config verification

Orchestrator aborts chain immediately if any step returns FAILED or NO_TRADE.
No real KRX/DART/KIS/OpenRouter/Telegram/OMS network calls permitted.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime
from inspect import isawaitable
from pathlib import Path
from typing import Any, Awaitable, Callable
from uuid import uuid4
from zoneinfo import ZoneInfo

if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

from backend.config import Settings, get_settings_for_mode
from backend.logging_utils import get_logger, mask_string, trade_id_var
from backend.utils.manifest import (
    DRY_RUN_MANIFEST_SCHEMA_VERSION,
    ConfigVerification,
    DryRunManifest,
    DryRunOverallStatus,
    DryRunStepResult,
    DryRunStepStatus,
    assert_manifest_secret_safe,
    compute_fingerprint,
    compute_lineage_chain_hash,
    store_manifest_in_db,
    write_dry_run_manifest,
)

logger = get_logger(__name__)
KST = ZoneInfo("Asia/Seoul")
BROKER_MODES = {"kis_virtual", "live_approval", "live_auto"}

P5_STEPS: list[tuple[str, str]] = [
    ("P5A", "Data Collection"),
    ("P5B", "Universe Selection"),
    ("P5C", "Factor Calculation"),
    ("P5D", "Candidate Evidence"),
    ("P5E", "Target Weight Strategy"),
    ("P5F", "AI Decision Bridge"),
    ("P5G", "Mock AI Decision Bridge"),
    ("P5H", "Trade Intent Delta"),
    ("P5I", "Candidate Order Preflight"),
]

StepExecutorFn = Callable[
    [str | None, dict[str, Any] | None],
    Awaitable[dict[str, Any]] | dict[str, Any],
]


class StepExecutor:
    """Callable wrapper for a P5 step executor."""

    def __init__(
        self,
        step_id: str,
        step_name: str,
        executor: StepExecutorFn | None = None,
    ) -> None:
        self.step_id = step_id
        self.step_name = step_name
        self.executor = executor

    async def execute(
        self,
        previous_output_fingerprint: str | None,
        step_input: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if self.executor is not None:
            result = self.executor(previous_output_fingerprint, step_input)
            if isawaitable(result):
                result = await result
            return result
        return self._default_execute(previous_output_fingerprint, step_input)

    def _default_execute(
        self,
        previous_output_fingerprint: str | None,
        step_input: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if previous_output_fingerprint is not None:
            input_fingerprint = previous_output_fingerprint
        else:
            input_fingerprint = compute_fingerprint(
                {"step": self.step_id, "initial": True}
            )

        output_payload = {
            "step_id": self.step_id,
            "status": "PASS",
            "fixture": True,
        }
        output_fingerprint = compute_fingerprint(output_payload)
        lineage_chain_hash = compute_lineage_chain_hash(
            previous_output_fingerprint, input_fingerprint
        )

        return {
            "status": "PASS",
            "input_fingerprint": input_fingerprint,
            "output_fingerprint": output_fingerprint,
            "lineage_chain_hash": lineage_chain_hash,
            "network_calls": 0,
            "fail_closed_checks": [
                "network_calls_zero",
                "no_secrets_in_output",
                "no_executable_fields",
            ],
            "details": {"fixture": True},
        }


async def run_p5j_dry_run(
    target_date: datetime,
    settings: Settings,
    step_executors: dict[str, StepExecutorFn] | None = None,
    report_dir: Path | None = None,
) -> DryRunManifest:
    """Run the P5J end-to-end dry-run orchestration.

    Chains P5A through P5I in sequence using fixture/mock inputs.
    Generates a single end-to-end manifest with lineage fingerprints,
    network_calls=0 verification, and fail-closed policy enforcement.

    Aborts chain immediately if any step returns FAILED or NO_TRADE.
    No real network calls permitted.
    """
    # 1. Verify config
    config_verification = ConfigVerification(
        trading_mode=settings.TRADING_MODE,
        kis_env=settings.KIS_ENV,
        live_auto_enabled=settings.LIVE_AUTO_ENABLED,
        kis_real_order_enabled=settings.KIS_REAL_ORDER_ENABLED,
        live_auto_require_release_manifest=settings.LIVE_AUTO_REQUIRE_RELEASE_MANIFEST,
    )

    # 2. Create step executors
    executors: dict[str, StepExecutor] = {}
    for step_id, step_name in P5_STEPS:
        executor_fn = step_executors.get(step_id) if step_executors else None
        executors[step_id] = StepExecutor(step_id, step_name, executor_fn)

    # 3. Run steps in sequence
    step_results: list[DryRunStepResult] = []
    previous_output_fingerprint: str | None = None
    abort_point: str | None = None
    abort_reason: str | None = None

    for step_id, step_name in P5_STEPS:
        if abort_point is not None:
            step_results.append(
                DryRunStepResult(
                    step_id=step_id,
                    step_name=step_name,
                    status=DryRunStepStatus.SKIPPED,
                    fail_closed_checks=["skipped_due_to_abort"],
                    details={"abort_point": abort_point},
                )
            )
            continue

        executor = executors[step_id]

        try:
            result = await executor.execute(previous_output_fingerprint)

            # Validate network_calls
            nc = result.get("network_calls", 0)
            if nc != 0:
                result["status"] = "FAIL"
                result["abort_reason"] = f"network_calls={nc} is non-zero"

            status_str = result.get("status", "FAIL")
            if status_str not in ("PASS", "FAIL", "NO_TRADE"):
                status_str = "FAIL"
                result["abort_reason"] = f"Invalid status: {result.get('status')}"

            is_abort = status_str in ("FAIL", "NO_TRADE")
            abort_msg = result.get("abort_reason") if is_abort else None

            step_result = DryRunStepResult(
                step_id=step_id,
                step_name=step_name,
                status=DryRunStepStatus(status_str),
                input_fingerprint=result.get("input_fingerprint"),
                output_fingerprint=result.get("output_fingerprint"),
                lineage_chain_hash=result.get("lineage_chain_hash"),
                network_calls=0,
                fail_closed_checks=result.get(
                    "fail_closed_checks",
                    [
                        "network_calls_zero",
                        "no_secrets_in_output",
                        "no_executable_fields",
                    ],
                ),
                is_abort_point=is_abort,
                abort_reason=abort_msg,
                details=result.get("details", {}),
            )

            step_results.append(step_result)

            if is_abort:
                abort_point = step_id
                abort_reason = abort_msg or status_str
            else:
                previous_output_fingerprint = step_result.output_fingerprint

        except Exception as exc:
            masked_exc = mask_string(str(exc))
            step_result = DryRunStepResult(
                step_id=step_id,
                step_name=step_name,
                status=DryRunStepStatus.FAIL,
                is_abort_point=True,
                abort_reason=masked_exc,
                fail_closed_checks=["exception_during_execution"],
                details={"error_type": type(exc).__name__},
            )
            step_results.append(step_result)
            abort_point = step_id
            abort_reason = masked_exc

    # 4. Determine overall status
    if abort_point is not None:
        overall_status = DryRunOverallStatus.ABORTED
    elif all(s.status == DryRunStepStatus.PASS for s in step_results):
        overall_status = DryRunOverallStatus.PASS
    else:
        overall_status = DryRunOverallStatus.FAIL

    # 5. Compute output fingerprint
    run_id = f"DRY-{target_date:%Y%m%d}-{uuid4().hex[:12]}"
    created_at = datetime.now(KST)
    completed_at = datetime.now(KST)

    manifest_content = {
        "run_id": run_id,
        "schema_version": DRY_RUN_MANIFEST_SCHEMA_VERSION,
        "trade_date": target_date.date().isoformat(),
        "trading_mode": settings.TRADING_MODE,
        "status": overall_status.value,
        "config_verification": config_verification.model_dump(mode="json"),
        "steps": [s.model_dump(mode="json") for s in step_results],
        "oms_submit_attempted": False,
        "total_network_calls": 0,
        "secret_safe": True,
        "abort_point": abort_point,
        "abort_reason": abort_reason,
    }
    output_fingerprint = compute_fingerprint(manifest_content)

    # 6. Create manifest
    manifest = DryRunManifest(
        run_id=run_id,
        schema_version=DRY_RUN_MANIFEST_SCHEMA_VERSION,
        trade_date=target_date.date().isoformat(),
        trading_mode=settings.TRADING_MODE,
        created_at=created_at,
        completed_at=completed_at,
        status=overall_status,
        config_verification=config_verification,
        steps=step_results,
        total_network_calls=0,
        oms_submit_attempted=False,
        secret_safe=True,
        abort_point=abort_point,
        abort_reason=abort_reason,
        output_fingerprint=output_fingerprint,
    )

    # 7. Write manifest to file
    artifact_root = report_dir or Path("artifacts/dry_run_manifests")
    try:
        write_dry_run_manifest(manifest, artifact_root=artifact_root)
    except Exception as exc:
        logger.warning(f"Failed to write manifest file: {mask_string(exc)}")

    # 8. Store manifest in DB
    try:
        await store_manifest_in_db(manifest)
    except Exception as exc:
        logger.warning(f"Failed to store manifest in DB: {mask_string(exc)}")

    logger.info(
        f"P5J dry-run orchestration completed: status={manifest.status.value}, "
        f"steps={len(manifest.steps)}, abort_point={manifest.abort_point}"
    )

    return manifest


def _require_runtime(settings: Settings, guard_registry: Any) -> None:
    required = (
        "risk_guard",
        "ai_validator",
        "kill_switch",
        "live_gate",
        "data_quality_guard",
        "order_state_machine",
        "reconciler",
    )
    missing = [name for name in required if getattr(guard_registry, name, None) is None]
    if missing:
        raise RuntimeError(
            f"Required P1 safety components are unavailable: {', '.join(missing)}"
        )
    if (
        settings.TRADING_MODE in BROKER_MODES
        and guard_registry.reconciler.broker_adapter is None
    ):
        raise RuntimeError(
            f"{settings.TRADING_MODE} requires a configured broker adapter "
            f"for reconciliation"
        )
    if settings.TRADING_MODE == "live_auto" and not settings.LIVE_AUTO_ENABLED:
        raise RuntimeError("live_auto requires explicit LIVE_AUTO_ENABLED approval")


async def evaluate_order_proposal(
    proposal: dict[str, Any],
    settings: Settings,
    guard_registry: Any,
) -> dict[str, Any]:
    """Run one proposed order through every applicable P1 safety gate."""
    market_result = guard_registry.data_quality_guard.validate(proposal.get("market_data"))
    if not market_result.is_valid:
        return {
            "status": "NO_TRADE",
            "symbol": market_result.symbol,
            "reason": market_result.reason,
            "gate": "data_quality",
        }

    decision = guard_registry.ai_validator.validate(proposal.get("ai_decision"))
    if decision.decision == "HOLD":
        return {
            "status": "NO_TRADE",
            "symbol": decision.symbol,
            "reason": "AI decision is HOLD",
            "gate": "ai_decision",
        }
    metrics = proposal.get("risk_metrics") or {}
    quantity = int(proposal.get("quantity", 0))
    price = float(
        proposal.get("price", market_result.validated_data.close_price)
    )
    if quantity <= 0 or price <= 0:
        return {
            "status": "NO_TRADE",
            "symbol": decision.symbol,
            "reason": "Order quantity and price must be positive",
            "gate": "order_validation",
        }
    proposed_order_value = quantity * price
    if proposed_order_value > decision.max_order_value:
        return {
            "status": "NO_TRADE",
            "symbol": decision.symbol,
            "reason": "Proposed order value exceeds the AI decision maximum",
            "gate": "ai_decision",
        }

    await guard_registry.kill_switch.evaluate_circuit_breaker_durable(
        daily_pnl_pct=metrics["daily_pnl_pct"],
        max_drawdown=metrics["max_drawdown"],
    )
    await guard_registry.kill_switch.check_durable()

    guard_registry.risk_guard.validate_pre_trade(
        symbol=decision.symbol,
        proposed_stock_weight=decision.target_weight,
        sector_name=metrics.get("sector_name"),
        proposed_sector_weight=metrics.get("proposed_sector_weight"),
        theme_name=metrics.get("theme_name"),
        proposed_theme_weight=metrics.get("proposed_theme_weight"),
        daily_pnl_pct=metrics["daily_pnl_pct"],
        monthly_pnl_pct=metrics["monthly_pnl_pct"],
        order_value=proposed_order_value,
        avg_daily_value_20d=metrics["avg_daily_value_20d"],
        current_cash_ratio=metrics["current_cash_ratio"],
        current_open_positions=metrics.get("current_open_positions", 0),
        current_daily_trades=metrics.get("current_daily_trades", 0),
    )

    if settings.TRADING_MODE in BROKER_MODES:
        reconciliation = await guard_registry.reconciler.reconcile()
        if not reconciliation.is_matched:
            guard_registry.reconciler.ensure_trading_allowed()

    intent_id = proposal.get("order_intent_id") or (
        f"{decision.symbol}-{int(decision.valid_until.timestamp())}"
    )
    await guard_registry.live_gate.request_approval(
        intent_id,
        {
            "symbol": decision.symbol,
            "decision": decision.decision,
            "max_order_value": decision.max_order_value,
        },
    )

    if settings.TRADING_MODE == "dry_run":
        order = guard_registry.order_state_machine.create_order(
            order_intent_id=intent_id,
            symbol=decision.symbol,
            client_order_id=proposal.get("client_order_id"),
            decision=decision.decision,
            quantity=quantity,
            price=price,
        )
    else:
        order = await guard_registry.order_state_machine.create_order_persistent(
            order_intent_id=intent_id,
            symbol=decision.symbol,
            client_order_id=proposal.get("client_order_id"),
            decision=decision.decision,
            quantity=quantity,
            price=price,
        )

    return {
        "status": "PLANNED",
        "symbol": decision.symbol,
        "decision": decision.decision,
        "order_intent_id": order.order_intent_id,
        "client_order_id": order.client_order_id,
        "quantity": order.quantity,
        "price": order.price,
        "valid_until": decision.valid_until.isoformat(),
    }


async def pre_market_phase(target_date: datetime) -> None:
    logger.info(f"[{target_date:%Y-%m-%d}] Starting Pre-Market Phase...")
    logger.info("Pre-Market Phase completed.")


async def market_hours_phase(
    target_date: datetime,
    settings: Settings,
    guard_registry: Any,
    proposals: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    logger.info(f"[{target_date:%Y-%m-%d}] Starting Market-Hours Phase...")
    results = [
        await evaluate_order_proposal(proposal, settings, guard_registry)
        for proposal in proposals
    ]
    logger.info("Market-Hours Phase completed.")
    return results


async def post_market_phase(target_date: datetime) -> None:
    logger.info(f"[{target_date:%Y-%m-%d}] Starting Post-Market Phase...")
    logger.info("Post-Market Phase completed.")


async def run_trading_day(
    target_date: datetime | None = None,
    *,
    settings: Settings,
    guard_registry: Any = None,
    proposals: list[dict[str, Any]] | None = None,
    report_dir: Path | None = None,
    step_executors: dict[str, StepExecutorFn] | None = None,
) -> dict[str, Any]:
    """Run the safe planning lifecycle with P5J dry-run orchestration.

    This function never submits broker orders.
    """
    target_date = target_date or datetime.now(KST)
    if target_date.tzinfo is None:
        target_date = target_date.replace(tzinfo=KST)

    trade_id_var.set(f"day-{target_date:%Y%m%d}")
    logger.info(
        f"=== Trading Day Orchestrator Started for {target_date:%Y-%m-%d} ==="
    )

    # Run P5J dry-run orchestration
    manifest: DryRunManifest | None = None
    if settings.TRADING_MODE == "dry_run":
        try:
            manifest = await run_p5j_dry_run(
                target_date=target_date,
                settings=settings,
                step_executors=step_executors,
                report_dir=report_dir,
            )
        except ValueError as exc:
            logger.error(f"P5J dry-run orchestration failed: {exc}")
            manifest = None

    # Run existing guard-based logic if guard_registry is provided
    planned: list[dict[str, Any]] = []
    if guard_registry is not None:
        _require_runtime(settings, guard_registry)
        await guard_registry.kill_switch.check_durable()
        await pre_market_phase(target_date)
        planned = await market_hours_phase(
            target_date,
            settings,
            guard_registry,
            proposals or [],
        )
        await post_market_phase(target_date)

    # Build result dict
    result: dict[str, Any] = {
        "trade_date": target_date.date().isoformat(),
        "mode": settings.TRADING_MODE,
        "status": (
            "NO_TRADE" if (guard_registry is not None and not planned) else (
                manifest.status.value
                if manifest
                else ("NO_TRADE" if not planned else "PLANNED")
            )
        ),
        "planned_orders": planned,
        "broker_submission": False,
    }

    if manifest is not None:
        result["manifest"] = manifest.model_dump(mode="json")
        result["manifest_run_id"] = manifest.run_id
        result["manifest_status"] = manifest.status.value
        result["oms_submit_attempted"] = manifest.oms_submit_attempted
        result["total_network_calls"] = manifest.total_network_calls
        result["secret_safe"] = manifest.secret_safe

    # Write report
    output_dir = report_dir or Path("reports")
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / (
        f"trading_day_{target_date:%Y%m%d}_{settings.TRADING_MODE}.json"
    )
    output_path.write_text(
        json.dumps(result, ensure_ascii=True, indent=2, default=str),
        encoding="utf-8",
    )
    result["report_path"] = str(output_path)

    logger.info(
        f"=== Trading Day Orchestrator Completed: {result['status']} ==="
    )
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="K-Stock Quant Auto-Trading Day Runner"
    )
    parser.add_argument(
        "--mode",
        default="dry_run",
        choices=[
            "dry_run",
            "paper_trading",
            "kis_virtual",
            "live_approval",
            "live_auto",
        ],
    )
    parser.add_argument(
        "--date", default=None, help="Target trading date (YYYY-MM-DD)"
    )
    return parser.parse_args()


async def _cli_main() -> None:
    from backend.main import _init_guards, guard_registry, init_db

    args = parse_args()
    settings = get_settings_for_mode(args.mode)
    await init_db()
    await _init_guards(settings)

    target_date = (
        datetime.strptime(args.date, "%Y-%m-%d").replace(tzinfo=KST)
        if args.date
        else datetime.now(KST)
    )
    result = await run_trading_day(
        target_date,
        settings=settings,
        guard_registry=guard_registry,
    )
    print(json.dumps(result, ensure_ascii=True, default=str))


if __name__ == "__main__":
    asyncio.run(_cli_main())
