from __future__ import annotations

import pytest

from backend.utils.exceptions import (
    APIConnectionError,
    AuthenticationError,
    KISRateLimitError,
    KISResponseError,
)
from backend.portfolio.kis_virtual_execution_models import (
    ExecutionReason,
    ExecutionStatus,
)
from backend.tests.p6k_fixtures import (
    CountingBuilder,
    FakeReadOnlySource,
    run_execution,
    valid_settings,
)


def test_env_invalid_skips_source_builder():
    builder = CountingBuilder()
    result = run_execution(
        settings=valid_settings(TRADING_MODE="dry_run"),
        build_source=builder,
        approved=True,
        confirmed=True,
    )
    assert result.status is ExecutionStatus.BLOCKED
    assert result.outcome_reason is ExecutionReason.ENV_INVALID
    assert builder.calls == 0
    assert result.contacted_kis is False


def test_not_confirmed_skips_source_builder():
    builder = CountingBuilder()
    result = run_execution(build_source=builder, approved=True, confirmed=False)
    assert result.outcome_reason is ExecutionReason.NOT_CONFIRMED
    assert builder.calls == 0
    assert builder.source.reads == 0


def test_not_approved_skips_source_builder():
    builder = CountingBuilder()
    result = run_execution(build_source=builder, approved=False, confirmed=True)
    assert result.outcome_reason is ExecutionReason.APPROVAL_NOT_GRANTED
    assert builder.calls == 0
    assert builder.source.reads == 0


def test_duplicate_blocked_without_allow_repeat():
    builder = CountingBuilder()
    result = run_execution(build_source=builder, existing_pass_exists=True, allow_repeat=False)
    assert result.outcome_reason is ExecutionReason.DUPLICATE_EXECUTION
    assert builder.calls == 0


def test_repeat_requires_reason():
    builder = CountingBuilder()
    result = run_execution(
        build_source=builder, existing_pass_exists=True, allow_repeat=True, reason=""
    )
    assert result.outcome_reason is ExecutionReason.REPEAT_REASON_REQUIRED
    assert builder.calls == 0


def test_repeat_with_reason_executes():
    builder = CountingBuilder()
    result = run_execution(
        build_source=builder, existing_pass_exists=True, allow_repeat=True, reason="ops recheck"
    )
    assert result.status is ExecutionStatus.PASS
    assert builder.calls == 1
    assert builder.source.reads == 2


def test_pass_records_p6i_and_safe_counts():
    builder = CountingBuilder()
    result = run_execution(build_source=builder)
    assert result.status is ExecutionStatus.PASS
    assert result.position_count == 1
    assert result.open_order_count == 1
    assert result.network_calls == 2
    assert result.p6i_record_id is not None
    assert result.p6j_attempt_id is not None


@pytest.mark.parametrize(
    "exc, reason",
    [
        (KISRateLimitError("429"), ExecutionReason.RATE_LIMITED),
        (AuthenticationError("bad token"), ExecutionReason.AUTH_FAILED),
        (KISResponseError("market closed 휴장"), ExecutionReason.MARKET_CLOSED),
        (APIConnectionError("reset"), ExecutionReason.NETWORK_ERROR),
        (RuntimeError("boom"), ExecutionReason.UNEXPECTED),
    ],
)
def test_kis_failures_are_safe_failure_evidence(exc, reason):
    builder = CountingBuilder(FakeReadOnlySource(raise_on_positions=exc))
    result = run_execution(build_source=builder)
    assert result.status is ExecutionStatus.FAILED
    assert result.outcome_reason is reason
    assert result.contacted_kis is True
    assert result.network_calls >= 1
    assert result.p6i_record_id is None


def test_empty_balance_is_safe_failure_evidence():
    builder = CountingBuilder(FakeReadOnlySource(positions=[], open_orders=[]))
    result = run_execution(build_source=builder)
    assert result.status is ExecutionStatus.FAILED
    assert result.outcome_reason is ExecutionReason.EMPTY_BALANCE
    assert builder.source.reads == 2


def test_deterministic():
    first = run_execution(build_source=CountingBuilder())
    second = run_execution(build_source=CountingBuilder())
    assert first.output_fingerprint == second.output_fingerprint
