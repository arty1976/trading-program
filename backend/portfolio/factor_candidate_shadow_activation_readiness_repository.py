"""Append-only P9Q shadow-activation readiness repository."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_shadow_activation_readiness import (
    KisShadowActivationReadinessLineageRecord as LineageRow,
    KisShadowActivationReadinessRecord as ReadinessRow,
    KisShadowActivationReadinessReviewRecord as ReviewRow,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_repository import (
    ArmDryRunTransitionRepository,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_repository import (
    NewRolloutStartAuthorizationRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationTransitionEvidence,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_contracts import (
    ShadowActivationReadinessContractError,
    assert_shadow_activation_readiness_persistable,
    assert_shadow_activation_ready_candidate,
    build_shadow_activation_readiness_lineage,
    build_shadow_activation_readiness_observation,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
    ShadowActivationReadinessEvidence,
    ShadowActivationReadinessLineageEntry,
    ShadowActivationReadinessPersistenceReceipt,
    ShadowActivationReadinessReview,
    ShadowActivationReadinessReviewDecision,
    ShadowActivationReadinessStatus,
    StoredShadowActivationReadiness,
    shadow_activation_readiness_columns,
    shadow_activation_readiness_false_flags,
    shadow_activation_readiness_from_storage_payload,
    shadow_activation_readiness_lineage_columns,
    shadow_activation_readiness_review_fingerprint,
    shadow_activation_readiness_storage_payload,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_review_rules import (
    ShadowActivationReadinessReviewPolicy,
    derive_shadow_activation_readiness_status,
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


class ShadowActivationReadinessRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P9Q readiness rows."""


class ShadowActivationReadinessRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_shadow_activation_readiness(
        self,
        evidence: ShadowActivationReadinessEvidence,
        *,
        lineage: list[ShadowActivationReadinessLineageEntry],
        now: datetime,
    ) -> ShadowActivationReadinessPersistenceReceipt:
        _aware(now)
        assert_shadow_activation_readiness_persistable(evidence)
        self._assert_lineage_consistent(evidence, lineage)
        existing = await self._readiness_row(evidence.readiness_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise ShadowActivationReadinessRepositoryError(
                    "P9Q_READINESS_FINGERPRINT_CONFLICT"
                )
            return ShadowActivationReadinessPersistenceReceipt(
                readiness_id=evidence.readiness_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.readiness_status.value,
                lineage_row_count=len(await self._lineage_rows(evidence.readiness_id)),
                stored=False,
                idempotent=True,
            )

        self.session.add(
            ReadinessRow(
                evidence_json=shadow_activation_readiness_storage_payload(evidence),
                network_calls=evidence.network_calls,
                evaluated_at=evidence.evaluated_at,
                generated_at=evidence.generated_at,
                created_at=now,
                **shadow_activation_readiness_columns(evidence),
                **shadow_activation_readiness_false_flags(evidence),
            )
        )
        await self.session.flush()
        for entry in lineage:
            self.session.add(
                LineageRow(
                    readiness_id=evidence.readiness_id,
                    created_at=now,
                    **shadow_activation_readiness_lineage_columns(entry),
                )
            )
        await self.session.flush()
        return ShadowActivationReadinessPersistenceReceipt(
            readiness_id=evidence.readiness_id,
            output_fingerprint=evidence.output_fingerprint,
            source_status=evidence.readiness_status.value,
            lineage_row_count=len(lineage),
            stored=True,
            idempotent=False,
        )

    async def get_shadow_activation_readiness(
        self,
        readiness_id: str,
        *,
        now: datetime,
        live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
        | None = None,
        current_source_gate: CandidateRankingRolloutGateEvidence | None = None,
        policy: ShadowActivationReadinessReviewPolicy | None = None,
    ) -> StoredShadowActivationReadiness | None:
        _aware(now)
        row = await self._readiness_row(readiness_id)
        if row is None:
            return None
        reviews = await self.list_shadow_activation_readiness_reviews(readiness_id)
        try:
            evidence = shadow_activation_readiness_from_storage_payload(
                dict(row.evidence_json)
            )
            assert_shadow_activation_readiness_persistable(evidence)
            columns = shadow_activation_readiness_columns(evidence)
            if any(getattr(row, key) != columns[key] for key in columns):
                raise ValueError("persisted readiness column mismatch")
            flags = shadow_activation_readiness_false_flags(evidence)
            if any(getattr(row, key) != flags[key] for key in flags):
                raise ValueError("persisted readiness flag mismatch")
            if row.network_calls != evidence.network_calls:
                raise ValueError("persisted readiness network_calls mismatch")
            if _as_kst(row.evaluated_at) != evidence.evaluated_at.astimezone(KST):
                raise ValueError("persisted evaluated_at mismatch")
            if _as_kst(row.generated_at) != evidence.generated_at.astimezone(KST):
                raise ValueError("persisted generated_at mismatch")
            lineage = self._lineage_from_rows(await self._lineage_rows(readiness_id))
            self._assert_lineage_consistent(evidence, lineage)
        except Exception as exc:
            raise ShadowActivationReadinessRepositoryError(
                "P9Q_READINESS_REPLAY_MISMATCH"
            ) from exc

        status = await self._evaluate_status(
            evidence,
            lineage,
            reviews,
            now=now,
            live_activation_lineage=live_activation_lineage,
            current_source_gate=current_source_gate,
            policy=policy,
        )
        return StoredShadowActivationReadiness(
            evidence=evidence,
            lineage=lineage,
            reviews=reviews,
            evidence_status=status,
            persisted_at=_as_kst(row.created_at),
        )

    async def list_shadow_activation_readiness(
        self,
        *,
        now: datetime,
        arm_dry_run_apply_id: str | None = None,
    ) -> list[StoredShadowActivationReadiness]:
        query = select(ReadinessRow).order_by(ReadinessRow.created_at, ReadinessRow.id)
        if arm_dry_run_apply_id is not None:
            query = query.where(ReadinessRow.arm_dry_run_apply_id == arm_dry_run_apply_id)
        rows = (await self.session.execute(query)).scalars().all()
        stored: list[StoredShadowActivationReadiness] = []
        for row in rows:
            item = await self.get_shadow_activation_readiness(
                row.readiness_id, now=now
            )
            if item is not None:
                stored.append(item)
        return stored

    async def record_shadow_activation_readiness_review(
        self,
        readiness_id: str,
        *,
        operator_name: str,
        decision: ShadowActivationReadinessReviewDecision | str,
        reason: str,
        now: datetime,
        live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
        | None = None,
        policy: ShadowActivationReadinessReviewPolicy | None = None,
    ) -> ShadowActivationReadinessReview:
        _aware(now)
        normalized = ShadowActivationReadinessReviewDecision(decision)
        payload = {
            "readiness_id": readiness_id,
            "operator_name": operator_name.strip(),
            "decision": normalized.value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        review = ShadowActivationReadinessReview(
            review_id="SARR-"
            + shadow_activation_readiness_review_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            stored = self._review_from_row(existing)
            if stored != review:
                raise ShadowActivationReadinessRepositoryError(
                    "P9Q_REVIEW_IDEMPOTENCY_CONFLICT"
                )
            return stored

        stored_readiness = await self.get_shadow_activation_readiness(
            readiness_id,
            now=now,
            live_activation_lineage=live_activation_lineage,
            policy=policy,
        )
        if stored_readiness is None:
            raise ShadowActivationReadinessRepositoryError("P9Q_READINESS_NOT_FOUND")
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

    async def list_shadow_activation_readiness_reviews(
        self, readiness_id: str
    ) -> list[ShadowActivationReadinessReview]:
        rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.readiness_id == readiness_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        return [self._review_from_row(row) for row in rows]

    async def assert_shadow_activation_ready_candidate(
        self,
        readiness_id: str,
        *,
        now: datetime,
        live_activation_lineage: list[RankingRolloutActivationTransitionEvidence],
        policy: ShadowActivationReadinessReviewPolicy | None = None,
    ) -> StoredShadowActivationReadiness:
        stored = await self.get_shadow_activation_readiness(
            readiness_id,
            now=now,
            live_activation_lineage=live_activation_lineage,
            policy=policy,
        )
        if stored is None:
            raise ShadowActivationReadinessRepositoryError("P9Q_READINESS_NOT_FOUND")
        assert_shadow_activation_ready_candidate(stored)
        return stored

    async def _evaluate_status(
        self,
        evidence: ShadowActivationReadinessEvidence,
        lineage: list[ShadowActivationReadinessLineageEntry],
        reviews: list[ShadowActivationReadinessReview],
        *,
        now: datetime,
        live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
        | None,
        current_source_gate: CandidateRankingRolloutGateEvidence | None,
        policy: ShadowActivationReadinessReviewPolicy | None,
    ) -> ShadowActivationReadinessStatus:
        try:
            stored_arm = await ArmDryRunTransitionRepository(self.session).get_apply(
                evidence.arm_dry_run_apply_id, now=now
            )
        except Exception:
            stored_arm = None
        try:
            stored_authorization = await NewRolloutStartAuthorizationRepository(
                self.session
            ).get_authorization(
                evidence.new_rollout_start_authorization_id,
                now=now,
            )
        except Exception:
            stored_authorization = None
        observation, _codes, inspection = build_shadow_activation_readiness_observation(
            stored_arm,
            stored_authorization,
            live_activation_lineage or [],
            current_source_gate=current_source_gate,
        )
        if (
            stored_arm is not None
            and stored_authorization is not None
            and inspection.arm_transition is not None
            and inspection.observed_head == evidence.arm_dry_run_transition_id
        ):
            expected = build_shadow_activation_readiness_lineage(
                evidence,
                stored_arm=stored_arm,
                stored_authorization=stored_authorization,
                inspection=inspection,
            )
            if [
                shadow_activation_readiness_lineage_columns(item)
                for item in lineage
            ] != [
                shadow_activation_readiness_lineage_columns(item)
                for item in expected
            ]:
                raise ShadowActivationReadinessRepositoryError(
                    "P9Q_LINEAGE_REPLAY_MISMATCH"
                )
        return derive_shadow_activation_readiness_status(
            observation, reviews, policy=policy
        )

    def _assert_lineage_consistent(
        self,
        evidence: ShadowActivationReadinessEvidence,
        lineage: list[ShadowActivationReadinessLineageEntry],
    ) -> None:
        if [entry.sequence_index for entry in lineage] != list(range(len(lineage))):
            raise ShadowActivationReadinessRepositoryError("P9Q_LINEAGE_SEQUENCE_BROKEN")
        seen_types = [entry.lineage_type for entry in lineage]
        if len(set(seen_types)) != len(seen_types):
            raise ShadowActivationReadinessRepositoryError("P9Q_LINEAGE_TYPE_DUPLICATE")
        valid_ids = {
            evidence.arm_dry_run_apply_id,
            evidence.new_rollout_start_authorization_id,
            evidence.new_rollout_readiness_id,
            evidence.reset_apply_id,
            evidence.reset_authorization_id,
            evidence.rollback_close_id,
            evidence.confirm_authorization_id,
            evidence.confirm_candidate_id,
            evidence.rollback_apply_id,
            evidence.request_authorization_id,
            evidence.monitoring_candidate_id,
            evidence.summary_id,
            evidence.confirm_transition_id,
            evidence.reset_transition_id,
            evidence.arm_dry_run_transition_id,
            evidence.source_gate_id,
            evidence.adoption_id,
        }
        valid_ids.discard(None)
        for entry in lineage:
            if entry.lineage_id not in valid_ids:
                raise ShadowActivationReadinessRepositoryError(
                    "P9Q_LINEAGE_ID_UNKNOWN"
                )

    def _lineage_from_rows(
        self, rows: list[dict]
    ) -> list[ShadowActivationReadinessLineageEntry]:
        return [
            ShadowActivationReadinessLineageEntry(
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
    def _review_from_row(row: ReviewRow) -> ShadowActivationReadinessReview:
        return ShadowActivationReadinessReview(
            review_id=row.review_id,
            readiness_id=row.readiness_id,
            operator_name=row.operator_name,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )


async def derive_shadow_activation_readiness_status_from_repository(
    repository: ShadowActivationReadinessRepository,
    readiness_id: str,
    *,
    now: datetime,
    live_activation_lineage: list[RankingRolloutActivationTransitionEvidence],
) -> ShadowActivationReadinessStatus:
    stored = await repository.get_shadow_activation_readiness(
        readiness_id, now=now, live_activation_lineage=live_activation_lineage
    )
    if stored is None:
        raise ShadowActivationReadinessRepositoryError("P9Q_READINESS_NOT_FOUND")
    return stored.evidence_status


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ShadowActivationReadinessRepositoryError("P9Q_TIME_NOT_AWARE")
