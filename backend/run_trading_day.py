import asyncio
import sys
import os
import argparse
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


def parse_args() -> argparse.Namespace:
    import argparse
    parser = argparse.ArgumentParser(description="K-Stock Quant Auto-Trading Day Runner")
    parser.add_argument("--mode", type=str, default="dry_run", choices=["dry_run", "paper_trading", "kis_virtual", "live_approval", "live_auto"], help="Trading mode to execute")
    parser.add_argument("--date", type=str, default=None, help="Target trading date (YYYY-MM-DD)")
    return parser.parse_args()


if __name__ == "__main__":
    import argparse
    from backend.main import _init_guards
    from backend.config import get_settings
    
    args = parse_args()
    
    # Override settings TRADING_MODE with command line arg
    settings = get_settings()
    settings.TRADING_MODE = args.mode
    
    target_date = None
    if args.date:
        target_date = datetime.strptime(args.date, "%Y-%m-%d").replace(tzinfo=ZoneInfo("Asia/Seoul"))
    else:
        target_date = datetime.now(ZoneInfo("Asia/Seoul"))
        
    async def main():
        # Initialize guards
        await _init_guards()
        # Run trading day
        await run_trading_day(target_date)
        
    asyncio.run(main())
