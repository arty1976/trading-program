"""Append-only P8D versioned risk-policy repository."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_virtual_risk_policy import (
    KisVirtualRiskPolicyRecord as PolicyRow,
    KisVirtualRiskPolicyCheckRecord as CheckRow,
    KisVirtualRiskPolicyReviewRecord as ReviewRow,
    KisVirtualRiskPolicyRevocationRecord as RevocationRow,
    KisVirtualRiskPolicySupersessionRecord as SupersessionRow,
)
from backend.portfolio.kis_virtual_risk_policy_models import (
    KisVirtualRiskPolicyEvidence,
    RiskPolicyStatus,
)
from backend.portfolio.kis_virtual_risk_policy_persistence_contracts import (
    assert_risk_policy_persistable,
    evaluate_risk_policy_persistence_status,
)
from backend.portfolio.kis_virtual_risk_policy_persistence_models import (
    RiskPolicyCheckRow,
    RiskPolicyPersistenceReceipt,
    RiskPolicyPersistenceStatus,
    RiskPolicyReview,
    RiskPolicyReviewDecision,
    RiskPolicyRevocation,
    RiskPolicySupersession,
    StoredRiskPolicy,
    risk_policy_check_rows,
    risk_policy_from_storage_payload,
    risk_policy_review_fingerprint,
    risk_policy_revocation_fingerprint,
    risk_policy_storage_payload,
    risk_policy_supersession_fingerprint,
    risk_policy_threshold_columns,
)


KST = ZoneInfo("Asia/Seoul")


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class VirtualRiskPolicyRepositoryError(RuntimeError):
    """Raised for missing, conflicting, terminal, or corrupt P8D rows."""


class VirtualRiskPolicyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_policy(
        self,
        evidence: KisVirtualRiskPolicyEvidence,
        *,
        now: datetime,
    ) -> RiskPolicyPersistenceReceipt:
        self._aware(now)
        checks = assert_risk_policy_persistable(evidence)
        existing = await self._policy_row(evidence.risk_policy_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise VirtualRiskPolicyRepositoryError(
                    "P8D_POLICY_FINGERPRINT_CONFLICT"
                )
            await self.get_policy(evidence.risk_policy_id)
            return RiskPolicyPersistenceReceipt(
                policy_id=evidence.risk_policy_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.status.value,
                stored=False,
                idempotent=True,
            )

        columns = risk_policy_threshold_columns(evidence.policy)
        self.session.add(
            PolicyRow(
                policy_id=evidence.risk_policy_id,
                schema_version=evidence.schema_version,
                policy_version=evidence.policy.policy_version,
                design_id=evidence.design_id,
                status=evidence.status.value,
                design_status=evidence.design_status.value,
                effective_from=evidence.policy.effective_from,
                effective_until=evidence.policy.effective_until,
                allowed_market_sessions_json=list(
                    evidence.policy.allowed_market_sessions
                ),
                policy_fingerprint=evidence.policy_fingerprint,
                source_fingerprint=evidence.design_source_fingerprint,
                design_output_fingerprint=evidence.design_output_fingerprint,
                output_fingerprint=evidence.output_fingerprint,
                evidence_json=risk_policy_storage_payload(evidence),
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
                **columns,
            )
        )
        await self.session.flush()
        for check in checks:
            self.session.add(
                CheckRow(
                    policy_id=evidence.risk_policy_id,
                    check_name=check.check_name,
                    required=check.required,
                    enabled=check.enabled,
                    check_fingerprint=check.check_fingerprint,
                    created_at=now,
                )
            )
        await self.session.flush()
        return RiskPolicyPersistenceReceipt(
            policy_id=evidence.risk_policy_id,
            output_fingerprint=evidence.output_fingerprint,
            source_status=evidence.status.value,
            stored=True,
            idempotent=False,
        )

    async def get_policy(self, policy_id: str) -> StoredRiskPolicy | None:
        row = await self._policy_row(policy_id)
        if row is None:
            return None
        reviews = await self.list_reviews(policy_id)
        revocations = await self.list_revocations(policy_id)
        superseded_by = await self._outgoing_supersession(policy_id)
        supersedes = await self._incoming_supersessions(policy_id)
        try:
            checks = await self._check_rows(policy_id)
            evidence = risk_policy_from_storage_payload(dict(row.evidence_json))
            assert_risk_policy_persistable(evidence, expected_checks=checks)
            direct_values = {
                "risk_policy_id": row.policy_id,
                "schema_version": row.schema_version,
                "design_id": row.design_id,
                "status": row.status,
                "design_status": row.design_status,
                "policy_fingerprint": row.policy_fingerprint,
                "design_source_fingerprint": row.source_fingerprint,
                "design_output_fingerprint": row.design_output_fingerprint,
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
            if any(
                evidence_values[key] != value
                for key, value in direct_values.items()
            ):
                raise ValueError("persisted risk-policy column mismatch")
            if row.policy_version != evidence.policy.policy_version:
                raise ValueError("persisted risk-policy version mismatch")
            if risk_policy_threshold_columns(evidence.policy) != {
                field: getattr(row, field)
                for field in risk_policy_threshold_columns(evidence.policy)
            }:
                raise ValueError("persisted risk-policy threshold mismatch")
            if list(row.allowed_market_sessions_json) != list(
                evidence.policy.allowed_market_sessions
            ):
                raise ValueError("persisted risk-policy sessions mismatch")
            if _as_kst_or_none(row.effective_from) != _instant(
                evidence.policy.effective_from
            ):
                raise ValueError("persisted risk-policy effective_from mismatch")
            if _as_kst_or_none(row.effective_until) != _instant(
                evidence.policy.effective_until
            ):
                raise ValueError("persisted risk-policy effective_until mismatch")
            if _as_kst(row.generated_at) != evidence.generated_at.astimezone(KST):
                raise ValueError("persisted risk-policy timestamp mismatch")
        except Exception as exc:
            raise VirtualRiskPolicyRepositoryError(
                "P8D_POLICY_REPLAY_MISMATCH"
            ) from exc
        policy_status = evaluate_risk_policy_persistence_status(
            evidence,
            reviews,
            revoked=bool(revocations),
            superseded=superseded_by is not None,
        )
        return StoredRiskPolicy(
            evidence=evidence,
            checks=checks,
            reviews=reviews,
            revocations=revocations,
            superseded_by=superseded_by,
            supersedes=supersedes,
            policy_status=policy_status,
            persisted_at=_as_kst(row.created_at),
        )

    async def record_review(
        self,
        policy_id: str,
        *,
        operator_name: str,
        decision: RiskPolicyReviewDecision | str,
        reason: str,
        now: datetime,
    ) -> RiskPolicyReview:
        self._aware(now)
        normalized = RiskPolicyReviewDecision(decision)
        payload = {
            "policy_id": policy_id,
            "operator_name": operator_name.strip(),
            "decision": normalized.value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        review = RiskPolicyReview(
            review_id="VRPR-" + risk_policy_review_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            return self._review_from_row(existing)
        stored = await self._require_active(policy_id)
        if (
            normalized is RiskPolicyReviewDecision.APPROVED
            and stored.evidence.status is not RiskPolicyStatus.RISK_POLICY_READY
        ):
            raise VirtualRiskPolicyRepositoryError(
                "P8D_SOURCE_NOT_APPROVAL_CANDIDATE"
            )
        self.session.add(
            ReviewRow(
                review_id=review.review_id,
                policy_id=policy_id,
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
        policy_id: str,
        *,
        operator_name: str,
        reason: str,
        now: datetime,
    ) -> RiskPolicyRevocation:
        self._aware(now)
        payload = {
            "policy_id": policy_id,
            "operator_name": operator_name.strip(),
            "reason": reason.strip(),
            "revoked_at": now,
        }
        event = RiskPolicyRevocation(
            revocation_id="VRPK-"
            + risk_policy_revocation_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(RevocationRow).where(
                RevocationRow.revocation_id == event.revocation_id
            )
        )
        if existing is not None:
            return self._revocation_from_row(existing)
        stored = await self._require_active(policy_id)
        if (
            stored.policy_status
            is not RiskPolicyPersistenceStatus.ACTIVE_READY_CANDIDATE
        ):
            raise VirtualRiskPolicyRepositoryError(
                "P8D_NOT_APPROVED_FOR_REVOCATION"
            )
        self.session.add(
            RevocationRow(
                revocation_id=event.revocation_id,
                policy_id=policy_id,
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
        old_policy_id: str,
        new_policy_id: str,
        *,
        operator_name: str,
        reason: str,
        now: datetime,
    ) -> RiskPolicySupersession:
        self._aware(now)
        payload = {
            "old_policy_id": old_policy_id,
            "new_policy_id": new_policy_id,
            "operator_name": operator_name.strip(),
            "reason": reason.strip(),
            "superseded_at": now,
        }
        event = RiskPolicySupersession(
            supersession_id="VRPS-"
            + risk_policy_supersession_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(SupersessionRow).where(
                SupersessionRow.supersession_id == event.supersession_id
            )
        )
        if existing is not None:
            return self._supersession_from_row(existing)
        await self._require_active(old_policy_id)
        try:
            await self._require_active(new_policy_id)
        except VirtualRiskPolicyRepositoryError as exc:
            raise VirtualRiskPolicyRepositoryError(
                "P8D_NEW_POLICY_NOT_ACTIVE"
            ) from exc
        self.session.add(
            SupersessionRow(
                supersession_id=event.supersession_id,
                old_policy_id=old_policy_id,
                new_policy_id=new_policy_id,
                operator_name=event.operator_name,
                reason=event.reason,
                superseded_at=event.superseded_at,
                created_at=now,
            )
        )
        await self.session.flush()
        return event

    async def list_reviews(self, policy_id: str) -> list[RiskPolicyReview]:
        rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.policy_id == policy_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        return [self._review_from_row(row) for row in rows]

    async def list_revocations(self, policy_id: str) -> list[RiskPolicyRevocation]:
        rows = (
            await self.session.execute(
                select(RevocationRow)
                .where(RevocationRow.policy_id == policy_id)
                .order_by(RevocationRow.revoked_at, RevocationRow.id)
            )
        ).scalars().all()
        return [self._revocation_from_row(row) for row in rows]

    async def list_policies(self) -> list[StoredRiskPolicy]:
        rows = (
            await self.session.execute(
                select(PolicyRow).order_by(PolicyRow.created_at, PolicyRow.id)
            )
        ).scalars().all()
        stored: list[StoredRiskPolicy] = []
        for row in rows:
            item = await self.get_policy(row.policy_id)
            if item is not None:
                stored.append(item)
        return stored

    async def list_active_candidates(self) -> list[StoredRiskPolicy]:
        return [
            item
            for item in await self.list_policies()
            if item.policy_status
            is RiskPolicyPersistenceStatus.ACTIVE_READY_CANDIDATE
        ]

    async def _require_active(self, policy_id: str) -> StoredRiskPolicy:
        stored = await self.get_policy(policy_id)
        if stored is None:
            raise VirtualRiskPolicyRepositoryError("P8D_POLICY_NOT_FOUND")
        if stored.revocations:
            raise VirtualRiskPolicyRepositoryError("P8D_POLICY_REVOKED")
        if stored.superseded_by is not None:
            raise VirtualRiskPolicyRepositoryError("P8D_POLICY_SUPERSEDED")
        return stored

    async def _policy_row(self, policy_id: str) -> PolicyRow | None:
        return await self.session.scalar(
            select(PolicyRow).where(PolicyRow.policy_id == policy_id)
        )

    async def _check_rows(self, policy_id: str) -> list[RiskPolicyCheckRow]:
        rows = (
            await self.session.execute(
                select(CheckRow)
                .where(CheckRow.policy_id == policy_id)
                .order_by(CheckRow.check_name)
            )
        ).scalars().all()
        return [
            RiskPolicyCheckRow(
                check_name=row.check_name,
                required=row.required,
                enabled=row.enabled,
                check_fingerprint=row.check_fingerprint,
            )
            for row in rows
        ]

    async def _outgoing_supersession(
        self, policy_id: str
    ) -> RiskPolicySupersession | None:
        row = await self.session.scalar(
            select(SupersessionRow).where(
                SupersessionRow.old_policy_id == policy_id
            )
        )
        return self._supersession_from_row(row) if row else None

    async def _incoming_supersessions(
        self, policy_id: str
    ) -> list[RiskPolicySupersession]:
        rows = (
            await self.session.execute(
                select(SupersessionRow)
                .where(SupersessionRow.new_policy_id == policy_id)
                .order_by(SupersessionRow.superseded_at, SupersessionRow.id)
            )
        ).scalars().all()
        return [self._supersession_from_row(row) for row in rows]

    @staticmethod
    def _review_from_row(row: ReviewRow) -> RiskPolicyReview:
        return RiskPolicyReview(
            review_id=row.review_id,
            policy_id=row.policy_id,
            operator_name=row.operator_name,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )

    @staticmethod
    def _revocation_from_row(row: RevocationRow) -> RiskPolicyRevocation:
        return RiskPolicyRevocation(
            revocation_id=row.revocation_id,
            policy_id=row.policy_id,
            operator_name=row.operator_name,
            reason=row.reason,
            revoked_at=_as_kst(row.revoked_at),
        )

    @staticmethod
    def _supersession_from_row(row: SupersessionRow) -> RiskPolicySupersession:
        return RiskPolicySupersession(
            supersession_id=row.supersession_id,
            old_policy_id=row.old_policy_id,
            new_policy_id=row.new_policy_id,
            operator_name=row.operator_name,
            reason=row.reason,
            superseded_at=_as_kst(row.superseded_at),
        )

    @staticmethod
    def _aware(value: datetime) -> None:
        if value.tzinfo is None or value.utcoffset() is None:
            raise VirtualRiskPolicyRepositoryError("P8D_TIME_NOT_AWARE")


def _as_kst_or_none(value: datetime | None) -> str | None:
    return None if value is None else _as_kst(value).isoformat()


def _instant(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(KST).isoformat()
