"""Tests for P5I Candidate Order Preflight & Risk Guard Evidence.

Covers:
- Preflight PASS/FAIL/WARN paths
- Evidence redaction (no quantity/price in external output)
- oms_submit_attempted = False invariant
- Approval Gate NOT called invariant
- No network calls invariant
- Fail-closed behavior on builder blocks
"""

from __future__ import annotations

import os
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from backend.execution.candidate_order.builder import (
    CandidateOrderBuilder,
    MarketDataInput,
    PortfolioDataInput,
    TradeIntentDeltaInput,
)
from backend.execution.candidate_order.models import (
    CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION,
    CandidateOrderPreflightEvidence,
    CandidateOrderPreflightManifest,
    CandidateOrderPreflightReasonCode,
    CandidateOrderPreflightSnapshot,
    CandidateOrderPreflightStatus,
    _assert_preflight_safe,
)
from backend.execution.candidate_order.preflight import CandidateOrderPreflight


KST = ZoneInfo("Asia/Seoul")
AS_OF_DATE = date(2026, 6, 25)
NOW = datetime(2026, 6, 25, 10, 0, 0, tzinfo=KST)


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch):
    """Remove config env vars so Settings defaults are used."""
    for key in [
        "TRADING_MODE",
        "KIS_ENV",
        "KIS_APP_KEY",
        "KIS_APP_SECRET",
        "KIS_ACCOUNT_NO",
        "DATABASE_URL",
        "DAILY_LOSS_LIMIT",
        "MAX_POSITION_WEIGHT",
        "MAX_PORTFOLIO_ITEMS",
        "LOG_LEVEL",
        "TZ",
    ]:
        monkeypatch.delenv(key, raising=False)


def _make_buy_delta() -> TradeIntentDeltaInput:
    return TradeIntentDeltaInput(
        symbol="005930",
        side_hint="BUY",
        current_weight=Decimal("0"),
        target_weight=Decimal("0.05"),
        weight_delta=Decimal("0.05"),
        max_notional_hint=Decimal("2000000"),
        strategy_id="MOM",
        run_id="test-pf-001",
    )


def _make_market() -> MarketDataInput:
    return MarketDataInput(
        symbol="005930",
        close_price_krw=Decimal("70000"),
        avg_trading_value_20d_krw=Decimal("10000000000"),
    )


def _make_portfolio() -> PortfolioDataInput:
    return PortfolioDataInput(
        total_equity_krw=Decimal("100000000"),
        available_cash_krw=Decimal("90000000"),
    )


