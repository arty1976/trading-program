import pytest
import sys
import argparse
from unittest.mock import patch, MagicMock, AsyncMock
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.main import parse_args, init_db, async_main, main


class TestParseArgs:
    def test_parse_args_default(self, monkeypatch):
        monkeypatch.setattr(sys, 'argv', ['main.py'])
        args = parse_args()
        assert args.selfcheck is False
        assert args.date is None

    def test_parse_args_selfcheck(self, monkeypatch):
        monkeypatch.setattr(sys, 'argv', ['main.py', '--selfcheck'])
        args = parse_args()
        assert args.selfcheck is True

    def test_parse_args_date(self, monkeypatch):
        monkeypatch.setattr(sys, 'argv', ['main.py', '--date', '2023-10-10'])
        args = parse_args()
        assert args.date == '2023-10-10'


class TestInitDb:
    @patch('sqlalchemy.create_engine')
    @patch('backend.main.Base')
    @patch('backend.main.get_settings')
    def test_init_db_sqlite(self, mock_get_settings, mock_base, mock_create_engine):
        mock_settings = MagicMock()
        mock_settings.DATABASE_URL = "sqlite+aiosqlite:///./test.db"
        mock_get_settings.return_value = mock_settings
        
        init_db()
        
        mock_create_engine.assert_called_once_with("sqlite:///./test.db")
        mock_base.metadata.create_all.assert_called_once()

    @patch('sqlalchemy.create_engine')
    @patch('backend.main.Base')
    @patch('backend.main.get_settings')
    def test_init_db_postgres(self, mock_get_settings, mock_base, mock_create_engine):
        mock_settings = MagicMock()
        mock_settings.DATABASE_URL = "postgresql+asyncpg://user:pass@localhost/db"
        mock_get_settings.return_value = mock_settings
        
        init_db()
        
        mock_create_engine.assert_called_once_with("postgresql+psycopg2://user:pass@localhost/db")
        mock_base.metadata.create_all.assert_called_once()


class TestAsyncMain:
    @pytest.mark.asyncio
    @patch('backend.main.parse_args')
    @patch('backend.main.get_settings')
    @patch('sqlalchemy.ext.asyncio.create_async_engine')
    @patch('sqlalchemy.text')
    async def test_async_main_selfcheck_success(self, mock_text, mock_create_async_engine, mock_get_settings, mock_parse_args):
        mock_parse_args.return_value = argparse.Namespace(selfcheck=True, date=None)
        mock_settings = MagicMock()
        mock_settings.TRADING_MODE = "PAPER"
        mock_settings.KIS_ENV = "PROD"
        mock_settings.DATABASE_URL = "sqlite+aiosqlite:///:memory:"
        mock_get_settings.return_value = mock_settings
        
        mock_engine = MagicMock()
        mock_conn = AsyncMock()
        
        class AsyncContextManagerMock:
            async def __aenter__(self):
                return mock_conn
            async def __aexit__(self, exc_type, exc_val, exc_tb):
                pass
                
        mock_engine.connect.return_value = AsyncContextManagerMock()
        mock_create_async_engine.return_value = mock_engine
        
        await async_main()
        
        mock_create_async_engine.assert_called_once_with("sqlite+aiosqlite:///:memory:")
        mock_conn.execute.assert_called_once()
        mock_engine.dispose.assert_called_once()

    @pytest.mark.asyncio
    @patch('backend.main.parse_args')
    @patch('backend.main.get_settings')
    @patch('sqlalchemy.ext.asyncio.create_async_engine')
    async def test_async_main_selfcheck_failure(self, mock_create_async_engine, mock_get_settings, mock_parse_args):
        mock_parse_args.return_value = argparse.Namespace(selfcheck=True, date=None)
        mock_settings = MagicMock()
        mock_settings.TRADING_MODE = "PAPER"
        mock_settings.KIS_ENV = "PROD"
        mock_settings.DATABASE_URL = "sqlite+aiosqlite:///:memory:"
        mock_get_settings.return_value = mock_settings
        
        mock_engine = MagicMock()
        mock_engine.connect.side_effect = Exception("DB connection failed")
        mock_create_async_engine.return_value = mock_engine
        
        with pytest.raises(SystemExit) as exc_info:
            await async_main()
        assert exc_info.value.code == 1

    @pytest.mark.asyncio
    @patch('backend.run_trading_day.run_trading_day', new_callable=AsyncMock)
    @patch('backend.main.init_db')
    @patch('backend.main.parse_args')
    @patch('backend.main.get_settings')
    async def test_async_main_normal_execution(self, mock_get_settings, mock_parse_args, mock_init_db, mock_run_trading_day):
        mock_parse_args.return_value = argparse.Namespace(selfcheck=False, date="2023-10-10")
        mock_get_settings.return_value = MagicMock()
        
        await async_main()
        
        mock_init_db.assert_called_once()
        mock_run_trading_day.assert_called_once()
        called_date = mock_run_trading_day.call_args[0][0]
        assert called_date.year == 2023
        assert called_date.month == 10
        assert called_date.day == 10
        assert called_date.tzinfo == ZoneInfo("Asia/Seoul")

    @pytest.mark.asyncio
    @patch('backend.run_trading_day.run_trading_day', new_callable=AsyncMock)
    @patch('backend.main.init_db')
    @patch('backend.main.parse_args')
    @patch('backend.main.get_settings')
    async def test_async_main_normal_execution_no_date(self, mock_get_settings, mock_parse_args, mock_init_db, mock_run_trading_day):
        mock_parse_args.return_value = argparse.Namespace(selfcheck=False, date=None)
        mock_get_settings.return_value = MagicMock()
        
        await async_main()
        
        mock_init_db.assert_called_once()
        mock_run_trading_day.assert_called_once()
        called_date = mock_run_trading_day.call_args[0][0]
        assert called_date.tzinfo == ZoneInfo("Asia/Seoul")


class TestMain:
    @patch('backend.main.asyncio.run')
    def test_main_success(self, mock_asyncio_run):
        main()
        mock_asyncio_run.assert_called_once()

    @patch('backend.main.asyncio.run', side_effect=KeyboardInterrupt)
    def test_main_keyboard_interrupt(self, mock_asyncio_run):
        main()

    @patch('backend.main.asyncio.run', side_effect=Exception("Crash"))
    def test_main_exception(self, mock_asyncio_run):
        with pytest.raises(SystemExit) as exc_info:
            main()
        assert exc_info.value.code == 1
