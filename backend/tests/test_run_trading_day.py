import pytest
from datetime import datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch, AsyncMock

@pytest.mark.asyncio
async def test_run_trading_day_default_date():
    from backend.run_trading_day import run_trading_day
    with patch('backend.run_trading_day.pre_market_phase', new_callable=AsyncMock) as pre, \
         patch('backend.run_trading_day.market_hours_phase', new_callable=AsyncMock) as market, \
         patch('backend.run_trading_day.post_market_phase', new_callable=AsyncMock) as post:
        
        await run_trading_day()
        
        pre.assert_awaited_once()
        market.assert_awaited_once()
        post.assert_awaited_once()

@pytest.mark.asyncio
async def test_run_trading_day_specific_date():
    from backend.run_trading_day import run_trading_day
    target = datetime(2024, 1, 1, tzinfo=ZoneInfo("Asia/Seoul"))
    with patch('backend.run_trading_day.pre_market_phase', new_callable=AsyncMock) as pre, \
         patch('backend.run_trading_day.market_hours_phase', new_callable=AsyncMock) as market, \
         patch('backend.run_trading_day.post_market_phase', new_callable=AsyncMock) as post:
        
        await run_trading_day(target_date=target)
        
        pre.assert_awaited_once_with(target)
        market.assert_awaited_once_with(target)
        post.assert_awaited_once_with(target)

@pytest.mark.asyncio
async def test_run_trading_day_naive_date():
    from backend.run_trading_day import run_trading_day
    target = datetime(2024, 1, 1)  # naive datetime
    with patch('backend.run_trading_day.pre_market_phase', new_callable=AsyncMock) as pre, \
         patch('backend.run_trading_day.market_hours_phase', new_callable=AsyncMock) as market, \
         patch('backend.run_trading_day.post_market_phase', new_callable=AsyncMock) as post:
        
        await run_trading_day(target_date=target)
        
        called_target = pre.call_args[0][0]
        assert called_target.tzinfo is not None
        assert called_target.tzinfo.key == "Asia/Seoul"

@pytest.mark.asyncio
async def test_run_trading_day_phase_failure():
    from backend.run_trading_day import run_trading_day
    with patch('backend.run_trading_day.pre_market_phase', new_callable=AsyncMock, side_effect=Exception("Pre-market fail")), \
         patch('backend.run_trading_day.market_hours_phase', new_callable=AsyncMock) as market, \
         patch('backend.run_trading_day.post_market_phase', new_callable=AsyncMock) as post:
        
        with pytest.raises(Exception, match="Pre-market fail"):
            await run_trading_day()
            
        market.assert_not_awaited()
        post.assert_not_awaited()
