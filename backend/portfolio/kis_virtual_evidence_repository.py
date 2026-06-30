"""Async append-only repository for durable P6I KIS virtual read-only evidence."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_virtual import (
    KisVirtualOperatorReview as KisVirtualOperatorReviewRow,
    KisVirtualPortfolioStateEvidence as KisVirtualPortfolioStateEvidenceRow,
    KisVirtualReadonlySmokeRun as KisVirtualReadonlySmokeRunRow,
)
from backend.portfolio.models import PortfolioStateSnapshot, PortfolioStateStatus
from backend.portfolio.kis_virtual_state_models import KisVirtualReadonlySmokeResult
from backend.portfolio.kis_virtual_evidence_contracts import (
    assert_kis_virtual_readonly_evidence_safe,
)
from backend.portfolio.kis_virtual_evidence_models import (
    KisVirtualEvidenceReceipt,
    KisVirtualOperatorReview,
    KisVirtualPortfolioStateEvidence,
    KisVirtualReadinessOutcome,
    OperatorDecision,
    StoredKisVirtualEvidence,
    kis_virtual_operator_review_fingerprint,
    kis_virtual_state_evidence_fingerprint,
)


KST = ZoneInfo("Asia/Seoul")


def _as_kst(value: datetime) -> datetime:
    """Re-attach KST to a naive datetime read back from SQLite (KST-only system)."""
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class KisVirtualEvidenceRepositoryError(RuntimeError):
    """Raised when durable KIS virtual evidence is missing or inconsistent."""


class KisVirtualEvidenceRepository:
    """Persists one immutable smoke run plus an append-only operator audit."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_smoke_run(
        self,
        smoke_result: KisVirtualReadonlySmokeResult,
        *,
        portfolio_snapshot: PortfolioStateSnapshot | None = None,
        source: str = "cli",
        now: datetime,
    ) -> KisVirtualEvidenceReceipt:
        if now.tzinfo is None or now.utcoffset() is None:
            raise KisVirtualEvidenceRepositoryError("KIS_VIRTUAL_EVIDENCE_TIME_NOT_AWARE")
        assert_kis_virtual_readonly_evidence_safe(
            smoke_result,
            portfolio_snapshot,
            now=now,
        )

        existing = await self._get_smoke_row(smoke_result.result_id)
        if existing is not None:
            if existing.smoke_output_fingerprint != smoke_result.output_fingerprint:
                raise KisVirtualEvidenceRepositoryError(
                    "KIS_VIRTUAL_EVIDENCE_FINGERPRINT_CONFLICT"
                )
            evidence_row = await self._get_state_evidence_row(smoke_result.result_id)
            return KisVirtualEvidenceReceipt(
                smoke_result_id=smoke_result.result_id,
                smoke_output_fingerprint=smoke_result.output_fingerprint,
                stored=False,
                idempotent=True,
                evidence_id=evidence_row.evidence_id if evidence_row else None,
            )

        self.session.add(
            KisVirtualReadonlySmokeRunRow(
                smoke_result_id=smoke_result.result_id,
                readiness_pack_id=smoke_result.readiness_pack_id,
                readiness_decision_id=smoke_result.readiness_decision_id,
                status=smoke_result.status.value,
                mode=smoke_result.mode.value,
                source=source.strip() or "cli",
                portfolio_snapshot_id=(
                    portfolio_snapshot.snapshot_id if portfolio_snapshot else None
                ),
                portfolio_output_fingerprint=smoke_result.portfolio_state_fingerprint,
                smoke_output_fingerprint=smoke_result.output_fingerprint,
                cash_count=1 if smoke_result.cash_present else 0,
                position_count=smoke_result.position_count,
                pending_order_count=smoke_result.pending_order_count,
                network_calls=smoke_result.network_calls,
                order_endpoint_called=smoke_result.order_endpoint_called,
                signing_endpoint_called=smoke_result.signing_endpoint_called,
                oms_submit_attempted=smoke_result.oms_submit_attempted,
                live_auto_enabled=smoke_result.live_auto_enabled,
                kis_real_order_enabled=smoke_result.kis_real_order_enabled,
                safe_details_json=smoke_result.model_dump(mode="json"),
                created_at=now,
            )
        )
        # Flush the parent smoke run before the child evidence row so the
        # foreign key on smoke_result_id is satisfied under PRAGMA foreign_keys.
        await self.session.flush()

        evidence_id: str | None = None
        if portfolio_snapshot is not None:
            evidence = self._build_state_evidence(smoke_result, portfolio_snapshot)
            evidence_id = evidence.evidence_id
            self.session.add(
                KisVirtualPortfolioStateEvidenceRow(
                    evidence_id=evidence.evidence_id,
                    smoke_result_id=evidence.smoke_result_id,
                    portfolio_snapshot_id=evidence.portfolio_snapshot_id,
                    portfolio_output_fingerprint=evidence.portfolio_output_fingerprint,
                    status=evidence.status.value,
                    as_of_date=evidence.as_of_date,
                    cash_weight=evidence.cash_weight,
                    position_count=evidence.position_count,
                    pending_order_count=evidence.pending_order_count,
                    state_reason_codes_json=evidence.state_reason_codes,
                    output_fingerprint=evidence.output_fingerprint,
                    created_at=now,
                )
            )
        await self.session.flush()
        return KisVirtualEvidenceReceipt(
            smoke_result_id=smoke_result.result_id,
            smoke_output_fingerprint=smoke_result.output_fingerprint,
            stored=True,
            idempotent=False,
            evidence_id=evidence_id,
        )

    async def record_review(
        self,
        smoke_result_id: str,
        *,
        operator_name: str,
        decision: OperatorDecision | str,
        reason: str,
        now: datetime,
    ) -> KisVirtualOperatorReview:
        if now.tzinfo is None or now.utcoffset() is None:
            raise KisVirtualEvidenceRepositoryError("KIS_VIRTUAL_EVIDENCE_TIME_NOT_AWARE")
        if not operator_name or not operator_name.strip():
            raise KisVirtualEvidenceRepositoryError("KIS_VIRTUAL_EVIDENCE_OPERATOR_REQUIRED")
        if not reason or not reason.strip():
            raise KisVirtualEvidenceRepositoryError("KIS_VIRTUAL_EVIDENCE_REASON_REQUIRED")
        if await self._get_smoke_row(smoke_result_id) is None:
            raise KisVirtualEvidenceRepositoryError("KIS_VIRTUAL_EVIDENCE_SMOKE_NOT_FOUND")

        review = self._build_review(
            smoke_result_id=smoke_result_id,
            operator_name=operator_name,
            decision=OperatorDecision(decision),
            reason=reason,
            now=now,
        )
        existing = await self._get_review_row(review.review_id)
        if existing is None:
            self.session.add(
                KisVirtualOperatorReviewRow(
                    review_id=review.review_id,
                    smoke_result_id=review.smoke_result_id,
                    operator_name=review.operator_name,
                    decision=review.decision.value,
                    reason=review.reason,
                    reviewed_at=review.reviewed_at,
                    created_at=now,
                )
            )
            await self.session.flush()
        return review

    async def get_smoke_run(
        self,
        smoke_result_id: str,
    ) -> StoredKisVirtualEvidence | None:
        row = await self._get_smoke_row(smoke_result_id)
        if row is None:
            return None
        evidence_row = await self._get_state_evidence_row(smoke_result_id)
        portfolio_evidence = (
            self._evidence_from_row(evidence_row) if evidence_row is not None else None
        )
        review_rows = (
            await self.session.execute(
                select(KisVirtualOperatorReviewRow)
                .where(KisVirtualOperatorReviewRow.smoke_result_id == smoke_result_id)
                .order_by(KisVirtualOperatorReviewRow.reviewed_at)
            )
        ).scalars().all()
        reviews = [self._review_from_row(item) for item in review_rows]
        return StoredKisVirtualEvidence(
            smoke_result_id=row.smoke_result_id,
            readiness_pack_id=row.readiness_pack_id,
            readiness_decision_id=row.readiness_decision_id,
            status=row.status,
            mode=row.mode,
            source=row.source,
            smoke_output_fingerprint=row.smoke_output_fingerprint,
            cash_count=row.cash_count,
            position_count=row.position_count,
            pending_order_count=row.pending_order_count,
            network_calls=row.network_calls,
            portfolio_evidence=portfolio_evidence,
            reviews=reviews,
            created_at=_as_kst(row.created_at),
        )

    def readiness_outcome(
        self,
        stored: StoredKisVirtualEvidence,
    ) -> KisVirtualReadinessOutcome:
        from backend.portfolio.kis_virtual_evidence_contracts import (
            evaluate_kis_virtual_readiness,
        )

        return evaluate_kis_virtual_readiness(stored)

    # -- internal helpers -------------------------------------------------

    def _build_state_evidence(
        self,
        smoke_result: KisVirtualReadonlySmokeResult,
        snapshot: PortfolioStateSnapshot,
    ) -> KisVirtualPortfolioStateEvidence:
        reason_codes = sorted(snapshot.manifest.reason_counts.keys())
        payload = {
            "smoke_result_id": smoke_result.result_id,
            "portfolio_snapshot_id": snapshot.snapshot_id,
            "portfolio_output_fingerprint": snapshot.output_fingerprint,
            "status": snapshot.status.value,
            "as_of_date": snapshot.as_of_date.isoformat(),
            "cash_weight": str(snapshot.cash.cash_weight),
            "position_count": len(snapshot.positions),
            "pending_order_count": len(snapshot.pending_orders),
            "state_reason_codes": reason_codes,
        }
        output_fingerprint = kis_virtual_state_evidence_fingerprint(payload)
        return KisVirtualPortfolioStateEvidence(
            evidence_id="KVE-" + output_fingerprint[:24],
            output_fingerprint=output_fingerprint,
            smoke_result_id=smoke_result.result_id,
            portfolio_snapshot_id=snapshot.snapshot_id,
            portfolio_output_fingerprint=snapshot.output_fingerprint,
            status=snapshot.status,
            as_of_date=snapshot.as_of_date,
            cash_weight=snapshot.cash.cash_weight,
            position_count=len(snapshot.positions),
            pending_order_count=len(snapshot.pending_orders),
            state_reason_codes=reason_codes,
        )

    def _build_review(
        self,
        *,
        smoke_result_id: str,
        operator_name: str,
        decision: OperatorDecision,
        reason: str,
        now: datetime,
    ) -> KisVirtualOperatorReview:
        payload = {
            "smoke_result_id": smoke_result_id,
            "operator_name": operator_name.strip(),
            "decision": decision.value,
            "reason": reason.strip(),
            "reviewed_at": now.isoformat(),
        }
        output_fingerprint = kis_virtual_operator_review_fingerprint(payload)
        return KisVirtualOperatorReview(
            review_id="KVR-" + output_fingerprint[:24],
            output_fingerprint=output_fingerprint,
            smoke_result_id=smoke_result_id,
            operator_name=operator_name.strip(),
            decision=decision,
            reason=reason.strip(),
            reviewed_at=now,
        )

    def _evidence_from_row(
        self,
        row: KisVirtualPortfolioStateEvidenceRow,
    ) -> KisVirtualPortfolioStateEvidence:
        return KisVirtualPortfolioStateEvidence(
            evidence_id=row.evidence_id,
            output_fingerprint=row.output_fingerprint,
            smoke_result_id=row.smoke_result_id,
            portfolio_snapshot_id=row.portfolio_snapshot_id,
            portfolio_output_fingerprint=row.portfolio_output_fingerprint,
            status=PortfolioStateStatus(row.status),
            as_of_date=row.as_of_date,
            cash_weight=Decimal(str(row.cash_weight)),
            position_count=row.position_count,
            pending_order_count=row.pending_order_count,
            state_reason_codes=list(row.state_reason_codes_json or []),
        )

    def _review_from_row(
        self,
        row: KisVirtualOperatorReviewRow,
    ) -> KisVirtualOperatorReview:
        reviewed_at = _as_kst(row.reviewed_at)
        return KisVirtualOperatorReview(
            review_id=row.review_id,
            output_fingerprint=_review_output_fingerprint(row, reviewed_at),
            smoke_result_id=row.smoke_result_id,
            operator_name=row.operator_name,
            decision=OperatorDecision(row.decision),
            reason=row.reason,
            reviewed_at=reviewed_at,
        )

    async def _get_smoke_row(
        self,
        smoke_result_id: str,
    ) -> KisVirtualReadonlySmokeRunRow | None:
        return (
            await self.session.execute(
                select(KisVirtualReadonlySmokeRunRow).where(
                    KisVirtualReadonlySmokeRunRow.smoke_result_id == smoke_result_id
                )
            )
        ).scalar_one_or_none()

    async def _get_state_evidence_row(
        self,
        smoke_result_id: str,
    ) -> KisVirtualPortfolioStateEvidenceRow | None:
        return (
            await self.session.execute(
                select(KisVirtualPortfolioStateEvidenceRow).where(
                    KisVirtualPortfolioStateEvidenceRow.smoke_result_id == smoke_result_id
                )
            )
        ).scalars().first()

    async def _get_review_row(
        self,
        review_id: str,
    ) -> KisVirtualOperatorReviewRow | None:
        return (
            await self.session.execute(
                select(KisVirtualOperatorReviewRow).where(
                    KisVirtualOperatorReviewRow.review_id == review_id
                )
            )
        ).scalar_one_or_none()


def _review_output_fingerprint(
    row: KisVirtualOperatorReviewRow,
    reviewed_at: datetime,
) -> str:
    payload = {
        "smoke_result_id": row.smoke_result_id,
        "operator_name": row.operator_name,
        "decision": row.decision,
        "reason": row.reason,
        "reviewed_at": reviewed_at.isoformat(),
    }
    return kis_virtual_operator_review_fingerprint(payload)
