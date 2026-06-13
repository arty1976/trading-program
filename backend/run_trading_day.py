import asyncio
import sys
import os
from datetime import datetime
from zoneinfo import ZoneInfo

# Adjust sys.path to include the root directory when run directly
if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)


from backend.logging_utils import get_logger, trade_id_var

logger = get_logger(__name__)

async def pre_market_phase(target_date: datetime) -> None:
    """Pre-market phase: Data fetching, universe selection, AI decision preparation."""
    logger.info(f"[{target_date.strftime('%Y-%m-%d')}] Starting Pre-Market Phase...")
    # Placeholder for P1+ components
    # await fetch_market_data()
    # await calculate_factors()
    # await generate_ai_decisions()
    logger.info("Pre-Market Phase completed.")

async def market_hours_phase(target_date: datetime) -> None:
    """Market-hours phase: Order execution, position monitoring, risk management."""
    logger.info(f"[{target_date.strftime('%Y-%m-%d')}] Starting Market-Hours Phase...")
    # Placeholder for P1+ components
    # await execute_orders()
    # await monitor_positions()
    # await check_risk_limits()
    logger.info("Market-Hours Phase completed.")

async def post_market_phase(target_date: datetime) -> None:
    """Post-market phase: Reconciliation, portfolio snapshot, audit logging."""
    logger.info(f"[{target_date.strftime('%Y-%m-%d')}] Starting Post-Market Phase...")
    # Placeholder for P1+ components
    # await reconcile_executions()
    # await save_portfolio_snapshot()
    # await generate_audit_logs()
    logger.info("Post-Market Phase completed.")

async def run_trading_day(target_date: datetime | None = None) -> None:
    """Top-level orchestrator for the trading day lifecycle."""
    if target_date is None:
        target_date = datetime.now(ZoneInfo("Asia/Seoul"))
        
    if target_date.tzinfo is None:
        target_date = target_date.replace(tzinfo=ZoneInfo("Asia/Seoul"))
        
    trade_id_var.set(f"day-{target_date.strftime('%Y%m%d')}")
    logger.info(f"=== Trading Day Orchestrator Started for {target_date.strftime('%Y-%m-%d')} ===")
    
    try:
        await pre_market_phase(target_date)
        await market_hours_phase(target_date)
        await post_market_phase(target_date)
        logger.info(f"=== Trading Day Orchestrator Completed Successfully ===")
    except Exception as e:
        logger.exception(f"Trading Day Orchestrator failed: {e}")
        raise
