"""
Data Quality Guard Module
Validates incoming market and volume data. 
Rejects invalid or missing data with NO_TRADE signal to ensure fail-closed operation.
Implements PASS/WARN/FAIL status model, OHLCV integrity, outlier detection, 
and KRX/KIS comparison interface.

NOTE: Freshness/stale data validation (comparing trade_date with current market date/time) 
is deferred to Phase 3 (P3) as it requires integration with the live market schedule, 
calendar, and real-time listener state.
"""

from datetime import date
from typing import Any, Literal
from pydantic import BaseModel, model_validator, Field, ValidationError
from backend.utils.exceptions import DataQualityError
from backend.logging_utils import get_logger

logger = get_logger(__name__)

class MarketData(BaseModel):
    """Pydantic model for strict validation of market daily price data."""
    symbol: str = Field(..., min_length=1, max_length=20)
    trade_date: date
    open_price: float
    high_price: float
    low_price: float
    close_price: float
    volume: int
    trade_value: float | None = None
    prev_close_price: float | None = None
    avg_volume_20d: float | None = None
    is_suspended: bool = False
    is_delisted: bool = False
    is_management: bool = False
    source: str | None = None

    @model_validator(mode='after')
    def validate_ohlcv_integrity(self) -> 'MarketData':
        # 1. Check for zero or negative prices
        if self.open_price <= 0 or self.high_price <= 0 or self.low_price <= 0 or self.close_price <= 0:
            raise ValueError("All price fields (open, high, low, close) must be strictly greater than 0.")
        
        # 2. Check for negative volume
        if self.volume < 0:
            raise ValueError("Volume cannot be negative.")
            
        # 3. Check OHLC logical consistency
        if self.high_price < self.low_price:
            raise ValueError("High price cannot be less than low price (high < low).")
        if self.close_price > self.high_price:
            raise ValueError("Close price cannot be greater than high price (close > high).")
        if self.open_price > self.high_price:
            raise ValueError("Open price cannot be greater than high price (open > high).")
        if self.open_price < self.low_price:
            raise ValueError("Open price cannot be less than low price (open < low).")
        if self.close_price < self.low_price:
            raise ValueError("Close price cannot be less than low price (close < low).")
            
        return self


class GuardResult(BaseModel):
    """Result of the Data Quality Guard validation."""
    symbol: str
    status: Literal['PASS', 'WARN', 'FAIL']
    is_valid: bool  # True if PASS or WARN, False if FAIL
    signal: str     # 'VALID' or 'NO_TRADE'
    reason: str | None = None
    warnings: list[str] = Field(default_factory=list)
    validated_data: MarketData | None = None


class KrxKisComparisonInterface:
    """
    Interface to compare KRX and KIS data for consistency.
    Returns FAIL if there is a mismatch in OHLCV data.
    """
    @staticmethod
    def compare(krx_data: MarketData | dict[str, Any] | None, kis_data: MarketData | dict[str, Any] | None) -> GuardResult:
        if krx_data is None or kis_data is None:
            return GuardResult(
                symbol="UNKNOWN",
                status="FAIL",
                is_valid=False,
                signal="NO_TRADE",
                reason="Missing KRX or KIS data for comparison"
            )
        
        try:
            krx = krx_data if isinstance(krx_data, MarketData) else MarketData(**krx_data)
            kis = kis_data if isinstance(kis_data, MarketData) else MarketData(**kis_data)
        except Exception as e:
            return GuardResult(
                symbol="UNKNOWN",
                status="FAIL",
                is_valid=False,
                signal="NO_TRADE",
                reason=f"Failed to parse KRX/KIS data: {e}"
            )
        
        if krx.symbol != kis.symbol:
            return GuardResult(
                symbol=krx.symbol, 
                status="FAIL", 
                is_valid=False, 
                signal="NO_TRADE", 
                reason=f"Symbol mismatch: KRX({krx.symbol}) vs KIS({kis.symbol})"
            )
            
        mismatches = []
        if abs(krx.open_price - kis.open_price) > 1e-4: mismatches.append("open_price")
        if abs(krx.high_price - kis.high_price) > 1e-4: mismatches.append("high_price")
        if abs(krx.low_price - kis.low_price) > 1e-4: mismatches.append("low_price")
        if abs(krx.close_price - kis.close_price) > 1e-4: mismatches.append("close_price")
        if krx.volume != kis.volume: mismatches.append("volume")
        
        if mismatches:
            return GuardResult(
                symbol=krx.symbol,
                status="FAIL",
                is_valid=False,
                signal="NO_TRADE",
                reason=f"KRX/KIS data mismatch: {', '.join(mismatches)}",
                validated_data=krx
            )
            
        return GuardResult(
            symbol=krx.symbol,
            status="PASS",
            is_valid=True,
            signal="VALID",
            validated_data=krx
        )


