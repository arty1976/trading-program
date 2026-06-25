from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend.portfolio.fixture_loader import load_portfolio_state_fixture
from backend.portfolio.models import (
    CashSnapshot,
    PORTFOLIO_STATE_SCHEMA_VERSION,
    PortfolioStateReasonCode,
    PortfolioStateStatus,
    assert_portfolio_state_safe,
)
from backend.portfolio.state_builder import PortfolioStateBuilder


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/portfolio"
AS_OF = date(2026, 6, 22)
KST = ZoneInfo("Asia/Seoul")
FIXED_NOW = datetime(2026, 6, 22, 16, 30, tzinfo=KST)


def test_portfolio_state_snapshot_schema_parses_pass_fixture():
    result = load_portfolio_state_fixture(FIXTURES / "portfolio_state_pass.json")
    snapshot = PortfolioStateBuilder().build(provider_result=result, as_of_date=AS_OF, now=FIXED_NOW)
    assert snapshot.schema_version == PORTFOLIO_STATE_SCHEMA_VERSION
    assert snapshot.status is PortfolioStateStatus.PASS
    assert snapshot.manifest.network_calls == 0
    assert snapshot.cash.available_cash_krw > 0
    assert snapshot.positions[0].held_shares == 20
    assert snapshot.manifest.reason_counts == {
        PortfolioStateReasonCode.PORTFOLIO_STATE_PASS.value: 1
    }


def test_models_forbid_executable_order_field_names():
    with pytest.raises(ValueError, match="Executable order field"):
        assert_portfolio_state_safe({"quantity": 1})
    with pytest.raises(ValueError, match="Executable order field"):
        assert_portfolio_state_safe({"order_price": 70000})
    with pytest.raises(ValueError, match="Executable order field"):
        assert_portfolio_state_safe({"broker_order_id": "abc"})
    with pytest.raises(ValueError, match="Executable order field"):
        assert_portfolio_state_safe({"account_no": "123"})
    with pytest.raises(ValueError, match="Raw portfolio field"):
        assert_portfolio_state_safe({"raw_kis_response": {"ok": True}})


def test_extra_fields_are_forbidden():
    with pytest.raises(ValueError, match="Extra inputs"):
        CashSnapshot.model_validate(
            {
                "currency": "KRW",
                "available_cash_krw": "1",
                "settled_cash_krw": "1",
                "total_cash_krw": "1",
                "total_equity_krw": "10",
                "cash_weight": "0.10",
                "updated_at": "2026-06-22T16:25:00+09:00",
                "unexpected": "blocked",
            }
        )
