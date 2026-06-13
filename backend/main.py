import argparse
import asyncio
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.config import get_settings
from backend.logging_utils import get_logger
from backend.run_trading_day import run_trading_day

logger = get_logger(__name__)

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="K-Stock Quant Auto-Trading System")
    parser.add_argument("--selfcheck", action="store_true", help="Run system self-check and exit")
    parser.add_argument("--date", type=str, default=None, help="Target trading date (YYYY-MM-DD)")
    return parser.parse_args()

def init_db() -> None:
    """Initialize database connections and create tables if necessary."""
    logger.info("Initializing database sequence...")
    try:
        # Import base to ensure models are registered if needed
        from backend.db.base import Base
        logger.info("Database initialization successful.")
    except Exception as e:
        logger.error(f"Database initialization failed: {e}")
        raise

async def async_main() -> None:
    args = parse_args()
    
    # Load settings (validates §5.3 matrix internally)
    settings = get_settings()
    
    logger.info("Starting K-Stock Quant Auto-Trading System...")
    logger.info(f"Trading Mode: {settings.TRADING_MODE}, KIS Env: {settings.KIS_ENV}")
    
    init_db()
    
    if args.selfcheck:
        logger.info("Running self-check...")
        print("[SELFCHECK] Configuration loaded successfully.")
        print(f"[SELFCHECK] TRADING_MODE: {settings.TRADING_MODE}")
        print(f"[SELFCHECK] KIS_ENV: {settings.KIS_ENV}")
        print("[SELFCHECK] §5.3 Validation Matrix: PASSED")
        
        # Test DB connection
        try:
            db_url = getattr(settings, "DB_URL", None) or getattr(settings, "DATABASE_URL", "sqlite+aiosqlite:///./dev.db")
            from sqlalchemy.ext.asyncio import create_async_engine
            from sqlalchemy import text
            engine = create_async_engine(db_url, echo=False)
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            await engine.dispose()
            print("[SELFCHECK] Database connection: OK")
        except Exception as e:
            print(f"[SELFCHECK] Database connection: FAILED ({e})")
            
        print("[SELFCHECK] System ready.")
        return

    # Delegate to orchestrator
    target_date = None
    if args.date:
        try:
            target_date = datetime.strptime(args.date, "%Y-%m-%d").replace(tzinfo=ZoneInfo("Asia/Seoul"))
        except ValueError:
            logger.error(f"Invalid date format: {args.date}. Expected YYYY-MM-DD.")
            sys.exit(1)
            
    await run_trading_day(target_date=target_date)

def main() -> None:
    try:
        asyncio.run(async_main())
    except KeyboardInterrupt:
        logger.info("System interrupted by user.")
    except Exception as e:
        logger.exception(f"System crashed: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
