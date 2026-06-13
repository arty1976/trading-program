"""
Data Quality Guard Module
Validates incoming market and volume data. 
Rejects invalid or missing data with NO_TRADE signal to ensure fail-closed operation.
"""

from datetime import date
from typing import Any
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
    avg_volume_20d: float | None = None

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
            raise ValueError("High price cannot be less than low price.")
        if self.high_price < self.open_price or self.high_price < self.close_price:
            raise ValueError("High price must be greater than or equal to open and close prices.")
        if self.low_price > self.open_price or self.low_price > self.close_price:
            raise ValueError("Low price must be less than or equal to open and close prices.")
            
        return self


class GuardResult(BaseModel):
    """Result of the Data Quality Guard validation."""
    symbol: str
    is_valid: bool
    signal: str  # 'VALID' or 'NO_TRADE'
    reason: str | None = None
    validated_data: MarketData | None = None


class DataQualityGuard:
    """
    Validates market data and returns a fail-closed NO_TRADE signal 
    if data is missing, invalid, or logically inconsistent.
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
            GuardResult with signal='VALID' or 'NO_TRADE'.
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
            
            # Check for abnormal volume spike (outlier)
            if parsed_data.avg_volume_20d is not None and parsed_data.avg_volume_20d > 0:
                if parsed_data.volume > parsed_data.avg_volume_20d * volume_spike_multiplier:
                    raise DataQualityError(
                        f"Abnormal volume spike detected: {parsed_data.volume} > "
                        f"{volume_spike_multiplier}x avg_volume_20d ({parsed_data.avg_volume_20d})"
                    )
                
            return GuardResult(
                symbol=symbol,
                is_valid=True,
                signal="VALID",
                validated_data=parsed_data
            )
            
        except ValidationError as e:
            logger.error(f"Data Quality Guard REJECTED data for {symbol} due to Pydantic ValidationError: {e.errors()}")
            return GuardResult(
                symbol=symbol,
                is_valid=False,
                signal="NO_TRADE",
                reason=f"Pydantic validation failed: {e.errors()}"
            )
        except Exception as e:
            logger.error(f"Data Quality Guard REJECTED data for {symbol}: {e}")
            return GuardResult(
                symbol=symbol,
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
