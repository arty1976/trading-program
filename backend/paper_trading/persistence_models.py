"""P6C durable paper-session persistence and replay evidence schemas."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import (
    PaperLedgerSnapshot,
    PaperPnLSnapshot,
    assert_paper_ledger_safe,
    paper_fingerprint,
)
from backend.paper_trading.reconciliation_models import PaperReconciliationResult


PAPER_PERSISTENCE_SCHEMA_VERSION = "p6c.v1"


class PaperSessionReplayStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"


class PaperPersistenceCounts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    orders: int = Field(ge=0)
    fills: int = Field(ge=0)
    cash_entries: int = Field(ge=1)
    position_entries: int = Field(ge=0)
    reconciliation_runs: int = Field(ge=1)


class PaperSessionPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    receipt_id: str = Field(pattern=r"^PSR-[0-9a-f]{24}$")
    schema_version: str = PAPER_PERSISTENCE_SCHEMA_VERSION
    paper_session_id: str = Field(pattern=r"^PS-[0-9a-f]{24}$")
    ledger_id: str = Field(pattern=r"^PL-[0-9a-f]{24}$")
    persisted_at: datetime
    idempotent: bool
    counts: PaperPersistenceCounts
    ledger_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    pnl_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reconciliation_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False

    @field_validator("persisted_at")
    @classmethod
    def validate_persisted_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Paper persistence time must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_receipt(self) -> "PaperSessionPersistenceReceipt":
        if persistence_receipt_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Paper persistence receipt fingerprint mismatch")
        if self.receipt_id != "PSR-" + self.output_fingerprint[:24]:
            raise ValueError("Paper persistence receipt ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


class PaperSessionReplayResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    replay_id: str = Field(pattern=r"^PSP-[0-9a-f]{24}$")
    schema_version: str = PAPER_PERSISTENCE_SCHEMA_VERSION
    paper_session_id: str = Field(pattern=r"^PS-[0-9a-f]{24}$")
    replayed_at: datetime
    status: PaperSessionReplayStatus
    source_ledger_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    replay_ledger_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_pnl_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    replay_pnl_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_reconciliation_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    replay_reconciliation_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    counts: PaperPersistenceCounts
    reason_codes: list[str]
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False

    @field_validator("replayed_at")
    @classmethod
    def validate_replayed_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Paper session replay time must be timezone-aware")
        return value

    @field_validator("reason_codes")
    @classmethod
    def normalize_reason_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @model_validator(mode="after")
    def validate_replay(self) -> "PaperSessionReplayResult":
        fingerprints_match = (
            self.source_ledger_fingerprint == self.replay_ledger_fingerprint
            and self.source_pnl_fingerprint == self.replay_pnl_fingerprint
            and self.source_reconciliation_fingerprint
            == self.replay_reconciliation_fingerprint
        )
        if self.status is PaperSessionReplayStatus.PASS:
            if self.reason_codes or not fingerprints_match:
                raise ValueError("PASS paper session replay must have matching fingerprints")
        elif not self.reason_codes:
            raise ValueError("FAIL paper session replay requires reason codes")
        if session_replay_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Paper session replay fingerprint mismatch")
        if self.replay_id != "PSP-" + self.output_fingerprint[:24]:
            raise ValueError("Paper session replay ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


class StoredPaperSession(BaseModel):
    """Validated normalized data loaded from the six P6C persistence tables."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    paper_session_id: str = Field(pattern=r"^PS-[0-9a-f]{24}$")
    ledger: PaperLedgerSnapshot
    pnl: PaperPnLSnapshot
    reconciliation: PaperReconciliationResult
    counts: PaperPersistenceCounts


def calculate_paper_session_id(
    *,
    ledger: PaperLedgerSnapshot,
    pnl: PaperPnLSnapshot,
    reconciliation: PaperReconciliationResult,
) -> str:
    return "PS-" + paper_fingerprint(
        {
            "ledger_id": ledger.ledger_id,
            "ledger_output_fingerprint": ledger.output_fingerprint,
            "pnl_output_fingerprint": pnl.output_fingerprint,
            "reconciliation_output_fingerprint": reconciliation.output_fingerprint,
        }
    )[:24]


def persistence_receipt_fingerprint(
    receipt: PaperSessionPersistenceReceipt | dict[str, Any],
) -> str:
    payload = _payload(receipt)
    payload.pop("receipt_id", None)
    payload.pop("output_fingerprint", None)
    return paper_fingerprint(payload)


def session_replay_fingerprint(
    replay: PaperSessionReplayResult | dict[str, Any],
) -> str:
    payload = _payload(replay)
    payload.pop("replay_id", None)
    payload.pop("output_fingerprint", None)
    payload.pop("replayed_at", None)
    return paper_fingerprint(payload)


def _payload(value: BaseModel | dict[str, Any]) -> dict[str, Any]:
    source = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else dict(value)
    )
    payload = _jsonable(source)
    payload.setdefault("schema_version", PAPER_PERSISTENCE_SCHEMA_VERSION)
    return payload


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
