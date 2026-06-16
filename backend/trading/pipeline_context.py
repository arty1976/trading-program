from pydantic import BaseModel, Field
from datetime import date
from typing import Any
from backend.data.quality_guard import MarketData

class PipelineInput(BaseModel):
    symbol: str
    trade_date: date
    trading_mode: str
    market_data: dict[str, Any] | MarketData | None = None
    source: str
    run_id: str
    strategy_id: str

class TradingPipelineContext(BaseModel):
    symbol: str
    trade_date: date
    trading_mode: str
    market_data: dict[str, Any] | MarketData | None = None
    source: str
    run_id: str
    strategy_id: str
