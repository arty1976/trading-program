import pytest
import sys
import os
from unittest.mock import patch, MagicMock, AsyncMock


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    env_vars = [
        "TRADING_MODE", "KIS_ENV", "KIS_APP_KEY", "KIS_APP_SECRET", 
        "KIS_ACCOUNT_NO", "DATABASE_URL", "DAILY_LOSS_LIMIT", 
        "MAX_POSITION_WEIGHT", "MAX_PORTFOLIO_ITEMS", "LOG_LEVEL", "TZ",
        "KIS_ACCOUNT_PASSWORD"
    ]
    for var in env_vars:
        monkeypatch.delenv(var, raising=False)


from backend.main import parse_args, main


def test_parse_args_default():
    with patch('sys.argv', ['main.py']):
        args = parse_args()
        assert args.mode is None


def test_parse_args_with_mode():
    with patch('sys.argv', ['main.py', '--mode', 'paper_trading']):
        args = parse_args()
        assert args.mode == 'paper_trading'


@pytest.mark.asyncio
async def test_main_success():
    with patch('sys.argv', ['main.py']), \
         patch('backend.config.get_settings') as mock_get_settings, \
         patch('backend.logging_utils.get_logger') as mock_get_logger, \
         patch('backend.db.Base') as mock_base, \
         patch('backend.run_trading_day.run_trading_day', new_callable=AsyncMock) as mock_run, \
         patch('sqlalchemy.ext.asyncio.create_async_engine') as mock_engine:
        
        mock_settings = MagicMock()
        mock_settings.TRADING_MODE = "dry_run"
        mock_settings.KIS_ENV = "virtual"
        mock_settings.DATABASE_URL = "sqlite+aiosqlite:///:memory:"
        mock_get_settings.return_value = mock_settings
        
        mock_logger = MagicMock()
        mock_get_logger.return_value = mock_logger
        
        mock_engine_instance = MagicMock()
        mock_cm = AsyncMock()
        mock_cm.__aenter__.return_value = AsyncMock()
        mock_engine_instance.begin.return_value = mock_cm
        mock_engine_instance.dispose = AsyncMock()
        mock_engine.return_value = mock_engine_instance
        
        await main()
        
        mock_run.assert_awaited_once()
        mock_logger.info.assert_any_call("System shutdown complete.")


@pytest.mark.asyncio
async def test_main_sets_env_var():
    with patch('sys.argv', ['main.py', '--mode', 'paper_trading']), \
         patch('backend.config.get_settings') as mock_get_settings, \
         patch('backend.logging_utils.get_logger') as mock_get_logger, \
         patch('backend.db.Base'), \
         patch('backend.run_trading_day.run_trading_day', new_callable=AsyncMock), \
         patch('sqlalchemy.ext.asyncio.create_async_engine') as mock_engine:
        
        mock_settings = MagicMock()
        mock_settings.TRADING_MODE = "paper_trading"
        mock_settings.KIS_ENV = "virtual"
        mock_settings.DATABASE_URL = "sqlite+aiosqlite:///:memory:"
        mock_get_settings.return_value = mock_settings
        
        mock_logger = MagicMock()
        mock_get_logger.return_value = mock_logger
        
        mock_engine_instance = MagicMock()
        mock_cm = AsyncMock()
        mock_cm.__aenter__.return_value = AsyncMock()
        mock_engine_instance.begin.return_value = mock_cm
        mock_engine_instance.dispose = AsyncMock()
        mock_engine.return_value = mock_engine_instance
        
        await main()
        
        assert os.environ.get("TRADING_MODE") == "paper_trading"


@pytest.mark.asyncio
async def test_main_config_failure():
    with patch('sys.argv', ['main.py']), \
         patch('backend.config.get_settings') as mock_get_settings:
        
        mock_get_settings.side_effect = ValueError("Config error")
        
        with pytest.raises(SystemExit) as exc_info:
            await main()
        assert exc_info.value.code == 1


@pytest.mark.asyncio
async def test_main_db_init_failure():
    with patch('sys.argv', ['main.py']), \
         patch('backend.config.get_settings') as mock_get_settings, \
         patch('backend.logging_utils.get_logger') as mock_get_logger, \
         patch('backend.db.Base'), \
         patch('sqlalchemy.ext.asyncio.create_async_engine') as mock_engine:
        
        mock_settings = MagicMock()
        mock_settings.TRADING_MODE = "dry_run"
        mock_settings.KIS_ENV = "virtual"
        mock_settings.DATABASE_URL = "sqlite+aiosqlite:///:memory:"
        mock_get_settings.return_value = mock_settings
        
        mock_logger = MagicMock()
        mock_get_logger.return_value = mock_logger
        
        mock_engine_instance = MagicMock()
        mock_cm = AsyncMock()
        mock_cm.__aenter__.side_effect = RuntimeError("DB connection failed")
        mock_engine_instance.begin.return_value = mock_cm
        mock_engine_instance.dispose = AsyncMock()
        mock_engine.return_value = mock_engine_instance
        
        with pytest.raises(RuntimeError, match="DB connection failed"):
            await main()
