"""Async append-only repository for durable P6C paper-trading sessions."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.paper import (
    PaperCashLedgerEntry,
    PaperOrderRecord,
    PaperPositionLedgerEntry,
    PaperReconciliationRun,
    PaperSession,
    SimulatedFillRecord,
)
from backend.paper_trading.ledger_models import (
    PaperLedgerSnapshot,
    PaperPnLSnapshot,
    PaperPosition,
    SimulatedFill,
    assert_paper_ledger_safe,
    paper_fingerprint,
)
from backend.paper_trading.persistence_contracts import validate_persistence_inputs
from backend.paper_trading.persistence_models import (
    PAPER_PERSISTENCE_SCHEMA_VERSION,
    PaperPersistenceCounts,
    PaperSessionPersistenceReceipt,
    StoredPaperSession,
    persistence_receipt_fingerprint,
)
from backend.paper_trading.reconciliation_models import PaperReconciliationResult


SQLITE_NUMERIC_TOLERANCE = Decimal("0.00000001")


class PaperPersistenceRepositoryError(RuntimeError):
    """Raised when durable paper-session evidence is missing or inconsistent."""


class PaperLedgerPersistenceRepository:
    """Persists one immutable final snapshot per deterministic paper session."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def persist_session(
        self,
        *,
        ledger: PaperLedgerSnapshot,
        pnl: PaperPnLSnapshot,
        reconciliation: PaperReconciliationResult,
        now: datetime,
    ) -> PaperSessionPersistenceReceipt:
        if now.tzinfo is None or now.utcoffset() is None:
            raise PaperPersistenceRepositoryError(
                "PAPER_PERSISTENCE_TIME_NOT_TIMEZONE_AWARE"
            )
        paper_session_id = validate_persistence_inputs(
            ledger=ledger,
            pnl=pnl,
            reconciliation=reconciliation,
        )
        existing = await self._get_session_row(paper_session_id)
        if existing is not None:
            self._assert_existing_session_matches(
                existing=existing,
                ledger=ledger,
                pnl=pnl,
                reconciliation=reconciliation,
            )
            stored = await self.load_session(paper_session_id)
            return self._build_receipt(
                stored=stored,
                persisted_at=now,
                idempotent=True,
            )

        await self._assert_global_ids_available(
            ledger=ledger,
            reconciliation=reconciliation,
        )
        header = ledger.model_dump(mode="json")
        for key in ("opening_positions", "orders", "fills", "positions"):
            header.pop(key)
        assert_paper_ledger_safe(header)
        self.session.add(
            PaperSession(
                paper_session_id=paper_session_id,
                ledger_id=ledger.ledger_id,
                schema_version=PAPER_PERSISTENCE_SCHEMA_VERSION,
                status="PERSISTED",
                as_of_date=ledger.as_of_date,
                ledger_header=header,
                pnl_payload=pnl.model_dump(mode="json"),
                ledger_output_fingerprint=ledger.output_fingerprint,
                pnl_output_fingerprint=pnl.output_fingerprint,
                reconciliation_output_fingerprint=reconciliation.output_fingerprint,
                network_calls=0,
                oms_submit_attempted=False,
                session_created_at=ledger.created_at,
                persisted_at=now,
            )
        )
        await self.session.flush()

        for event_sequence, order in enumerate(ledger.orders, start=1):
            payload = order.model_dump(mode="json")
            self.session.add(
                PaperOrderRecord(
                    paper_session_id=paper_session_id,
                    paper_order_id=order.paper_order_id,
                    event_sequence=event_sequence,
                    symbol=order.symbol,
                    status=order.status.value,
                    requested_quantity=order.requested_quantity,
                    filled_quantity=order.filled_quantity,
                    remaining_quantity=order.remaining_quantity,
                    record_fingerprint=paper_fingerprint(payload),
                    order_payload=payload,
                    created_at=order.created_at,
                )
            )
        await self.session.flush()

        for event_sequence, fill in enumerate(ledger.fills, start=1):
            payload = fill.model_dump(mode="json")
            self.session.add(
                SimulatedFillRecord(
                    paper_session_id=paper_session_id,
                    simulated_fill_id=fill.simulated_fill_id,
                    paper_order_id=fill.paper_order_id,
                    event_sequence=event_sequence,
                    fill_sequence=fill.fill_sequence,
                    symbol=fill.symbol,
                    quantity=fill.quantity,
                    record_fingerprint=paper_fingerprint(payload),
                    fill_payload=payload,
                    filled_at=fill.filled_at,
                )
            )
        await self.session.flush()

        for entry in self._cash_entries(
            paper_session_id=paper_session_id,
            ledger=ledger,
        ):
            self.session.add(PaperCashLedgerEntry(**entry))
        for stage, positions in (
            ("OPENING", ledger.opening_positions),
            ("FINAL", ledger.positions),
        ):
            for position in positions:
                payload = position.model_dump(mode="json")
                self.session.add(
                    PaperPositionLedgerEntry(
                        paper_session_id=paper_session_id,
                        snapshot_stage=stage,
                        symbol=position.symbol,
                        quantity=position.quantity,
                        average_cost_krw=position.average_cost_krw,
                        mark_price_krw=position.mark_price_krw,
                        market_value_krw=position.market_value_krw,
                        record_fingerprint=paper_fingerprint(payload),
                        position_payload=payload,
                        recorded_at=position.updated_at,
                    )
                )
        self.session.add(
            PaperReconciliationRun(
                paper_session_id=paper_session_id,
                reconciliation_id=reconciliation.reconciliation_id,
                status=reconciliation.status.value,
                invariant_fingerprint=(
                    reconciliation.invariant_audit.output_fingerprint
                ),
                replay_fingerprint=reconciliation.replay_audit.output_fingerprint,
                output_fingerprint=reconciliation.output_fingerprint,
                result_payload=reconciliation.model_dump(mode="json"),
                network_calls=0,
                oms_submit_attempted=False,
                created_at=reconciliation.created_at,
                persisted_at=now,
            )
        )
        await self.session.flush()
        stored = await self.load_session(paper_session_id)
        return self._build_receipt(
            stored=stored,
            persisted_at=now,
            idempotent=False,
        )

    async def load_session(self, paper_session_id: str) -> StoredPaperSession:
        session_row = await self._get_session_row(paper_session_id)
        if session_row is None:
            raise PaperPersistenceRepositoryError("PAPER_SESSION_NOT_FOUND")
        order_rows = list(
            (
                await self.session.scalars(
                    select(PaperOrderRecord)
                    .where(PaperOrderRecord.paper_session_id == paper_session_id)
                    .order_by(PaperOrderRecord.event_sequence)
                )
            ).all()
        )
        fill_rows = list(
            (
                await self.session.scalars(
                    select(SimulatedFillRecord)
                    .where(SimulatedFillRecord.paper_session_id == paper_session_id)
                    .order_by(SimulatedFillRecord.event_sequence)
                )
            ).all()
        )
        cash_rows = list(
            (
                await self.session.scalars(
                    select(PaperCashLedgerEntry)
                    .where(PaperCashLedgerEntry.paper_session_id == paper_session_id)
                    .order_by(PaperCashLedgerEntry.event_sequence)
                )
            ).all()
        )
        position_rows = list(
            (
                await self.session.scalars(
                    select(PaperPositionLedgerEntry)
                    .where(
                        PaperPositionLedgerEntry.paper_session_id == paper_session_id
                    )
                    .order_by(
                        PaperPositionLedgerEntry.snapshot_stage,
                        PaperPositionLedgerEntry.symbol,
                    )
                )
            ).all()
        )
        reconciliation_rows = list(
            (
                await self.session.scalars(
                    select(PaperReconciliationRun)
                    .where(
                        PaperReconciliationRun.paper_session_id == paper_session_id
                    )
                    .order_by(PaperReconciliationRun.id)
                )
            ).all()
        )
        if len(reconciliation_rows) != 1:
            raise PaperPersistenceRepositoryError(
                "PAPER_SESSION_RECONCILIATION_COUNT_INVALID"
            )

        orders = [self._validate_order_row(row) for row in order_rows]
        fills = [self._validate_fill_row(row) for row in fill_rows]
        opening_positions = self._validate_position_rows(
            position_rows,
            stage="OPENING",
        )
        final_positions = self._validate_position_rows(
            position_rows,
            stage="FINAL",
        )
        ledger_payload = dict(session_row.ledger_header)
        ledger_payload.update(
            {
                "opening_positions": [
                    position.model_dump(mode="json") for position in opening_positions
                ],
                "orders": [order.model_dump(mode="json") for order in orders],
                "fills": [fill.model_dump(mode="json") for fill in fills],
                "positions": [
                    position.model_dump(mode="json") for position in final_positions
                ],
            }
        )
        try:
            ledger = PaperLedgerSnapshot.model_validate(ledger_payload)
            pnl = PaperPnLSnapshot.model_validate(session_row.pnl_payload)
            reconciliation = PaperReconciliationResult.model_validate(
                reconciliation_rows[0].result_payload
            )
        except Exception as exc:
            raise PaperPersistenceRepositoryError(
                "PAPER_SESSION_PAYLOAD_INVALID"
            ) from exc
        self._validate_session_columns(
            row=session_row,
            ledger=ledger,
            pnl=pnl,
            reconciliation=reconciliation,
        )
        self._validate_reconciliation_row(
            row=reconciliation_rows[0],
            reconciliation=reconciliation,
        )
        self._validate_cash_rows(
            paper_session_id=paper_session_id,
            ledger=ledger,
            rows=cash_rows,
        )
        expected_session_id = validate_persistence_inputs(
            ledger=ledger,
            pnl=pnl,
            reconciliation=reconciliation,
        )
        if expected_session_id != paper_session_id:
            raise PaperPersistenceRepositoryError("PAPER_SESSION_ID_MISMATCH")
        return StoredPaperSession(
            paper_session_id=paper_session_id,
            ledger=ledger,
            pnl=pnl,
            reconciliation=reconciliation,
            counts=PaperPersistenceCounts(
                orders=len(order_rows),
                fills=len(fill_rows),
                cash_entries=len(cash_rows),
                position_entries=len(position_rows),
                reconciliation_runs=len(reconciliation_rows),
            ),
        )

    async def _get_session_row(self, paper_session_id: str) -> PaperSession | None:
        return await self.session.scalar(
            select(PaperSession).where(
                PaperSession.paper_session_id == paper_session_id
            )
        )

    async def _assert_global_ids_available(
        self,
        *,
        ledger: PaperLedgerSnapshot,
        reconciliation: PaperReconciliationResult,
    ) -> None:
        existing_ledger = await self.session.scalar(
            select(PaperSession.id).where(PaperSession.ledger_id == ledger.ledger_id)
        )
        if existing_ledger is not None:
            raise PaperPersistenceRepositoryError("PAPER_LEDGER_ID_ALREADY_PERSISTED")
        order_ids = [order.paper_order_id for order in ledger.orders]
        fill_ids = [fill.simulated_fill_id for fill in ledger.fills]
        if order_ids:
            count = await self.session.scalar(
                select(func.count()).select_from(PaperOrderRecord).where(
                    PaperOrderRecord.paper_order_id.in_(order_ids)
                )
            )
            if count:
                raise PaperPersistenceRepositoryError("DUPLICATE_PAPER_ORDER_ID")
        if fill_ids:
            count = await self.session.scalar(
                select(func.count()).select_from(SimulatedFillRecord).where(
                    SimulatedFillRecord.simulated_fill_id.in_(fill_ids)
                )
            )
            if count:
                raise PaperPersistenceRepositoryError("DUPLICATE_SIMULATED_FILL_ID")
        existing_reconciliation = await self.session.scalar(
            select(PaperReconciliationRun.id).where(
                PaperReconciliationRun.reconciliation_id
                == reconciliation.reconciliation_id
            )
        )
        if existing_reconciliation is not None:
            raise PaperPersistenceRepositoryError(
                "DUPLICATE_PAPER_RECONCILIATION_ID"
            )

    @staticmethod
    def _assert_existing_session_matches(
        *,
        existing: PaperSession,
        ledger: PaperLedgerSnapshot,
        pnl: PaperPnLSnapshot,
        reconciliation: PaperReconciliationResult,
    ) -> None:
        if (
            existing.ledger_id != ledger.ledger_id
            or existing.ledger_output_fingerprint != ledger.output_fingerprint
            or existing.pnl_output_fingerprint != pnl.output_fingerprint
            or existing.reconciliation_output_fingerprint
            != reconciliation.output_fingerprint
        ):
            raise PaperPersistenceRepositoryError("PAPER_SESSION_IDEMPOTENCY_CONFLICT")

    @staticmethod
    def _cash_entries(
        *,
        paper_session_id: str,
        ledger: PaperLedgerSnapshot,
    ) -> list[dict[str, Any]]:
        balance = ledger.starting_cash_krw
        opening = {
            "paper_session_id": paper_session_id,
            "event_sequence": 0,
            "event_type": "OPENING",
            "simulated_fill_id": None,
            "delta_krw": ledger.starting_cash_krw,
            "balance_krw": balance,
            "recorded_at": ledger.created_at,
        }
        opening["record_fingerprint"] = _cash_fingerprint(opening)
        result = [opening]
        for event_sequence, fill in enumerate(ledger.fills, start=1):
            balance += fill.net_cash_impact_krw
            row = {
                "paper_session_id": paper_session_id,
                "event_sequence": event_sequence,
                "event_type": "FILL",
                "simulated_fill_id": fill.simulated_fill_id,
                "delta_krw": fill.net_cash_impact_krw,
                "balance_krw": balance,
                "recorded_at": fill.filled_at,
            }
            row["record_fingerprint"] = _cash_fingerprint(row)
            result.append(row)
        if balance != ledger.cash_balance_krw:
            raise PaperPersistenceRepositoryError("PAPER_CASH_BUILD_MISMATCH")
        return result

    @staticmethod
    def _validate_order_row(row: PaperOrderRecord):
        from backend.paper_trading.ledger_models import PaperOrder

        try:
            order = PaperOrder.model_validate(row.order_payload)
        except Exception as exc:
            raise PaperPersistenceRepositoryError("PAPER_ORDER_PAYLOAD_INVALID") from exc
        if (
            paper_fingerprint(row.order_payload) != row.record_fingerprint
            or row.paper_order_id != order.paper_order_id
            or row.symbol != order.symbol
            or row.status != order.status.value
            or row.requested_quantity != order.requested_quantity
            or row.filled_quantity != order.filled_quantity
            or row.remaining_quantity != order.remaining_quantity
        ):
            raise PaperPersistenceRepositoryError("PAPER_ORDER_ROW_MISMATCH")
        return order

    @staticmethod
    def _validate_fill_row(row: SimulatedFillRecord) -> SimulatedFill:
        try:
            fill = SimulatedFill.model_validate(row.fill_payload)
        except Exception as exc:
            raise PaperPersistenceRepositoryError("SIMULATED_FILL_PAYLOAD_INVALID") from exc
        if (
            paper_fingerprint(row.fill_payload) != row.record_fingerprint
            or row.simulated_fill_id != fill.simulated_fill_id
            or row.paper_order_id != fill.paper_order_id
            or row.fill_sequence != fill.fill_sequence
            or row.symbol != fill.symbol
            or row.quantity != fill.quantity
        ):
            raise PaperPersistenceRepositoryError("SIMULATED_FILL_ROW_MISMATCH")
        return fill

    @staticmethod
    def _validate_position_rows(
        rows: list[PaperPositionLedgerEntry],
        *,
        stage: str,
    ) -> list[PaperPosition]:
        result: list[PaperPosition] = []
        for row in rows:
            if row.snapshot_stage != stage:
                continue
            try:
                position = PaperPosition.model_validate(row.position_payload)
            except Exception as exc:
                raise PaperPersistenceRepositoryError(
                    "PAPER_POSITION_PAYLOAD_INVALID"
                ) from exc
            if (
                paper_fingerprint(row.position_payload) != row.record_fingerprint
                or row.symbol != position.symbol
                or row.quantity != position.quantity
                or not _stored_decimal_matches(
                    row.average_cost_krw, position.average_cost_krw
                )
                or not _stored_decimal_matches(
                    row.mark_price_krw, position.mark_price_krw
                )
                or not _stored_decimal_matches(
                    row.market_value_krw, position.market_value_krw
                )
            ):
                raise PaperPersistenceRepositoryError("PAPER_POSITION_ROW_MISMATCH")
            result.append(position)
        return result

    @staticmethod
    def _validate_session_columns(
        *,
        row: PaperSession,
        ledger: PaperLedgerSnapshot,
        pnl: PaperPnLSnapshot,
        reconciliation: PaperReconciliationResult,
    ) -> None:
        assert_paper_ledger_safe(row.ledger_header)
        assert_paper_ledger_safe(row.pnl_payload)
        if (
            row.status != "PERSISTED"
            or row.schema_version != PAPER_PERSISTENCE_SCHEMA_VERSION
            or row.network_calls != 0
            or row.oms_submit_attempted
            or row.ledger_id != ledger.ledger_id
            or row.as_of_date != ledger.as_of_date
            or row.ledger_output_fingerprint != ledger.output_fingerprint
            or row.pnl_output_fingerprint != pnl.output_fingerprint
            or row.reconciliation_output_fingerprint
            != reconciliation.output_fingerprint
        ):
            raise PaperPersistenceRepositoryError("PAPER_SESSION_ROW_MISMATCH")

    @staticmethod
    def _validate_reconciliation_row(
        *,
        row: PaperReconciliationRun,
        reconciliation: PaperReconciliationResult,
    ) -> None:
        assert_paper_ledger_safe(row.result_payload)
        if (
            row.reconciliation_id != reconciliation.reconciliation_id
            or row.status != reconciliation.status.value
            or row.invariant_fingerprint
            != reconciliation.invariant_audit.output_fingerprint
            or row.replay_fingerprint
            != reconciliation.replay_audit.output_fingerprint
            or row.output_fingerprint != reconciliation.output_fingerprint
            or row.network_calls != 0
            or row.oms_submit_attempted
        ):
            raise PaperPersistenceRepositoryError(
                "PAPER_RECONCILIATION_ROW_MISMATCH"
            )

    @staticmethod
    def _validate_cash_rows(
        *,
        paper_session_id: str,
        ledger: PaperLedgerSnapshot,
        rows: list[PaperCashLedgerEntry],
    ) -> None:
        expected = PaperLedgerPersistenceRepository._cash_entries(
            paper_session_id=paper_session_id,
            ledger=ledger,
        )
        if len(rows) != len(expected):
            raise PaperPersistenceRepositoryError("PAPER_CASH_ENTRY_COUNT_MISMATCH")
        for row, expected_row in zip(rows, expected, strict=True):
            delta_matches = _stored_decimal_matches(
                row.delta_krw, expected_row["delta_krw"]
            )
            balance_matches = _stored_decimal_matches(
                row.balance_krw, expected_row["balance_krw"]
            )
            actual = {
                "paper_session_id": row.paper_session_id,
                "event_sequence": row.event_sequence,
                "event_type": row.event_type,
                "simulated_fill_id": row.simulated_fill_id,
                "delta_krw": expected_row["delta_krw"],
                "balance_krw": expected_row["balance_krw"],
                "recorded_at": expected_row["recorded_at"],
            }
            if (
                row.event_sequence != expected_row["event_sequence"]
                or row.event_type != expected_row["event_type"]
                or row.simulated_fill_id != expected_row["simulated_fill_id"]
                or not delta_matches
                or not balance_matches
                or row.record_fingerprint != _cash_fingerprint(actual)
            ):
                raise PaperPersistenceRepositoryError("PAPER_CASH_ROW_MISMATCH")

    @staticmethod
    def _build_receipt(
        *,
        stored: StoredPaperSession,
        persisted_at: datetime,
        idempotent: bool,
    ) -> PaperSessionPersistenceReceipt:
        payload = {
            "paper_session_id": stored.paper_session_id,
            "ledger_id": stored.ledger.ledger_id,
            "persisted_at": persisted_at,
            "idempotent": idempotent,
            "counts": stored.counts.model_dump(mode="json"),
            "ledger_output_fingerprint": stored.ledger.output_fingerprint,
            "pnl_output_fingerprint": stored.pnl.output_fingerprint,
            "reconciliation_output_fingerprint": (
                stored.reconciliation.output_fingerprint
            ),
            "network_calls": 0,
            "oms_submit_attempted": False,
        }
        output_fingerprint = persistence_receipt_fingerprint(payload)
        return PaperSessionPersistenceReceipt(
            receipt_id="PSR-" + output_fingerprint[:24],
            output_fingerprint=output_fingerprint,
            **payload,
        )


def _cash_fingerprint(row: dict[str, Any]) -> str:
    return paper_fingerprint(
        {
            "paper_session_id": row["paper_session_id"],
            "event_sequence": row["event_sequence"],
            "event_type": row["event_type"],
            "simulated_fill_id": row["simulated_fill_id"],
            "delta_krw": _decimal_text(row["delta_krw"]),
            "balance_krw": _decimal_text(row["balance_krw"]),
        }
    )


def _decimal_text(value: Decimal | str) -> str:
    normalized = Decimal(value).normalize()
    return "0" if normalized == 0 else format(normalized, "f")


def _stored_decimal_matches(stored: Decimal | str, expected: Decimal | str) -> bool:
    """Allow only SQLite's least-significant Numeric(30, 8) conversion drift."""
    return abs(Decimal(stored) - Decimal(expected)) <= SQLITE_NUMERIC_TOLERANCE
