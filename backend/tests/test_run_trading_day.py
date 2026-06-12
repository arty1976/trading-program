import pytest
from datetime import date
from unittest.mock import MagicMock, patch, AsyncMock

from backend.run_trading_day import (
    TradingDayContext,
    phase_pre_market,
    phase_market_hours,
    phase_post_market,
    run_trading_day
)

def test_trading_day_context_creation():
    settings = MagicMock()
    target_date = date(2023, 10, 10)
    ctx = TradingDayContext(target_date=target_date, settings=settings)
    assert ctx.target_date == target_date
    assert ctx.settings == settings

@pytest.mark.asyncio
async def test_phase_pre_market():
    ctx = TradingDayContext(target_date=date(2023, 10, 10), settings=MagicMock())
    with patch('backend.run_trading_day.logger') as mock_logger:
        await phase_pre_market(ctx)
        assert mock_logger.info.call_count == 2

@pytest.mark.asyncio
async def test_phase_market_hours():
    ctx = TradingDayContext(target_date=date(2023, 10, 10), settings=MagicMock())
    with patch('backend.run_trading_day.logger') as mock_logger:
        await phase_market_hours(ctx)
        assert mock_logger.info.call_count == 2

@pytest.mark.asyncio
async def test_phase_post_market():
    ctx = TradingDayContext(target_date=date(2023, 10, 10), settings=MagicMock())
    with patch('backend.run_trading_day.logger') as mock_logger:
        await phase_post_market(ctx)
        assert mock_logger.info.call_count == 2

@pytest.mark.asyncio
async def test_run_trading_day_sequence():
    settings = MagicMock()
    target_date = date(2023, 10, 10)
    
    with patch('backend.run_trading_day.phase_pre_market', new_callable=AsyncMock) as mock_pre, \
         patch('backend.run_trading_day.phase_market_hours', new_callable=AsyncMock) as mock_market, \
         patch('backend.run_trading_day.phase_post_market', new_callable=AsyncMock) as mock_post, \
         patch('backend.run_trading_day.logger'):
         
        await run_trading_day(settings=settings, target_date=target_date)
        
        mock_pre.assert_awaited_once()
        mock_market.assert_awaited_once()
        mock_post.assert_awaited_once()
        
        # Verify context passed to phases
        assert mock_pre.await_args.args[0].target_date == target_date
        assert mock_pre.await_args.args[0].settings == settings
        assert mock_market.await_args.args[0].target_date == target_date
        assert mock_post.await_args.args[0].target_date == target_date
