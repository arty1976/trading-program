import argparse
import asyncio
import sys
import os


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="K-Stock Quant Auto-Trading System")
    parser.add_argument(
        "--mode",
        type=str,
        choices=["dry_run", "paper_trading", "kis_virtual", "live_approval", "live_auto"],
        default=None,
        help="Override TRADING_MODE from environment"
    )
    return parser.parse_args()


async def main() -> None:
    args = parse_args()
    
    if args.mode:
        os.environ["TRADING_MODE"] = args.mode
        
    # Import after setting env var to ensure singleton picks it up if evaluated at import
    from backend.config import get_settings
    from backend.logging_utils import get_logger
    from backend.db import Base
    from backend.run_trading_day import run_trading_day
    
    logger = get_logger(__name__)
    
    try:
        settings = get_settings()
    except Exception as e:
        print(f"FATAL: Configuration validation failed. Fail-closed. Error: {e}", file=sys.stderr)
        sys.exit(1)
        
    logger.info(f"System starting in TRADING_MODE={settings.TRADING_MODE}, KIS_ENV={settings.KIS_ENV}")
    
    from sqlalchemy.ext.asyncio import create_async_engine
    
    async def init_db() -> None:
        engine = create_async_engine(settings.DATABASE_URL, echo=False)
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            logger.info("Database tables verified/created successfully.")
        finally:
            await engine.dispose()

    try:
        await init_db()
    except Exception as e:
        logger.error(f"Database initialization failed: {e}")
        raise
        
    try:
        await run_trading_day()
    except Exception as e:
        logger.error(f"Trading day orchestrator failed: {e}")
        raise
        
    logger.info("System shutdown complete.")


if __name__ == "__main__":
    asyncio.run(main())
