"""P8M factor-engine adoption hook validation models.

The hook validates that the P8L active adopted :class:`FactorScoringPolicy`
can be applied at the composite-aggregation stage without breaking the P5C
output contract. The legacy path here is a legacy-compatible proxy — a
FIXED_CLAMP per-factor normalisation followed by the P5C-style arithmetic
mean, with no percentile remap — not a numeric reproduction of the full
P5C engine (which consumes fundamentals, price history, and flow data).
``backend/data/factor_engine.py`` itself is never modified by this stage.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint


FACTOR_ENGINE_VALIDATION_SCHEMA_VERSION = "p8m.v1"

P8M_FACTOR_FIELDS = (
    "value",
    "quality",
    "momentum",
    "low_volatility",
    "liquidity",
    "flow",
)


class FactorEngineInputMode(StrEnum):
    FIXTURE = "FIXTURE"
    LOCAL_DB_SNAPSHOT = "LOCAL_DB_SNAPSHOT"


class FactorEngineValidationStatus(StrEnum):
    ADOPTION_VALIDATED = "ADOPTION_VALIDATED"
    SHADOW_VALIDATED = "SHADOW_VALIDATED"
    LEGACY_USED = "LEGACY_USED"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class FactorEngineHookConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    validation_id: str = Field(min_length=1, max_length=120)
    apply_active_adoption: bool
    expected_adoption_id: str | None = Field(
        default=None, pattern=r"^FSA-[0-9a-f]{24}$"
    )
    expected_policy_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    input_mode: FactorEngineInputMode = FactorEngineInputMode.FIXTURE
    as_of_date: date
    min_cross_section: int = Field(default=5, ge=2, le=1000)
    require_backward_compatible_schema: Literal[True] = True
    output_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_config(self) -> "FactorEngineHookConfig":
        fingerprint = factor_hook_config_fingerprint(self)
        if self.output_fingerprint is not None and self.output_fingerprint != fingerprint:
            raise ValueError("factor hook config fingerprint mismatch")
        return self


class FactorInputRow(BaseModel):
    """One symbol's raw factor observations for a single cross-section date."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of_date: date
    symbol: str = Field(pattern=r"^\d{6}$")
    sector: str | None = Field(default=None, max_length=80)
    value: Decimal | None = None
    quality: Decimal | None = None
    momentum: Decimal | None = None
    low_volatility: Decimal | None = None
    liquidity: Decimal | None = None
    flow: Decimal | None = None

    def factor_values(self) -> dict[str, Decimal | None]:
        return {name: getattr(self, name) for name in P8M_FACTOR_FIELDS}


class FactorEngineValidationEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    validation_id: str = Field(min_length=1, max_length=120)
    schema_version: str = FACTOR_ENGINE_VALIDATION_SCHEMA_VERSION
    status: FactorEngineValidationStatus
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    input_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    legacy_output_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    adopted_output_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    row_count: int = Field(ge=0)
    min_score: Decimal | None = None
    max_score: Decimal | None = None
    null_score_count: int = Field(ge=0)
    schema_compatible: bool
    rank_correlation_legacy_vs_adopted: Decimal | None = None
    changed_symbol_count: int | None = Field(default=None, ge=0)
    reason_codes: list[str] = Field(min_length=1)
    next_step_recommendation: str = "P8N_PRODUCTION_ROLLOUT_REVIEW_ONLY"
    network_calls: Literal[0] = 0
    virtual_execution_allowed: Literal[False] = False
    order_submission_allowed: Literal[False] = False
    hashkey_allowed: Literal[False] = False
    signing_allowed: Literal[False] = False
    cash_order_allowed: Literal[False] = False
    oms_submit_allowed: Literal[False] = False
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("reason_codes")
    @classmethod
    def normalize_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "FactorEngineValidationEvidence":
        if self.status is FactorEngineValidationStatus.ADOPTION_VALIDATED:
            if self.adoption_id is None or self.adopted_output_fingerprint is None:
                raise ValueError("ADOPTION_VALIDATED requires adoption outputs")
        fingerprint = factor_validation_evidence_fingerprint(self)
        if fingerprint != self.output_fingerprint:
            raise ValueError("factor validation evidence fingerprint mismatch")
        return self


def factor_hook_config_fingerprint(
    config: FactorEngineHookConfig | dict[str, Any],
) -> str:
    payload = (
        config.model_dump(mode="json")
        if isinstance(config, BaseModel)
        else dict(config)
    )
    payload.pop("output_fingerprint", None)
    return paper_fingerprint(payload)


def factor_input_rows_fingerprint(rows: list[FactorInputRow]) -> str:
    payload = [
        row.model_dump(mode="json")
        for row in sorted(rows, key=lambda item: (item.as_of_date, item.symbol))
    ]
    return paper_fingerprint(payload)


def factor_scores_fingerprint(scores: dict[str, Decimal]) -> str:
    payload = {
        symbol: format(score.normalize(), "f")
        for symbol, score in sorted(scores.items())
    }
    return paper_fingerprint(payload)


def factor_validation_evidence_fingerprint(
    evidence: FactorEngineValidationEvidence | dict[str, Any],
) -> str:
    payload = (
        evidence.model_dump(mode="python")
        if isinstance(evidence, BaseModel)
        else dict(evidence)
    )
    payload.setdefault("schema_version", FACTOR_ENGINE_VALIDATION_SCHEMA_VERSION)
    for key in ("generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _jsonable(value.model_dump(mode="python"))
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, StrEnum):
        return value.value
    return value
