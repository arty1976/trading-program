"""Policy values for AI decision validation."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from backend.config import Settings


DecisionType = Literal["BUY", "SELL", "HOLD", "REDUCE", "EXIT"]
DECISION_TYPES: tuple[DecisionType, ...] = ("BUY", "SELL", "HOLD", "REDUCE", "EXIT")


class AIDecisionValidationPolicy(BaseModel):
    confidence_thresholds: dict[DecisionType, float] = Field(
        default_factory=lambda: {
            "BUY": 0.75,
            "SELL": 0.70,
            "HOLD": 0.50,
            "REDUCE": 0.60,
            "EXIT": 0.55,
        }
    )
    max_order_value: float = Field(default=2_000_000.0, ge=0.0)

    @model_validator(mode="after")
    def require_all_decision_thresholds(self) -> "AIDecisionValidationPolicy":
        missing = set(DECISION_TYPES) - set(self.confidence_thresholds)
        extra = set(self.confidence_thresholds) - set(DECISION_TYPES)
        if missing or extra:
            raise ValueError(
                "confidence_thresholds must contain exactly BUY/SELL/HOLD/REDUCE/EXIT"
            )
        for decision, threshold in self.confidence_thresholds.items():
            if not 0.0 <= threshold <= 1.0:
                raise ValueError(f"{decision} confidence threshold must be between 0 and 1")
        return self

    @classmethod
    def from_settings(cls, settings: Settings) -> "AIDecisionValidationPolicy":
        return cls(
            confidence_thresholds={
                "BUY": settings.MIN_AI_CONFIDENCE_BUY,
                "SELL": settings.MIN_AI_CONFIDENCE_SELL,
                "HOLD": settings.MIN_AI_CONFIDENCE_HOLD,
                "REDUCE": settings.MIN_AI_CONFIDENCE_REDUCE,
                "EXIT": settings.MIN_AI_CONFIDENCE_EXIT,
            },
            max_order_value=settings.MAX_SINGLE_ORDER_VALUE_KRW,
        )

    def threshold_for(self, decision: DecisionType) -> float:
        return self.confidence_thresholds[decision]

    @staticmethod
    def setting_name_for(decision: DecisionType) -> str:
        return f"MIN_AI_CONFIDENCE_{decision}"
