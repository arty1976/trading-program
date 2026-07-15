"""Append-only P9U dual-write capture readiness repository with replay parity.

Reads never trust the stored readiness status column: the evidence JSON and the
denormalized columns are re-derived and re-fingerprinted, the stored lineage is
rebuilt and compared, the P9T source is *fresh-read* through its own repository with
the current live P8U journal, and only then is the current readiness status derived.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_shadow_dual_write_capture_readiness import (
    KisShadowDualWriteCaptureReadinessLineageRecord as LineageRow,
    KisShadowDualWriteCaptureReadinessRecord as ReadinessRow,
    KisShadowDualWriteCaptureReadinessReviewRecord as ReviewRow,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationTransitionEvidence,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_repository import (
    ShadowActivationTransitionRepository,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_contracts import (
    build_dual_write_capture_readiness_lineage,
    build_dual_write_capture_readiness_observation,
    assert_shadow_dual_write_capture_readiness_persistable,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    DualWriteCapturePrerequisites,
    ShadowDualWriteCaptureReadinessEvidence,
    ShadowDualWriteCaptureReadinessLineageEntry,
    ShadowDualWriteCaptureReadinessPersistenceReceipt,
    ShadowDualWriteCaptureReadinessReview,
    ShadowDualWriteCaptureReadinessReviewDecision,
    ShadowDualWriteCaptureReadinessStatus,
    StoredShadowDualWriteCaptureReadiness,
    shadow_dual_write_capture_readiness_columns,
    shadow_dual_write_capture_readiness_false_flags,
    shadow_dual_write_capture_readiness_from_storage_payload,
    shadow_dual_write_capture_readiness_lineage_columns,
    shadow_dual_write_capture_readiness_review_fingerprint,
    shadow_dual_write_capture_readiness_storage_payload,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_review_rules import (
    ShadowDualWriteCaptureReadinessReviewPolicy,
    derive_shadow_dual_write_capture_readiness_status,
)


KST = ZoneInfo("Asia/Seoul")

_LINEAGE_COLUMN_KEYS = (
    "sequence_index",
    "lineage_type",
    "lineage_id",
    "fingerprint",
    "previous_lineage_id",
    "schema_version",
)

_BLOCKED = (
    ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READINESS_BLOCKED
)


class ShadowDualWriteCaptureReadinessRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P9U rows."""


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class ShadowDualWriteCaptureReadinessRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_shadow_dual_write_capture_readiness(
        self,
        evidence: ShadowDualWriteCaptureReadinessEvidence,
        *,
        lineage: list[ShadowDualWriteCaptureReadinessLineageEntry],
        now: datetime,
    ) -> ShadowDualWriteCaptureReadinessPersistenceReceipt:
        _aware(now)
        assert_shadow_dual_write_capture_readiness_persistable(evidence)
        self._assert_lineage_consistent(evidence, lineage)

        existing = await self._readiness_row(evidence.readiness_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise ShadowDualWriteCaptureReadinessRepositoryError(
                    "P9U_READINESS_FINGERPRINT_CONFLICT"
                )
            return ShadowDualWriteCaptureReadinessPersistenceReceipt(
                readiness_id=evidence.readiness_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.readiness_status.value,
                lineage_row_count=len(await self._lineage_rows(evidence.readiness_id)),
                stored=False,
                idempotent=True,
            )

        self.session.add(
            ReadinessRow(
                evidence_json=shadow_dual_write_capture_readiness_storage_payload(
                    evidence
                ),
                network_calls=evidence.network_calls,
                evaluated_at=evidence.evaluated_at,
                generated_at=evidence.generated_at,
                created_at=now,
                **shadow_dual_write_capture_readiness_columns(evidence),
                **shadow_dual_write_capture_readiness_false_flags(evidence),
            )
        )
        await self.session.flush()
        for entry in lineage:
            self.session.add(
                LineageRow(
                    readiness_id=evidence.readiness_id,
                    created_at=now,
                    **shadow_dual_write_capture_readiness_lineage_columns(entry),
                )
            )
        await self.session.flush()
        return ShadowDualWriteCaptureReadinessPersistenceReceipt(
            readiness_id=evidence.readiness_id,
            output_fingerprint=evidence.output_fingerprint,
            source_status=evidence.readiness_status.value,
            lineage_row_count=len(lineage),
            stored=True,
            idempotent=False,
        )

    async def record_shadow_dual_write_capture_readiness_review(
        self,
        readiness_id: str,
        *,
        operator_principal_id: str,
        decision: ShadowDualWriteCaptureReadinessReviewDecision | str,
        reason: str,
        now: datetime,
        live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
        | None = None,
        prerequisites: DualWriteCapturePrerequisites | None = None,
        policy: ShadowDualWriteCaptureReadinessReviewPolicy | None = None,
    ) -> ShadowDualWriteCaptureReadinessReview:
        _aware(now)
        normalized = ShadowDualWriteCaptureReadinessReviewDecision(decision)
        payload = {
            "readiness_id": readiness_id,
            "operator_principal_id": operator_principal_id.strip(),
            "decision": normalized.value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        review = ShadowDualWriteCaptureReadinessReview(
            review_id="DCRR-"
            + shadow_dual_write_capture_readiness_review_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            return self._review_from_row(existing)

        # A conflicting duplicate -- same operator + decision + timestamp but a
        # different reason -- fails closed rather than silently appending.
        conflict = await self.session.scalar(
            select(ReviewRow).where(
                ReviewRow.readiness_id == readiness_id,
                ReviewRow.operator_principal_id == review.operator_principal_id,
                ReviewRow.decision == review.decision.value,
                ReviewRow.reviewed_at == review.reviewed_at,
            )
        )
        if conflict is not None and conflict.reason != review.reason:
            raise ShadowDualWriteCaptureReadinessRepositoryError(
                "P9U_REVIEW_CONFLICT"
            )

        stored = await self.get_shadow_dual_write_capture_readiness(
            readiness_id,
            now=now,
            live_activation_lineage=live_activation_lineage,
            prerequisites=prerequisites,
            policy=policy,
        )
        if stored is None:
            raise ShadowDualWriteCaptureReadinessRepositoryError(
                "P9U_READINESS_NOT_FOUND"
            )

        self.session.add(
            ReviewRow(
                review_id=review.review_id,
                readiness_id=readiness_id,
                operator_principal_id=review.operator_principal_id,
                decision=review.decision.value,
                reason=review.reason,
                reviewed_at=review.reviewed_at,
                created_at=now,
            )
        )
        await self.session.flush()
        return review

    async def get_shadow_dual_write_capture_readiness(
        self,
        readiness_id: str,
        *,
        now: datetime,
        live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
        | None = None,
        prerequisites: DualWriteCapturePrerequisites | None = None,
        current_source_gate=None,
        policy: ShadowDualWriteCaptureReadinessReviewPolicy | None = None,
    ) -> StoredShadowDualWriteCaptureReadiness | None:
        _aware(now)
        row = await self._readiness_row(readiness_id)
        if row is None:
            return None
        reviews = await self.list_shadow_dual_write_capture_readiness_reviews(
            readiness_id
        )

        try:
            evidence = shadow_dual_write_capture_readiness_from_storage_payload(
                dict(row.evidence_json)
            )
            assert_shadow_dual_write_capture_readiness_persistable(evidence)

            columns = shadow_dual_write_capture_readiness_columns(evidence)
            if any(getattr(row, key) != columns[key] for key in columns):
                raise ValueError("persisted readiness column mismatch")
            flags = shadow_dual_write_capture_readiness_false_flags(evidence)
            if any(getattr(row, key) != flags[key] for key in flags):
                raise ValueError("persisted false flag mismatch")
            if row.network_calls != evidence.network_calls:
                raise ValueError("persisted network_calls mismatch")
            if _as_kst(row.evaluated_at) != evidence.evaluated_at.astimezone(KST):
                raise ValueError("persisted evaluated_at mismatch")
            if _as_kst(row.generated_at) != evidence.generated_at.astimezone(KST):
                raise ValueError("persisted generated_at mismatch")

            rebuilt_lineage = build_dual_write_capture_readiness_lineage(evidence)
            if await self._lineage_rows(readiness_id) != [
                shadow_dual_write_capture_readiness_lineage_columns(entry)
                for entry in rebuilt_lineage
            ]:
                raise ValueError("persisted lineage column mismatch")
        except Exception as exc:
            raise ShadowDualWriteCaptureReadinessRepositoryError(
                "P9U_READINESS_REPLAY_MISMATCH"
            ) from exc

        status, source_close_status = await self._derive_current_status(
            evidence,
            reviews,
            now=now,
            live_activation_lineage=live_activation_lineage,
            prerequisites=prerequisites,
            current_source_gate=current_source_gate,
            policy=policy,
        )
        return StoredShadowDualWriteCaptureReadiness(
            evidence=evidence,
            lineage=rebuilt_lineage,
            reviews=reviews,
            evidence_status=status,
            persisted_at=_as_kst(row.created_at),
            source_close_status=source_close_status,
        )

    async def list_shadow_dual_write_capture_readiness(
        self,
        *,
        now: datetime,
        shadow_activation_apply_id: str | None = None,
        live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
        | None = None,
        prerequisites: DualWriteCapturePrerequisites | None = None,
        policy: ShadowDualWriteCaptureReadinessReviewPolicy | None = None,
    ) -> list[StoredShadowDualWriteCaptureReadiness]:
        query = select(ReadinessRow).order_by(ReadinessRow.created_at, ReadinessRow.id)
        if shadow_activation_apply_id is not None:
            query = query.where(
                ReadinessRow.shadow_activation_apply_id == shadow_activation_apply_id
            )
        rows = (await self.session.execute(query)).scalars().all()
        stored: list[StoredShadowDualWriteCaptureReadiness] = []
        for row in rows:
            item = await self.get_shadow_dual_write_capture_readiness(
                row.readiness_id,
                now=now,
                live_activation_lineage=live_activation_lineage,
                prerequisites=prerequisites,
                policy=policy,
            )
            if item is not None:
                stored.append(item)
        return stored

    async def list_shadow_dual_write_capture_readiness_reviews(
        self, readiness_id: str
    ) -> list[ShadowDualWriteCaptureReadinessReview]:
        rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.readiness_id == readiness_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        return [self._review_from_row(row) for row in rows]

    async def _derive_current_status(
        self,
        evidence: ShadowDualWriteCaptureReadinessEvidence,
        reviews: list[ShadowDualWriteCaptureReadinessReview],
        *,
        now: datetime,
        live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
        | None,
        prerequisites: DualWriteCapturePrerequisites | None,
        current_source_gate,
        policy: ShadowDualWriteCaptureReadinessReviewPolicy | None,
    ) -> tuple[ShadowDualWriteCaptureReadinessStatus, str | None]:
        try:
            stored_p9t = await ShadowActivationTransitionRepository(
                self.session
            ).get_shadow_activation_transition_apply(
                evidence.shadow_activation_apply_id,
                now=now,
                live_activation_lineage=live_activation_lineage,
            )
        except Exception:
            return _BLOCKED, None
        if stored_p9t is None:
            return _BLOCKED, None

        prereq = prerequisites or _prerequisites_from_evidence(evidence)
        try:
            observation, _codes = build_dual_write_capture_readiness_observation(
                stored_p9t, prereq, current_source_gate=current_source_gate
            )
        except Exception:
            return _BLOCKED, stored_p9t.evidence_status.value
        status = derive_shadow_dual_write_capture_readiness_status(
            observation, reviews, policy=policy
        )
        return status, stored_p9t.evidence_status.value

    def _assert_lineage_consistent(
        self,
        evidence: ShadowDualWriteCaptureReadinessEvidence,
        lineage: list[ShadowDualWriteCaptureReadinessLineageEntry],
    ) -> None:
        expected = build_dual_write_capture_readiness_lineage(evidence)
        if [item.model_dump(mode="json") for item in lineage] != [
            item.model_dump(mode="json") for item in expected
        ]:
            raise ShadowDualWriteCaptureReadinessRepositoryError(
                "P9U_LINEAGE_INCONSISTENT"
            )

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
        return [
            {key: getattr(row, key) for key in _LINEAGE_COLUMN_KEYS} for row in rows
        ]

    @staticmethod
    def _review_from_row(row: ReviewRow) -> ShadowDualWriteCaptureReadinessReview:
        return ShadowDualWriteCaptureReadinessReview(
            review_id=row.review_id,
            readiness_id=row.readiness_id,
            operator_principal_id=row.operator_principal_id,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )


def _prerequisites_from_evidence(
    evidence: ShadowDualWriteCaptureReadinessEvidence,
) -> DualWriteCapturePrerequisites | None:
    if (
        evidence.capture_policy_fingerprint is None
        or evidence.capture_bound_transition_id is None
        or evidence.capture_session_key is None
    ):
        return None
    return DualWriteCapturePrerequisites(
        shadow_output_schema_version=evidence.shadow_output_schema_version,
        capture_schema_version=evidence.capture_schema_version,
        comparison_schema_version=evidence.comparison_schema_version,
        capture_policy_fingerprint=evidence.capture_policy_fingerprint,
        bound_activation_transition_id=evidence.capture_bound_transition_id,
        bound_source_gate_id=evidence.source_gate_id,
        bound_adoption_id=evidence.adoption_id,
        bound_policy_fingerprint=evidence.policy_fingerprint,
        minimum_observation_count=evidence.minimum_observation_count,
        capture_session_key=evidence.capture_session_key,
    )


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ShadowDualWriteCaptureReadinessRepositoryError("P9U_TIME_NOT_AWARE")
