"""Fail-closed validation for the canonical AI decision contract."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Literal
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError, ValidationError as JsonSchemaValidationError
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from backend.config import Settings, get_settings
from backend.logging_utils import get_logger
from backend.ai.validation_policy import AIDecisionValidationPolicy, DecisionType
from backend.ai.validation_result import AIDecisionValidationResult

logger = get_logger(__name__)
KST = ZoneInfo("Asia/Seoul")

ALLOWED_DECISION_TYPES = {"BUY", "SELL", "HOLD", "REDUCE", "EXIT"}
REGISTRY_FIELDS = ("reason_codes", "risk_notes", "invalidate_if")
REGISTRY_VIOLATION_CODES = {
    "reason_codes": "UNREGISTERED_REASON_CODE",
    "risk_notes": "UNREGISTERED_RISK_NOTE",
    "invalidate_if": "UNREGISTERED_INVALIDATE_CONDITION",
}

NowProvider = Callable[[], datetime]
RawDecision = dict[str, Any] | str


class MalformedQwenJSONError(ValueError):
    """Raised when a Qwen string cannot be decoded as JSON."""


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

class AIDecisionValidator:
    """Validate decisions against both JSON Schema and the typed runtime model."""

    _instance: "AIDecisionValidator | None" = None

    @classmethod
    def initialize(
        cls,
        schema_path: str | None = None,
        *,
        settings: Settings | None = None,
        policy: AIDecisionValidationPolicy | None = None,
        now_provider: NowProvider | None = None,
    ) -> "AIDecisionValidator":
        if cls._instance is None:
            cls._instance = cls(
                schema_path=schema_path,
                settings=settings,
                policy=policy,
                now_provider=now_provider,
            )
        return cls._instance

    @classmethod
    def setup(
        cls,
        schema_path: str | None = None,
        *,
        settings: Settings | None = None,
        policy: AIDecisionValidationPolicy | None = None,
        now_provider: NowProvider | None = None,
    ) -> "AIDecisionValidator":
        return cls.initialize(
            schema_path=schema_path,
            settings=settings,
            policy=policy,
            now_provider=now_provider,
        )

    def __init__(
        self,
        schema_path: str | None = None,
        settings: Settings | None = None,
        policy: AIDecisionValidationPolicy | None = None,
        now_provider: NowProvider | None = None,
    ):
        self.settings = settings or get_settings()
        self.policy = policy or AIDecisionValidationPolicy.from_settings(self.settings)
        self.now_provider = now_provider or (lambda: datetime.now(KST))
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
            self._registries = self._load_registries()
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

    def _load_registries(self) -> dict[str, frozenset[str]]:
        registries: dict[str, frozenset[str]] = {}
        properties = self._schema.get("properties", {})
        for field in REGISTRY_FIELDS:
            values = properties.get(field, {}).get("items", {}).get("enum")
            if not isinstance(values, list) or not all(
                isinstance(value, str) for value in values
            ):
                raise RuntimeError(f"AI decision schema registry is missing: {field}")
            registries[field] = frozenset(values)
        return registries

    @staticmethod
    def _parse_raw_decision(raw_decision: RawDecision) -> dict[str, Any]:
        if isinstance(raw_decision, str):
            try:
                parsed = json.loads(raw_decision)
            except json.JSONDecodeError as exc:
                raise MalformedQwenJSONError(
                    f"Malformed Qwen JSON response: {exc.msg}"
                ) from exc
        elif isinstance(raw_decision, dict):
            parsed = raw_decision
        else:
            raise ValueError("raw_decision must be a dictionary or JSON object string")

        if not isinstance(parsed, dict):
            raise ValueError("Qwen JSON response must decode to an object")
        return parsed

    def _registry_violations(
        self,
        raw_decision: dict[str, Any],
    ) -> tuple[list[str], list[str]]:
        violation_codes: list[str] = []
        reasons: list[str] = []
        for field, registry in self._registries.items():
            values = raw_decision.get(field)
            if not isinstance(values, list):
                continue
            unknown = sorted(
                value
                for value in values
                if isinstance(value, str) and value not in registry
            )
            if unknown:
                violation_codes.append(REGISTRY_VIOLATION_CODES[field])
                reasons.append(f"{field} contains unregistered values: {unknown}")
        return violation_codes, reasons

    def _current_time(self) -> datetime:
        now = self.now_provider()
        if not isinstance(now, datetime):
            raise ValueError("now_provider must return a datetime")
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now_provider must return a timezone-aware datetime")
        return now.astimezone(KST)

    @staticmethod
    def _fail(reason: str, violation_code: str) -> AIDecisionValidationResult:
        logger.error(reason)
        return AIDecisionValidationResult.fail_result(
            reason=reason,
            violation_codes=[violation_code],
        )

    def evaluate(
        self,
        raw_decision: RawDecision,
        *,
        expected_symbol: str | None = None,
    ) -> AIDecisionValidationResult:
        try:
            decision_data = self._parse_raw_decision(raw_decision)
        except ValueError as exc:
            code = (
                "MALFORMED_JSON"
                if isinstance(exc, MalformedQwenJSONError)
                else "AI_DECISION_INPUT_INVALID"
            )
            return self._fail(str(exc), code)

        registry_codes, registry_reasons = self._registry_violations(decision_data)
        if registry_codes:
            reason = "; ".join(registry_reasons)
            logger.error(reason)
            return AIDecisionValidationResult.fail_result(
                reason=reason,
                violation_codes=registry_codes,
            )

        try:
            self._validator.validate(decision_data)
        except JsonSchemaValidationError as exc:
            return self._fail(
                f"JSON Schema validation failed: {exc.message}",
                "JSON_SCHEMA_INVALID",
            )

        try:
            payload = AIDecisionPayload.model_validate(decision_data)
        except ValidationError as exc:
            return self._fail(
                f"AI decision payload validation failed: {exc.errors()[0]['msg']}",
                "AI_DECISION_PAYLOAD_INVALID",
            )

        if expected_symbol is not None and payload.symbol != expected_symbol:
            return self._fail(
                "AI decision symbol does not match the pipeline symbol: "
                f"expected {expected_symbol}, got {payload.symbol}",
                "SYMBOL_MISMATCH",
            )

        try:
            now = self._current_time()
        except Exception as exc:
            return self._fail(str(exc), "NOW_PROVIDER_INVALID")
        if payload.valid_until <= now:
            return self._fail(
                f"Decision for {payload.symbol} expired at {payload.valid_until}",
                "DECISION_EXPIRED",
            )

        if payload.max_order_value > self.policy.max_order_value:
            return self._fail(
                "AI decision max_order_value exceeds MAX_SINGLE_ORDER_VALUE_KRW: "
                f"{payload.max_order_value} > {self.policy.max_order_value}",
                "AI_MAX_ORDER_VALUE_EXCEEDED",
            )

        decision = payload.decision
        threshold = self.policy.threshold_for(decision)
        if payload.confidence < threshold:
            setting_name = self.policy.setting_name_for(decision)
            reason = (
                f"AI decision confidence is below {setting_name}: "
                f"{payload.confidence} < {threshold}"
            )
            # BUY and SELL are capital-moving decisions: fail-closed
            if decision in ("BUY", "SELL"):
                return self._fail(
                    reason,
                    f"AI_CONFIDENCE_BELOW_{decision}_THRESHOLD",
                )
            # HOLD, REDUCE, EXIT: warn only, mode-specific handling applies
            return AIDecisionValidationResult.warn_result(
                reason=reason,
                warnings=[f"AI_CONFIDENCE_BELOW_{decision}_THRESHOLD"],
                validated_decision=payload,
                confidence_threshold=threshold,
            )

        logger.info(f"Successfully validated decision for {payload.symbol}")
        return AIDecisionValidationResult.pass_result(
            validated_decision=payload,
            confidence_threshold=threshold,
        )

    def validate(
        self,
        raw_decision: RawDecision,
        *,
        expected_symbol: str | None = None,
    ) -> AIDecisionPayload:
        result = self.evaluate(raw_decision, expected_symbol=expected_symbol)
        if result.status != "PASS" or not result.is_allowed:
            raise ValueError(result.reason or "AI decision validation failed")
        return result.validated_decision
