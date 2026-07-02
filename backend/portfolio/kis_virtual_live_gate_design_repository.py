"""Append-only P8B live-gate design repository."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_virtual_live_gate_design import (
    KisVirtualLiveGateDesignRecord as DesignRow,
    KisVirtualLiveGateDesignReviewRecord as ReviewRow,
    KisVirtualLiveGateDesignRevocationRecord as RevocationRow,
    KisVirtualLiveGateDesignSupersessionRecord as SupersessionRow,
)
from backend.portfolio.kis_virtual_live_gate_design_models import (
    KisVirtualLiveGateDesignEvidence,
    LiveGateDesignStatus,
)
from backend.portfolio.kis_virtual_live_gate_design_persistence_contracts import (
    assert_live_gate_design_persistable,
    evaluate_live_gate_design_persistence_status,
)
from backend.portfolio.kis_virtual_live_gate_design_persistence_models import (
    LiveGateDesignPersistenceReceipt,
    LiveGateDesignPersistenceStatus,
    LiveGateDesignReview,
    LiveGateDesignReviewDecision,
    LiveGateDesignRevocation,
    LiveGateDesignSupersession,
    StoredLiveGateDesign,
    live_gate_design_from_storage_payload,
    live_gate_design_review_fingerprint,
    live_gate_design_revocation_fingerprint,
    live_gate_design_storage_payload,
    live_gate_design_supersession_fingerprint,
)


KST = ZoneInfo("Asia/Seoul")


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class VirtualLiveGateDesignRepositoryError(RuntimeError):
    """Raised for missing, conflicting, terminal, or corrupt P8B rows."""


class VirtualLiveGateDesignRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_design(
        self,
        evidence: KisVirtualLiveGateDesignEvidence,
        *,
        now: datetime,
    ) -> LiveGateDesignPersistenceReceipt:
        self._aware(now)
        contract_fingerprints = assert_live_gate_design_persistable(evidence)
        existing = await self._design_row(evidence.design_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise VirtualLiveGateDesignRepositoryError(
                    "P8B_DESIGN_FINGERPRINT_CONFLICT"
                )
            await self.get_design(evidence.design_id)
            return LiveGateDesignPersistenceReceipt(
                design_id=evidence.design_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.status.value,
                stored=False,
                idempotent=True,
            )

        self.session.add(
            DesignRow(
                design_id=evidence.design_id,
                schema_version=evidence.schema_version,
                operator_package_id=evidence.operator_package_id,
                readiness_id=evidence.readiness_id,
                status=evidence.status.value,
                package_fingerprint=evidence.package_fingerprint,
                design_policy_fingerprint=evidence.design_policy_fingerprint,
                risk_policy_contract_fingerprint=contract_fingerprints[
                    "risk_policy_contract"
                ],
                oms_boundary_contract_fingerprint=contract_fingerprints[
                    "oms_boundary_contract"
                ],
                live_gate_contract_fingerprint=contract_fingerprints[
                    "live_gate_contract"
                ],
                reconciliation_contract_fingerprint=contract_fingerprints[
                    "reconciliation_contract"
                ],
                operator_approval_contract_fingerprint=contract_fingerprints[
                    "operator_approval_contract"
                ],
                kill_switch_contract_fingerprint=contract_fingerprints[
                    "kill_switch_contract"
                ],
                audit_log_contract_fingerprint=contract_fingerprints[
                    "audit_log_contract"
                ],
                rollback_contract_fingerprint=contract_fingerprints[
                    "rollback_contract"
                ],
                output_fingerprint=evidence.output_fingerprint,
                evidence_json=live_gate_design_storage_payload(evidence),
                network_calls=evidence.network_calls,
                virtual_execution_allowed=evidence.virtual_execution_allowed,
                order_submission_allowed=evidence.order_submission_allowed,
                hashkey_allowed=evidence.hashkey_allowed,
                signing_allowed=evidence.signing_allowed,
                cash_order_allowed=evidence.cash_order_allowed,
                oms_submit_allowed=evidence.oms_submit_allowed,
                submitted=evidence.submitted,
                order_endpoint_called=evidence.order_endpoint_called,
                signing_endpoint_called=evidence.signing_endpoint_called,
                cash_order_endpoint_called=evidence.cash_order_endpoint_called,
                oms_submit_attempted=evidence.oms_submit_attempted,
                live_auto_enabled=evidence.live_auto_enabled,
                kis_real_order_enabled=evidence.kis_real_order_enabled,
                generated_at=evidence.generated_at,
                created_at=now,
            )
        )
        await self.session.flush()
        return LiveGateDesignPersistenceReceipt(
            design_id=evidence.design_id,
            output_fingerprint=evidence.output_fingerprint,
            source_status=evidence.status.value,
            stored=True,
            idempotent=False,
        )

    async def get_design(self, design_id: str) -> StoredLiveGateDesign | None:
        row = await self._design_row(design_id)
        if row is None:
            return None
        reviews = await self.list_reviews(design_id)
        revocations = await self.list_revocations(design_id)
        superseded_by = await self._outgoing_supersession(design_id)
        supersedes = await self._incoming_supersessions(design_id)
        contract_fingerprints = self._contract_fingerprints_from_row(row)
        try:
            evidence = live_gate_design_from_storage_payload(dict(row.evidence_json))
            assert_live_gate_design_persistable(
                evidence,
                expected_contract_fingerprints=contract_fingerprints,
            )
            direct_values = {
                "design_id": row.design_id,
                "schema_version": row.schema_version,
                "operator_package_id": row.operator_package_id,
                "readiness_id": row.readiness_id,
                "status": row.status,
                "package_fingerprint": row.package_fingerprint,
                "design_policy_fingerprint": row.design_policy_fingerprint,
                "output_fingerprint": row.output_fingerprint,
                "network_calls": row.network_calls,
                "virtual_execution_allowed": row.virtual_execution_allowed,
                "order_submission_allowed": row.order_submission_allowed,
                "hashkey_allowed": row.hashkey_allowed,
                "signing_allowed": row.signing_allowed,
                "cash_order_allowed": row.cash_order_allowed,
                "oms_submit_allowed": row.oms_submit_allowed,
                "submitted": row.submitted,
                "order_endpoint_called": row.order_endpoint_called,
                "signing_endpoint_called": row.signing_endpoint_called,
                "cash_order_endpoint_called": row.cash_order_endpoint_called,
                "oms_submit_attempted": row.oms_submit_attempted,
                "live_auto_enabled": row.live_auto_enabled,
                "kis_real_order_enabled": row.kis_real_order_enabled,
            }
            evidence_values = evidence.model_dump(mode="python")
            if any(evidence_values[key] != value for key, value in direct_values.items()):
                raise ValueError("persisted live-gate design column mismatch")
            if _as_kst(row.generated_at) != evidence.generated_at.astimezone(KST):
                raise ValueError("persisted live-gate design timestamp mismatch")
        except Exception as exc:
            raise VirtualLiveGateDesignRepositoryError(
                "P8B_DESIGN_REPLAY_MISMATCH"
            ) from exc
        design_status = evaluate_live_gate_design_persistence_status(
            evidence,
            reviews,
            revoked=bool(revocations),
            superseded=superseded_by is not None,
        )
        return StoredLiveGateDesign(
            evidence=evidence,
            reviews=reviews,
            revocations=revocations,
            superseded_by=superseded_by,
            supersedes=supersedes,
            design_status=design_status,
            contract_fingerprints=contract_fingerprints,
            persisted_at=_as_kst(row.created_at),
        )

    async def record_review(
        self,
        design_id: str,
        *,
        operator_name: str,
        decision: LiveGateDesignReviewDecision | str,
        reason: str,
        now: datetime,
    ) -> LiveGateDesignReview:
        self._aware(now)
        normalized = LiveGateDesignReviewDecision(decision)
        payload = {
            "design_id": design_id,
            "operator_name": operator_name.strip(),
            "decision": normalized.value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        review = LiveGateDesignReview(
            review_id="VGDR-" + live_gate_design_review_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            return self._review_from_row(existing)
        stored = await self._require_active(design_id)
        if (
            normalized is LiveGateDesignReviewDecision.APPROVED
            and stored.evidence.status is not LiveGateDesignStatus.DESIGN_READY
        ):
            raise VirtualLiveGateDesignRepositoryError(
                "P8B_SOURCE_NOT_APPROVAL_CANDIDATE"
            )
        self.session.add(
            ReviewRow(
                review_id=review.review_id,
                design_id=design_id,
                operator_name=review.operator_name,
                decision=review.decision.value,
                reason=review.reason,
                reviewed_at=review.reviewed_at,
                created_at=now,
            )
        )
        await self.session.flush()
        return review

    async def record_revocation(
        self,
        design_id: str,
        *,
        operator_name: str,
        reason: str,
        now: datetime,
    ) -> LiveGateDesignRevocation:
        self._aware(now)
        payload = {
            "design_id": design_id,
            "operator_name": operator_name.strip(),
            "reason": reason.strip(),
            "revoked_at": now,
        }
        event = LiveGateDesignRevocation(
            revocation_id="VGDK-"
            + live_gate_design_revocation_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(RevocationRow).where(
                RevocationRow.revocation_id == event.revocation_id
            )
        )
        if existing is not None:
            return self._revocation_from_row(existing)
        stored = await self._require_active(design_id)
        if (
            stored.design_status
            is not LiveGateDesignPersistenceStatus.READY_FOR_IMPLEMENTATION
        ):
            raise VirtualLiveGateDesignRepositoryError(
                "P8B_NOT_APPROVED_FOR_REVOCATION"
            )
        self.session.add(
            RevocationRow(
                revocation_id=event.revocation_id,
                design_id=design_id,
                operator_name=event.operator_name,
                reason=event.reason,
                revoked_at=event.revoked_at,
                created_at=now,
            )
        )
        await self.session.flush()
        return event

    async def record_supersession(
        self,
        old_design_id: str,
        new_design_id: str,
        *,
        operator_name: str,
        reason: str,
        now: datetime,
    ) -> LiveGateDesignSupersession:
        self._aware(now)
        payload = {
            "old_design_id": old_design_id,
            "new_design_id": new_design_id,
            "operator_name": operator_name.strip(),
            "reason": reason.strip(),
            "superseded_at": now,
        }
        event = LiveGateDesignSupersession(
            supersession_id="VGDS-"
            + live_gate_design_supersession_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(SupersessionRow).where(
                SupersessionRow.supersession_id == event.supersession_id
            )
        )
        if existing is not None:
            return self._supersession_from_row(existing)
        await self._require_active(old_design_id)
        try:
            await self._require_active(new_design_id)
        except VirtualLiveGateDesignRepositoryError as exc:
            raise VirtualLiveGateDesignRepositoryError(
                "P8B_NEW_DESIGN_NOT_ACTIVE"
            ) from exc
        self.session.add(
            SupersessionRow(
                supersession_id=event.supersession_id,
                old_design_id=old_design_id,
                new_design_id=new_design_id,
                operator_name=event.operator_name,
                reason=event.reason,
                superseded_at=event.superseded_at,
                created_at=now,
            )
        )
        await self.session.flush()
        return event

    async def list_reviews(self, design_id: str) -> list[LiveGateDesignReview]:
        rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.design_id == design_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        return [self._review_from_row(row) for row in rows]

    async def list_revocations(
        self, design_id: str
    ) -> list[LiveGateDesignRevocation]:
        rows = (
            await self.session.execute(
                select(RevocationRow)
                .where(RevocationRow.design_id == design_id)
                .order_by(RevocationRow.revoked_at, RevocationRow.id)
            )
        ).scalars().all()
        return [self._revocation_from_row(row) for row in rows]

    async def _require_active(self, design_id: str) -> StoredLiveGateDesign:
        stored = await self.get_design(design_id)
        if stored is None:
            raise VirtualLiveGateDesignRepositoryError("P8B_DESIGN_NOT_FOUND")
        if stored.revocations:
            raise VirtualLiveGateDesignRepositoryError("P8B_DESIGN_REVOKED")
        if stored.superseded_by is not None:
            raise VirtualLiveGateDesignRepositoryError("P8B_DESIGN_SUPERSEDED")
        return stored

    async def _design_row(self, design_id: str) -> DesignRow | None:
        return await self.session.scalar(
            select(DesignRow).where(DesignRow.design_id == design_id)
        )

    async def _outgoing_supersession(
        self, design_id: str
    ) -> LiveGateDesignSupersession | None:
        row = await self.session.scalar(
            select(SupersessionRow).where(
                SupersessionRow.old_design_id == design_id
            )
        )
        return self._supersession_from_row(row) if row else None

    async def _incoming_supersessions(
        self, design_id: str
    ) -> list[LiveGateDesignSupersession]:
        rows = (
            await self.session.execute(
                select(SupersessionRow)
                .where(SupersessionRow.new_design_id == design_id)
                .order_by(SupersessionRow.superseded_at, SupersessionRow.id)
            )
        ).scalars().all()
        return [self._supersession_from_row(row) for row in rows]

    @staticmethod
    def _contract_fingerprints_from_row(row: DesignRow) -> dict[str, str]:
        return {
            "risk_policy_contract": row.risk_policy_contract_fingerprint,
            "oms_boundary_contract": row.oms_boundary_contract_fingerprint,
            "live_gate_contract": row.live_gate_contract_fingerprint,
            "reconciliation_contract": row.reconciliation_contract_fingerprint,
            "operator_approval_contract": row.operator_approval_contract_fingerprint,
            "kill_switch_contract": row.kill_switch_contract_fingerprint,
            "audit_log_contract": row.audit_log_contract_fingerprint,
            "rollback_contract": row.rollback_contract_fingerprint,
        }

    @staticmethod
    def _review_from_row(row: ReviewRow) -> LiveGateDesignReview:
        return LiveGateDesignReview(
            review_id=row.review_id,
            design_id=row.design_id,
            operator_name=row.operator_name,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )

    @staticmethod
    def _revocation_from_row(row: RevocationRow) -> LiveGateDesignRevocation:
        return LiveGateDesignRevocation(
            revocation_id=row.revocation_id,
            design_id=row.design_id,
            operator_name=row.operator_name,
            reason=row.reason,
            revoked_at=_as_kst(row.revoked_at),
        )

    @staticmethod
    def _supersession_from_row(
        row: SupersessionRow,
    ) -> LiveGateDesignSupersession:
        return LiveGateDesignSupersession(
            supersession_id=row.supersession_id,
            old_design_id=row.old_design_id,
            new_design_id=row.new_design_id,
            operator_name=row.operator_name,
            reason=row.reason,
            superseded_at=_as_kst(row.superseded_at),
        )

    @staticmethod
    def _aware(value: datetime) -> None:
        if value.tzinfo is None or value.utcoffset() is None:
            raise VirtualLiveGateDesignRepositoryError("P8B_TIME_NOT_AWARE")
