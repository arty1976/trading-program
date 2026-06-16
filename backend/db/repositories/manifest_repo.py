from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.market import CollectionManifest, MarketRawData, _now_kst
from backend.db.repositories._upsert import execute_upsert


class ManifestRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_manifest(
        self,
        *,
        source: str,
        target_date: date,
        snapshot_id: str,
        started_at: datetime,
        status: str,
        completed_at: datetime | None = None,
        row_count: int = 0,
        checksum: str | None = None,
        error_message: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> CollectionManifest:
        values = {
            "source": source,
            "target_date": target_date,
            "snapshot_id": snapshot_id,
            "started_at": started_at,
            "completed_at": completed_at,
            "status": status,
            "row_count": row_count,
            "checksum": checksum,
            "error_message": error_message,
            "details": details,
            "created_at": _now_kst(),
        }
        await execute_upsert(
            self.session,
            CollectionManifest,
            values,
            conflict_columns=("source", "target_date", "snapshot_id"),
            update_columns=(
                "completed_at",
                "status",
                "row_count",
                "checksum",
                "error_message",
                "details",
            ),
        )
        result = await self.session.execute(
            select(CollectionManifest).where(
                CollectionManifest.source == source,
                CollectionManifest.target_date == target_date,
                CollectionManifest.snapshot_id == snapshot_id,
            )
        )
        return result.scalar_one()

    async def complete_manifest(
        self,
        manifest_id: int,
        *,
        status: str,
        row_count: int,
        checksum: str | None = None,
        error_message: str | None = None,
        completed_at: datetime | None = None,
    ) -> None:
        await self.session.execute(
            update(CollectionManifest)
            .where(CollectionManifest.id == manifest_id)
            .values(
                status=status,
                row_count=row_count,
                checksum=checksum,
                error_message=error_message,
                completed_at=completed_at or _now_kst(),
            )
        )

    async def save_raw_payloads(
        self, rows: Sequence[Mapping[str, Any]]
    ) -> int:
        if not rows:
            return 0
        prepared = [dict(row, created_at=row.get("created_at", _now_kst())) for row in rows]
        return await execute_upsert(
            self.session,
            MarketRawData,
            prepared,
            conflict_columns=("symbol", "trade_date", "source"),
        )
