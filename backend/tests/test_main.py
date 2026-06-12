import pytest
import sys
import builtins
import asyncio
from datetime import date, datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch, MagicMock, AsyncMock

from backend.main import parse_args, main, SEOUL_TZ

def test_parse_args_defaults():
    with patch('sys.argv', ['main.py']):
        args = parse_args()
        assert args.mode is None
        assert args.date is None

def test_parse_args_with_mode_and_date():
    with patch('sys.argv', ['main.py', '--mode', 'paper_trading', '--date', '2023-10-10']):
        args = parse_args()
        assert args.mode == 'paper_trading'
        assert args.date == '2023-10-10'

@pytest.mark.asyncio
async def test_main_success_default_date():
    with patch('backend.main.parse_args') as mock_parse_args, \
         patch('backend.main.get_settings') as mock_get_settings, \
         patch('backend.main.get_logger') as mock_get_logger, \
         patch('backend.db.init_db', new_callable=AsyncMock) as mock_init_db, \
         patch('backend.main.run_trading_day', new_callable=AsyncMock) as mock_run_trading_day:
        
        mock_parse_args.return_value = MagicMock(mode=None, date=None)
        mock_settings = MagicMock()
        mock_get_settings.return_value = mock_settings
        mock_logger = MagicMock()
        mock_get_logger.return_value = mock_logger
        
        await main()
        
        mock_init_db.assert_awaited_once()
        mock_run_trading_day.assert_awaited_once()
        args, kwargs = mock_run_trading_day.await_args
        assert kwargs['settings'] == mock_settings
        assert kwargs['target_date'] == datetime.now(SEOUL_TZ).date()

@pytest.mark.asyncio
async def test_main_success_with_date():
    with patch('backend.main.parse_args') as mock_parse_args, \
         patch('backend.main.get_settings') as mock_get_settings, \
         patch('backend.main.get_logger') as mock_get_logger, \
         patch('backend.db.init_db', new_callable=AsyncMock) as mock_init_db, \
         patch('backend.main.run_trading_day', new_callable=AsyncMock) as mock_run_trading_day:
        
        mock_parse_args.return_value = MagicMock(mode=None, date='2023-10-10')
        mock_settings = MagicMock()
        mock_get_settings.return_value = mock_settings
        mock_logger = MagicMock()
        mock_get_logger.return_value = mock_logger
        
        await main()
        
        mock_init_db.assert_awaited_once()
        mock_run_trading_day.assert_awaited_once()
        args, kwargs = mock_run_trading_day.await_args
        assert kwargs['target_date'] == date(2023, 10, 10)

@pytest.mark.asyncio
async def test_main_invalid_date_format():
    with patch('backend.main.parse_args') as mock_parse_args, \
         patch('backend.main.get_settings') as mock_get_settings, \
         patch('backend.main.get_logger') as mock_get_logger, \
         patch('backend.db.init_db', new_callable=AsyncMock):
        
        mock_parse_args.return_value = MagicMock(mode=None, date='invalid-date')
        mock_get_settings.return_value = MagicMock()
        mock_get_logger.return_value = MagicMock()
        
        with pytest.raises(SystemExit) as exc_info:
            await main()
        assert exc_info.value.code == 1

@pytest.mark.asyncio
async def test_main_db_init_failure():
    with patch('backend.main.parse_args') as mock_parse_args, \
         patch('backend.main.get_settings') as mock_get_settings, \
         patch('backend.main.get_logger') as mock_get_logger, \
         patch('backend.db.init_db', new_callable=AsyncMock) as mock_init_db:
        
        mock_parse_args.return_value = MagicMock(mode=None, date=None)
        mock_get_settings.return_value = MagicMock()
        mock_get_logger.return_value = MagicMock()
        mock_init_db.side_effect = Exception("DB connection failed")
        
        with pytest.raises(Exception, match="DB connection failed"):
            await main()

@pytest.mark.asyncio
async def test_main_db_import_error():
    real_import = builtins.__import__
    def mock_import(name, *args, **kwargs):
        if name == 'backend.db' or name.startswith('backend.db.'):
            raise ImportError("Mocked import error")
        return real_import(name, *args, **kwargs)
        
    with patch('backend.main.parse_args') as mock_parse_args, \
         patch('backend.main.get_settings'), \
         patch('backend.main.get_logger') as mock_get_logger, \
         patch('builtins.__import__', side_effect=mock_import):
        
        mock_parse_args.return_value = MagicMock(mode=None, date=None)
        mock_logger = MagicMock()
        mock_get_logger.return_value = mock_logger
        
        with pytest.raises(ImportError):
            await main()

@pytest.mark.asyncio
async def test_main_sync_init_db():
    with patch('backend.main.parse_args') as mock_parse_args, \
         patch('backend.main.get_settings') as mock_get_settings, \
         patch('backend.main.get_logger') as mock_get_logger, \
         patch('backend.db.init_db', new_callable=MagicMock) as mock_init_db, \
         patch('backend.main.run_trading_day', new_callable=AsyncMock), \
         patch('asyncio.iscoroutinefunction', return_value=False):
        
        mock_parse_args.return_value = MagicMock(mode=None, date=None)
        mock_get_settings.return_value = MagicMock()
        mock_get_logger.return_value = MagicMock()
        
        await main()
            
        mock_init_db.assert_called_once()

@pytest.mark.asyncio
async def test_main_run_trading_day_failure():
    with patch('backend.main.parse_args') as mock_parse_args, \
         patch('backend.main.get_settings') as mock_get_settings, \
         patch('backend.main.get_logger') as mock_get_logger, \
         patch('backend.db.init_db', new_callable=AsyncMock), \
         patch('backend.main.run_trading_day', new_callable=AsyncMock) as mock_run_trading_day:
        
        mock_parse_args.return_value = MagicMock(mode=None, date=None)
        mock_get_settings.return_value = MagicMock()
        mock_get_logger.return_value = MagicMock()
        mock_run_trading_day.side_effect = Exception("Trading day failed")
        
        with pytest.raises(Exception, match="Trading day failed"):
            await main()
