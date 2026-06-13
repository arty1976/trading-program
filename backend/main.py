import argparse
import asyncio
import logging
import sys
from datetime import datetime

from backend.config import get_settings
from backend.logging.logger import get_logger
from backend.db.session import engine
from backend.db.models import Base
from backend.run_trading_day import run_trading_day
from backend.utils.datetime_utils import now_kst


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="K-Stock Quant Auto-Trading System Entry Point")
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="Target trading date in YYYY-MM-DD format. Defaults to today (KST)."
    )
    parser.add_argument(
        "--init-db",
        action="store_true",
        help="Initialize database tables and exit."
    )
    return parser.parse_args()


async def init_db() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def main() -> None:
    args = parse_args()
    
    # 1. Load Configuration
    settings = get_settings()
    
    # 2. Setup Logging
    logger = get_logger("main")
    logger.info("Starting K-Stock Quant Auto-Trading System...")
    logger.info(f"Trading Mode: {settings.TRADING_MODE}, KIS Env: {settings.KIS_ENV}")
    
    # 3. Initialize Database
    try:
        await init_db()
        logger.info("Database initialized successfully.")
    except Exception as e:
        logger.error(f"Failed to initialize database: {e}", exc_info=True)
        raise
        
    if args.init_db:
        logger.info("Database initialization complete. Exiting due to --init-db flag.")
        return

    # 4. Determine Target Date
    target_date = None
    if args.date:
        try:
            target_date = datetime.strptime(args.date, "%Y-%m-%d").date()
        except ValueError:
            logger.error(f"Invalid date format: {args.date}. Use YYYY-MM-DD.")
            sys.exit(1)
    else:
        target_date = now_kst().date()
        
    logger.info(f"Target trading date: {target_date}")
    
    # 5. Run Trading Day Orchestrator
    try:
        await run_trading_day(target_date)
    except Exception as e:
        logger.error(f"Trading day execution failed: {e}", exc_info=True)
        sys.exit(1)
        
    logger.info("System shutdown complete.")


if __name__ == "__main__":
    asyncio.run(main())
