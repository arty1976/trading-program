import argparse
import asyncio
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.config import get_settings
from backend.logging_utils import get_logger
from backend.db.base import Base

logger = get_logger(__name__)


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(description="K-Stock Quant Auto-Trading System")
    parser.add_argument("--selfcheck", action="store_true", help="Run system self-check and exit")
    parser.add_argument("--date", type=str, default=None, help="Target trading date (YYYY-MM-DD)")
    return parser.parse_args()


def init_db() -> None:
    """Initialize database schema synchronously."""
    settings = get_settings()
    url = settings.DATABASE_URL
    
    # Convert async driver URLs to sync equivalents for schema creation
    if "+asyncpg" in url:
        url = url.replace("+asyncpg", "+psycopg2")
    elif "+aiosqlite" in url:
        url = url.replace("+aiosqlite", "")
        
    from sqlalchemy import create_engine
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    logger.info("Database tables created/verified.")


async def async_main() -> None:
    """Async entrypoint for the application."""
    args = parse_args()
    settings = get_settings()
    
    logger.info("Starting K-Stock Quant Auto-Trading System...")
    
    if args.selfcheck:
        logger.info("Running self-check...")
        try:
            # Settings validation matrix is enforced on instantiation
            logger.info(f"[OK] Configuration loaded. Mode: {settings.TRADING_MODE}, KIS_ENV: {settings.KIS_ENV}")
            
            # Test DB connection
            from sqlalchemy.ext.asyncio import create_async_engine
            from sqlalchemy import text
            engine = create_async_engine(settings.DATABASE_URL)
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            await engine.dispose()
            logger.info("[OK] Database connection successful")
            
            print("Self-check completed successfully.")
        except Exception as e:
            logger.error(f"Self-check failed: {e}")
            print(f"Self-check failed: {e}")
            sys.exit(1)
        return

    # Normal execution flow
    init_db()
    
    from backend.run_trading_day import run_trading_day
    
    target_date = None
    if args.date:
        target_date = datetime.strptime(args.date, "%Y-%m-%d").replace(tzinfo=ZoneInfo("Asia/Seoul"))
    else:
        target_date = datetime.now(ZoneInfo("Asia/Seoul"))
        
    await run_trading_day(target_date)


def main() -> None:
    """Main synchronous entrypoint."""
    try:
        asyncio.run(async_main())
    except KeyboardInterrupt:
        logger.info("System interrupted by user.")
    except Exception as e:
        logger.exception(f"System crashed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
