from __future__ import annotations

from backend.portfolio.kis_virtual_execution_guard import (
    check_repeat_guard,
    evaluate_env_preflight,
)
from backend.portfolio.kis_virtual_execution_models import ExecutionReason
from backend.tests.p6k_fixtures import valid_settings


def test_env_preflight_ok():
    pre = evaluate_env_preflight(valid_settings())
    assert pre.ok is True
    assert pre.credentials_present is True
    assert pre.credential_count == 3
    assert pre.reason_codes == []


def test_env_preflight_rejects_wrong_mode_and_env():
    pre = evaluate_env_preflight(valid_settings(TRADING_MODE="dry_run", KIS_ENV=""))
    assert pre.ok is False
    assert "TRADING_MODE_NOT_KIS_VIRTUAL" in pre.reason_codes
    assert "KIS_ENV_NOT_VIRTUAL" in pre.reason_codes


def test_env_preflight_rejects_live_flags():
    pre = evaluate_env_preflight(
        valid_settings(LIVE_AUTO_ENABLED=True, KIS_REAL_ORDER_ENABLED=True)
    )
    assert pre.ok is False
    assert "LIVE_AUTO_ENABLED_TRUE" in pre.reason_codes
    assert "KIS_REAL_ORDER_ENABLED_TRUE" in pre.reason_codes


def test_env_preflight_counts_missing_credentials_without_values():
    pre = evaluate_env_preflight(valid_settings(KIS_APP_SECRET=None, KIS_ACCOUNT_NO=""))
    assert pre.ok is False
    assert pre.credentials_present is False
    assert pre.credential_count == 1
    assert "CREDENTIALS_MISSING" in pre.reason_codes
    # reason codes must never echo a credential value
    blob = " ".join(pre.reason_codes)
    assert "app-key" not in blob and "app-secret" not in blob


def test_repeat_guard_blocks_duplicate_without_allow():
    assert check_repeat_guard(existing_pass_exists=True, allow_repeat=False, reason="") is (
        ExecutionReason.DUPLICATE_EXECUTION
    )


def test_repeat_guard_requires_reason_when_repeating():
    assert check_repeat_guard(existing_pass_exists=True, allow_repeat=True, reason="  ") is (
        ExecutionReason.REPEAT_REASON_REQUIRED
    )


def test_repeat_guard_allows_with_reason():
    assert check_repeat_guard(existing_pass_exists=True, allow_repeat=True, reason="recheck") is None


def test_repeat_guard_allows_fresh():
    assert check_repeat_guard(existing_pass_exists=False, allow_repeat=False, reason="") is None
