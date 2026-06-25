"""Tests for P5I Candidate Order Preflight & Risk Guard Evidence."""

from __future__ import annotations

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
    CandidateOrderPreflightStatus,
    _assert_preflight_safe,
)
from backend.execution.candidate_order.preflight import CandidateOrderPreflight


KST = ZoneInfo("Asia/Seoul")


class TestCandidateOrderBuilder:
    def test_buy_with_sufficient_cash(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="BUY",
            current_weight=Decimal("0"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("0.05"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-001",
        )
        market = MarketDataInput(
            symbol="005930",
            close_price_krw=Decimal("70000"),
            avg_trading_value_20d_krw=Decimal("10000000000"),
        )
        portfolio = PortfolioDataInput(
            total_equity_krw=Decimal("100000000"),
            available_cash_krw=Decimal("90000000"),
        )
        result = builder.build(delta, market, portfolio)
        assert result.status == "PASS"
        assert result.order is not None
        assert result.order.quantity > 0
        assert result.order.price > 0
        assert result.order.side == "BUY"

    def test_buy_with_insufficient_cash(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="BUY",
            current_weight=Decimal("0"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("0.05"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-002",
        )
        market = MarketDataInput(
            symbol="005930",
            close_price_krw=Decimal("70000"),
            avg_trading_value_20d_krw=Decimal("10000000000"),
        )
        portfolio = PortfolioDataInput(
            total_equity_krw=Decimal("100000000"),
            available_cash_krw=Decimal("0"),
        )
        result = builder.build(delta, market, portfolio)
        assert result.status == "BLOCKED"
        assert "INSUFFICIENT_CASH" in result.violation_codes

    def test_hold_no_order(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="HOLD",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("0"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-003",
        )
        market = MarketDataInput(
            symbol="005930",
            close_price_krw=Decimal("70000"),
            avg_trading_value_20d_krw=Decimal("10000000000"),
        )
        portfolio = PortfolioDataInput(
            total_equity_krw=Decimal("100000000"),
            available_cash_krw=Decimal("90000000"),
        )
        result = builder.build(delta, market, portfolio)
        assert result.status == "BLOCKED"
        assert "HOLD_NO_ORDER" in result.violation_codes

    def test_sell_no_position(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="SELL",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.02"),
            weight_delta=Decimal("-0.03"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-004",
        )
        market = MarketDataInput(
            symbol="005930",
            close_price_krw=Decimal("70000"),
            avg_trading_value_20d_krw=Decimal("10000000000"),
        )
        portfolio = PortfolioDataInput(
            total_equity_krw=Decimal("100000000"),
            available_cash_krw=Decimal("90000000"),
            current_position_qty=0,
        )
        result = builder.build(delta, market, portfolio)
        assert result.status == "BLOCKED"
        assert any("NO_POSITION" in code for code in result.violation_codes)

    def test_exit_with_position(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="EXIT",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0"),
            weight_delta=Decimal("-0.05"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-005",
        )
        market = MarketDataInput(
            symbol="005930",
            close_price_krw=Decimal("70000"),
            avg_trading_value_20d_krw=Decimal("10000000000"),
        )
        portfolio = PortfolioDataInput(
            total_equity_krw=Decimal("100000000"),
            available_cash_krw=Decimal("90000000"),
            current_position_qty=100,
        )
        result = builder.build(delta, market, portfolio)
        assert result.status == "PASS"
        assert result.order is not None
        assert result.order.decision == "EXIT"
        assert result.order.quantity == 100


class TestCandidateOrderPreflight:
    def _make_buy_inputs(self) -> tuple[TradeIntentDeltaInput, MarketDataInput, PortfolioDataInput]:
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="BUY",
            current_weight=Decimal("0"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("0.05"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-pf-001",
        )
        market = MarketDataInput(
            symbol="005930",
            close_price_krw=Decimal("70000"),
            avg_trading_value_20d_krw=Decimal("10000000000"),
        )
        portfolio = PortfolioDataInput(
            total_equity_krw=Decimal("100000000"),
            available_cash_krw=Decimal("90000000"),
        )
        return delta, market, portfolio

    def test_preflight_pass(self) -> None:
        preflight = CandidateOrderPreflight()
        delta, market, portfolio = self._make_buy_inputs()
        snapshot = preflight.run(
            delta,
            market,
            portfolio,
            as_of_date=date(2026, 6, 25),
            now=datetime(2026, 6, 25, 10, 0, 0, tzinfo=KST),
        )
        assert snapshot.status in (
            CandidateOrderPreflightStatus.PASS,
            CandidateOrderPreflightStatus.WARN,
        )
        assert snapshot.manifest.oms_submit_attempted is False
        assert snapshot.manifest.approval_gate_called is False
        assert snapshot.manifest.network_calls == 0

    def test_preflight_evidence_redacted(self) -> None:
        preflight = CandidateOrderPreflight()
        delta, market, portfolio = self._make_buy_inputs()
        snapshot = preflight.run(
            delta,
            market,
            portfolio,
            as_of_date=date(2026, 6, 25),
            now=datetime(2026, 6, 25, 10, 0, 0, tzinfo=KST),
        )
        evidence_dict = snapshot.evidence[0].model_dump(mode="")
        assert "quantity" not in evidence_dict
        assert "price" not in evidence_dict
        assert "order_value" not in evidence_dict
        assert "order_id" not in evidence_dict
        assert "client_order_id" not in evidence_dict
        assert "broker_order_id" not in evidence_dict
        assert "builder_passed" in evidence_dict
        assert "builder_quantity_valid" in evidence_dict
        assert "builder_price_valid" in evidence_dict
        assert "risk_guard_passed" in evidence_dict
        assert "risk_position_size_ok" in evidence_dict
        assert "risk_sector_concentration_ok" in evidence_dict
        assert "risk_leverage_ok" in evidence_dict

    def test_preflight_oms_submit_not_attempted(self) -> None:
        preflight = CandidateOrderPreflight()
        delta, market, portfolio = self._make_buy_inputs()
        snapshot = preflight.run(
            delta,
            market,
            portfolio,
            as_of_date=date(2026, 6, 25),
            now=datetime(2026, 6, 25, 10, 0, 0, tzinfo=KST),
        )
        assert snapshot.manifest.oms_submit_attempted is False
        for evidence in snapshot.evidence:
            assert evidence.oms_submit_allowed is False

    def test_preflight_approval_gate_not_called(self) -> None:
        preflight = CandidateOrderPreflight()
        delta, market, portfolio = self._make_buy_inputs()
        snapshot = preflight.run(
            delta,
            market,
            portfolio,
            as_of_date=date(2026, 6, 25),
            now=datetime(2026, 6, 25, 10, 0, 0, tzinfo=KST),
        )
        assert snapshot.manifest.approval_gate_called is False
        for evidence in snapshot.evidence:
            assert evidence.approval_gate_called is False

    def test_preflight_no_network_calls(self) -> None:
        preflight = CandidateOrderPreflight()
        delta, market, portfolio = self._make_buy_inputs()
        snapshot = preflight.run(
            delta,
            market,
            portfolio,
            as_of_date=date(2026, 6, 25),
            now=datetime(2026, 6, 25, 10, 0, 0, tzinfo=KST),
        )
        assert snapshot.manifest.network_calls == 0
        for evidence in snapshot.evidence:
            assert evidence.network_calls == 0

    def test_preflight_blocked_hold(self) -> None:
        preflight = CandidateOrderPreflight()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="HOLD",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("0"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-pf-hold",
        )
        market = MarketDataInput(
            symbol="005930",
            close_price_krw=Decimal("70000"),
            avg_trading_value_20d_krw=Decimal("10000000000"),
        )
        portfolio = PortfolioDataInput(
            total_equity_krw=Decimal("100000000"),
            available_cash_krw=Decimal("90000000"),
        )
        snapshot = preflight.run(
            delta,
            market,
            portfolio,
            as_of_date=date(2026, 6, 25),
            now=datetime(2026, 6, 25, 10, 0, 0, tzinfo=KST),
        )
        assert snapshot.status == CandidateOrderPreflightStatus.FAIL
        assert snapshot.evidence[0].builder_passed is False

    def test_preflight_snapshot_output_fingerprint(self) -> None:
        preflight = CandidateOrderPreflight()
        delta, market, portfolio = self._make_buy_inputs()
        snapshot = preflight.run(
            delta,
            market,
            portfolio,
            as_of_date=date(2026, 6, 25),
            now=datetime(2026, 6, 25, 10, 0, 0, tzinfo=KST),
        )
        assert len(snapshot.output_fingerprint) == 64
        assert snapshot.manifest.output_fingerprint == snapshot.output_fingerprint

    def test_preflight_evidence_no_forbidden_keys(self) -> None:
        safe_dict = {
            "symbol": "005930",
            "builder_passed": True,
            "risk_guard_passed": True,
        }
        _assert_preflight_safe(safe_dict)

        with pytest.raises(ValueError, match="Executable field is forbidden"):
            _assert_preflight_safe({"quantity": 100})

        with pytest.raises(ValueError, match="Executable field is forbidden"):
            _assert_preflight_safe({"price": 70000})

        with pytest.raises(ValueError, match="Executable field is forbidden"):
            _assert_preflight_safe({"order_value": 7000000})

        with pytest.raises(ValueError, match="Executable field is forbidden"):
            _assert_preflight_safe({"client_order_id": "test-001"})

    def test_preflight_evidence_rejects_oms_submit(self) -> None:
        from backend.execution.candidate_order.models import (
            CandidateOrderPreflightEvidence,
            CandidateOrderPreflightReasonCode,
        )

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

    def test_preflight_evidence_rejects_approval_gate(self) -> None:
        from backend.execution.candidate_order.models import (
            CandidateOrderPreflightEvidence,
            CandidateOrderPreflightReasonCode,
        )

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

    def test_preflight_manifest_rejects_oms_submit(self) -> None:
        from backend.execution.candidate_order.models import (
            CandidateOrderPreflightManifest,
            CandidateOrderPreflightStatus,
        )

        with pytest.raises(ValueError, match="OMS submit attempts are forbidden"):
            CandidateOrderPreflightManifest(
                snapshot_id="test-snap",
                strategy_id="MOM",
                as_of_date=date(2026, 6, 25),
                created_at=datetime(2026, 6, 25, 10, 0, 0, tzinfo=KST),
                status=CandidateOrderPreflightStatus.PASS,
                evidence_count=1,
                reason_counts={"PREFLIGHT_PASS": 1},
                output_fingerprint="a" * 64,
                policy={},
                oms_submit_attempted=True,
            )

    def test_preflight_manifest_rejects_approval_gate(self) -> None:
        from backend.execution.candidate_order.models import (
            CandidateOrderPreflightManifest,
            CandidateOrderPreflightStatus,
        )

        with pytest.raises(ValueError, match="Approval gate must not be called"):
            CandidateOrderPreflightManifest(
                snapshot_id="test-snap",
                strategy_id="MOM",
                as_of_date=date(2026, 6, 25),
                created_at=datetime(2026, 6, 25, 10, 0, 0, tzinfo=KST),
                status=CandidateOrderPreflightStatus.PASS,
                evidence_count=1,
                reason_counts={"PREFLIGHT_PASS": 1},
                output_fingerprint="a" * 64,
                policy={},
                approval_gate_called=True,
            )

    def test_preflight_reason_codes_include_oms_and_approval(self) -> None:
        preflight = CandidateOrderPreflight()
        delta, market, portfolio = self._make_buy_inputs()
        snapshot = preflight.run(
            delta,
            market,
            portfolio,
            as_of_date=date(2026, 6, 25),
            now=datetime(2026, 6, 25, 10, 0, 0, tzinfo=KST),
        )
        reason_code_values = {code.value for code in snapshot.evidence[0].reason_codes}
        assert "OMS_SUBMIT_FORBIDDEN" in reason_code_values
        assert "APPROVAL_GATE_NOT_CALLED" in reason_code_values
