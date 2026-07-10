"""Append-only P9L new-rollout readiness repository with fresh-read re-evaluation.

Recording is append-only and idempotent on identical evidence; a conflicting
duplicate id/fingerprint fails closed. Every read reconstructs the evidence from
stored JSON, re-validates it, compares it against the denormalized columns,
independently rebuilds the source lineage from the lineage rows, and -- crucially
-- fresh-reads the P9J, P9K and P9E sources so that a later upstream DISPUTE,
authorization revocation, or blocked close downgrades the derived status without
mutating the original readiness row. Passing the live P8U journal additionally
re-checks the activation head for drift.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_new_rollout_cycle_readiness import (
    KisNewRolloutCycleReadinessLineageRecord as LineageRow,
    KisNewRolloutCycleReadinessRecord as ReadinessRow,
    KisNewRolloutCycleReadinessReviewRecord as ReviewRow,
)
from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_contracts import (
    assert_new_rollout_readiness_persistable,
    build_new_rollout_readiness_observation,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NEW_ROLLOUT_CARRY_THROUGH_KEYS,
    NewRolloutCycleReadinessEvidence,
    NewRolloutReadinessLineageEntry,
    NewRolloutReadinessPersistenceReceipt,
    NewRolloutReadinessReview,
    NewRolloutReadinessReviewDecision,
    NewRolloutReadinessStatus,
    StoredNewRolloutReadiness,
    new_rollout_readiness_columns,
    new_rollout_readiness_false_flags,
    new_rollout_readiness_from_storage_payload,
    new_rollout_readiness_lineage_columns,
    new_rollout_readiness_review_fingerprint,
    new_rollout_readiness_storage_payload,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_review_rules import (
    NewRolloutReadinessReviewPolicy,
    derive_new_rollout_readiness_status,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationTransitionEvidence,
)
from backend.portfolio.factor_candidate_reset_authorization_repository import (
    ResetAuthorizationRepository,
)
from backend.portfolio.factor_candidate_reset_transition_repository import (
    ResetTransitionRepository,
)


KST = ZoneInfo("Asia/Seoul")

_LINEAGE_COLUMN_KEYS = (
    "sequence_index",
    "lineage_type",
    "lineage_id",
    "fingerprint",
    "previous_lineage_id",
)


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class NewRolloutReadinessRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P9L readiness rows."""


class NewRolloutReadinessRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_readiness(
        self,
        evidence: NewRolloutCycleReadinessEvidence,
        *,
        lineage: list[NewRolloutReadinessLineageEntry],
        now: datetime,
    ) -> NewRolloutReadinessPersistenceReceipt:
        _aware(now)
        assert_new_rollout_readiness_persistable(evidence)
        self._assert_lineage_consistent(evidence, lineage)

        existing = await self._readiness_row(evidence.readiness_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise NewRolloutReadinessRepositoryError(
                    "P9L_READINESS_FINGERPRINT_CONFLICT"
                )
            return NewRolloutReadinessPersistenceReceipt(
                readiness_id=evidence.readiness_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.readiness_status.value,
                lineage_row_count=len(await self._lineage_rows(evidence.readiness_id)),
                stored=False,
                idempotent=True,
            )

        self.session.add(
            ReadinessRow(
                evidence_json=new_rollout_readiness_storage_payload(evidence),
                network_calls=evidence.network_calls,
                evaluated_at=evidence.evaluated_at,
                generated_at=evidence.generated_at,
                created_at=now,
                **new_rollout_readiness_columns(evidence),
                **new_rollout_readiness_false_flags(evidence),
            )
        )
        await self.session.flush()
        for entry in lineage:
            self.session.add(
                LineageRow(
                    readiness_id=evidence.readiness_id,
                    created_at=now,
                    **new_rollout_readiness_lineage_columns(entry),
                )
            )
        await self.session.flush()
        return NewRolloutReadinessPersistenceReceipt(
            readiness_id=evidence.readiness_id,
            output_fingerprint=evidence.output_fingerprint,
            source_status=evidence.readiness_status.value,
            lineage_row_count=len(lineage),
            stored=True,
            idempotent=False,
        )

    async def record_review(
        self,
        readiness_id: str,
        *,
        operator_name: str,
        decision: NewRolloutReadinessReviewDecision | str,
        reason: str,
        now: datetime,
        policy: NewRolloutReadinessReviewPolicy | None = None,
        live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
        | None = None,
    ) -> NewRolloutReadinessReview:
        _aware(now)
        normalized = NewRolloutReadinessReviewDecision(decision)
        payload = {
            "readiness_id": readiness_id,
            "operator_name": operator_name.strip(),
            "decision": normalized.value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        review = NewRolloutReadinessReview(
            review_id="NRRR-" + new_rollout_readiness_review_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            return self._review_from_row(existing)

        stored = await self.get_readiness(
            readiness_id,
            now=now,
            policy=policy,
            live_activation_lineage=live_activation_lineage,
        )
        if stored is None:
            raise NewRolloutReadinessRepositoryError("P9L_READINESS_NOT_FOUND")

        self.session.add(
            ReviewRow(
                review_id=review.review_id,
                readiness_id=readiness_id,
                operator_name=review.operator_name,
                decision=review.decision.value,
                reason=review.reason,
                reviewed_at=review.reviewed_at,
                created_at=now,
            )
        )
        await self.session.flush()
        return review

    async def get_readiness(
        self,
        readiness_id: str,
        *,
        now: datetime,
        policy: NewRolloutReadinessReviewPolicy | None = None,
        live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
        | None = None,
    ) -> StoredNewRolloutReadiness | None:
        _aware(now)
        row = await self._readiness_row(readiness_id)
        if row is None:
            return None
        reviews = await self.list_reviews(readiness_id)
        try:
            evidence = new_rollout_readiness_from_storage_payload(dict(row.evidence_json))
            assert_new_rollout_readiness_persistable(evidence)

            columns = new_rollout_readiness_columns(evidence)
            if any(getattr(row, key) != columns[key] for key in columns):
                raise ValueError("persisted readiness column mismatch")
            flags = new_rollout_readiness_false_flags(evidence)
            if any(getattr(row, key) != flags[key] for key in flags):
                raise ValueError("persisted readiness flag mismatch")
            if row.network_calls != evidence.network_calls:
                raise ValueError("persisted readiness network_calls mismatch")

            lineage = self._lineage_from_rows(await self._lineage_rows(readiness_id))
            self._assert_lineage_consistent(evidence, lineage)
            if _as_kst(row.generated_at) != evidence.generated_at.astimezone(KST):
                raise ValueError("persisted readiness timestamp mismatch")
            if _as_kst(row.evaluated_at) != evidence.evaluated_at.astimezone(KST):
                raise ValueError("persisted readiness evaluated_at mismatch")
        except Exception as exc:
            raise NewRolloutReadinessRepositoryError(
                "P9L_READINESS_REPLAY_MISMATCH"
            ) from exc

        status = await self._evaluate_status(
            evidence,
            reviews,
            now=now,
            policy=policy,
            live_activation_lineage=live_activation_lineage,
        )
        return StoredNewRolloutReadiness(
            evidence=evidence,
            lineage=lineage,
            reviews=reviews,
            evidence_status=status,
            persisted_at=_as_kst(row.created_at),
        )

    async def list_readiness_for_summary(
        self,
        summary_id: str,
        *,
        now: datetime,
        policy: NewRolloutReadinessReviewPolicy | None = None,
    ) -> list[StoredNewRolloutReadiness]:
        rows = (
            await self.session.execute(
                select(ReadinessRow)
                .where(ReadinessRow.summary_id == summary_id)
                .order_by(ReadinessRow.created_at, ReadinessRow.id)
            )
        ).scalars().all()
        stored: list[StoredNewRolloutReadiness] = []
        for row in rows:
            item = await self.get_readiness(row.readiness_id, now=now, policy=policy)
            if item is not None:
                stored.append(item)
        return stored

    async def list_reviews(self, readiness_id: str) -> list[NewRolloutReadinessReview]:
        rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.readiness_id == readiness_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        return [self._review_from_row(row) for row in rows]

    async def assert_new_rollout_ready_candidate(
        self,
        readiness_id: str,
        *,
        now: datetime,
        policy: NewRolloutReadinessReviewPolicy | None = None,
        live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
        | None = None,
    ) -> StoredNewRolloutReadiness:
        stored = await self.get_readiness(
            readiness_id,
            now=now,
            policy=policy,
            live_activation_lineage=live_activation_lineage,
        )
        if stored is None:
            raise NewRolloutReadinessRepositoryError("P9L_READINESS_NOT_FOUND")
        from backend.portfolio.factor_candidate_new_rollout_readiness_contracts import (
            assert_new_rollout_ready_candidate,
        )

        assert_new_rollout_ready_candidate(stored)
        return stored

    async def _evaluate_status(
        self,
        evidence: NewRolloutCycleReadinessEvidence,
        reviews: list[NewRolloutReadinessReview],
        *,
        now: datetime,
        policy: NewRolloutReadinessReviewPolicy | None,
        live_activation_lineage: list[RankingRolloutActivationTransitionEvidence] | None,
    ) -> NewRolloutReadinessStatus:
        stored_reset = await ResetTransitionRepository(self.session).get_apply(
            evidence.reset_apply_id
        )
        stored_close = await ConfirmTransitionRepository(self.session).get_apply(
            evidence.rollback_close_id
        )
        stored_authorization = await ResetAuthorizationRepository(
            self.session
        ).get_authorization(evidence.reset_authorization_id, now=now)

        if stored_reset is None or stored_close is None or stored_authorization is None:
            # A source row vanished: fail closed as blocked.
            return NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_BLOCKED

        observation, _codes, _confirm, _reset = build_new_rollout_readiness_observation(
            stored_reset,
            stored_authorization,
            stored_close,
            live_activation_lineage,
            fallback_evidence=evidence,
        )
        return derive_new_rollout_readiness_status(observation, reviews, policy=policy)

    def _assert_lineage_consistent(
        self,
        evidence: NewRolloutCycleReadinessEvidence,
        lineage: list[NewRolloutReadinessLineageEntry],
    ) -> None:
        if [entry.sequence_index for entry in lineage] != list(range(len(lineage))):
            raise NewRolloutReadinessRepositoryError("P9L_LINEAGE_SEQUENCE_BROKEN")
        seen_types = [entry.lineage_type for entry in lineage]
        if len(set(seen_types)) != len(seen_types):
            raise NewRolloutReadinessRepositoryError("P9L_LINEAGE_TYPE_DUPLICATE")
        valid_ids = {
            getattr(evidence, key)
            for key in NEW_ROLLOUT_CARRY_THROUGH_KEYS
            if getattr(evidence, key) is not None
        }
        for entry in lineage:
            if entry.lineage_id not in valid_ids:
                raise NewRolloutReadinessRepositoryError("P9L_LINEAGE_ID_UNKNOWN")

    def _lineage_from_rows(
        self, rows: list[dict]
    ) -> list[NewRolloutReadinessLineageEntry]:
        return [
            NewRolloutReadinessLineageEntry(
                sequence_index=row["sequence_index"],
                lineage_type=row["lineage_type"],
                lineage_id=row["lineage_id"],
                fingerprint=row["fingerprint"],
                previous_lineage_id=row["previous_lineage_id"],
            )
            for row in rows
        ]

    async def _readiness_row(self, readiness_id: str) -> ReadinessRow | None:
        return await self.session.scalar(
            select(ReadinessRow).where(ReadinessRow.readiness_id == readiness_id)
        )

    async def _lineage_query(self, readiness_id: str):
        return (
            await self.session.execute(
                select(LineageRow)
                .where(LineageRow.readiness_id == readiness_id)
                .order_by(LineageRow.sequence_index)
            )
        ).scalars().all()

    async def _lineage_rows(self, readiness_id: str) -> list[dict]:
        rows = await self._lineage_query(readiness_id)
        return [{key: getattr(row, key) for key in _LINEAGE_COLUMN_KEYS} for row in rows]

    @staticmethod
    def _review_from_row(row: ReviewRow) -> NewRolloutReadinessReview:
        return NewRolloutReadinessReview(
            review_id=row.review_id,
            readiness_id=row.readiness_id,
            operator_name=row.operator_name,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise NewRolloutReadinessRepositoryError("P9L_TIME_NOT_AWARE")
