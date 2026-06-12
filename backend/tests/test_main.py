import pytest
import sys
import argparse
from unittest.mock import patch, AsyncMock, MagicMock
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.main import parse_args, async_main, main


@pytest.fixture(autouse=True)
def isolate_env(monkeypatch):
    env_vars = [
        "TRADING_MODE", "KIS_ENV", "KIS_APP_KEY", "KIS_APP_SECRET", 
        "KIS_ACCOUNT_NO", "DATABASE_URL", "DAILY_LOSS_LIMIT"
    ]
    for var in env_vars:
        monkeypatch.delenv(var, raising=False)


def test_parse_args_default():
    with patch('sys.argv', ['main.py']):
        args = parse_args()
        assert args.date is None


def test_parse_args_with_date():
    with patch('sys.argv', ['main.py', '--date', '2023-10-10']):
        args = parse_args()
        assert args.date == '2023-10-10'


@pytest.mark.asyncio
async def test_async_main_valid_date():
    args = argparse.Namespace(date='2023-10-10')
    with patch('backend.main.Settings') as mock_settings_cls, \
         patch('backend.main.get_logger') as mock_get_logger, \
         patch('backend.main.run_trading_day', new_callable=AsyncMock) as mock_run:
        
        mock_settings = MagicMock()
        mock_settings.TRADING_MODE = "PAPER"
        mock_settings.KIS_ENV = "mock"
        mock_settings_cls.return_value = mock_settings
        mock_get_logger.return_value = MagicMock()
        
        await async_main(args)
        mock_run.assert_called_once()
        call_kwargs = mock_run.call_args.kwargs
        assert call_kwargs['target_date'].year == 2023
        assert call_kwargs['target_date'].month == 10
        assert call_kwargs['target_date'].day == 10


@pytest.mark.asyncio
async def test_async_main_invalid_date():
    args = argparse.Namespace(date='invalid-date')
    with patch('backend.main.Settings') as mock_settings_cls, \
         patch('backend.main.get_logger') as mock_get_logger, \
         patch('backend.main.run_trading_day', new_callable=AsyncMock) as mock_run:
        
        mock_settings_cls.return_value = MagicMock()
        mock_logger = MagicMock()
        mock_get_logger.return_value = mock_logger
        
        with pytest.raises(SystemExit) as exc_info:
            await async_main(args)
        assert exc_info.value.code == 1
        mock_run.assert_not_called()
        mock_logger.error.assert_called_once()


@pytest.mark.asyncio
async def test_async_main_no_date():
    args = argparse.Namespace(date=None)
    with patch('backend.main.Settings') as mock_settings_cls, \
         patch('backend.main.get_logger') as mock_get_logger, \
         patch('backend.main.run_trading_day', new_callable=AsyncMock) as mock_run:
        
        mock_settings_cls.return_value = MagicMock()
        mock_get_logger.return_value = MagicMock()
        
        await async_main(args)
        mock_run.assert_called_once()
        call_kwargs = mock_run.call_args.kwargs
        assert call_kwargs['target_date'] is None


def test_main_keyboard_interrupt():
    with patch('backend.main.parse_args') as mock_parse, \
         patch('asyncio.run', side_effect=KeyboardInterrupt):
        with pytest.raises(SystemExit) as exc_info:
            main()
        assert exc_info.value.code == 0


def test_main_generic_exception():
    with patch('backend.main.parse_args') as mock_parse, \
         patch('asyncio.run', side_effect=Exception("Fatal")):
        with pytest.raises(SystemExit) as exc_info:
            main()
        assert exc_info.value.code == 1
