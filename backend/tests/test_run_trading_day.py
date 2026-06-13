import pytest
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


from backend.run_trading_day import (
    run_trading_day,
    pre_market_phase,
    market_hours_phase,
    post_market_phase,
)


@pytest.mark.asyncio
async def test_pre_market_phase():
    await pre_market_phase()


@pytest.mark.asyncio
async def test_market_hours_phase():
    await market_hours_phase()


@pytest.mark.asyncio
async def test_post_market_phase():
    await post_market_phase()


@pytest.mark.asyncio
async def test_run_trading_day_not_trading_day():
    with patch('backend.run_trading_day.get_settings') as mock_settings, \
         patch('backend.run_trading_day.is_trading_day', return_value=False), \
         patch('backend.run_trading_day.pre_market_phase', new_callable=AsyncMock) as mock_pre, \
         patch('backend.run_trading_day.market_hours_phase', new_callable=AsyncMock) as mock_market, \
         patch('backend.run_trading_day.post_market_phase', new_callable=AsyncMock) as mock_post:
        
        mock_settings.return_value = MagicMock()
        await run_trading_day()
        
        mock_pre.assert_not_awaited()
        mock_market.assert_not_awaited()
        mock_post.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_trading_day_is_trading_day():
    with patch('backend.run_trading_day.get_settings') as mock_settings, \
         patch('backend.run_trading_day.is_trading_day', return_value=True), \
         patch('backend.run_trading_day.pre_market_phase', new_callable=AsyncMock) as mock_pre, \
         patch('backend.run_trading_day.market_hours_phase', new_callable=AsyncMock) as mock_market, \
         patch('backend.run_trading_day.post_market_phase', new_callable=AsyncMock) as mock_post:
        
        mock_settings.return_value = MagicMock()
        await run_trading_day()
        
        mock_pre.assert_awaited_once()
        mock_market.assert_awaited_once()
        mock_post.assert_awaited_once()


@pytest.mark.asyncio
async def test_run_trading_day_phase_failure():
    with patch('backend.run_trading_day.get_settings') as mock_settings, \
         patch('backend.run_trading_day.is_trading_day', return_value=True), \
         patch('backend.run_trading_day.pre_market_phase', new_callable=AsyncMock) as mock_pre, \
         patch('backend.run_trading_day.market_hours_phase', new_callable=AsyncMock) as mock_market, \
         patch('backend.run_trading_day.post_market_phase', new_callable=AsyncMock) as mock_post:
        
        mock_settings.return_value = MagicMock()
        mock_market.side_effect = RuntimeError("Market crash")
        
        with pytest.raises(RuntimeError, match="Market crash"):
            await run_trading_day()
            
        mock_pre.assert_awaited_once()
        mock_market.assert_awaited_once()
        mock_post.assert_not_awaited()
