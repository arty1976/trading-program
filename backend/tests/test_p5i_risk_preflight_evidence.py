"""Tests for P5I Risk Guard preflight evidence models.

Covers evidence-only risk validation without network calls, boolean
validation field mapping, and safety invariants (no OMS submit,
no approval gate, no network calls).
"""

from __future__ import annotations

import pytest

from backend.risk.preflight_evidence import (
    RiskPreflightCheckResult,
    RiskPreflightCheckType,
    RiskPreflightEvidence,
    build_risk_preflight_evidence_from_guard_result,
)


class TestRiskPreflightEvidenceAllPass:
    """Tests when all risk checks pass."""

    def test_all_checks_passed_when_no_violations(self) -> None:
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

    def test_no_violation_codes_when_clean(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=[],
            is_allowed=True,
        )
        assert evidence.violation_codes == []
        assert evidence.warning_codes == []

    def test_any_warnings_false_when_no_warnings(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=[],
            is_allowed=True,
        )
        assert evidence.any_warnings is False

    def test_all_six_checks_present(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=[],
            is_allowed=True,
        )
        assert len(evidence.checks) == 6
        check_types = {c.check_type for c in evidence.checks}
        assert RiskPreflightCheckType.POSITION_SIZE in check_types
        assert RiskPreflightCheckType.SECTOR_CONCENTRATION in check_types
        assert RiskPreflightCheckType.LEVERAGE in check_types
        assert RiskPreflightCheckType.LIQUIDITY in check_types
        assert RiskPreflightCheckType.CASH_RATIO in check_types
        assert RiskPreflightCheckType.SINGLE_ORDER_VALUE in check_types


class TestRiskPreflightEvidenceViolations:
    """Tests for individual violation mappings."""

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

    def test_single_order_value_violation(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=["SINGLE_ORDER_VALUE_EXCEEDED"],
            warnings=[],
            is_allowed=False,
        )
        assert evidence.single_order_value_ok is False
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

    def test_multiple_violations(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[
                "POSITION_WEIGHT_EXCEEDED",
                "CASH_RATIO_TOO_LOW",
                "ORDER_VALUE_LIQUIDITY_EXCEEDED",
            ],
            warnings=[],
            is_allowed=False,
        )
        assert evidence.position_size_ok is False
        assert evidence.cash_ratio_ok is False
        assert evidence.liquidity_ok is False
        assert evidence.all_checks_passed is False
        assert len(evidence.violation_codes) == 3

    def test_all_checks_passed_false_when_not_allowed(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=[],
            is_allowed=False,
        )
        assert evidence.all_checks_passed is False


class TestRiskPreflightEvidenceWarnings:
    """Tests for warning recording."""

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
        assert "SECTOR_WEIGHT_NEAR_LIMIT" in evidence.warning_codes

    def test_warnings_normalized_uppercase(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=["volatility_high", " Volatility_High "],
            is_allowed=True,
        )
        assert evidence.warning_codes == ["VOLATILITY_HIGH"]

    def test_violation_codes_normalized_uppercase(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=["position_weight_exceeded", " POSITION_WEIGHT_EXCEEDED "],
            warnings=[],
            is_allowed=False,
        )
        assert evidence.violation_codes == ["POSITION_WEIGHT_EXCEEDED"]


class TestRiskPreflightEvidenceSafetyInvariants:
    """CRITICAL safety invariants for risk preflight evidence."""

    def test_oms_submit_attempted_false(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=[],
            is_allowed=True,
        )
        assert evidence.oms_submit_attempted is False

    def test_approval_gate_called_false(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=[],
            is_allowed=True,
        )
        assert evidence.approval_gate_called is False

    def test_network_calls_zero(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=[],
            is_allowed=True,
        )
        assert evidence.network_calls == 0

    def test_model_rejects_oms_submit_true(self) -> None:
        with pytest.raises(ValueError, match="OMS submit attempts are forbidden"):
            RiskPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                oms_submit_attempted=True,
            )

    def test_model_rejects_approval_gate_true(self) -> None:
        with pytest.raises(ValueError, match="Approval gate must not be called"):
            RiskPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                approval_gate_called=True,
            )

    def test_model_rejects_nonzero_network(self) -> None:
        with pytest.raises(ValueError, match="Network calls are forbidden"):
            RiskPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                network_calls=1,
            )

    def test_model_rejects_extra_fields(self) -> None:
        with pytest.raises(Exception):
            RiskPreflightEvidence(
                symbol="005930",
                strategy_id="MOM",
                quantity=100,
            )

    def test_model_rejects_bad_symbol(self) -> None:
        with pytest.raises(Exception):
            RiskPreflightEvidence(
                symbol="abc",
                strategy_id="MOM",
            )


