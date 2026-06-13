import pytest
from datetime import date

from backend.data.quality_guard import DataQualityGuard, MarketData, GuardResult
from backend.utils.exceptions import DataQualityError


def get_valid_data():
    return {
        "symbol": "005930",
        "trade_date": date(2024, 5, 1),
        "open_price": 70000.0,
        "high_price": 72000.0,
        "low_price": 69000.0,
        "close_price": 71000.0,
        "volume": 1000000,
    }


class TestDataQualityGuardValidate:
    def test_valid_market_data_dict(self):
        data = get_valid_data()
        result = DataQualityGuard.validate(data)
        assert result.is_valid is True
        assert result.signal == "VALID"
        assert result.symbol == "005930"
        assert result.validated_data is not None
        assert result.validated_data.symbol == "005930"

    def test_valid_market_data_object(self):
        data = MarketData(**get_valid_data())
        result = DataQualityGuard.validate(data)
        assert result.is_valid is True
        assert result.signal == "VALID"

    def test_missing_required_fields(self):
        data = get_valid_data()
        del data["volume"]
        result = DataQualityGuard.validate(data)
        assert result.is_valid is False
        assert result.signal == "NO_TRADE"
        assert "Missing required fields" in result.reason

    def test_none_required_fields(self):
        data = get_valid_data()
        data["close_price"] = None
        result = DataQualityGuard.validate(data)
        assert result.is_valid is False
        assert result.signal == "NO_TRADE"
        assert "Null/None value detected" in result.reason

    def test_negative_price(self):
        data = get_valid_data()
        data["open_price"] = -100.0
        result = DataQualityGuard.validate(data)
        assert result.is_valid is False
        assert result.signal == "NO_TRADE"
        assert "strictly greater than 0" in result.reason

    def test_zero_price(self):
        data = get_valid_data()
        data["close_price"] = 0.0
        result = DataQualityGuard.validate(data)
        assert result.is_valid is False
        assert result.signal == "NO_TRADE"

    def test_high_less_than_low(self):
        data = get_valid_data()
        data["high_price"] = 68000.0
        data["low_price"] = 69000.0
        result = DataQualityGuard.validate(data)
        assert result.is_valid is False
        assert result.signal == "NO_TRADE"
        assert "High price cannot be less than low price" in result.reason

    def test_high_less_than_open(self):
        data = get_valid_data()
        data["high_price"] = 69500.0
        data["open_price"] = 70000.0
        result = DataQualityGuard.validate(data)
        assert result.is_valid is False
        assert result.signal == "NO_TRADE"

    def test_low_greater_than_close(self):
        data = get_valid_data()
        data["low_price"] = 71500.0
        data["close_price"] = 71000.0
        result = DataQualityGuard.validate(data)
        assert result.is_valid is False
        assert result.signal == "NO_TRADE"

    def test_negative_volume(self):
        data = get_valid_data()
        data["volume"] = -100
        result = DataQualityGuard.validate(data)
        assert result.is_valid is False
        assert result.signal == "NO_TRADE"
        assert "Volume cannot be negative" in result.reason

    def test_volume_spike(self):
        data = get_valid_data()
        data["volume"] = 21000000
        result = DataQualityGuard.validate(data, avg_volume_20d=1000000.0)
        assert result.is_valid is False
        assert result.signal == "NO_TRADE"
        assert "Abnormal volume spike detected" in result.reason

    def test_volume_spike_custom_multiplier(self):
        data = get_valid_data()
        data["volume"] = 6000000
        result = DataQualityGuard.validate(data, avg_volume_20d=1000000.0, volume_spike_multiplier=5.0)
        assert result.is_valid is False
        assert result.signal == "NO_TRADE"
        assert "Abnormal volume spike detected" in result.reason

    def test_unsupported_data_type(self):
        result = DataQualityGuard.validate("invalid_string")
        assert result.is_valid is False
        assert result.signal == "NO_TRADE"
        assert "Unsupported data type" in result.reason

    def test_avg_volume_20d_injection_dict(self):
        data = get_valid_data()
        result = DataQualityGuard.validate(data, avg_volume_20d=500000.0)
        assert result.is_valid is True
        assert result.validated_data.avg_volume_20d == 500000.0

    def test_avg_volume_20d_injection_object(self):
        data = MarketData(**get_valid_data())
        result = DataQualityGuard.validate(data, avg_volume_20d=500000.0)
        assert result.is_valid is True
        assert result.validated_data.avg_volume_20d == 500000.0


class TestDataQualityGuardValidateStrict:
    def test_validate_strict_success(self):
        data = get_valid_data()
        result = DataQualityGuard.validate_strict(data)
        assert isinstance(result, MarketData)
        assert result.symbol == "005930"

    def test_validate_strict_failure(self):
        data = get_valid_data()
        data["volume"] = -100
        with pytest.raises(DataQualityError, match="Data validation failed"):
            DataQualityGuard.validate_strict(data)
