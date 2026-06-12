import asyncio
from datetime import datetime
from typing import Optional

from backend.config import Settings
from backend.logging.logger import get_logger
from backend.utils.datetime_utils import now_kst, is_trading_day

logger = get_logger("orchestrator")


async def pre_market_phase(settings: Settings) -> None:
    """Pre-market phase: Data fetching, universe selection, AI decision."""
    logger.info("Starting PRE-MARKET phase...")
    # Placeholder for P1+ components
    logger.info("PRE-MARKET phase completed.")


async def market_hours_phase(settings: Settings) -> None:
    """Market-hours phase: Order execution, monitoring, risk management."""
    logger.info("Starting MARKET-HOURS phase...")
    # Placeholder for P1+ components
    logger.info("MARKET-HOURS phase completed.")


async def post_market_phase(settings: Settings) -> None:
    """Post-market phase: Reconciliation, portfolio snapshot, audit logging."""
    logger.info("Starting POST-MARKET phase...")
    # Placeholder for P1+ components
    logger.info("POST-MARKET phase completed.")


async def run_trading_day(target_date: Optional[datetime] = None, settings: Optional[Settings] = None) -> None:
    """Top-level orchestrator for the trading day lifecycle."""
    if settings is None:
        settings = Settings()
        
    current_time = target_date or now_kst()
    
    logger.info(f"Orchestrator started for trading day: {current_time.strftime('%Y-%m-%d')}")
    
    if not is_trading_day(current_time):
        logger.info(f"{current_time.strftime('%Y-%m-%d')} is not a trading day. Exiting orchestrator.")
        return

    try:
        await pre_market_phase(settings)
        await market_hours_phase(settings)
        await post_market_phase(settings)
        logger.info("Trading day lifecycle completed successfully.")
    except Exception as e:
        logger.exception(f"Trading day orchestrator failed: {e}")
        raise
