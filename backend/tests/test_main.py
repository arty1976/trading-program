import pytest
import sys
import argparse
import asyncio
from unittest.mock import patch, MagicMock, AsyncMock

def test_parse_args_default():
    from backend.main import parse_args
    with patch('sys.argv', ['main.py']):
        args = parse_args()
    assert args.selfcheck is False
    assert args.date is None

def test_parse_args_selfcheck():
    from backend.main import parse_args
    with patch('sys.argv', ['main.py', '--selfcheck']):
        args = parse_args()
    assert args.selfcheck is True

def test_parse_args_date():
    from backend.main import parse_args
    with patch('sys.argv', ['main.py', '--date', '2024-01-01']):
        args = parse_args()
    assert args.date == '2024-01-01'

@pytest.mark.asyncio
async def test_init_db_success():
    from backend.main import init_db
    mock_db = MagicMock()
    mock_db.init_db = AsyncMock()
    with patch.dict(sys.modules, {'backend.db': mock_db}):
        await init_db()
        mock_db.init_db.assert_awaited_once()

@pytest.mark.asyncio
async def test_init_db_import_error():
    from backend.main import init_db
    with patch.dict(sys.modules, {'backend.db': None}):
        with pytest.raises(RuntimeError, match="Required database initialization"):
            await init_db()

@pytest.mark.asyncio
async def test_init_db_runtime_error():
    from backend.main import init_db
    mock_db = MagicMock()
    mock_db.init_db = AsyncMock(side_effect=RuntimeError("DB crash"))
    with patch.dict(sys.modules, {'backend.db': mock_db}):
        with pytest.raises(RuntimeError, match="DB crash"):
            await init_db()

@pytest.mark.asyncio
async def test_async_main_selfcheck():
    from backend.main import async_main
    mock_db = MagicMock()
    mock_db.test_connection = AsyncMock()
    
    with patch('backend.main.parse_args') as mock_args, \
         patch('backend.main.get_settings') as mock_settings, \
         patch('backend.main.init_db') as mock_init_db, \
         patch.dict(sys.modules, {'backend.db': mock_db}):
        
        mock_args.return_value = argparse.Namespace(selfcheck=True, date=None)
        await async_main()
        
        mock_settings.assert_called_once()
        mock_init_db.assert_called_once()
        mock_db.test_connection.assert_awaited_once()

@pytest.mark.asyncio
async def test_async_main_selfcheck_db_fail():
    from backend.main import async_main
    mock_db = MagicMock()
    mock_db.test_connection = AsyncMock(side_effect=Exception("DB fail"))
    
    with patch('backend.main.parse_args') as mock_args, \
         patch('backend.main.get_settings'), \
         patch('backend.main.init_db'), \
         patch.dict(sys.modules, {'backend.db': mock_db}):
        
        mock_args.return_value = argparse.Namespace(selfcheck=True, date=None)
        with pytest.raises(Exception, match="DB fail"):
            await async_main()

@pytest.mark.asyncio
async def test_async_main_run_trading_day():
    from backend.main import async_main
    
    with patch('backend.main.parse_args') as mock_args, \
         patch('backend.main.get_settings'), \
         patch('backend.main.init_db'), \
         patch('backend.run_trading_day.run_trading_day', new_callable=AsyncMock) as mock_run:
        
        mock_args.return_value = argparse.Namespace(selfcheck=False, date='2024-05-01')
        await async_main()
        
        mock_run.assert_awaited_once()
        called_date = mock_run.call_args.kwargs['target_date']
        assert called_date.year == 2024
        assert called_date.month == 5
        assert called_date.day == 1

@pytest.mark.asyncio
async def test_async_main_run_trading_day_no_date():
    from backend.main import async_main
    
    with patch('backend.main.parse_args') as mock_args, \
         patch('backend.main.get_settings'), \
         patch('backend.main.init_db'), \
         patch('backend.run_trading_day.run_trading_day', new_callable=AsyncMock) as mock_run:
        
        mock_args.return_value = argparse.Namespace(selfcheck=False, date=None)
        await async_main()
        
        mock_run.assert_awaited_once()
        called_date = mock_run.call_args.kwargs['target_date']
        assert called_date.tzinfo is not None

def test_main_success():
    from backend.main import main
    with patch('backend.main.async_main', new=MagicMock(return_value="async-main")), \
         patch('asyncio.run') as mock_run:
        main()
        if sys.platform == "win32":
            mock_run.assert_called_once_with("async-main", loop_factory=asyncio.SelectorEventLoop)
        else:
            mock_run.assert_called_once_with("async-main")

def test_main_keyboard_interrupt():
    from backend.main import main
    with patch('backend.main.async_main', new=MagicMock(return_value="async-main")), \
         patch('asyncio.run', side_effect=KeyboardInterrupt):
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0

def test_main_exception():
    from backend.main import main
    with patch('backend.main.async_main', new=MagicMock(return_value="async-main")), \
         patch('asyncio.run', side_effect=Exception("Fatal")):
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 1
