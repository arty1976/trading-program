import pytest
from datetime import date
from backend.data.quality_guard import DataQualityGuard, MarketData, KrxKisComparisonInterface, GuardResult
from backend.utils.exceptions import DataQualityError

def test_ohlcv_integrity_fail_high_low():
    data = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 100,
        "high_price": 90, # high < low
        "low_price": 95,
        "close_price": 92,
        "volume": 1000
    }
    res = DataQualityGuard.validate(data)
    assert res.status == "FAIL"
    assert res.signal == "NO_TRADE"
    assert res.is_valid is False

def test_ohlcv_integrity_fail_close_high():
    data = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 100,
        "high_price": 100,
        "low_price": 95,
        "close_price": 105, # close > high
        "volume": 1000
    }
    res = DataQualityGuard.validate(data)
    assert res.status == "FAIL"

def test_ohlcv_integrity_fail_open_high():
    data = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 110, # open > high
        "high_price": 100,
        "low_price": 95,
        "close_price": 98,
        "volume": 1000
    }
    res = DataQualityGuard.validate(data)
    assert res.status == "FAIL"

def test_ohlcv_integrity_fail_open_low():
    data = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 90, # open < low
        "high_price": 100,
        "low_price": 95,
        "close_price": 98,
        "volume": 1000
    }
    res = DataQualityGuard.validate(data)
    assert res.status == "FAIL"

def test_ohlcv_integrity_fail_close_low():
    data = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 98,
        "high_price": 100,
        "low_price": 95,
        "close_price": 90, # close < low
        "volume": 1000
    }
    res = DataQualityGuard.validate(data)
    assert res.status == "FAIL"

def test_null_field_fail():
    data = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 100,
        "high_price": 100,
        "low_price": 100,
        "close_price": None, # null field
        "volume": 1000
    }
    res = DataQualityGuard.validate(data)
    assert res.status == "FAIL"
    assert "Null/None" in res.reason

def test_price_change_warn():
    data = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 100,
        "high_price": 140,
        "low_price": 100,
        "close_price": 140,
        "volume": 1000,
        "prev_close_price": 100
    }
    res = DataQualityGuard.validate(data)
    assert res.status == "WARN"
    assert res.is_valid is True
    assert any("30%" in w for w in res.warnings)

def test_volume_zero_fail():
    data = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 100,
        "high_price": 100,
        "low_price": 100,
        "close_price": 100,
        "volume": 0,
        "trade_value": 1000
    }
    res = DataQualityGuard.validate(data)
    assert res.status == "FAIL"

def test_suspended_fail():
    data = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 100,
        "high_price": 100,
        "low_price": 100,
        "close_price": 100,
        "volume": 1000,
        "is_suspended": True
    }
    res = DataQualityGuard.validate(data)
    assert res.status == "FAIL"
    assert "suspended" in res.reason

def test_delisted_fail():
    data = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 100,
        "high_price": 100,
        "low_price": 100,
        "close_price": 100,
        "volume": 1000,
        "is_delisted": True
    }
    res = DataQualityGuard.validate(data)
    assert res.status == "FAIL"
    assert "delisted" in res.reason

def test_management_fail():
    data = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 100,
        "high_price": 100,
        "low_price": 100,
        "close_price": 100,
        "volume": 1000,
        "is_management": True
    }
    res = DataQualityGuard.validate(data)
    assert res.status == "FAIL"
    assert "management" in res.reason

def test_missing_field_fail():
    data = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 100,
        "high_price": 100,
        "low_price": 100,
        # missing close_price
        "volume": 1000
    }
    res = DataQualityGuard.validate(data)
    assert res.status == "FAIL"
    assert "Missing required fields" in res.reason

def test_krx_kis_mismatch():
    krx = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 100,
        "high_price": 100,
        "low_price": 100,
        "close_price": 100,
        "volume": 1000
    }
    kis = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 100,
        "high_price": 100,
        "low_price": 100,
        "close_price": 105, # mismatch
        "volume": 1000
    }
    res = KrxKisComparisonInterface.compare(krx, kis)
    assert res.status == "FAIL"
    
def test_krx_kis_match():
    krx = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 100,
        "high_price": 100,
        "low_price": 100,
        "close_price": 100,
        "volume": 1000
    }
    res = KrxKisComparisonInterface.compare(krx, krx)
    assert res.status == "PASS"

def test_fail_closed_enforcement():
    data = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 100,
        "high_price": 90, # invalid
        "low_price": 95,
        "close_price": 92,
        "volume": 1000
    }
    res = DataQualityGuard.validate(data)
    assert res.status == "FAIL"
    
    with pytest.raises(DataQualityError) as excinfo:
        DataQualityGuard.enforce_fail_closed(res, "kis_virtual")
    assert "FAIL-CLOSED TRIGGERED" in str(excinfo.value)

    with pytest.raises(DataQualityError):
        DataQualityGuard.enforce_fail_closed(res, "live_approval")

    # Should not raise for dry_run
    DataQualityGuard.enforce_fail_closed(res, "dry_run")

def test_validate_strict_raises():
    data = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 100,
        "high_price": 90, # invalid
        "low_price": 95,
        "close_price": 92,
        "volume": 1000
    }
    with pytest.raises(DataQualityError):
        DataQualityGuard.validate_strict(data)

def test_validate_strict_passes():
    data = {
        "symbol": "000001",
        "trade_date": date(2024, 1, 1),
        "open_price": 100,
        "high_price": 110,
        "low_price": 95,
        "close_price": 105,
        "volume": 1000
    }
    res = DataQualityGuard.validate_strict(data)
    assert res.symbol == "000001"
