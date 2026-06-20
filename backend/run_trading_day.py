"""Trading-day dry-run planner with mandatory P1 safety gates."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

from backend.config import Settings, get_settings_for_mode
from backend.logging_utils import get_logger, trade_id_var

logger = get_logger(__name__)
KST = ZoneInfo("Asia/Seoul")
BROKER_MODES = {"kis_virtual", "live_approval", "live_auto"}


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
        raise RuntimeError(f"Required P1 safety components are unavailable: {', '.join(missing)}")
    if settings.TRADING_MODE in BROKER_MODES and guard_registry.reconciler.broker_adapter is None:
        raise RuntimeError(
            f"{settings.TRADING_MODE} requires a configured broker adapter for reconciliation"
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
    price = float(proposal.get("price", market_result.validated_data.close_price))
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
    guard_registry: Any,
    proposals: list[dict[str, Any]] | None = None,
    report_dir: Path | None = None,
) -> dict[str, Any]:
    """Run the safe planning lifecycle. This function never submits broker orders."""
    _require_runtime(settings, guard_registry)
    target_date = target_date or datetime.now(KST)
    if target_date.tzinfo is None:
        target_date = target_date.replace(tzinfo=KST)

    trade_id_var.set(f"day-{target_date:%Y%m%d}")
    logger.info(f"=== Trading Day Orchestrator Started for {target_date:%Y-%m-%d} ===")

    await guard_registry.kill_switch.check_durable()
    await pre_market_phase(target_date)
    planned = await market_hours_phase(
        target_date,
        settings,
        guard_registry,
        proposals or [],
    )
    await post_market_phase(target_date)

    result = {
        "trade_date": target_date.date().isoformat(),
        "mode": settings.TRADING_MODE,
        "status": "NO_TRADE" if not planned else "PLANNED",
        "planned_orders": planned,
        "broker_submission": False,
    }
    output_dir = report_dir or Path("reports")
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"trading_day_{target_date:%Y%m%d}_{settings.TRADING_MODE}.json"
    output_path.write_text(json.dumps(result, ensure_ascii=True, indent=2), encoding="utf-8")
    result["report_path"] = str(output_path)
    logger.info(f"=== Trading Day Orchestrator Completed: {result['status']} ===")
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="K-Stock Quant Auto-Trading Day Runner")
    parser.add_argument(
        "--mode",
        default="dry_run",
        choices=["dry_run", "paper_trading", "kis_virtual", "live_approval", "live_auto"],
    )
    parser.add_argument("--date", default=None, help="Target trading date (YYYY-MM-DD)")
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
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    asyncio.run(_cli_main())
