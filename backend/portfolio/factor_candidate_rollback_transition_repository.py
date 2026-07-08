"""Append-only P9B rollback transition repository with P8U replay parity.

On write the repository stores the P9A ``RTAE`` apply evidence, the P8U ``CRAT``
lineage chain it observed or extended, and (separately) P9B-native ``RTPE``
preflight records. On read it reconstructs the evidence and the lineage from the
stored JSON, revalidates both, checks every denormalised column, independently
replays the P8U chain **from the stored lineage rows alone** (sequence, previous
links, from/to continuity, head state), and re-verifies the RRAE / DMRC / CRAT
binding. Any drift fails closed.

Nothing here executes a system rollback, applies a further P8U transition, or
replaces the production P5C candidate ranking.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_rollback_transition import (
    KisRollbackConfirmCandidateRecord as ConfirmRow,
    KisRollbackTransitionApplyRecord as ApplyRow,
    KisRollbackTransitionLineageRecord as LineageRow,
    KisRollbackTransitionPreflightRecord as PreflightRow,
    KisRollbackTransitionReviewRecord as ReviewRow,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_rollback_transition_models import (
    RollbackTransitionApplyEvidence,
)
from backend.portfolio.factor_candidate_rollback_transition_persistence_contracts import (
    assert_apply_binding_valid,
    assert_confirm_candidate_safe,
    assert_preflight_persistable,
    assert_rollback_transition_persistable,
)
from backend.portfolio.factor_candidate_rollback_transition_persistence_models import (
    ConfirmRollbackReviewCandidate,
    PreflightPersistenceReceipt,
    RollbackTransitionApplyMode,
    RollbackTransitionPersistenceReceipt,
    RollbackTransitionPreflightEvidence,
    RollbackTransitionReview,
    RollbackTransitionReviewDecision,
    StoredRollbackTransitionApply,
    confirm_rollback_candidate_columns,
    rollback_transition_apply_columns,
    rollback_transition_false_flags,
    rollback_transition_from_storage_payload,
    rollback_transition_lineage_columns,
    rollback_transition_lineage_from_storage_payload,
    rollback_transition_preflight_columns,
    rollback_transition_review_fingerprint,
    rollback_transition_storage_payload,
)
from backend.portfolio.factor_candidate_rollback_transition_review_rules import (
    RollbackTransitionReviewPolicy,
    build_confirm_rollback_candidate,
    evaluate_rollback_transition_status,
)


KST = ZoneInfo("Asia/Seoul")

_LINEAGE_COLUMN_KEYS = (
    "sequence_index",
    "transition_id",
    "previous_transition_id",
    "action",
    "from_state",
    "to_state",
    "output_mode",
    "source_gate_id",
    "adoption_id",
    "transition_fingerprint",
)

_APPLIED_STATE = RankingRolloutActivationState.ROLLBACK_REQUESTED.value
_APPLIED_OUTPUT_MODE = RankingRolloutOutputMode.LEGACY_ONLY.value
_APPLIED_ACTION = RankingActivationAction.REQUEST_ROLLBACK.value


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class RollbackTransitionRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P9B rollback transition rows."""


class RollbackTransitionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # -- writes -------------------------------------------------------------

    async def record_apply(
        self,
        evidence: RollbackTransitionApplyEvidence,
        *,
        lineage: list[RankingRolloutActivationTransitionEvidence],
        apply_mode: RollbackTransitionApplyMode | str = RollbackTransitionApplyMode.APPLY,
        now: datetime,
    ) -> RollbackTransitionPersistenceReceipt:
        _aware(now)
        mode = RollbackTransitionApplyMode(apply_mode)
        assert_rollback_transition_persistable(evidence)
        if mode is RollbackTransitionApplyMode.PREFLIGHT and evidence.transition_applied:
            raise RollbackTransitionRepositoryError("P9B_PREFLIGHT_CANNOT_APPLY")
        assert_apply_binding_valid(evidence, lineage)

        existing = await self._apply_row(evidence.apply_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise RollbackTransitionRepositoryError("P9B_APPLY_FINGERPRINT_CONFLICT")
            await self.get_apply(evidence.apply_id)
            return RollbackTransitionPersistenceReceipt(
                apply_id=evidence.apply_id,
                output_fingerprint=evidence.output_fingerprint,
                apply_mode=RollbackTransitionApplyMode(existing.apply_mode),
                source_status=evidence.status.value,
                lineage_row_count=len(await self._lineage_rows(evidence.apply_id)),
                stored=False,
                idempotent=True,
            )

        self.session.add(
            ApplyRow(
                apply_mode=mode.value,
                evidence_json=rollback_transition_storage_payload(evidence),
                network_calls=evidence.network_calls,
                generated_at=evidence.generated_at,
                created_at=now,
                **rollback_transition_apply_columns(evidence),
                **rollback_transition_false_flags(evidence),
            )
        )
        await self.session.flush()
        for transition in lineage:
            self.session.add(
                LineageRow(
                    apply_id=evidence.apply_id,
                    transition_json=transition.model_dump(mode="json"),
                    created_at=now,
                    **rollback_transition_lineage_columns(transition),
                )
            )
        await self.session.flush()
        return RollbackTransitionPersistenceReceipt(
            apply_id=evidence.apply_id,
            output_fingerprint=evidence.output_fingerprint,
            apply_mode=mode,
            source_status=evidence.status.value,
            lineage_row_count=len(lineage),
            stored=True,
            idempotent=False,
        )

    async def record_preflight(
        self,
        evidence: RollbackTransitionPreflightEvidence,
        *,
        now: datetime,
    ) -> PreflightPersistenceReceipt:
        _aware(now)
        assert_preflight_persistable(evidence)
        existing = await self.session.scalar(
            select(PreflightRow).where(PreflightRow.preflight_id == evidence.preflight_id)
        )
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise RollbackTransitionRepositoryError(
                    "P9B_PREFLIGHT_FINGERPRINT_CONFLICT"
                )
            return PreflightPersistenceReceipt(
                preflight_id=evidence.preflight_id,
                output_fingerprint=evidence.output_fingerprint,
                outcome=evidence.outcome,
                stored=False,
                idempotent=True,
            )
        self.session.add(
            PreflightRow(
                evidence_json=evidence.model_dump(mode="json"),
                network_calls=evidence.network_calls,
                transition_applied=evidence.transition_applied,
                rollback_executed=evidence.rollback_executed,
                rollback_execution_allowed=evidence.rollback_execution_allowed,
                ranking_replacement_allowed=evidence.ranking_replacement_allowed,
                candidate_selection_replacement_allowed=(
                    evidence.candidate_selection_replacement_allowed
                ),
                generated_at=evidence.generated_at,
                created_at=now,
                **rollback_transition_preflight_columns(evidence),
            )
        )
        await self.session.flush()
        return PreflightPersistenceReceipt(
            preflight_id=evidence.preflight_id,
            output_fingerprint=evidence.output_fingerprint,
            outcome=evidence.outcome,
            stored=True,
            idempotent=False,
        )

    async def record_review(
        self,
        apply_id: str,
        *,
        operator_name: str,
        decision: RollbackTransitionReviewDecision | str,
        reason: str,
        now: datetime,
        policy: RollbackTransitionReviewPolicy | None = None,
    ) -> RollbackTransitionReview:
        _aware(now)
        normalized = RollbackTransitionReviewDecision(decision)
        payload = {
            "apply_id": apply_id,
            "operator_name": operator_name.strip(),
            "decision": normalized.value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        review = RollbackTransitionReview(
            review_id="RTRR-" + rollback_transition_review_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            return self._review_from_row(existing)

        stored = await self.get_apply(apply_id, policy=policy)
        if stored is None:
            raise RollbackTransitionRepositoryError("P9B_APPLY_NOT_FOUND")
        # CONFIRM / DISPUTE are post-apply judgments: they need an applied journal.
        if (
            normalized
            in (
                RollbackTransitionReviewDecision.CONFIRM,
                RollbackTransitionReviewDecision.DISPUTE,
            )
            and not stored.evidence.transition_applied
        ):
            raise RollbackTransitionRepositoryError("P9B_APPLY_NOT_APPLIED")

        self.session.add(
            ReviewRow(
                review_id=review.review_id,
                apply_id=apply_id,
                operator_name=review.operator_name,
                decision=review.decision.value,
                reason=review.reason,
                reviewed_at=review.reviewed_at,
                created_at=now,
            )
        )
        await self.session.flush()

        if normalized is RollbackTransitionReviewDecision.CONFIRM:
            candidate = build_confirm_rollback_candidate(
                stored.evidence,
                review,
                now=now,
                reviews=stored.reviews,
                policy=policy,
            )
            if candidate is not None:
                await self._record_confirm_candidate(candidate, now=now)
        return review

    async def _record_confirm_candidate(
        self,
        candidate: ConfirmRollbackReviewCandidate,
        *,
        now: datetime,
    ) -> None:
        assert_confirm_candidate_safe(candidate)
        existing = await self.session.scalar(
            select(ConfirmRow).where(
                ConfirmRow.confirm_candidate_id == candidate.confirm_candidate_id
            )
        )
        if existing is not None:
            return
        self.session.add(
            ConfirmRow(
                created_at=now,
                generated_at=candidate.generated_at,
                **confirm_rollback_candidate_columns(candidate),
            )
        )
        await self.session.flush()

    # -- reads --------------------------------------------------------------

    async def get_apply(
        self,
        apply_id: str,
        *,
        policy: RollbackTransitionReviewPolicy | None = None,
    ) -> StoredRollbackTransitionApply | None:
        row = await self._apply_row(apply_id)
        if row is None:
            return None
        reviews = await self.list_reviews(apply_id)
        candidates = await self.list_confirm_candidates(apply_id)
        try:
            evidence = rollback_transition_from_storage_payload(dict(row.evidence_json))
            assert_rollback_transition_persistable(evidence)
            columns = rollback_transition_apply_columns(evidence)
            # SQLite hands back naive datetimes; compare that column tz-normalised.
            expires_at = columns.pop("authorization_expires_at")
            if any(getattr(row, key) != columns[key] for key in columns):
                raise ValueError("persisted apply column mismatch")
            if _as_kst(row.authorization_expires_at) != expires_at.astimezone(KST):
                raise ValueError("persisted authorization expiry mismatch")

            lineage_rows = await self._lineage_rows(apply_id)
            lineage = [
                rollback_transition_lineage_from_storage_payload(dict(item))
                for item in await self._lineage_json(apply_id)
            ]
            expected = [rollback_transition_lineage_columns(t) for t in lineage]
            if lineage_rows != expected:
                raise ValueError("persisted lineage column mismatch")

            # Independent replay of the P8U chain from the stored rows alone.
            self._assert_replay_parity(row, lineage_rows)
            # RRAE / DMRC / CRAT binding, re-derived from the reconstructed chain.
            assert_apply_binding_valid(evidence, lineage)
            if evidence.authorization_id != row.authorization_id:
                raise ValueError("persisted authorization binding mismatch")
            if evidence.candidate_id != row.candidate_id:
                raise ValueError("persisted candidate binding mismatch")

            for candidate in candidates:
                assert_confirm_candidate_safe(candidate)
                if candidate.apply_id != apply_id:
                    raise ValueError("confirm candidate apply mismatch")
            if _as_kst(row.generated_at) != evidence.generated_at.astimezone(KST):
                raise ValueError("persisted apply timestamp mismatch")
        except Exception as exc:
            raise RollbackTransitionRepositoryError("P9B_APPLY_REPLAY_MISMATCH") from exc

        status = evaluate_rollback_transition_status(evidence, reviews, policy=policy)
        return StoredRollbackTransitionApply(
            evidence=evidence,
            apply_mode=RollbackTransitionApplyMode(row.apply_mode),
            lineage=lineage,
            reviews=reviews,
            confirm_candidates=candidates,
            evidence_status=status,
            persisted_at=_as_kst(row.created_at),
        )

    async def get_preflight(
        self, preflight_id: str
    ) -> RollbackTransitionPreflightEvidence | None:
        row = await self.session.scalar(
            select(PreflightRow).where(PreflightRow.preflight_id == preflight_id)
        )
        if row is None:
            return None
        try:
            evidence = RollbackTransitionPreflightEvidence.model_validate(
                dict(row.evidence_json)
            )
            assert_preflight_persistable(evidence)
            columns = rollback_transition_preflight_columns(evidence)
            if any(getattr(row, key) != columns[key] for key in columns):
                raise ValueError("persisted preflight column mismatch")
        except Exception as exc:
            raise RollbackTransitionRepositoryError(
                "P9B_PREFLIGHT_REPLAY_MISMATCH"
            ) from exc
        return evidence

    async def list_reviews(self, apply_id: str) -> list[RollbackTransitionReview]:
        rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.apply_id == apply_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        return [self._review_from_row(row) for row in rows]

    async def list_confirm_candidates(
        self, apply_id: str
    ) -> list[ConfirmRollbackReviewCandidate]:
        rows = (
            await self.session.execute(
                select(ConfirmRow)
                .where(ConfirmRow.apply_id == apply_id)
                .order_by(ConfirmRow.generated_at, ConfirmRow.id)
            )
        ).scalars().all()
        return [self._candidate_from_row(row) for row in rows]

    async def list_applies_for_authorization(
        self,
        authorization_id: str,
        *,
        policy: RollbackTransitionReviewPolicy | None = None,
    ) -> list[StoredRollbackTransitionApply]:
        rows = (
            await self.session.execute(
                select(ApplyRow)
                .where(ApplyRow.authorization_id == authorization_id)
                .order_by(ApplyRow.created_at, ApplyRow.id)
            )
        ).scalars().all()
        stored: list[StoredRollbackTransitionApply] = []
        for row in rows:
            item = await self.get_apply(row.apply_id, policy=policy)
            if item is not None:
                stored.append(item)
        return stored

    async def list_preflights_for_authorization(
        self, authorization_id: str
    ) -> list[RollbackTransitionPreflightEvidence]:
        rows = (
            await self.session.execute(
                select(PreflightRow)
                .where(PreflightRow.authorization_id == authorization_id)
                .order_by(PreflightRow.created_at, PreflightRow.id)
            )
        ).scalars().all()
        return [await self.get_preflight(row.preflight_id) for row in rows]

    # -- replay parity ------------------------------------------------------

    def _assert_replay_parity(self, row: ApplyRow, lineage_rows: list[dict]) -> None:
        if not lineage_rows:
            raise ValueError("stored lineage is empty")
        if [item["sequence_index"] for item in lineage_rows] != list(
            range(len(lineage_rows))
        ):
            raise ValueError("replayed lineage sequence mismatch")
        if lineage_rows[0]["previous_transition_id"] is not None:
            raise ValueError("replayed lineage root mismatch")
        for previous, current in zip(lineage_rows, lineage_rows[1:]):
            if current["previous_transition_id"] != previous["transition_id"]:
                raise ValueError("replayed lineage chain broken")
            if current["from_state"] != previous["to_state"]:
                raise ValueError("replayed lineage state discontinuity")

        head = lineage_rows[-1]
        if row.transition_applied:
            if head["transition_id"] != row.applied_transition_id:
                raise ValueError("replayed applied transition mismatch")
            if head["action"] != _APPLIED_ACTION:
                raise ValueError("replayed head action mismatch")
            if head["to_state"] != _APPLIED_STATE:
                raise ValueError("replayed head state mismatch")
            if head["output_mode"] != _APPLIED_OUTPUT_MODE:
                raise ValueError("replayed head output mode mismatch")
            if head["previous_transition_id"] != row.source_transition_id:
                raise ValueError("replayed source transition mismatch")
            if row.resulting_activation_state != _APPLIED_STATE:
                raise ValueError("replayed resulting state mismatch")
        else:
            if head["to_state"] != row.observed_activation_state:
                raise ValueError("replayed observed state mismatch")
            if head["output_mode"] != row.observed_output_mode:
                raise ValueError("replayed observed output mode mismatch")

    # -- row helpers --------------------------------------------------------

    async def _apply_row(self, apply_id: str) -> ApplyRow | None:
        return await self.session.scalar(
            select(ApplyRow).where(ApplyRow.apply_id == apply_id)
        )

    async def _lineage_rows(self, apply_id: str) -> list[dict]:
        rows = (
            await self.session.execute(
                select(LineageRow)
                .where(LineageRow.apply_id == apply_id)
                .order_by(LineageRow.sequence_index)
            )
        ).scalars().all()
        return [{key: getattr(row, key) for key in _LINEAGE_COLUMN_KEYS} for row in rows]

    async def _lineage_json(self, apply_id: str) -> list[dict]:
        rows = (
            await self.session.execute(
                select(LineageRow)
                .where(LineageRow.apply_id == apply_id)
                .order_by(LineageRow.sequence_index)
            )
        ).scalars().all()
        return [row.transition_json for row in rows]

    @staticmethod
    def _review_from_row(row: ReviewRow) -> RollbackTransitionReview:
        return RollbackTransitionReview(
            review_id=row.review_id,
            apply_id=row.apply_id,
            operator_name=row.operator_name,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )

    @staticmethod
    def _candidate_from_row(row: ConfirmRow) -> ConfirmRollbackReviewCandidate:
        return ConfirmRollbackReviewCandidate(
            confirm_candidate_id=row.confirm_candidate_id,
            apply_id=row.apply_id,
            authorization_id=row.authorization_id,
            monitoring_candidate_id=row.monitoring_candidate_id,
            summary_id=row.summary_id,
            source_transition_id=row.source_transition_id,
            adoption_id=row.adoption_id,
            source_gate_id=row.source_gate_id,
            confirm_review_id=row.confirm_review_id,
            operator_name=row.operator_name,
            reason_codes=list(row.reason_codes),
            generated_at=_as_kst(row.generated_at),
            output_fingerprint=row.output_fingerprint,
        )


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise RollbackTransitionRepositoryError("P9B_TIME_NOT_AWARE")
