import pytest
from datetime import date
from backend.data.quality_guard import DataQualityGuard, MarketData, KrxKisComparisonInterface, GuardResult
from backend.utils.exceptions import DataQualityError


def _valid_data(**overrides):
    data = {
        "symbol": "005930",
        "trade_date": date(2024, 1, 1),
        "open_price": 100.0,
        "high_price": 110.0,
        "low_price": 95.0,
        "close_price": 105.0,
        "volume": 1000,
    }
    data.update(overrides)
    return data


def test_valid_data_pass():
    res = DataQualityGuard.validate(_valid_data())
    assert res.status == "PASS"
    assert res.signal == "VALID"
    assert res.is_valid is True


def test_ohlcv_integrity_fail_high_low():
    res = DataQualityGuard.validate(_valid_data(high_price=90.0, low_price=95.0, close_price=92.0))
    assert res.status == "FAIL"
    assert res.signal == "NO_TRADE"
    assert res.is_valid is False


def test_ohlcv_integrity_fail_close_high():
    res = DataQualityGuard.validate(_valid_data(close_price=115.0))
    assert res.status == "FAIL"


def test_ohlcv_integrity_fail_open_high():
    res = DataQualityGuard.validate(_valid_data(open_price=115.0))
    assert res.status == "FAIL"


def test_ohlcv_integrity_fail_open_low():
    res = DataQualityGuard.validate(_valid_data(open_price=90.0))
    assert res.status == "FAIL"


def test_ohlcv_integrity_fail_close_low():
    res = DataQualityGuard.validate(_valid_data(close_price=90.0))
    assert res.status == "FAIL"


def test_null_field_fail():
    data = _valid_data()
    data["close_price"] = None
    res = DataQualityGuard.validate(data)
    assert res.status == "FAIL"
    assert "Null/None" in res.reason


def test_price_change_warn():
    res = DataQualityGuard.validate(_valid_data(close_price=140.0, high_price=145.0, prev_close_price=100.0))
    assert res.status == "WARN"
    assert res.is_valid is True
    assert any("30%" in w for w in res.warnings)


def test_volume_zero_with_trade_value_fail():
    res = DataQualityGuard.validate(_valid_data(volume=0, trade_value=1000.0))
    assert res.status == "FAIL"
    assert "volume=0 but trade_value>0" in res.reason


def test_volume_zero_no_trade_value_fail():
    res = DataQualityGuard.validate(_valid_data(volume=0))
    assert res.status == "FAIL"
    assert "volume=0" in res.reason


def test_volume_spike_fail():
    res = DataQualityGuard.validate(_valid_data(volume=21000, avg_volume_20d=1000.0))
    assert res.status == "FAIL"
    assert "Abnormal volume spike" in res.reason


def test_suspended_fail():
    res = DataQualityGuard.validate(_valid_data(is_suspended=True))
    assert res.status == "FAIL"
    assert "suspended" in res.reason


def test_delisted_fail():
    res = DataQualityGuard.validate(_valid_data(is_delisted=True))
    assert res.status == "FAIL"
    assert "delisted" in res.reason


def test_management_fail():
    res = DataQualityGuard.validate(_valid_data(is_management=True))
    assert res.status == "FAIL"
    assert "management" in res.reason


def test_missing_field_fail():
    data = _valid_data()
    del data["close_price"]
    res = DataQualityGuard.validate(data)
    assert res.status == "FAIL"
    assert "Missing required fields" in res.reason


def test_krx_kis_mismatch():
    krx = _valid_data()
    kis = _valid_data(close_price=105.5)
    res = KrxKisComparisonInterface.compare(krx, kis)
    assert res.status == "FAIL"
    assert "mismatch" in res.reason


def test_krx_kis_match():
    krx = _valid_data()
    res = KrxKisComparisonInterface.compare(krx, krx)
    assert res.status == "PASS"
    assert res.is_valid is True


def test_krx_kis_missing_data():
    res = KrxKisComparisonInterface.compare(None, _valid_data())
    assert res.status == "FAIL"
    assert "Missing" in res.reason


def test_fail_closed_enforcement_live_virtual():
    res = DataQualityGuard.validate(_valid_data(high_price=90.0, low_price=95.0, close_price=92.0))
    assert res.status == "FAIL"

    with pytest.raises(DataQualityError) as excinfo:
        DataQualityGuard.enforce_fail_closed(res, "kis_virtual")
    assert "FAIL-CLOSED TRIGGERED" in str(excinfo.value)

    with pytest.raises(DataQualityError):
        DataQualityGuard.enforce_fail_closed(res, "live_approval")

    with pytest.raises(DataQualityError):
        DataQualityGuard.enforce_fail_closed(res, "live_auto")


def test_fail_closed_enforcement_dry_run_no_raise():
    res = DataQualityGuard.validate(_valid_data(high_price=90.0, low_price=95.0, close_price=92.0))
    # Should not raise for dry_run or paper_trading
    DataQualityGuard.enforce_fail_closed(res, "dry_run")
    DataQualityGuard.enforce_fail_closed(res, "paper_trading")


def test_validate_strict_raises():
    with pytest.raises(DataQualityError):
        DataQualityGuard.validate_strict(_valid_data(high_price=90.0, low_price=95.0, close_price=92.0))


def test_validate_strict_passes():
    res = DataQualityGuard.validate_strict(_valid_data())
    assert res.symbol == "005930"


def test_none_data_fail():
    res = DataQualityGuard.validate(None)
    assert res.status == "FAIL"
    assert "None" in res.reason


def test_fail_closed_enforcement_warn_live_auto():
    # Create a WARN status result (price change > 30%)
    res = DataQualityGuard.validate(_valid_data(close_price=140.0, high_price=145.0, prev_close_price=100.0))
    assert res.status == "WARN"

    # Should raise error for live_auto
    with pytest.raises(DataQualityError) as excinfo:
        DataQualityGuard.enforce_fail_closed(res, "live_auto")
    assert "FAIL-CLOSED TRIGGERED" in str(excinfo.value)
    assert "WARN" in str(excinfo.value)

    # Should NOT raise error for live_approval, kis_virtual, dry_run, paper_trading
    DataQualityGuard.enforce_fail_closed(res, "live_approval")
    DataQualityGuard.enforce_fail_closed(res, "kis_virtual")
    DataQualityGuard.enforce_fail_closed(res, "dry_run")
    DataQualityGuard.enforce_fail_closed(res, "paper_trading")
