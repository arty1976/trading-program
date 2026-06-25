"""Tests for Risk Guard preflight evidence models."""

from __future__ import annotations

import pytest

from backend.risk.preflight_evidence import (
    RiskPreflightCheckType,
    RiskPreflightEvidence,
    build_risk_preflight_evidence_from_guard_result,
)


class TestRiskPreflightEvidence:
    def test_all_checks_passed(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=[],
            is_allowed=True,
        )
        assert evidence.all_checks_passed is True
        assert evidence.position_size_ok is True
        assert evidence.sector_concentration_ok is True
        assert evidence.leverage_ok is True
        assert evidence.liquidity_ok is True
        assert evidence.cash_ratio_ok is True
        assert evidence.single_order_value_ok is True
        assert evidence.oms_submit_attempted is False
        assert evidence.approval_gate_called is False
        assert evidence.network_calls == 0

    def test_position_size_violation(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=["POSITION_WEIGHT_EXCEEDED"],
            warnings=[],
            is_allowed=False,
        )
        assert evidence.position_size_ok is False
        assert evidence.all_checks_passed is False
        assert "POSITION_WEIGHT_EXCEEDED" in evidence.violation_codes

    def test_sector_concentration_violation(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=["SECTOR_WEIGHT_EXCEEDED"],
            warnings=[],
            is_allowed=False,
        )
        assert evidence.sector_concentration_ok is False
        assert evidence.all_checks_passed is False

    def test_leverage_always_ok(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=[],
            is_allowed=True,
        )
        assert evidence.leverage_ok is True

    def test_liquidity_violation(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=["ORDER_VALUE_LIQUIDITY_EXCEEDED"],
            warnings=[],
            is_allowed=False,
        )
        assert evidence.liquidity_ok is False
        assert evidence.all_checks_passed is False

    def test_cash_ratio_violation(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=["CASH_RATIO_TOO_LOW"],
            warnings=[],
            is_allowed=False,
        )
        assert evidence.cash_ratio_ok is False
        assert evidence.all_checks_passed is False

    def test_oms_submit_forbidden(self) -> None:
        with pytest.raises(ValueError, match="OMS submit attempts are forbidden"):
            RiskPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                oms_submit_attempted=True,
            )

    def test_approval_gate_forbidden(self) -> None:
        with pytest.raises(ValueError, match="Approval gate must not be called"):
            RiskPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                approval_gate_called=True,
            )

    def test_network_calls_forbidden(self) -> None:
        with pytest.raises(ValueError, match="Network calls are forbidden"):
            RiskPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                network_calls=1,
            )

    def test_no_executable_fields_in_evidence(self) -> None:
        with pytest.raises(Exception):
            RiskPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                quantity=100,
            )

    def test_check_results_populated(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=[],
            is_allowed=True,
        )
        assert len(evidence.checks) == 6
        check_types = {check.check_type for check in evidence.checks}
        assert RiskPreflightCheckType.POSITION_SIZE in check_types
        assert RiskPreflightCheckType.SECTOR_CONCENTRATION in check_types
        assert RiskPreflightCheckType.LEVERAGE in check_types
        assert RiskPreflightCheckType.LIQUIDITY in check_types
        assert RiskPreflightCheckType.CASH_RATIO in check_types
        assert RiskPreflightCheckType.SINGLE_ORDER_VALUE in check_types

    def test_multiple_violations(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[
                "POSITION_WEIGHT_EXCEEDED",
                "CASH_RATIO_TOO_LOW",
            ],
            warnings=[],
            is_allowed=False,
        )
        assert evidence.position_size_ok is False
        assert evidence.cash_ratio_ok is False
        assert evidence.all_checks_passed is False
        assert len(evidence.violation_codes) == 2

    def test_warnings_recorded(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=["VOLATILITY_HIGH", "SECTOR_WEIGHT_NEAR_LIMIT"],
            is_allowed=True,
        )
        assert evidence.any_warnings is True
        assert len(evidence.warning_codes) == 2
        assert "VOLATILITY_HIGH" in evidence.warning_codes
