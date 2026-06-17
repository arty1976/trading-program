"""Structured Risk Guard inputs and outputs."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


RiskStatus = Literal["PASS", "WARN", "FAIL"]


class RiskGuardError(Exception):
    """Raised when Risk Guard policy blocks an order in fail-closed flows."""


class RiskGuardInput(BaseModel):
    symbol: str
    trading_mode: str
    candidate_order: Any
    qwen_decision: Any | None = None
    portfolio_snapshot: dict[str, Any] = Field(default_factory=dict)
    account_snapshot: dict[str, Any] = Field(default_factory=dict)
    market_snapshot: dict[str, Any] = Field(default_factory=dict)
    run_id: str
    strategy_id: str


class RiskGuardResult(BaseModel):
    status: RiskStatus
    is_allowed: bool
    reason: str | None = None
    violation_codes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    adjusted_order: Any | None = None
    original_order: Any | None = None
    risk_score: float = 0.0
    audit_event: Any | None = None

    @classmethod
    def pass_result(
        cls,
        *,
        original_order: Any,
        adjusted_order: Any | None,
        audit_event: Any,
    ) -> "RiskGuardResult":
        return cls(
            status="PASS",
            is_allowed=True,
            reason="Risk Guard passed",
            original_order=original_order,
            adjusted_order=adjusted_order,
            risk_score=0.0,
            audit_event=audit_event,
        )

    @classmethod
    def warn_result(
        cls,
        *,
        warnings: list[str],
        original_order: Any,
        adjusted_order: Any | None,
        risk_score: float,
        audit_event: Any,
    ) -> "RiskGuardResult":
        return cls(
            status="WARN",
            is_allowed=True,
            reason="Risk Guard warnings require mode-specific handling",
            warnings=warnings,
            original_order=original_order,
            adjusted_order=adjusted_order,
            risk_score=risk_score,
            audit_event=audit_event,
        )

    @classmethod
    def fail_result(
        cls,
        *,
        reason: str,
        violation_codes: list[str],
        warnings: list[str],
        original_order: Any,
        adjusted_order: Any | None,
        risk_score: float,
        audit_event: Any,
    ) -> "RiskGuardResult":
        return cls(
            status="FAIL",
            is_allowed=False,
            reason=reason,
            violation_codes=violation_codes,
            warnings=warnings,
            original_order=original_order,
            adjusted_order=adjusted_order,
            risk_score=risk_score,
            audit_event=audit_event,
        )
