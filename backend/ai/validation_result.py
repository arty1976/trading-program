"""Structured AI Decision Validator outcomes."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


AIValidationStatus = Literal["PASS", "WARN", "FAIL"]


class AIDecisionValidationResult(BaseModel):
    status: AIValidationStatus
    is_allowed: bool
    reason: str | None = None
    violation_codes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    validated_decision: Any | None = None
    confidence_threshold: float | None = None
    audit_event: Any | None = None

    @model_validator(mode="after")
    def validate_result_contract(self) -> "AIDecisionValidationResult":
        if self.status == "FAIL" and self.is_allowed:
            raise ValueError("FAIL AI validation results cannot be allowed")
        if self.status in {"PASS", "WARN"} and not self.is_allowed:
            raise ValueError("PASS/WARN AI validation results must be allowed")
        if self.status in {"PASS", "WARN"} and self.validated_decision is None:
            raise ValueError("PASS/WARN AI validation results require a decision")
        if self.status == "WARN" and not self.warnings:
            raise ValueError("WARN AI validation results require warnings")
        if self.status == "FAIL" and not self.violation_codes:
            raise ValueError("FAIL AI validation results require violation codes")
        return self

    @classmethod
    def pass_result(
        cls,
        *,
        validated_decision: Any,
        confidence_threshold: float,
        audit_event: Any | None = None,
    ) -> "AIDecisionValidationResult":
        return cls(
            status="PASS",
            is_allowed=True,
            reason="AI decision validation passed",
            validated_decision=validated_decision,
            confidence_threshold=confidence_threshold,
            audit_event=audit_event,
        )

    @classmethod
    def warn_result(
        cls,
        *,
        reason: str,
        warnings: list[str],
        validated_decision: Any,
        confidence_threshold: float,
        audit_event: Any | None = None,
    ) -> "AIDecisionValidationResult":
        return cls(
            status="WARN",
            is_allowed=True,
            reason=reason,
            warnings=warnings,
            validated_decision=validated_decision,
            confidence_threshold=confidence_threshold,
            audit_event=audit_event,
        )

    @classmethod
    def fail_result(
        cls,
        *,
        reason: str,
        violation_codes: list[str],
        audit_event: Any | None = None,
    ) -> "AIDecisionValidationResult":
        return cls(
            status="FAIL",
            is_allowed=False,
            reason=reason,
            violation_codes=violation_codes,
            audit_event=audit_event,
        )
