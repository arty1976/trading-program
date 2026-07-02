"""P8G versioned exit-policy and no-submit position evaluation models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint


KIS_VIRTUAL_EXIT_POLICY_SCHEMA_VERSION = "p8g.v1"

EXIT_POLICY_REQUIRED_FIELDS = (
    "policy_version",
    "effective_from",
    "stop_loss_pct",
    "take_profit_pct",
    "trailing_stop_pct",
    "max_holding_days",
    "score_decay_exit_threshold",
    "stale_quote_max_seconds",
    "regime_exit_on_crisis",
    "kill_switch_exit_required",
)

EXIT_POSITION_REQUIRED_FIELDS = (
    "symbol",
    "quantity",
    "avg_price_krw",
    "current_price_krw",
    "peak_price_since_entry_krw",
    "entry_date",
    "holding_days",
    "entry_composite_score",
    "current_composite_score",
    "market_regime",
    "quote_timestamp",
)


class ExitPolicyBuildStatus(StrEnum):
    READY = "READY"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class ExitEvaluationStatus(StrEnum):
    EXIT_TRIGGERED = "EXIT_TRIGGERED"
    HOLD = "HOLD"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class PositionExitStatus(StrEnum):
    EXIT_TRIGGERED = "EXIT_TRIGGERED"
    HOLD = "HOLD"
    FAIL = "FAIL"


class ExitTrigger(StrEnum):
    EXIT_KILL_SWITCH = "EXIT_KILL_SWITCH"
    EXIT_REGIME_CRISIS = "EXIT_REGIME_CRISIS"
    EXIT_STOP_LOSS = "EXIT_STOP_LOSS"
    EXIT_TRAILING_STOP = "EXIT_TRAILING_STOP"
    EXIT_TAKE_PROFIT = "EXIT_TAKE_PROFIT"
    EXIT_MAX_HOLDING = "EXIT_MAX_HOLDING"
    EXIT_SCORE_DECAY = "EXIT_SCORE_DECAY"


EXIT_TRIGGER_PRIORITY = (
    ExitTrigger.EXIT_KILL_SWITCH,
    ExitTrigger.EXIT_REGIME_CRISIS,
    ExitTrigger.EXIT_STOP_LOSS,
    ExitTrigger.EXIT_TRAILING_STOP,
    ExitTrigger.EXIT_TAKE_PROFIT,
    ExitTrigger.EXIT_MAX_HOLDING,
    ExitTrigger.EXIT_SCORE_DECAY,
)


class VersionedExitPolicyContract(BaseModel):
    """Typed draft retained even when completeness or range checks fail."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    policy_version: str | None = Field(default=None, max_length=120)
    effective_from: datetime | None = None
    effective_until: datetime | None = None
    stop_loss_pct: Decimal | None = None
    take_profit_pct: Decimal | None = None
    trailing_stop_pct: Decimal | None = None
    max_holding_days: int | None = None
    score_decay_exit_threshold: Decimal | None = None
    stale_quote_max_seconds: int | None = None
    regime_exit_on_crisis: bool | None = None
    kill_switch_exit_required: bool | None = None

    @field_validator("policy_version")
    @classmethod
    def normalize_version(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


KisVirtualExitPolicyDraft = VersionedExitPolicyContract


class ExitPolicyBuildResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    exit_policy_id: str = Field(pattern=r"^XPL-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_EXIT_POLICY_SCHEMA_VERSION
    status: ExitPolicyBuildStatus
    parent_policy_id: str = Field(pattern=r"^VRP-[0-9a-f]{24}$")
    parent_policy_version: str = Field(min_length=1, max_length=120)
    parent_policy_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    parent_source_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy: VersionedExitPolicyContract
    policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    missing_fields: list[str] = Field(default_factory=list)
    invalid_fields: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(min_length=1)
    built_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("missing_fields", "invalid_fields", "reason_codes")
    @classmethod
    def normalize_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @field_validator("built_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("built_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_result(self) -> "ExitPolicyBuildResult":
        if versioned_exit_policy_fingerprint(self.policy) != self.policy_fingerprint:
            raise ValueError("exit-policy fingerprint mismatch")
        if self.status is ExitPolicyBuildStatus.READY and (
            self.missing_fields or self.invalid_fields
        ):
            raise ValueError("READY exit policy cannot have field errors")
        if self.status is ExitPolicyBuildStatus.NOT_READY and self.invalid_fields:
            raise ValueError("invalid exit-policy fields require FAIL")
        fingerprint = exit_policy_build_fingerprint(self)
        if fingerprint != self.output_fingerprint:
            raise ValueError("exit-policy build fingerprint mismatch")
        if self.exit_policy_id != "XPL-" + fingerprint[:24]:
            raise ValueError("exit-policy ID mismatch")
        return self


class ExitPositionSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str | None = Field(default=None, pattern=r"^\d{6}$")
    quantity: int | None = None
    avg_price_krw: Decimal | None = None
    current_price_krw: Decimal | None = None
    peak_price_since_entry_krw: Decimal | None = None
    entry_date: date | None = None
    holding_days: int | None = None
    entry_composite_score: Decimal | None = None
    current_composite_score: Decimal | None = None
    market_regime: str | None = Field(default=None, max_length=40)
    quote_timestamp: datetime | None = None

    @field_validator("market_regime")
    @classmethod
    def normalize_regime(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        return normalized or None

    @field_validator("quote_timestamp")
    @classmethod
    def require_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("quote_timestamp must be timezone-aware")
        return value


class ExitEvaluationContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    now: datetime | None = None
    kill_switch_active: bool | None = None
    expected_policy_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    expected_parent_policy_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )

    @field_validator("now")
    @classmethod
    def require_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("context now must be timezone-aware")
        return value


class PositionExitEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str | None = None
    status: PositionExitStatus
    position_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    loss_return_pct: Decimal | None = None
    peak_drawdown_pct: Decimal | None = None
    score_exit_level: Decimal | None = None
    triggers: list[ExitTrigger] = Field(default_factory=list)
    primary_trigger: ExitTrigger | None = None
    missing_fields: list[str] = Field(default_factory=list)
    invalid_fields: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(min_length=1)

    @field_validator("missing_fields", "invalid_fields", "reason_codes")
    @classmethod
    def normalize_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @field_validator("triggers")
    @classmethod
    def order_triggers(cls, value: list[ExitTrigger]) -> list[ExitTrigger]:
        present = set(value)
        return [item for item in EXIT_TRIGGER_PRIORITY if item in present]

    @model_validator(mode="after")
    def validate_position_result(self) -> "PositionExitEvaluation":
        expected_primary = self.triggers[0] if self.triggers else None
        if self.primary_trigger is not expected_primary:
            raise ValueError("primary trigger must follow exit priority")
        if self.status is PositionExitStatus.EXIT_TRIGGERED and not self.triggers:
            raise ValueError("EXIT_TRIGGERED requires a trigger")
        if self.status is PositionExitStatus.HOLD and self.triggers:
            raise ValueError("HOLD cannot contain exit triggers")
        if self.status is PositionExitStatus.FAIL and not (
            self.missing_fields or self.invalid_fields
        ):
            raise ValueError("failed position evaluation requires field errors")
        return self


class ExitSellIntentCandidate(BaseModel):
    """A no-submit SELL direction hint; never an executable order."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str = Field(pattern=r"^\d{6}$")
    quantity_hint: int = Field(gt=0)
    side_hint: Literal["SELL"] = "SELL"
    primary_trigger: ExitTrigger
    position_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    submitted: Literal[False] = False


class NoSubmitExitStatus(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evaluation_only: Literal[True] = True
    grants_order_permission: Literal[False] = False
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


class KisVirtualExitEvaluationEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    exit_evaluation_id: str = Field(pattern=r"^XEV-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_EXIT_POLICY_SCHEMA_VERSION
    status: ExitEvaluationStatus
    parent_policy_id: str = Field(pattern=r"^VRP-[0-9a-f]{24}$")
    parent_policy_version: str = Field(min_length=1, max_length=120)
    parent_policy_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    parent_source_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    exit_policy: ExitPolicyBuildResult
    position_snapshots: list[ExitPositionSnapshot]
    position_fingerprints: list[str]
    context_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    evaluations: list[PositionExitEvaluation]
    sell_intent_candidates: list[ExitSellIntentCandidate] = Field(default_factory=list)
    reason_codes: list[str] = Field(min_length=1)
    no_submit_status: NoSubmitExitStatus
    next_step_recommendation: str = "P8H_DETERMINISTIC_EXIT_BACKTEST_ONLY"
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
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "KisVirtualExitEvaluationEvidence":
        expected_positions = [
            exit_position_snapshot_fingerprint(item) for item in self.position_snapshots
        ]
        if self.position_fingerprints != expected_positions:
            raise ValueError("position fingerprints must match snapshots")
        if len(self.evaluations) not in (0, len(self.position_snapshots)):
            raise ValueError("position evaluations must align with snapshots")
        if self.status is ExitEvaluationStatus.EXIT_TRIGGERED and not self.sell_intent_candidates:
            raise ValueError("EXIT_TRIGGERED requires SELL intent candidates")
        if self.status is ExitEvaluationStatus.HOLD and self.sell_intent_candidates:
            raise ValueError("HOLD cannot contain SELL intent candidates")
        fingerprint = kis_virtual_exit_evaluation_fingerprint(self)
        if fingerprint != self.output_fingerprint:
            raise ValueError("exit-evaluation fingerprint mismatch")
        if self.exit_evaluation_id != "XEV-" + fingerprint[:24]:
            raise ValueError("exit-evaluation ID mismatch")
        return self


def versioned_exit_policy_fingerprint(
    policy: VersionedExitPolicyContract | dict[str, Any],
) -> str:
    payload = policy.model_dump(mode="python") if isinstance(policy, BaseModel) else dict(policy)
    return paper_fingerprint(_jsonable(payload))


def exit_policy_build_fingerprint(
    value: ExitPolicyBuildResult | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", KIS_VIRTUAL_EXIT_POLICY_SCHEMA_VERSION)
    for key in ("exit_policy_id", "built_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def exit_position_snapshot_fingerprint(
    value: ExitPositionSnapshot | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    return paper_fingerprint(_jsonable(payload))


def exit_evaluation_context_fingerprint(
    value: ExitEvaluationContext | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    return paper_fingerprint(_jsonable(payload))


def kis_virtual_exit_evaluation_fingerprint(
    value: KisVirtualExitEvaluationEvidence | dict[str, Any],
) -> str:
    payload = _jsonable(
        value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    )
    payload.setdefault("schema_version", KIS_VIRTUAL_EXIT_POLICY_SCHEMA_VERSION)
    for key in ("exit_evaluation_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    nested_policy = payload.get("exit_policy")
    if isinstance(nested_policy, dict):
        nested_policy = dict(nested_policy)
        nested_policy.pop("built_at", None)
        payload["exit_policy"] = nested_policy
    return paper_fingerprint(payload)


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