class DataQualityGuard:
    """
    Validates market data and returns a fail-closed NO_TRADE signal 
    if data is missing, invalid, or logically inconsistent.
    Enforces PASS/WARN/FAIL status model.
    """
    
    @staticmethod
    def validate(
        data: dict[str, Any] | MarketData | None,
        avg_volume_20d: float | None = None,
        volume_spike_multiplier: float = 20.0
    ) -> GuardResult:
        """
        Validates the input market data.
        
        Args:
            data: Dictionary or MarketData object containing OHLCV data.
            avg_volume_20d: 20-day average volume for spike detection.
            volume_spike_multiplier: Multiplier to determine abnormal volume spike.
            
        Returns:
            GuardResult with status='PASS'|'WARN'|'FAIL' and signal='VALID'|'NO_TRADE'.
        """
        symbol = "UNKNOWN"
        try:
            if data is None:
                raise DataQualityError("Input data is None. Missing data cannot be validated.")

            if isinstance(data, dict):
                symbol = data.get("symbol", "UNKNOWN")
                
                # Fail-closed: Check for missing keys or None values explicitly 
                # before Pydantic parsing to provide clear error messages.
                required_keys = {'symbol', 'trade_date', 'open_price', 'high_price', 'low_price', 'close_price', 'volume'}
                missing_keys = required_keys - set(data.keys())
                if missing_keys:
                    raise DataQualityError(f"Missing required fields: {missing_keys}")
                    
                for key in required_keys:
                    if data[key] is None:
                        raise DataQualityError(f"Null/None value detected for required field: '{key}'")
                
                # Inject avg_volume_20d if provided and not already in data
                if avg_volume_20d is not None and 'avg_volume_20d' not in data:
                    data['avg_volume_20d'] = avg_volume_20d
                        
                parsed_data = MarketData(**data)
            elif isinstance(data, MarketData):
                symbol = data.symbol
                parsed_data = data
                if avg_volume_20d is not None and parsed_data.avg_volume_20d is None:
                    # Create a copy to avoid mutating the original object unexpectedly
                    parsed_data = parsed_data.model_copy(update={'avg_volume_20d': avg_volume_20d})
            else:
                raise DataQualityError(f"Unsupported data type: {type(data)}")
            
            # Fail-closed: Trading halt / Delisted / Management stock
            if parsed_data.is_suspended or parsed_data.is_delisted or parsed_data.is_management:
                raise DataQualityError(
                    f"Trading blocked: suspended={parsed_data.is_suspended}, "
                    f"delisted={parsed_data.is_delisted}, management={parsed_data.is_management}"
                )

            # Fail-closed: Volume == 0 outlier check
            if parsed_data.volume == 0:
                if parsed_data.trade_value is not None and parsed_data.trade_value > 0:
                    raise DataQualityError("Abnormal data: volume=0 but trade_value>0")
                else:
                    raise DataQualityError("Abnormal data: volume=0 (likely trading halt or no trades)")

            # Abnormal volume spike (outlier) -> FAIL
            if parsed_data.avg_volume_20d is not None and parsed_data.avg_volume_20d > 0:
                if parsed_data.volume > parsed_data.avg_volume_20d * volume_spike_multiplier:
                    raise DataQualityError(
                        f"Abnormal volume spike detected: {parsed_data.volume} > "
                        f"{volume_spike_multiplier}x avg_volume_20d ({parsed_data.avg_volume_20d})"
                    )
            
            # WARN: Suspected missing adjustment (price change > 30%)
            warnings = []
            if parsed_data.prev_close_price is not None and parsed_data.prev_close_price > 0:
                change = abs(parsed_data.close_price - parsed_data.prev_close_price) / parsed_data.prev_close_price
                if change > 0.30:
                    warnings.append(f"Suspected missing adjustment: price change {change:.2%} > 30%")
                
            status = 'WARN' if warnings else 'PASS'
            return GuardResult(
                symbol=symbol,
                status=status,
                is_valid=True,
                signal="VALID",
                warnings=warnings,
                validated_data=parsed_data
            )
            
        except ValidationError as e:
            logger.error(f"Data Quality Guard REJECTED data for {symbol} due to Pydantic ValidationError: {e.errors()}")
            return GuardResult(
                symbol=symbol,
                status="FAIL",
                is_valid=False,
                signal="NO_TRADE",
                reason=f"Pydantic validation failed: {e.errors()}"
            )
        except Exception as e:
            logger.error(f"Data Quality Guard REJECTED data for {symbol}: {e}")
            return GuardResult(
                symbol=symbol,
                status="FAIL",
                is_valid=False,
                signal="NO_TRADE",
                reason=str(e)
            )

    @staticmethod
    def validate_strict(
        data: dict[str, Any] | MarketData | None,
        avg_volume_20d: float | None = None,
        volume_spike_multiplier: float = 20.0
    ) -> MarketData:
        """
        Strict validation that raises DataQualityError on failure.
        Use this when the caller wants to handle the exception directly 
        instead of receiving a NO_TRADE signal result.
        """
        result = DataQualityGuard.validate(data, avg_volume_20d, volume_spike_multiplier)
        if not result.is_valid:
            raise DataQualityError(f"Data validation failed for {result.symbol}: {result.reason}")
        return result.validated_data # type: ignore

    @staticmethod
    def enforce_fail_closed(result: GuardResult, trading_mode: str) -> None:
        """
        Enforces fail-closed policy for live/virtual modes.
        If data quality is FAIL, blocks Qwen call, order generation, and OMS submission.
        If status is WARN and mode is live_auto, blocks execution.
        """
        if not result.is_valid and trading_mode in ("kis_virtual", "live_approval", "live_auto"):
            raise DataQualityError(
                f"FAIL-CLOSED TRIGGERED: Data quality FAIL for {result.symbol} in {trading_mode} mode. "
                f"Reason: {result.reason}. Blocking Qwen, Order Gen, and OMS."
            )
        if result.status == "WARN" and trading_mode == "live_auto":
            raise DataQualityError(
                f"FAIL-CLOSED TRIGGERED: Data quality WARN for {result.symbol} in live_auto mode. "
                f"Warnings: {result.warnings}. Blocking automatic execution."
            )
