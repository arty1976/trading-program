from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from backend.data.collectors.base import (
    CollectorAuthError,
    CollectorMode,
    CollectorName,
    CollectorSchemaError,
    CollectorStatus,
    RawCollectorResponse,
)


KST = ZoneInfo("Asia/Seoul")


def test_collector_contract_enums_and_typed_errors_are_stable():
    assert CollectorName.KRX_LISTED.value == "krx-listed"
    assert CollectorMode.FIXTURE.value == "FIXTURE"
    assert CollectorStatus.FAIL.value == "FAIL"
    assert issubclass(CollectorSchemaError, RuntimeError)
    assert issubclass(CollectorAuthError, RuntimeError)


def test_raw_response_rejects_sensitive_fields():
    with pytest.raises(ValueError, match="Sensitive field"):
        RawCollectorResponse(
            collector_name=CollectorName.KRX_LISTED,
            mode=CollectorMode.MOCK,
            source="mock",
            collected_at=datetime(2026, 6, 22, tzinfo=KST),
            payload={"api_key": "must-not-survive"},
        )


def test_raw_response_accepts_secret_free_fixture_payload():
    response = RawCollectorResponse(
        collector_name=CollectorName.KRX_DAILY,
        mode=CollectorMode.FIXTURE,
        source="fixture",
        collected_at=datetime(2026, 6, 22, tzinfo=KST),
        payload={"symbol": "005930", "close_price": "71000"},
    )
    assert response.payload["symbol"] == "005930"