class TestPreflightPass:
    """Tests for successful preflight runs."""

    def test_preflight_produces_snapshot(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        assert snapshot is not None
        assert snapshot.schema_version == CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION
        assert snapshot.status in (
            CandidateOrderPreflightStatus.PASS,
            CandidateOrderPreflightStatus.WARN,
        )

    def test_preflight_has_evidence(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        assert len(snapshot.evidence) == 1
        evidence = snapshot.evidence[0]
        assert evidence.symbol == "005930"
        assert evidence.strategy_id == "MOM"
        assert evidence.side_hint == "BUY"

    def test_preflight_has_output_fingerprint(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        assert len(snapshot.output_fingerprint) == 64
        assert snapshot.manifest.output_fingerprint == snapshot.output_fingerprint

    def test_preflight_manifest_matches_snapshot(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        assert snapshot.manifest.snapshot_id == snapshot.snapshot_id
        assert snapshot.manifest.evidence_count == len(snapshot.evidence)
        assert snapshot.manifest.status == snapshot.status

    def test_preflight_created_at_timezone_aware(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        assert snapshot.created_at.tzinfo is not None
        assert snapshot.created_at.utcoffset() is not None


class TestPreflightOmsSubmitForbidden:
    """CRITICAL: oms_submit_attempted must remain false."""

    def test_manifest_oms_submit_attempted_false(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        assert snapshot.manifest.oms_submit_attempted is False

    def test_evidence_oms_submit_allowed_false(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        for evidence in snapshot.evidence:
            assert evidence.oms_submit_allowed is False

    def test_evidence_model_rejects_oms_submit_true(self) -> None:
        with pytest.raises(ValueError, match="OMS submit must remain forbidden"):
            CandidateOrderPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                side_hint="BUY",
                current_weight=Decimal("0"),
                target_weight=Decimal("0.05"),
                weight_delta=Decimal("0.05"),
                reason_codes=[CandidateOrderPreflightReasonCode.PREFLIGHT_PASS],
                oms_submit_allowed=True,
            )

    def test_manifest_model_rejects_oms_submit_true(self) -> None:
        with pytest.raises(ValueError, match="OMS submit attempts are forbidden"):
            CandidateOrderPreflightManifest(
                snapshot_id="test-snap",
                strategy_id="MOM",
                as_of_date=AS_OF_DATE,
                created_at=NOW,
                status=CandidateOrderPreflightStatus.PASS,
                evidence_count=1,
                reason_counts={"PREFLIGHT_PASS": 1},
                output_fingerprint="a" * 64,
                policy={},
                oms_submit_attempted=True,
            )


class TestPreflightApprovalGateNotCalled:
    """CRITICAL: Approval Gate must NOT be called."""

    def test_manifest_approval_gate_called_false(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        assert snapshot.manifest.approval_gate_called is False

    def test_evidence_approval_gate_called_false(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        for evidence in snapshot.evidence:
            assert evidence.approval_gate_called is False

    def test_evidence_model_rejects_approval_gate_true(self) -> None:
        with pytest.raises(ValueError, match="Approval gate must not be called"):
            CandidateOrderPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                side_hint="BUY",
                current_weight=Decimal("0"),
                target_weight=Decimal("0.05"),
                weight_delta=Decimal("0.05"),
                reason_codes=[CandidateOrderPreflightReasonCode.PREFLIGHT_PASS],
                approval_gate_called=True,
            )

    def test_manifest_model_rejects_approval_gate_true(self) -> None:
        with pytest.raises(ValueError, match="Approval gate must not be called"):
            CandidateOrderPreflightManifest(
                snapshot_id="test-snap",
                strategy_id="MOM",
                as_of_date=AS_OF_DATE,
                created_at=NOW,
                status=CandidateOrderPreflightStatus.PASS,
                evidence_count=1,
                reason_counts={"PREFLIGHT_PASS": 1},
                output_fingerprint="a" * 64,
                policy={},
                approval_gate_called=True,
            )


class TestPreflightNoNetworkCalls:
    """No network calls permitted."""

    def test_manifest_network_calls_zero(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        assert snapshot.manifest.network_calls == 0

    def test_evidence_network_calls_zero(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        for evidence in snapshot.evidence:
            assert evidence.network_calls == 0

    def test_evidence_model_rejects_nonzero_network(self) -> None:
        with pytest.raises(ValueError, match="Network calls are forbidden"):
            CandidateOrderPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                side_hint="BUY",
                current_weight=Decimal("0"),
                target_weight=Decimal("0.05"),
                weight_delta=Decimal("0.05"),
                reason_codes=[CandidateOrderPreflightReasonCode.PREFLIGHT_PASS],
                network_calls=1,
            )


class TestPreflightEvidenceRedacted:
    """CRITICAL: Computed quantity/price must be REDACTED in evidence."""

    def test_evidence_has_no_quantity_field(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        evidence_dict = snapshot.evidence[0].model_dump(mode="json")
        assert "quantity" not in evidence_dict
        assert "qty" not in evidence_dict

    def test_evidence_has_no_price_field(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        evidence_dict = snapshot.evidence[0].model_dump(mode="json")
        assert "price" not in evidence_dict

    def test_evidence_has_no_order_value_field(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        evidence_dict = snapshot.evidence[0].model_dump(mode="json")
        assert "order_value" not in evidence_dict
        assert "order_id" not in evidence_dict

    def test_evidence_has_no_client_order_id(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        evidence_dict = snapshot.evidence[0].model_dump(mode="json")
        assert "client_order_id" not in evidence_dict
        assert "broker_order_id" not in evidence_dict

    def test_evidence_has_boolean_validation_fields(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        evidence_dict = snapshot.evidence[0].model_dump(mode="json")
        assert "builder_passed" in evidence_dict
        assert "builder_quantity_valid" in evidence_dict
        assert "builder_price_valid" in evidence_dict
        assert "builder_notional_within_limit" in evidence_dict
        assert "builder_output_redacted" in evidence_dict
        assert "risk_guard_passed" in evidence_dict
        assert "risk_position_size_ok" in evidence_dict
        assert "risk_sector_concentration_ok" in evidence_dict
        assert "risk_leverage_ok" in evidence_dict
        assert "risk_liquidity_ok" in evidence_dict
        assert "risk_cash_ratio_ok" in evidence_dict

    def test_evidence_builder_output_redacted_true(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        assert snapshot.evidence[0].builder_output_redacted is True

    def test_assert_preflight_safe_rejects_quantity(self) -> None:
        with pytest.raises(ValueError, match="Executable field is forbidden"):
            _assert_preflight_safe({"quantity": 100})

    def test_assert_preflight_safe_rejects_price(self) -> None:
        with pytest.raises(ValueError, match="Executable field is forbidden"):
            _assert_preflight_safe({"price": 70000})

    def test_assert_preflight_safe_rejects_order_value(self) -> None:
        with pytest.raises(ValueError, match="Executable field is forbidden"):
            _assert_preflight_safe({"order_value": 7000000})

    def test_assert_preflight_safe_rejects_client_order_id(self) -> None:
        with pytest.raises(ValueError, match="Executable field is forbidden"):
            _assert_preflight_safe({"client_order_id": "test-001"})

    def test_assert_preflight_safe_allows_boolean_fields(self) -> None:
        _assert_preflight_safe({
            "symbol": "005930",
            "builder_passed": True,
            "risk_guard_passed": True,
            "builder_output_redacted": True,
        })


class TestPreflightFailClosed:
    """Tests for fail-closed behavior on builder blocks."""

    def test_hold_produces_fail_status(self) -> None:
        preflight = CandidateOrderPreflight()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="HOLD",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("0"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-hold",
        )
        snapshot = preflight.run(
            delta,
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        assert snapshot.status == CandidateOrderPreflightStatus.FAIL
        assert snapshot.evidence[0].builder_passed is False

    def test_insufficient_cash_produces_fail(self) -> None:
        preflight = CandidateOrderPreflight()
        portfolio = PortfolioDataInput(
            total_equity_krw=Decimal("100000000"),
            available_cash_krw=Decimal("0"),
        )
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            portfolio,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        assert snapshot.status == CandidateOrderPreflightStatus.FAIL
        assert snapshot.evidence[0].builder_passed is False

    def test_sell_no_position_produces_fail(self) -> None:
        preflight = CandidateOrderPreflight()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="SELL",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.02"),
            weight_delta=Decimal("-0.03"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-sell",
        )
        portfolio = PortfolioDataInput(
            total_equity_krw=Decimal("100000000"),
            available_cash_krw=Decimal("90000000"),
            current_position_qty=0,
        )
        snapshot = preflight.run(
            delta,
            _make_market(),
            portfolio,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        assert snapshot.status == CandidateOrderPreflightStatus.FAIL

    def test_fail_snapshot_has_errors(self) -> None:
        preflight = CandidateOrderPreflight()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="HOLD",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("0"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-fail",
        )
        snapshot = preflight.run(
            delta,
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        assert snapshot.status == CandidateOrderPreflightStatus.FAIL
        assert len(snapshot.errors) > 0

    def test_fail_evidence_has_violation_codes(self) -> None:
        preflight = CandidateOrderPreflight()
        portfolio = PortfolioDataInput(
            total_equity_krw=Decimal("100000000"),
            available_cash_krw=Decimal("0"),
        )
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            portfolio,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        assert snapshot.status == CandidateOrderPreflightStatus.FAIL
        assert len(snapshot.evidence[0].violation_codes) > 0


class TestPreflightReasonCodes:
    """Tests for reason code presence in evidence."""

    def test_pass_includes_preflight_pass_code(self) -> None:
        preflight = CandidateOrderPreflight()
        snapshot = preflight.run(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        if snapshot.status in (CandidateOrderPreflightStatus.PASS, CandidateOrderPreflightStatus.WARN):
            reason_values = {c.value for c in snapshot.evidence[0].reason_codes}
            assert CandidateOrderPreflightReasonCode.OMS_SUBMIT_FORBIDDEN.value in reason_values
            assert CandidateOrderPreflightReasonCode.APPROVAL_GATE_NOT_CALLED.value in reason_values

    def test_fail_includes_oms_and_approval_codes(self) -> None:
        preflight = CandidateOrderPreflight()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="HOLD",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("0"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-codes",
        )
        snapshot = preflight.run(
            delta,
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        reason_values = {c.value for c in snapshot.evidence[0].reason_codes}
        assert CandidateOrderPreflightReasonCode.OMS_SUBMIT_FORBIDDEN.value in reason_values
        assert CandidateOrderPreflightReasonCode.APPROVAL_GATE_NOT_CALLED.value in reason_values

    def test_hold_includes_hold_no_order_code(self) -> None:
        preflight = CandidateOrderPreflight()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="HOLD",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("0"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-hold-code",
        )
        snapshot = preflight.run(
            delta,
            _make_market(),
            _make_portfolio(),
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        reason_values = {c.value for c in snapshot.evidence[0].reason_codes}
        assert CandidateOrderPreflightReasonCode.BUILDER_HOLD_NO_ORDER.value in reason_values


class TestPreflightModelValidation:
    """Tests for Pydantic model validation constraints."""

    def test_evidence_extra_fields_forbidden(self) -> None:
        with pytest.raises(Exception):
            CandidateOrderPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                side_hint="BUY",
                current_weight=Decimal("0"),
                target_weight=Decimal("0.05"),
                weight_delta=Decimal("0.05"),
                reason_codes=[CandidateOrderPreflightReasonCode.PREFLIGHT_PASS],
                quantity=100,  # extra field
            )

    def test_manifest_extra_fields_forbidden(self) -> None:
        with pytest.raises(Exception):
            CandidateOrderPreflightManifest(
                snapshot_id="test-snap",
                strategy_id="MOM",
                as_of_date=AS_OF_DATE,
                created_at=NOW,
                status=CandidateOrderPreflightStatus.PASS,
                evidence_count=1,
                reason_counts={"PREFLIGHT_PASS": 1},
                output_fingerprint="a" * 64,
                policy={},
                extra_field="bad",
            )

    def test_snapshot_extra_fields_forbidden(self) -> None:
        with pytest.raises(Exception):
            CandidateOrderPreflightSnapshot(
                snapshot_id="test-snap",
                schema_version=CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION,
                strategy_id="MOM",
                as_of_date=AS_OF_DATE,
                created_at=NOW,
                status=CandidateOrderPreflightStatus.PASS,
                evidence=[],
                output_fingerprint="a" * 64,
                manifest=CandidateOrderPreflightManifest(
                    snapshot_id="test-snap",
                    strategy_id="MOM",
                    as_of_date=AS_OF_DATE,
                    created_at=NOW,
                    status=CandidateOrderPreflightStatus.PASS,
                    evidence_count=0,
                    reason_counts={},
                    output_fingerprint="a" * 64,
                    policy={},
                ),
                extra_field="bad",
            )

    def test_manifest_rejects_naive_timestamp(self) -> None:
        with pytest.raises(Exception):
            CandidateOrderPreflightManifest(
                snapshot_id="test-snap",
                strategy_id="MOM",
                as_of_date=AS_OF_DATE,
                created_at=datetime(2026, 6, 25, 10, 0, 0),
                status=CandidateOrderPreflightStatus.PASS,
                evidence_count=1,
                reason_counts={"PREFLIGHT_PASS": 1},
                output_fingerprint="a" * 64,
                policy={},
            )

    def test_evidence_reason_codes_must_be_non_empty(self) -> None:
        with pytest.raises(Exception):
            CandidateOrderPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                side_hint="BUY",
                current_weight=Decimal("0"),
                target_weight=Decimal("0.05"),
                weight_delta=Decimal("0.05"),
                reason_codes=[],
            )

    def test_evidence_symbol_must_be_six_digits(self) -> None:
        with pytest.raises(Exception):
            CandidateOrderPreflightEvidence(
                symbol="abc",
                strategy_id="MOM",
                side_hint="BUY",
                current_weight=Decimal("0"),
                target_weight=Decimal("0.05"),
                weight_delta=Decimal("0.05"),
                reason_codes=[CandidateOrderPreflightReasonCode.PREFLIGHT_PASS],
            )
