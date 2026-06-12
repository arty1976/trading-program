import pytest
from unittest.mock import patch, AsyncMock, MagicMock
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.run_trading_day import (
    run_trading_day,
    pre_market_phase,
    market_hours_phase,
    post_market_phase,
)


@pytest.fixture(autouse=True)
def isolate_env(monkeypatch):
    env_vars = [
        "TRADING_MODE", "KIS_ENV", "KIS_APP_KEY", "KIS_APP_SECRET", 
        "KIS_ACCOUNT_NO", "DATABASE_URL", "DAILY_LOSS_LIMIT"
    ]
    for var in env_vars:
        monkeypatch.delenv(var, raising=False)


@pytest.mark.asyncio
async def test_run_trading_day_is_trading_day():
    target_date = datetime(2023, 10, 10, tzinfo=ZoneInfo("Asia/Seoul"))
    mock_settings = MagicMock()
    
    with patch('backend.run_trading_day.is_trading_day', return_value=True), \
         patch('backend.run_trading_day.pre_market_phase', new_callable=AsyncMock) as mock_pre, \
         patch('backend.run_trading_day.market_hours_phase', new_callable=AsyncMock) as mock_market, \
         patch('backend.run_trading_day.post_market_phase', new_callable=AsyncMock) as mock_post:
        
        await run_trading_day(target_date=target_date, settings=mock_settings)
        
        mock_pre.assert_awaited_once_with(mock_settings)
        mock_market.assert_awaited_once_with(mock_settings)
        mock_post.assert_awaited_once_with(mock_settings)


@pytest.mark.asyncio
async def test_run_trading_day_not_trading_day():
    target_date = datetime(2023, 10, 7, tzinfo=ZoneInfo("Asia/Seoul"))
    mock_settings = MagicMock()
    
    with patch('backend.run_trading_day.is_trading_day', return_value=False), \
         patch('backend.run_trading_day.pre_market_phase', new_callable=AsyncMock) as mock_pre, \
         patch('backend.run_trading_day.market_hours_phase', new_callable=AsyncMock) as mock_market, \
         patch('backend.run_trading_day.post_market_phase', new_callable=AsyncMock) as mock_post:
        
        await run_trading_day(target_date=target_date, settings=mock_settings)
        
        mock_pre.assert_not_called()
        mock_market.assert_not_called()
        mock_post.assert_not_called()


@pytest.mark.asyncio
async def test_run_trading_day_phase_exception():
    target_date = datetime(2023, 10, 10, tzinfo=ZoneInfo("Asia/Seoul"))
    mock_settings = MagicMock()
    
    with patch('backend.run_trading_day.is_trading_day', return_value=True), \
         patch('backend.run_trading_day.pre_market_phase', new_callable=AsyncMock, side_effect=Exception("Pre-market failed")), \
         patch('backend.run_trading_day.market_hours_phase', new_callable=AsyncMock) as mock_market, \
         patch('backend.run_trading_day.post_market_phase', new_callable=AsyncMock) as mock_post:
        
        with pytest.raises(Exception, match="Pre-market failed"):
            await run_trading_day(target_date=target_date, settings=mock_settings)
            
        mock_market.assert_not_called()
        mock_post.assert_not_called()


@pytest.mark.asyncio
async def test_run_trading_day_default_settings():
    target_date = datetime(2023, 10, 10, tzinfo=ZoneInfo("Asia/Seoul"))
    
    with patch('backend.run_trading_day.Settings') as mock_settings_cls, \
         patch('backend.run_trading_day.is_trading_day', return_value=True), \
         patch('backend.run_trading_day.pre_market_phase', new_callable=AsyncMock), \
         patch('backend.run_trading_day.market_hours_phase', new_callable=AsyncMock), \
         patch('backend.run_trading_day.post_market_phase', new_callable=AsyncMock):
        
        mock_settings = MagicMock()
        mock_settings_cls.return_value = mock_settings
        
        await run_trading_day(target_date=target_date, settings=None)
        mock_settings_cls.assert_called_once()


@pytest.mark.asyncio
async def test_run_trading_day_no_target_date():
    mock_settings = MagicMock()
    mock_now = datetime(2023, 10, 10, tzinfo=ZoneInfo("Asia/Seoul"))
    
    with patch('backend.run_trading_day.now_kst', return_value=mock_now), \
         patch('backend.run_trading_day.is_trading_day', return_value=True) as mock_is_trading, \
         patch('backend.run_trading_day.pre_market_phase', new_callable=AsyncMock), \
         patch('backend.run_trading_day.market_hours_phase', new_callable=AsyncMock), \
         patch('backend.run_trading_day.post_market_phase', new_callable=AsyncMock):
        
        await run_trading_day(target_date=None, settings=mock_settings)
        mock_is_trading.assert_called_once_with(mock_now)


@pytest.mark.asyncio
async def test_pre_market_phase():
    mock_settings = MagicMock()
    await pre_market_phase(mock_settings)


@pytest.mark.asyncio
async def test_market_hours_phase():
    mock_settings = MagicMock()
    await market_hours_phase(mock_settings)


@pytest.mark.asyncio
async def test_post_market_phase():
    mock_settings = MagicMock()
    await post_market_phase(mock_settings)