class TestRiskPreflightCheckResult:
    """Tests for individual check result model."""

    def test_check_result_pass(self) -> None:
        result = RiskPreflightCheckResult(
            check_type=RiskPreflightCheckType.POSITION_SIZE,
            passed=True,
        )
        assert result.passed is True
        assert result.violation_code is None
        assert result.warning is None

    def test_check_result_fail_with_violation(self) -> None:
        result = RiskPreflightCheckResult(
            check_type=RiskPreflightCheckType.CASH_RATIO,
            passed=False,
            violation_code="CASH_RATIO_TOO_LOW",
        )
        assert result.passed is False
        assert result.violation_code == "CASH_RATIO_TOO_LOW"

    def test_check_result_strips_violation_code(self) -> None:
        result = RiskPreflightCheckResult(
            check_type=RiskPreflightCheckType.LIQUIDITY,
            passed=False,
            violation_code="  ORDER_VALUE_LIQUIDITY_EXCEEDED  ",
        )
        assert result.violation_code == "ORDER_VALUE_LIQUIDITY_EXCEEDED"

    def test_check_result_empty_violation_code_becomes_none(self) -> None:
        result = RiskPreflightCheckResult(
            check_type=RiskPreflightCheckType.LEVERAGE,
            passed=True,
            violation_code="  ",
        )
        assert result.violation_code is None

    def test_check_result_extra_field_rejected(self) -> None:
        with pytest.raises(Exception):
            RiskPreflightCheckResult(
                check_type=RiskPreflightCheckType.POSITION_SIZE,
                passed=True,
                quantity=100,
            )


class TestRiskPreflightEvidenceNoExecutableFields:
    """CRITICAL: No computed order quantity or price in evidence."""

    def test_evidence_has_no_quantity(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=[],
            is_allowed=True,
        )
        evidence_dict = evidence.model_dump()
        assert "quantity" not in evidence_dict
        assert "qty" not in evidence_dict

    def test_evidence_has_no_price(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=[],
            is_allowed=True,
        )
        evidence_dict = evidence.model_dump()
        assert "price" not in evidence_dict

    def test_evidence_has_no_order_value(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=[],
            is_allowed=True,
        )
        evidence_dict = evidence.model_dump()
        assert "order_value" not in evidence_dict
        assert "notional_value" not in evidence_dict

    def test_evidence_has_no_client_order_id(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=[],
            is_allowed=True,
        )
        evidence_dict = evidence.model_dump()
        assert "client_order_id" not in evidence_dict
        assert "broker_order_id" not in evidence_dict

    def test_evidence_has_only_boolean_validation_fields(self) -> None:
        evidence = build_risk_preflight_evidence_from_guard_result(
            symbol="005930",
            strategy_id="MOM",
            violation_codes=[],
            warnings=[],
            is_allowed=True,
        )
        evidence_dict = evidence.model_dump()
        assert isinstance(evidence_dict["position_size_ok"], bool)
        assert isinstance(evidence_dict["sector_concentration_ok"], bool)
        assert isinstance(evidence_dict["leverage_ok"], bool)
        assert isinstance(evidence_dict["liquidity_ok"], bool)
        assert isinstance(evidence_dict["cash_ratio_ok"], bool)
        assert isinstance(evidence_dict["single_order_value_ok"], bool)
        assert isinstance(evidence_dict["all_checks_passed"], bool)
        assert isinstance(evidence_dict["any_warnings"], bool)
        assert isinstance(evidence_dict["oms_submit_attempted"], bool)
        assert isinstance(evidence_dict["approval_gate_called"], bool)
        assert isinstance(evidence_dict["network_calls"], int)
