import asyncio
import logging
from datetime import date

from backend.logging.logger import get_logger
from backend.utils.datetime_utils import now_kst, is_trading_day
from backend.config import get_settings

logger = get_logger("run_trading_day")


async def pre_market_phase(target_date: date) -> None:
    """Pre-market phase: Data fetching, AI decision making, portfolio rebalancing."""
    logger.info(f"[{target_date}] Starting Pre-Market Phase...")
    # Placeholder for P1+ components
    # await fetch_market_data()
    # await run_ai_decisions()
    logger.info(f"[{target_date}] Pre-Market Phase completed.")


async def market_hours_phase(target_date: date) -> None:
    """Market-hours phase: Order execution, monitoring, risk management."""
    logger.info(f"[{target_date}] Starting Market-Hours Phase...")
    # Placeholder for P1+ components
    # while is_market_open():
    #     await monitor_positions()
    #     await execute_orders()
    #     await asyncio.sleep(60)
    logger.info(f"[{target_date}] Market-Hours Phase completed.")


async def post_market_phase(target_date: date) -> None:
    """Post-market phase: Reconciliation, portfolio snapshot, audit logging."""
    logger.info(f"[{target_date}] Starting Post-Market Phase...")
    # Placeholder for P1+ components
    # await reconcile_executions()
    # await save_portfolio_snapshot()
    logger.info(f"[{target_date}] Post-Market Phase completed.")


async def run_trading_day(target_date: date | None = None) -> None:
    """Top-level orchestrator for the trading day lifecycle."""
    settings = get_settings()
    
    if target_date is None:
        target_date = now_kst().date()
        
    logger.info(f"Initializing trading day orchestrator for {target_date} in {settings.TRADING_MODE} mode.")
    
    # Check if trading day
    if not is_trading_day(target_date):
        logger.info(f"{target_date} is not a trading day. Skipping execution.")
        return
        
    try:
        await pre_market_phase(target_date)
        await market_hours_phase(target_date)
        await post_market_phase(target_date)
    except Exception as e:
        logger.error(f"Critical failure during trading day {target_date}: {e}", exc_info=True)
        raise
        
    logger.info(f"Trading day {target_date} lifecycle completed successfully.")
