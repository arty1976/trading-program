"""
AI Decision Validator
Parses and validates AI trading decisions against schema and business codes.
Rejects expired decisions and enforces strict type safety.
"""

import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator, ConfigDict

from backend.logging_utils import get_logger

logger = get_logger(__name__)

try:
    import jsonschema
    HAS_JSONSCHEMA = True
except ImportError:
    jsonschema = None  # type: ignore
    HAS_JSONSCHEMA = False

# Allowed decision types based on docs/ai_decision_codes_v1.md
ALLOWED_DECISION_TYPES = {"BUY", "SELL", "HOLD", "CANCEL", "NO_TRADE"}


class AIDecisionPayload(BaseModel):
    """Pydantic model representing a validated AI trading decision."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision_id: str = Field(..., min_length=1)
    symbol: str = Field(..., min_length=1, max_length=10)
    decision_type: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    reasoning: str = Field(..., min_length=1)
    generated_at: datetime
    expires_at: datetime
    metadata: dict[str, Any] | None = None

    @field_validator('generated_at', 'expires_at', mode='before')
    @classmethod
    def ensure_timezone(cls, v: Any) -> datetime:
        if isinstance(v, str):
            dt = datetime.fromisoformat(v)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=ZoneInfo("Asia/Seoul"))
            return dt
        if isinstance(v, datetime) and v.tzinfo is None:
            return v.replace(tzinfo=ZoneInfo("Asia/Seoul"))
        return v

    @field_validator('decision_type')
    @classmethod
    def validate_decision_type(cls, v: str) -> str:
        v_upper = v.upper()
        if v_upper not in ALLOWED_DECISION_TYPES:
            raise ValueError(f"Invalid decision_type: {v}. Allowed: {ALLOWED_DECISION_TYPES}")
        return v_upper

    @model_validator(mode='after')
    def check_expiry_and_consistency(self) -> 'AIDecisionPayload':
        now = datetime.now(ZoneInfo("Asia/Seoul"))
        if self.expires_at <= now:
            raise ValueError(f"Decision {self.decision_id} has expired at {self.expires_at}. Current time: {now}")
        if self.expires_at <= self.generated_at:
            raise ValueError("expires_at must be strictly after generated_at")
        return self


class AIDecisionValidator:
    """
    Validates AI trading decisions against the JSON schema and business rules.
    Rejects expired decisions and ensures strict type/safety compliance.
    """
    
    _instance: 'AIDecisionValidator | None' = None

    @classmethod
    def initialize(cls, schema_path: str | None = None) -> 'AIDecisionValidator':
        """Initializes the singleton validator instance."""
        if cls._instance is None:
            cls._instance = cls(schema_path=schema_path)
        return cls._instance

    @classmethod
    def setup(cls, schema_path: str | None = None) -> 'AIDecisionValidator':
        """Alias for initialize to support varying guard init patterns."""
        return cls.initialize(schema_path=schema_path)

    def __init__(self, schema_path: str | None = None):
        self.schema_path = schema_path or "docs/schemas/ai_decision.schema.json"
        self._schema: dict[str, Any] | None = None
        self._load_schema()

    def _load_schema(self) -> None:
        """Attempts to load the JSON schema for reference."""
        if os.path.exists(self.schema_path):
            try:
                with open(self.schema_path, "r", encoding="utf-8") as f:
                    self._schema = json.load(f)
                logger.info(f"Loaded AI decision schema from {self.schema_path}")
            except Exception as e:
                logger.warning(f"Failed to load schema from {self.schema_path}: {e}")
        else:
            logger.debug(f"Schema file {self.schema_path} not found. Relying on Pydantic models.")

    def validate(self, raw_decision: dict[str, Any]) -> AIDecisionPayload:
        """
        Validates the raw AI decision dictionary.
        Returns the validated AIDecisionPayload.
        Raises ValidationError or ValueError on failure.
        """
        if not isinstance(raw_decision, dict):
            raise ValueError("raw_decision must be a dictionary")
            
        # Optional JSON Schema validation if library and schema are available
        if HAS_JSONSCHEMA and self._schema:
            try:
                jsonschema.validate(instance=raw_decision, schema=self._schema)
            except jsonschema.exceptions.ValidationError as e:
                msg = getattr(e, "message", str(e))
                logger.error(f"JSON Schema validation failed: {msg}")
                raise ValueError(f"JSON Schema validation failed: {msg}") from e
            except Exception as e:
                logger.error(f"Unexpected error during JSON Schema validation: {e}")
                raise

        try:
            payload = AIDecisionPayload(**raw_decision)
            logger.info(f"Successfully validated decision {payload.decision_id} for {payload.symbol}")
            return payload
        except ValidationError as e:
            logger.error(f"AI Decision validation failed: {e.errors()}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error during AI Decision validation: {e}")
            raise
