from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from backend.data.universe_models import (
    REASON_DESCRIPTIONS,
    UniverseMember,
    UniversePolicy,
    UniverseQualityStatus,
    UniverseReasonCode,
)


KST = ZoneInfo("Asia/Seoul")


def test_reason_codes_have_stable_human_descriptions():
    assert set(REASON_DESCRIPTIONS) == set(UniverseReasonCode)
    assert REASON_DESCRIPTIONS[UniverseReasonCode.TRADING_SUSPENDED]


def test_included_member_requires_pass_and_no_exclusion_reason():
    member = UniverseMember(
        symbol="005930",
        name="Samsung Electronics",
        market="KOSPI",
        included=True,
        quality_status=UniverseQualityStatus.PASS,
        trade_date=date(2026, 6, 22),
        close_price="71000",
        trading_value="1000000000",
        financial_complete=True,
    )
    assert member.reason_codes == []
    with pytest.raises(ValidationError, match="cannot have exclusion"):
        UniverseMember(
            symbol="005930",
            name="Samsung Electronics",
            market="KOSPI",
            included=True,
            quality_status=UniverseQualityStatus.PASS,
            reason_codes=[UniverseReasonCode.TRADING_SUSPENDED],
            exclusion_reasons=["suspended"],
        )


def test_excluded_member_requires_standard_reason_code():
    with pytest.raises(ValidationError, match="must have a reason code"):
        UniverseMember(
            symbol="000660",
            name="SK hynix",
            market="KOSPI",
            included=False,
            quality_status=UniverseQualityStatus.FAIL,
        )


def test_universe_policy_is_immutable_and_safe_by_default():
    policy = UniversePolicy()
    assert policy.minimum_trading_value > 0
    assert "DELISTING_RISK" in policy.blocked_risk_tags
    with pytest.raises(ValidationError):
        policy.minimum_trading_value = 0
