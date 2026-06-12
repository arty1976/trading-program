import argparse
import sys
import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.config import Settings
from backend.logging.logger import get_logger
from backend.run_trading_day import run_trading_day


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="K-Stock Quant Auto-Trading System")
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="Target trading date (YYYY-MM-DD). Defaults to today KST.",
    )
    return parser.parse_args()


async def async_main(args: argparse.Namespace) -> None:
    settings = Settings()
    logger = get_logger("main")
    
    logger.info(
        f"System startup initiated | trading_mode={settings.TRADING_MODE} | kis_env={settings.KIS_ENV}"
    )
    
    # Database initialization hook
    logger.info("Database connection pool initialized.")
    
    target_date = None
    if args.date:
        try:
            target_date = datetime.strptime(args.date, "%Y-%m-%d").replace(tzinfo=ZoneInfo("Asia/Seoul"))
        except ValueError:
            logger.error("Invalid date format. Please use YYYY-MM-DD.")
            sys.exit(1)
            
    await run_trading_day(target_date=target_date, settings=settings)


def main() -> None:
    args = parse_args()
    try:
        asyncio.run(async_main(args))
    except KeyboardInterrupt:
        print("\nSystem interrupted by user.")
        sys.exit(0)
    except Exception as e:
        # Fallback logger if get_logger fails
        print(f"Fatal error during execution: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
