import argparse
import sys
import logging
from datetime import datetime
from zoneinfo import ZoneInfo


def main() -> None:
    parser = argparse.ArgumentParser(description="K-Stock Quant Auto-Trading System Entry Point")
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="Target trading date in YYYY-MM-DD format. Defaults to today (Asia/Seoul).",
    )
    args = parser.parse_args()

    try:
        from backend.config import get_settings
        from backend.logging.logger import get_logger
        from backend.db.session import get_db_session
        from backend.run_trading_day import run_trading_day
        from sqlalchemy import text
    except ImportError as e:
        logging.basicConfig(level=logging.INFO)
        logging.getLogger("main").error(f"Failed to import core modules: {e}")
        sys.exit(1)

    try:
        settings = get_settings()
    except Exception as e:
        logging.basicConfig(level=logging.INFO)
        logging.getLogger("main").error(f"Failed to load configuration: {e}")
        sys.exit(1)

    logger = get_logger("main")
    
    logger.info(f"System starting. TRADING_MODE={settings.TRADING_MODE}, KIS_ENV={settings.KIS_ENV}")
    
    # Verify DB connection (Fail-Closed)
    try:
        with get_db_session() as session:
            session.execute(text("SELECT 1"))
            logger.info("Database connection verified.")
    except Exception as e:
        logger.exception("Failed to connect to database. Failing closed.")
        sys.exit(1)
        
    target_date = None
    if args.date:
        try:
            target_date = datetime.strptime(args.date, "%Y-%m-%d").replace(tzinfo=ZoneInfo("Asia/Seoul"))
        except ValueError:
            logger.error(f"Invalid date format: {args.date}. Expected YYYY-MM-DD.")
            sys.exit(1)
            
    try:
        run_trading_day(target_date=target_date)
    except Exception as e:
        logger.exception("Trading day orchestrator failed.")
        sys.exit(1)


if __name__ == "__main__":
    main()
