"""Risk Guard preflight evidence models for P5I.

Provides evidence-only risk validation without network calls.
Validates candidate orders against position size, sector concentration,
leverage, liquidity, and cash ratio limits.

CRITICAL: This module never contains computed order quantity or price.
Only boolean validation fields are exposed.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RiskPreflightCheckType(StrEnum):
    POSITION_SIZE = "POSITION_SIZE"
    SECTOR_CONCENTRATION = "SECTOR_CONCENTRATION"
    LEVERAGE = "LEVERAGE"
    LIQUIDITY = "LIQUIDITY"
    CASH_RATIO = "CASH_RATIO"
    SINGLE_ORDER_VALUE = "SINGLE_ORDER_VALUE"


class RiskPreflightCheckResult(BaseModel):
    """Result of a single risk preflight check (redacted, no order fields)."""

    model_config = ConfigDict(extra="forbid")

    check_type: RiskPreflightCheckType
    passed: bool
    violation_code: str | None = None
    warning: str | None = None

    @field_validator("violation_code", "warning")
    @classmethod
    def normalize_optional_str(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value if value else None


class RiskPreflightEvidence(BaseModel):
    """Redacted risk preflight evidence with boolean validation fields only.

    CRITICAL: This model never contains computed order quantity or price.
    """

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    strategy_id: str = Field(min_length=1, max_length=100)

    position_size_ok: bool = False
    sector_concentration_ok: bool = False
    leverage_ok: bool = True
    liquidity_ok: bool = False
    cash_ratio_ok: bool = False
    single_order_value_ok: bool = False

    all_checks_passed: bool = False
    any_warnings: bool = False

    violation_codes: list[str] = Field(default_factory=list, max_length=30)
    warning_codes: list[str] = Field(default_factory=list, max_length=30)

    checks: list[RiskPreflightCheckResult] = Field(default_factory=list)

    network_calls: int = Field(default=0, ge=0)
    oms_submit_attempted: bool = False
    approval_gate_called: bool = False

    @field_validator("violation_codes", "warning_codes")
    @classmethod
    def normalize_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    def model_post_init(self, __context: Any) -> None:
        if self.oms_submit_attempted:
            raise ValueError("OMS submit attempts are forbidden in risk preflight")
        if self.approval_gate_called:
            raise ValueError("Approval gate must not be called in risk preflight")
        if self.network_calls != 0:
            raise ValueError("Network calls are forbidden in risk preflight")


def build_risk_preflight_evidence_from_guard_result(
    *,
    symbol: str,
    strategy_id: str,
    violation_codes: list[str],
    warnings: list[str],
    is_allowed: bool,
) -> RiskPreflightEvidence:
    """Build redacted risk preflight evidence from RiskGuard violation codes.

    This function maps RiskGuard violation codes to boolean validation fields
    without exposing any computed order quantity or price.
    """
    violation_set = set(violation_codes)
    warning_set = set(warnings)

    position_size_ok = "POSITION_WEIGHT_EXCEEDED" not in violation_set
    sector_concentration_ok = "SECTOR_WEIGHT_EXCEEDED" not in violation_set
    leverage_ok = True
    liquidity_ok = "ORDER_VALUE_LIQUIDITY_EXCEEDED" not in violation_set
    cash_ratio_ok = "CASH_RATIO_TOO_LOW" not in violation_set
    single_order_value_ok = "SINGLE_ORDER_VALUE_EXCEEDED" not in violation_set

    checks: list[RiskPreflightCheckResult] = [
        RiskPreflightCheckResult(
            check_type=RiskPreflightCheckType.POSITION_SIZE,
            passed=position_size_ok,
            violation_code="POSITION_WEIGHT_EXCEEDED" if not position_size_ok else None,
        ),
        RiskPreflightCheckResult(
            check_type=RiskPreflightCheckType.SECTOR_CONCENTRATION,
            passed=sector_concentration_ok,
            violation_code="SECTOR_WEIGHT_EXCEEDED" if not sector_concentration_ok else None,
        ),
        RiskPreflightCheckResult(
            check_type=RiskPreflightCheckType.LEVERAGE,
            passed=leverage_ok,
        ),
        RiskPreflightCheckResult(
            check_type=RiskPreflightCheckType.LIQUIDITY,
            passed=liquidity_ok,
            violation_code="ORDER_VALUE_LIQUIDITY_EXCEEDED" if not liquidity_ok else None,
        ),
        RiskPreflightCheckResult(
            check_type=RiskPreflightCheckType.CASH_RATIO,
            passed=cash_ratio_ok,
            violation_code="CASH_RATIO_TOO_LOW" if not cash_ratio_ok else None,
        ),
        RiskPreflightCheckResult(
            check_type=RiskPreflightCheckType.SINGLE_ORDER_VALUE,
            passed=single_order_value_ok,
            violation_code="SINGLE_ORDER_VALUE_EXCEEDED" if not single_order_value_ok else None,
        ),
    ]

    all_passed = is_allowed and not violation_set
    any_warnings = bool(warning_set)

    return RiskPreflightEvidence(
        symbol=symbol,
        strategy_id=strategy_id,
        position_size_ok=position_size_ok,
        sector_concentration_ok=sector_concentration_ok,
        leverage_ok=leverage_ok,
        liquidity_ok=liquidity_ok,
        cash_ratio_ok=cash_ratio_ok,
        single_order_value_ok=single_order_value_ok,
        all_checks_passed=all_passed,
        any_warnings=any_warnings,
        violation_codes=list(violation_set),
        warning_codes=list(warning_set),
        checks=checks,
        network_calls=0,
        oms_submit_attempted=False,
        approval_gate_called=False,
    )
