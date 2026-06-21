import argparse
import asyncio
import sys
import os
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any

# Adjust sys.path to include the root directory when run directly
if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)


from backend.config import get_settings
from backend.logging_utils import get_logger, trade_id_var, log_safety_violation

logger = get_logger(__name__)


class GuardRegistry:
    """Registry to hold initialized P1 Safety Guards."""
    def __init__(self) -> None:
        self.risk_guard: Any | None = None
        self.ai_validator: Any | None = None
        self.kill_switch: Any | None = None
        self.live_gate: Any | None = None
        self.data_quality_guard: Any | None = None
        self.order_state_machine: Any | None = None
        self.reconciler: Any | None = None


guard_registry = GuardRegistry()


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
    except ImportError as e:
        logger.critical("Required database initialization module is unavailable.")
        raise RuntimeError("Required database initialization module is unavailable") from e
    except Exception as e:
        logger.error(f"Database initialization failed: {e}")
        raise


async def _init_guards(settings: Any | None = None) -> None:
    """Initialize P1 Safety Guards (Risk Guard, AI Validator, Kill Switch, Live Gate) and register them."""
    logger.info("Initializing P1 Safety Guards...")
    
    settings = settings or get_settings()
    broker_adapter = None
    if settings.TRADING_MODE in {"kis_virtual", "live_approval", "live_auto"}:
        from backend.execution.broker_adapter import BrokerAdapterPurpose
        from backend.execution.kis_adapter import create_kis_adapter

        try:
            broker_adapter = create_kis_adapter(
                purpose=BrokerAdapterPurpose.RECONCILIATION,
                settings=settings,
            )
        except Exception as exc:
            log_safety_violation(
                violation_type="BROKER_ADAPTER_INIT_FAILURE",
                severity="CRITICAL",
                details={
                    "trading_mode": settings.TRADING_MODE,
                    "purpose": BrokerAdapterPurpose.RECONCILIATION,
                },
            )
            raise RuntimeError("Required broker read adapter initialization failed") from exc

    required_guards = (
        ("RiskGuard", "backend.risk.guard", "RiskGuard", "risk_guard", {"settings": settings}),
        ("AIDecisionValidator", "backend.ai.validator", "AIDecisionValidator", "ai_validator", {}),
        ("KillSwitch", "backend.risk.kill_switch", "KillSwitch", "kill_switch", {"settings": settings}),
        ("OperatorApprovalGate", "backend.risk.live_gate", "OperatorApprovalGate", "live_gate", {"settings": settings}),
        ("DataQualityGuard", "backend.data.quality_guard", "DataQualityGuard", "data_quality_guard", {}),
        ("OrderStateMachine", "backend.execution.order_state_machine", "OrderStateMachine", "order_state_machine", {}),
        (
            "ExecutionReconciler",
            "backend.execution.reconciler",
            "ExecutionReconciler",
            "reconciler",
            {"broker_adapter": broker_adapter},
        ),
    )

    for guard_name, module_name, class_name, registry_name, kwargs in required_guards:
        try:
            module = __import__(module_name, fromlist=[class_name])
            guard_class = getattr(module, class_name)
            setattr(guard_registry, registry_name, guard_class(**kwargs))
            logger.info(f"{guard_name} initialized and registered successfully.")
        except Exception as e:
            log_safety_violation(
                violation_type="GUARD_INIT_FAILURE",
                severity="CRITICAL",
                details={"guard": guard_name, "error": str(e)},
            )
            logger.critical(f"Failed to initialize required guard {guard_name}: {e}")
            raise RuntimeError(f"Required guard initialization failed: {guard_name}") from e


async def _assert_durable_safety_latches_clear() -> None:
    from backend.risk.safety_latch import DurableSafetyLatchService

    await DurableSafetyLatchService().assert_clear()


async def _check_alert_subsystem(settings: Any) -> None:
    """Verify outbox availability and config presence without network access."""
    from sqlalchemy import select

    from backend.db.models.system import AlertOutbox
    from backend.db.session import get_session

    async with get_session() as session:
        await session.execute(select(AlertOutbox.id).limit(1))

    raw_token = getattr(settings, "TELEGRAM_BOT_TOKEN", None)
    raw_chat_id = getattr(settings, "TELEGRAM_CHAT_ID", None)
    token = raw_token if isinstance(raw_token, str) and raw_token else None
    chat_id = raw_chat_id if isinstance(raw_chat_id, str) and raw_chat_id else None
    enabled = getattr(settings, "TELEGRAM_ALERTS_ENABLED", False) is True
    if enabled and not (token and chat_id):
        raise RuntimeError(
            "Telegram alerts are enabled but required credentials are missing"
        )

    masked = {
        "bot_token": "********" if token else None,
        "chat_id": "********" if chat_id else None,
    }
    if token and token in str(masked):
        raise RuntimeError("Telegram bot token masking self-check failed")
    if chat_id and chat_id in str(masked):
        raise RuntimeError("Telegram chat ID masking self-check failed")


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
    await _assert_durable_safety_latches_clear()
    await _init_guards(settings)
    
    if args.selfcheck:
        logger.info("Running self-check...")
        try:
            from backend.db import test_connection
            await test_connection()
            logger.info("DB Connection: OK")
            await _check_alert_subsystem(settings)
            logger.info("Alert Outbox: OK")
        except ImportError as e:
            logger.critical("Required database connection test is unavailable.")
            raise RuntimeError("Required database connection test is unavailable") from e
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
        
    await run_trading_day(
        target_date=target_date,
        settings=settings,
        guard_registry=guard_registry,
    )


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
