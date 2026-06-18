"""Fail-closed validation for the canonical AI decision contract."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError, ValidationError as JsonSchemaValidationError
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.logging_utils import get_logger
from backend.config import Settings, get_settings

logger = get_logger(__name__)
KST = ZoneInfo("Asia/Seoul")

ALLOWED_DECISION_TYPES = {"BUY", "SELL", "HOLD", "REDUCE", "EXIT"}


class AIDecisionPayload(BaseModel):
    """Validated representation of docs/schemas/ai_decision.schema.json."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    symbol: str = Field(pattern=r"^[0-9]{6}$")
    name: str | None = Field(default=None, max_length=60)
    decision: Literal["BUY", "SELL", "HOLD", "REDUCE", "EXIT"]
    confidence: float = Field(ge=0.0, le=1.0)
    target_weight: float = Field(ge=0.0, le=0.15)
    max_order_value: int = Field(ge=0)
    valid_until: datetime
    reason_codes: list[str] = Field(min_length=1, max_length=10)
    risk_notes: list[str] = Field(default_factory=list, max_length=10)
    invalidate_if: list[str] = Field(default_factory=list, max_length=10)
    reason_text: str | None = Field(default=None, max_length=1000)

    @field_validator("valid_until", mode="before")
    @classmethod
    def require_kst_offset(cls, value: Any) -> datetime:
        if not isinstance(value, str) or not value.endswith("+09:00"):
            raise ValueError("valid_until must be an ISO 8601 string ending in +09:00")
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() != KST.utcoffset(parsed):
            raise ValueError("valid_until must use the Asia/Seoul UTC+09:00 offset")
        return parsed

    @field_validator("reason_codes", "risk_notes", "invalidate_if")
    @classmethod
    def require_unique_codes(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("decision code lists must contain unique values")
        return value

    @model_validator(mode="after")
    def reject_expired_decision(self) -> "AIDecisionPayload":
        if self.valid_until <= datetime.now(KST):
            raise ValueError(f"Decision for {self.symbol} expired at {self.valid_until}")
        return self


class AIDecisionValidator:
    """Validate decisions against both JSON Schema and the typed runtime model."""

    _instance: "AIDecisionValidator | None" = None

    @classmethod
    def initialize(cls, schema_path: str | None = None) -> "AIDecisionValidator":
        if cls._instance is None:
            cls._instance = cls(schema_path=schema_path)
        return cls._instance

    @classmethod
    def setup(cls, schema_path: str | None = None) -> "AIDecisionValidator":
        return cls.initialize(schema_path=schema_path)

    def __init__(
        self,
        schema_path: str | None = None,
        settings: Settings | None = None,
    ):
        self.settings = settings or get_settings()
        project_root = Path(__file__).resolve().parents[2]
        self.schema_path = Path(schema_path) if schema_path else (
            project_root / "docs" / "schemas" / "ai_decision.schema.json"
        )
        self._schema = self._load_schema()
        try:
            Draft202012Validator.check_schema(self._schema)
            self._validator = Draft202012Validator(
                self._schema,
                format_checker=FormatChecker(),
            )
        except SchemaError as e:
            raise RuntimeError(f"Invalid AI decision JSON Schema: {e.message}") from e

    def _load_schema(self) -> dict[str, Any]:
        if not self.schema_path.is_file():
            raise FileNotFoundError(f"AI decision schema not found: {self.schema_path}")
        try:
            schema = json.loads(self.schema_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise RuntimeError(f"Unable to load AI decision schema: {self.schema_path}") from e
        logger.info(f"Loaded AI decision schema from {self.schema_path}")
        return schema

    def validate(
        self,
        raw_decision: dict[str, Any],
        *,
        expected_symbol: str | None = None,
    ) -> AIDecisionPayload:
        if not isinstance(raw_decision, dict):
            raise ValueError("raw_decision must be a dictionary")

        try:
            self._validator.validate(raw_decision)
        except JsonSchemaValidationError as e:
            logger.error(f"JSON Schema validation failed: {e.message}")
            raise ValueError(f"JSON Schema validation failed: {e.message}") from e

        payload = AIDecisionPayload.model_validate(raw_decision)
        if expected_symbol is not None and payload.symbol != expected_symbol:
            raise ValueError(
                "AI decision symbol does not match the pipeline symbol: "
                f"expected {expected_symbol}, got {payload.symbol}"
            )
        if payload.confidence < self.settings.MIN_AI_CONFIDENCE:
            raise ValueError(
                "AI decision confidence is below MIN_AI_CONFIDENCE: "
                f"{payload.confidence} < {self.settings.MIN_AI_CONFIDENCE}"
            )
        if payload.max_order_value > self.settings.MAX_SINGLE_ORDER_VALUE_KRW:
            raise ValueError(
                "AI decision max_order_value exceeds MAX_SINGLE_ORDER_VALUE_KRW: "
                f"{payload.max_order_value} > {self.settings.MAX_SINGLE_ORDER_VALUE_KRW}"
            )
        logger.info(f"Successfully validated decision for {payload.symbol}")
        return payload
