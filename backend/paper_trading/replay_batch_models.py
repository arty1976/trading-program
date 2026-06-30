"""P6F multi-day paper replay and promotion evidence models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import (
    assert_paper_ledger_safe,
    paper_fingerprint,
)


PAPER_REPLAY_BATCH_SCHEMA_VERSION = "p6f.v1"


class ReplayDayScenario(StrEnum):
    TRADE = "TRADE"
    NO_TRADE = "NO_TRADE"
    FAILURE = "FAILURE"


class ReplayDayStatus(StrEnum):
    PASS = "PASS"
    NO_TRADE = "NO_TRADE"
    FAIL = "FAIL"
    SKIPPED = "SKIPPED"


class PromotionStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"


class PaperReplayDaySpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    session_date: date
    scenario: ReplayDayScenario = ReplayDayScenario.TRADE
    reason_codes: list[str] = Field(default_factory=list)

    @field_validator("reason_codes")
    @classmethod
    def normalize_reason_codes(cls, value: list[str]) -> list[str]:
        return _reason_codes(value)


class PromotionPolicy(BaseModel):
    """Typed paper-only thresholds; PASS never enables a live execution mode."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    min_trade_sessions: int = Field(default=2, ge=1)
    min_total_return_rate: Decimal = Field(default=Decimal("-0.05"), ge=-1, le=1)
    max_drawdown_rate: Decimal = Field(default=Decimal("0.10"), ge=0, le=1)
    max_turnover_rate: Decimal = Field(default=Decimal("2.00"), ge=0)
    max_cost_rate: Decimal = Field(default=Decimal("0.02"), ge=0, le=1)
    max_slippage_rate: Decimal = Field(default=Decimal("0.01"), ge=0, le=1)
    max_risk_guard_blocks: int = Field(default=10, ge=0)
    max_no_trade_ratio: Decimal = Field(default=Decimal("0.50"), ge=0, le=1)
    require_reconciliation_pass: Literal[True] = True
    require_replay_match: Literal[True] = True
    network_calls_allowed: Literal[0] = 0
    oms_submit_allowed: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False


class PaperReplayBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    strategy_id: str = Field(min_length=1, max_length=100)
    starting_cash_krw: Decimal = Field(gt=0)
    days: list[PaperReplayDaySpec] = Field(min_length=2)
    policy: PromotionPolicy = Field(default_factory=PromotionPolicy)

    @field_validator("strategy_id")
    @classmethod
    def normalize_strategy_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("strategy_id is required")
        return normalized

    @model_validator(mode="after")
    def validate_days(self) -> "PaperReplayBatchRequest":
        dates = [item.session_date for item in self.days]
        if dates != sorted(dates):
            raise ValueError("Paper replay days must be ordered")
        if len(dates) != len(set(dates)):
            raise ValueError("Paper replay days must be unique")
        return self


class PaperReplayDayMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    opening_equity_krw: Decimal = Field(gt=0)
    closing_equity_krw: Decimal = Field(ge=0)
    net_pnl_krw: Decimal
    total_return_rate: Decimal
    drawdown_rate: Decimal = Field(ge=0, le=1)
    turnover_rate: Decimal = Field(ge=0)
    total_cost_krw: Decimal = Field(ge=0)
    slippage_cost_krw: Decimal = Field(ge=0)
    risk_guard_block_count: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_equity(self) -> "PaperReplayDayMetrics":
        if self.closing_equity_krw - self.opening_equity_krw != self.net_pnl_krw:
            raise ValueError("Replay day net PnL does not reconcile")
        return self


class PaperReplayDayResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    session_date: date
    scenario: ReplayDayScenario
    status: ReplayDayStatus
    strategy_id: str = Field(min_length=1, max_length=100)
    paper_session_id: str | None = Field(
        default=None,
        pattern=r"^PS-[0-9a-f]{24}$",
    )
    p6e_manifest_id: str | None = Field(
        default=None,
        pattern=r"^PDSM-[0-9a-f]{24}$",
    )
    p6e_manifest_fingerprint: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )
    report_id: str | None = Field(default=None, pattern=r"^PDR-[0-9a-f]{24}$")
    report_fingerprint: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )
    session_replay_id: str | None = Field(
        default=None,
        pattern=r"^PSP-[0-9a-f]{24}$",
    )
    session_replay_fingerprint: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )
    reconciliation_pass: bool = False
    replay_fingerprints_match: bool = False
    metrics: PaperReplayDayMetrics | None = None
    reason_codes: list[str] = Field(min_length=1)
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False
    contains_broker_identifiers: Literal[False] = False

    @field_validator("reason_codes")
    @classmethod
    def normalize_reason_codes(cls, value: list[str]) -> list[str]:
        normalized = _reason_codes(value)
        if not normalized:
            raise ValueError("Replay day result requires reason codes")
        return normalized

    @model_validator(mode="after")
    def validate_status_contract(self) -> "PaperReplayDayResult":
        evidence = (
            self.paper_session_id,
            self.p6e_manifest_id,
            self.p6e_manifest_fingerprint,
            self.report_id,
            self.report_fingerprint,
            self.session_replay_id,
            self.session_replay_fingerprint,
        )
        if self.status is ReplayDayStatus.PASS:
            if self.scenario is not ReplayDayScenario.TRADE:
                raise ValueError("PASS replay day must be a TRADE scenario")
            if any(item is None for item in evidence) or self.metrics is None:
                raise ValueError("PASS replay day requires complete session evidence")
            if not self.reconciliation_pass or not self.replay_fingerprints_match:
                raise ValueError("PASS replay day requires reconciliation and replay parity")
        else:
            if any(item is not None for item in evidence) or self.metrics is not None:
                raise ValueError("Non-PASS replay day cannot contain session evidence")
            if self.reconciliation_pass or self.replay_fingerprints_match:
                raise ValueError("Non-PASS replay day cannot claim PASS evidence")
        if self.status is ReplayDayStatus.NO_TRADE and self.scenario is not ReplayDayScenario.NO_TRADE:
            raise ValueError("NO_TRADE status requires NO_TRADE scenario")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


class PaperReplayBatchMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    scheduled_day_count: int = Field(ge=2)
    trade_session_count: int = Field(ge=0)
    no_trade_day_count: int = Field(ge=0)
    failure_day_count: int = Field(ge=0)
    skipped_day_count: int = Field(ge=0)
    total_opening_equity_krw: Decimal = Field(ge=0)
    total_closing_equity_krw: Decimal = Field(ge=0)
    total_net_pnl_krw: Decimal
    compounded_return_rate: Decimal
    max_drawdown_rate: Decimal = Field(ge=0, le=1)
    aggregate_turnover_rate: Decimal = Field(ge=0)
    total_cost_krw: Decimal = Field(ge=0)
    total_slippage_cost_krw: Decimal = Field(ge=0)
    cost_rate: Decimal = Field(ge=0)
    slippage_rate: Decimal = Field(ge=0)
    risk_guard_block_count: int = Field(ge=0)
    no_trade_ratio: Decimal = Field(ge=0, le=1)
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_counts(self) -> "PaperReplayBatchMetrics":
        classified = (
            self.trade_session_count
            + self.no_trade_day_count
            + self.failure_day_count
            + self.skipped_day_count
        )
        if classified != self.scheduled_day_count:
            raise ValueError("Replay batch day counts do not reconcile")
        if replay_batch_metrics_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Replay batch metrics fingerprint mismatch")
        return self


class PromotionDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    decision_id: str = Field(pattern=r"^PPG-[0-9a-f]{24}$")
    status: PromotionStatus
    evaluated_at: datetime
    reason_codes: list[str] = Field(min_length=1)
    metrics_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    promotion_target: Literal["PAPER_TRADING_ONLY"] = "PAPER_TRADING_ONLY"
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("evaluated_at")
    @classmethod
    def validate_evaluated_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Promotion decision time must be timezone-aware")
        return value

    @field_validator("reason_codes")
    @classmethod
    def normalize_reason_codes(cls, value: list[str]) -> list[str]:
        normalized = _reason_codes(value)
        if not normalized:
            raise ValueError("Promotion decision requires reason codes")
        return normalized

    @model_validator(mode="after")
    def validate_decision(self) -> "PromotionDecision":
        if self.status is PromotionStatus.PASS and "PROMOTION_GATE_PASS" not in self.reason_codes:
            raise ValueError("PASS promotion decision requires PROMOTION_GATE_PASS")
        if self.status is PromotionStatus.FAIL and "PROMOTION_GATE_PASS" in self.reason_codes:
            raise ValueError("FAIL promotion decision cannot contain PROMOTION_GATE_PASS")
        if promotion_decision_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Promotion decision fingerprint mismatch")
        if self.decision_id != "PPG-" + self.output_fingerprint[:24]:
            raise ValueError("Promotion decision ID mismatch")
        return self


class PaperReplayBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    batch_id: str = Field(pattern=r"^PRB-[0-9a-f]{24}$")
    schema_version: str = PAPER_REPLAY_BATCH_SCHEMA_VERSION
    strategy_id: str = Field(min_length=1, max_length=100)
    start_date: date
    end_date: date
    created_at: datetime
    status: PromotionStatus
    days: list[PaperReplayDayResult] = Field(min_length=2)
    metrics: PaperReplayBatchMetrics
    promotion: PromotionDecision
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False
    contains_broker_identifiers: Literal[False] = False
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Replay batch created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_batch(self) -> "PaperReplayBatch":
        dates = [item.session_date for item in self.days]
        if dates != sorted(dates) or len(dates) != len(set(dates)):
            raise ValueError("Replay batch days must be ordered and unique")
        if self.start_date != dates[0] or self.end_date != dates[-1]:
            raise ValueError("Replay batch date range mismatch")
        if self.status is not self.promotion.status:
            raise ValueError("Replay batch status must match promotion decision")
        if self.metrics.scheduled_day_count != len(self.days):
            raise ValueError("Replay batch metrics count mismatch")
        if paper_replay_batch_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Replay batch fingerprint mismatch")
        if self.batch_id != "PRB-" + self.output_fingerprint[:24]:
            raise ValueError("Replay batch ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


def replay_batch_metrics_fingerprint(
    metrics: PaperReplayBatchMetrics | dict[str, Any],
) -> str:
    payload = _payload(metrics)
    payload.pop("output_fingerprint", None)
    return paper_fingerprint(payload)


def promotion_policy_fingerprint(policy: PromotionPolicy) -> str:
    return paper_fingerprint(policy.model_dump(mode="json"))


def promotion_decision_fingerprint(
    decision: PromotionDecision | dict[str, Any],
) -> str:
    payload = _payload(decision)
    payload.pop("decision_id", None)
    payload.pop("output_fingerprint", None)
    payload.pop("evaluated_at", None)
    return paper_fingerprint(payload)


def paper_replay_batch_fingerprint(
    batch: PaperReplayBatch | dict[str, Any],
) -> str:
    payload = _payload(batch)
    payload.setdefault("schema_version", PAPER_REPLAY_BATCH_SCHEMA_VERSION)
    payload.pop("batch_id", None)
    payload.pop("output_fingerprint", None)
    payload.pop("created_at", None)
    return paper_fingerprint(payload)


def _reason_codes(value: list[str]) -> list[str]:
    return sorted({item.strip().upper() for item in value if item.strip()})


def _payload(value: BaseModel | dict[str, Any]) -> dict[str, Any]:
    source = value.model_dump(mode="json") if isinstance(value, BaseModel) else dict(value)
    return _jsonable(source)


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value
