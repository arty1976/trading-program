"""P7G durable execution-plan and paper-run evidence models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_batch_execution_models import (
    ExecutionRollbackPolicy,
    KisVirtualBatchExecutionPlan,
)
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


KIS_VIRTUAL_BATCH_PAPER_RUN_SCHEMA_VERSION = "p7g.v1"


class BatchPaperFillMode(StrEnum):
    FULL = "FULL"
    PARTIAL = "PARTIAL"
    CANCEL = "CANCEL"
    EXPIRE = "EXPIRE"
    FAIL = "FAIL"


class BatchPaperRunStatus(StrEnum):
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    ROLLED_BACK = "ROLLED_BACK"
    FAILED = "FAILED"


class BatchPaperRunItemStatus(StrEnum):
    FILLED = "FILLED"
    PARTIAL = "PARTIAL"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    ROLLED_BACK = "ROLLED_BACK"


class BatchExecutionPlanPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_plan_id: str = Field(pattern=r"^VXP-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    item_count: int = Field(gt=0)
    stored: bool
    idempotent: bool


class BatchPaperRunItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    item_index: int = Field(ge=0)
    planned_order_ref: str = Field(pattern=r"^PO-[0-9a-f]{24}$")
    paper_order_id: str = Field(pattern=r"^PO-[0-9a-f]{24}$")
    simulated_fill_id: str | None = Field(default=None, pattern=r"^SF-[0-9a-f]{24}$")
    status: BatchPaperRunItemStatus
    cash_impact_krw: Decimal
    position_delta_quantity: int
    created_at: datetime
    item_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("created_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_item(self) -> "BatchPaperRunItem":
        if self.paper_order_id != self.planned_order_ref:
            raise ValueError("paper order ID must equal planned order ref")
        no_fill = self.status in {
            BatchPaperRunItemStatus.CANCELLED,
            BatchPaperRunItemStatus.EXPIRED,
            BatchPaperRunItemStatus.FAILED,
            BatchPaperRunItemStatus.SKIPPED,
        }
        if no_fill and self.simulated_fill_id is not None:
            raise ValueError("non-filled item cannot carry simulated_fill_id")
        if self.status in {
            BatchPaperRunItemStatus.FILLED,
            BatchPaperRunItemStatus.PARTIAL,
        } and self.simulated_fill_id is None:
            raise ValueError("filled item requires simulated_fill_id")
        if batch_paper_run_item_fingerprint(self) != self.item_fingerprint:
            raise ValueError("paper run item fingerprint mismatch")
        return self


class KisVirtualBatchPaperRun(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    paper_run_id: str = Field(pattern=r"^VPR-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_BATCH_PAPER_RUN_SCHEMA_VERSION
    execution_plan_id: str = Field(pattern=r"^VXP-[0-9a-f]{24}$")
    paper_session_id: str = Field(pattern=r"^PS-[0-9a-f]{24}$")
    status: BatchPaperRunStatus
    rollback_policy: ExecutionRollbackPolicy
    items: list[BatchPaperRunItem] = Field(min_length=1)
    executed_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    skipped_count: int = Field(ge=0)
    total_cash_impact_krw: Decimal
    total_position_delta: dict[str, int]
    ledger_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    replay_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason_codes: list[str] = Field(min_length=1)
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    created_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("created_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return value

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @model_validator(mode="after")
    def validate_run(self) -> "KisVirtualBatchPaperRun":
        if [item.item_index for item in self.items] != list(range(len(self.items))):
            raise ValueError("run items must preserve contiguous plan order")
        if self.ledger_fingerprint != self.replay_fingerprint:
            raise ValueError("paper run ledger/replay fingerprint mismatch")
        executed = sum(
            item.status
            in {
                BatchPaperRunItemStatus.FILLED,
                BatchPaperRunItemStatus.PARTIAL,
                BatchPaperRunItemStatus.ROLLED_BACK,
            }
            for item in self.items
        )
        failed = sum(item.status is BatchPaperRunItemStatus.FAILED for item in self.items)
        skipped = sum(item.status is BatchPaperRunItemStatus.SKIPPED for item in self.items)
        if (executed, failed, skipped) != (
            self.executed_count,
            self.failed_count,
            self.skipped_count,
        ):
            raise ValueError("paper run counts do not reconcile")
        cash = sum((item.cash_impact_krw for item in self.items), Decimal("0"))
        if cash != self.total_cash_impact_krw:
            raise ValueError("paper run cash aggregate mismatch")
        if kis_virtual_batch_paper_run_fingerprint(self) != self.output_fingerprint:
            raise ValueError("paper run fingerprint mismatch")
        if self.paper_run_id != "VPR-" + self.output_fingerprint[:24]:
            raise ValueError("paper run ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_virtual_order_safe(self.model_dump(mode="json"))


class BatchPaperReconciliation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["PASS"] = "PASS"
    execution_plan_id: str
    paper_run_id: str
    cash_expected_krw: Decimal
    cash_actual_krw: Decimal
    position_expected: dict[str, int]
    position_actual: dict[str, int]
    ledger_fingerprint: str
    replay_fingerprint: str


def batch_paper_run_item_fingerprint(value: BatchPaperRunItem | dict[str, Any]) -> str:
    payload = _payload(value)
    payload.pop("item_fingerprint", None)
    payload.pop("created_at", None)
    return paper_fingerprint(payload)


def batch_paper_run_ledger_fingerprint(
    execution_plan_id: str,
    paper_session_id: str,
    items: list[BatchPaperRunItem] | list[dict[str, Any]],
) -> str:
    return paper_fingerprint(
        {
            "schema_version": KIS_VIRTUAL_BATCH_PAPER_RUN_SCHEMA_VERSION,
            "execution_plan_id": execution_plan_id,
            "paper_session_id": paper_session_id,
            "items": [
                _payload(item) if isinstance(item, BaseModel) else _payload(dict(item))
                for item in items
            ],
        }
    )


def kis_virtual_batch_paper_run_fingerprint(
    value: KisVirtualBatchPaperRun | dict[str, Any],
) -> str:
    payload = _payload(value)
    payload.setdefault("schema_version", KIS_VIRTUAL_BATCH_PAPER_RUN_SCHEMA_VERSION)
    for key in ("paper_run_id", "output_fingerprint", "created_at"):
        payload.pop(key, None)
    return paper_fingerprint(payload)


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
