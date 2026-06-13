import pytest
from datetime import datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch, AsyncMock

from backend.run_trading_day import (
    run_trading_day,
    pre_market_phase,
    market_hours_phase,
    post_market_phase
)


class TestRunTradingDay:
    @pytest.mark.asyncio
    async def test_run_trading_day_success(self):
        target_date = datetime(2023, 10, 10, tzinfo=ZoneInfo("Asia/Seoul"))
        
        with patch('backend.run_trading_day.pre_market_phase', new_callable=AsyncMock) as mock_pre, \
             patch('backend.run_trading_day.market_hours_phase', new_callable=AsyncMock) as mock_market, \
             patch('backend.run_trading_day.post_market_phase', new_callable=AsyncMock) as mock_post:
            
            await run_trading_day(target_date)
            
            mock_pre.assert_called_once_with(target_date)
            mock_market.assert_called_once_with(target_date)
            mock_post.assert_called_once_with(target_date)

    @pytest.mark.asyncio
    async def test_run_trading_day_naive_date(self):
        target_date = datetime(2023, 10, 10)
        
        with pytest.raises(ValueError, match="target_date must be timezone-aware"):
            await run_trading_day(target_date)

    @pytest.mark.asyncio
    async def test_run_trading_day_phase_failure(self):
        target_date = datetime(2023, 10, 10, tzinfo=ZoneInfo("Asia/Seoul"))
        
        with patch('backend.run_trading_day.pre_market_phase', new_callable=AsyncMock, side_effect=Exception("Pre-market failed")) as mock_pre, \
             patch('backend.run_trading_day.market_hours_phase', new_callable=AsyncMock) as mock_market, \
             patch('backend.run_trading_day.post_market_phase', new_callable=AsyncMock) as mock_post:
            
            with pytest.raises(Exception, match="Pre-market failed"):
                await run_trading_day(target_date)
                
            mock_pre.assert_called_once()
            mock_market.assert_not_called()
            mock_post.assert_not_called()


class TestPhases:
    @pytest.mark.asyncio
    async def test_pre_market_phase(self):
        target_date = datetime(2023, 10, 10, tzinfo=ZoneInfo("Asia/Seoul"))
        await pre_market_phase(target_date)

    @pytest.mark.asyncio
    async def test_market_hours_phase(self):
        target_date = datetime(2023, 10, 10, tzinfo=ZoneInfo("Asia/Seoul"))
        await market_hours_phase(target_date)

    @pytest.mark.asyncio
    async def test_post_market_phase(self):
        target_date = datetime(2023, 10, 10, tzinfo=ZoneInfo("Asia/Seoul"))
        await post_market_phase(target_date)
