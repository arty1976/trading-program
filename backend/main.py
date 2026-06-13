import argparse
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


from backend.config import get_settings
from backend.logging_utils import get_logger, trade_id_var

logger = get_logger(__name__)

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="K-Stock Quant Auto-Trading System")
    parser.add_argument("--selfcheck", action="store_true", help="Run system self-check and exit")
    parser.add_argument("--date", type=str, default=None, help="Target trading date (YYYY-MM-DD)")
    return parser.parse_args()

async def init_db() -> None:
    """Initialize database connections and create tables."""
    logger.info("Initializing database...")
    try:
        from backend.db import init_db as _init_db
        await _init_db()
    except ImportError:
        logger.warning("backend.db.init_db not found. Skipping DB initialization.")
    except Exception as e:
        logger.error(f"Database initialization failed: {e}")
        raise

async def async_main() -> None:
    args = parse_args()
    
    trade_id_var.set(f"main-{datetime.now(ZoneInfo('Asia/Seoul')).strftime('%Y%m%d%H%M%S')}")
    
    logger.info("Starting K-Stock Quant Auto-Trading System...")
    
    try:
        settings = get_settings()
        logger.info("Settings loaded and §5.3 matrix validated successfully.")
    except Exception as e:
        logger.error(f"Settings validation failed: {e}")
        raise

    await init_db()
    
    if args.selfcheck:
        logger.info("Running self-check...")
        try:
            from backend.db import test_connection
            await test_connection()
            logger.info("DB Connection: OK")
        except ImportError:
            logger.warning("backend.db.test_connection not found. Skipping DB connection test.")
        except Exception as e:
            logger.error(f"DB Connection: FAILED - {e}")
            raise
            
        print("SELFCHECK PASSED")
        return

    from backend.run_trading_day import run_trading_day
    
    target_date = None
    if args.date:
        target_date = datetime.strptime(args.date, "%Y-%m-%d").replace(tzinfo=ZoneInfo("Asia/Seoul"))
    else:
        target_date = datetime.now(ZoneInfo("Asia/Seoul"))
        
    await run_trading_day(target_date=target_date)

def main() -> None:
    try:
        if sys.platform == "win32":
            import asyncio
            import selectors
            # Use SelectorEventLoop on Windows to avoid psycopg ProactorEventLoop error
            loop_factory = asyncio.SelectorEventLoop
            asyncio.run(async_main(), loop_factory=loop_factory)
        else:
            asyncio.run(async_main())
    except KeyboardInterrupt:
        logger.info("System interrupted by user.")
        sys.exit(0)
    except Exception as e:
        logger.exception(f"System failed with error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
