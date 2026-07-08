"""Append-only P9E confirm transition repository with dual-lineage replay parity.

On write the repository stores the P9D ``CTAE`` apply evidence, the P8U ``CRAT``
transition chain that produced the ROLLED_BACK head, and the P9C ``CFAA``
authorization action chain that permitted it. On read it reconstructs all three
from the stored JSON, revalidates them, checks every denormalised column,
independently replays the P8U chain **from the stored lineage rows alone**, replays
the authorization chain, and re-verifies the whole rollback-chain carry-through
(``CFAE`` -> ``CRCC`` -> ``RTAE`` -> ``RRAE`` -> ``DMRC`` -> ``CDMS``). Any drift
fails closed.

Nothing here executes a system rollback, applies a P8U transition, or replaces the
production P5C candidate ranking.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_confirm_transition import (
    KisConfirmAuthorizationLineageRecord as AuthLineageRow,
    KisConfirmTransitionApplyRecord as ApplyRow,
    KisConfirmTransitionLineageRecord as LineageRow,
    KisConfirmTransitionReviewRecord as ReviewRow,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    ConfirmAuthorizationActionEvidence,
)
from backend.portfolio.factor_candidate_confirm_transition_models import (
    ConfirmTransitionApplyEvidence,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_contracts import (
    assert_apply_binding_valid,
    assert_carry_through_complete,
    assert_confirm_transition_persistable,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_models import (
    CARRY_THROUGH_KEYS,
    ConfirmTransitionPersistenceReceipt,
    ConfirmTransitionReview,
    ConfirmTransitionReviewDecision,
    StoredConfirmTransitionApply,
    confirm_authorization_lineage_columns,
    confirm_authorization_lineage_from_storage_payload,
    confirm_transition_apply_columns,
    confirm_transition_false_flags,
    confirm_transition_from_storage_payload,
    confirm_transition_lineage_columns,
    confirm_transition_lineage_from_storage_payload,
    confirm_transition_review_fingerprint,
    confirm_transition_storage_payload,
)
from backend.portfolio.factor_candidate_confirm_transition_review_rules import (
    ConfirmTransitionReviewPolicy,
    evaluate_confirm_transition_status,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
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

_AUTH_COLUMN_KEYS = (
    "sequence_index",
    "action_id",
    "previous_action_id",
    "confirm_candidate_id",
    "candidate_fingerprint",
    "action",
    "operator_name",
    "reason",
    "action_fingerprint",
)

_APPLIED_STATE = RankingRolloutActivationState.ROLLED_BACK.value
_APPLIED_OUTPUT_MODE = RankingRolloutOutputMode.NONE.value
_APPLIED_ACTION = RankingActivationAction.CONFIRM_ROLLBACK.value


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class ConfirmTransitionRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P9E confirm transition rows."""


class ConfirmTransitionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # -- writes -------------------------------------------------------------

    async def record_apply(
        self,
        evidence: ConfirmTransitionApplyEvidence,
        *,
        transition_lineage: list,
        authorization_lineage: list[ConfirmAuthorizationActionEvidence],
        now: datetime,
    ) -> ConfirmTransitionPersistenceReceipt:
        _aware(now)
        assert_confirm_transition_persistable(evidence)
        assert_apply_binding_valid(evidence, transition_lineage, authorization_lineage)

        existing = await self._apply_row(evidence.apply_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise ConfirmTransitionRepositoryError("P9E_APPLY_FINGERPRINT_CONFLICT")
            await self.get_apply(evidence.apply_id)
            return ConfirmTransitionPersistenceReceipt(
                apply_id=evidence.apply_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.status.value,
                transition_lineage_row_count=len(
                    await self._lineage_rows(evidence.apply_id)
                ),
                authorization_lineage_row_count=len(
                    await self._auth_rows(evidence.apply_id)
                ),
                stored=False,
                idempotent=True,
            )

        self.session.add(
            ApplyRow(
                evidence_json=confirm_transition_storage_payload(evidence),
                network_calls=evidence.network_calls,
                generated_at=evidence.generated_at,
                created_at=now,
                **confirm_transition_apply_columns(evidence),
                **confirm_transition_false_flags(evidence),
            )
        )
        await self.session.flush()
        for transition in transition_lineage:
            self.session.add(
                LineageRow(
                    apply_id=evidence.apply_id,
                    transition_json=transition.model_dump(mode="json"),
                    created_at=now,
                    **confirm_transition_lineage_columns(transition),
                )
            )
        for action in authorization_lineage:
            self.session.add(
                AuthLineageRow(
                    apply_id=evidence.apply_id,
                    action_json=action.model_dump(mode="json"),
                    created_at=now,
                    **confirm_authorization_lineage_columns(action),
                )
            )
        await self.session.flush()
        return ConfirmTransitionPersistenceReceipt(
            apply_id=evidence.apply_id,
            output_fingerprint=evidence.output_fingerprint,
            source_status=evidence.status.value,
            transition_lineage_row_count=len(transition_lineage),
            authorization_lineage_row_count=len(authorization_lineage),
            stored=True,
            idempotent=False,
        )

    async def record_review(
        self,
        apply_id: str,
        *,
        operator_name: str,
        decision: ConfirmTransitionReviewDecision | str,
        reason: str,
        now: datetime,
        policy: ConfirmTransitionReviewPolicy | None = None,
    ) -> ConfirmTransitionReview:
        _aware(now)
        normalized = ConfirmTransitionReviewDecision(decision)
        payload = {
            "apply_id": apply_id,
            "operator_name": operator_name.strip(),
            "decision": normalized.value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        review = ConfirmTransitionReview(
            review_id="CTRR-" + confirm_transition_review_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            return self._review_from_row(existing)

        stored = await self.get_apply(apply_id, policy=policy)
        if stored is None:
            raise ConfirmTransitionRepositoryError("P9E_APPLY_NOT_FOUND")
        # A DISPUTE is a post-close judgment: it needs a closed chain to contest.
        if (
            normalized is ConfirmTransitionReviewDecision.DISPUTE
            and not stored.evidence.transition_applied
        ):
            raise ConfirmTransitionRepositoryError("P9E_APPLY_NOT_APPLIED")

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
        return review

    # -- reads --------------------------------------------------------------

    async def get_apply(
        self,
        apply_id: str,
        *,
        policy: ConfirmTransitionReviewPolicy | None = None,
    ) -> StoredConfirmTransitionApply | None:
        row = await self._apply_row(apply_id)
        if row is None:
            return None
        reviews = await self.list_reviews(apply_id)
        try:
            evidence = confirm_transition_from_storage_payload(dict(row.evidence_json))
            assert_confirm_transition_persistable(evidence)
            assert_carry_through_complete(evidence)

            columns = confirm_transition_apply_columns(evidence)
            # SQLite hands back naive datetimes; compare that column tz-normalised.
            expires_at = columns.pop("authorization_expires_at")
            if any(getattr(row, key) != columns[key] for key in columns):
                raise ValueError("persisted apply column mismatch")
            if _as_kst(row.authorization_expires_at) != expires_at.astimezone(KST):
                raise ValueError("persisted authorization expiry mismatch")

            # The carry-through columns must agree with the reconstructed evidence.
            for key in CARRY_THROUGH_KEYS:
                if getattr(row, key) != getattr(evidence, key):
                    raise ValueError(f"persisted carry-through mismatch: {key}")

            lineage_rows = await self._lineage_rows(apply_id)
            transition_lineage = [
                confirm_transition_lineage_from_storage_payload(dict(item))
                for item in await self._lineage_json(apply_id)
            ]
            if lineage_rows != [
                confirm_transition_lineage_columns(t) for t in transition_lineage
            ]:
                raise ValueError("persisted transition lineage column mismatch")

            auth_rows = await self._auth_rows(apply_id)
            authorization_lineage = [
                confirm_authorization_lineage_from_storage_payload(dict(item))
                for item in await self._auth_json(apply_id)
            ]
            expected_auth = [
                {k: v for k, v in confirm_authorization_lineage_columns(a).items()
                 if k in _AUTH_COLUMN_KEYS}
                for a in authorization_lineage
            ]
            if auth_rows != expected_auth:
                raise ValueError("persisted authorization lineage column mismatch")

            # Independent replay of the P8U chain from the stored rows alone.
            self._assert_replay_parity(row, lineage_rows)
            # Both lineages plus the CRAT / FSA / CRRG binding, re-derived.
            assert_apply_binding_valid(
                evidence, transition_lineage, authorization_lineage
            )
            if _as_kst(row.generated_at) != evidence.generated_at.astimezone(KST):
                raise ValueError("persisted apply timestamp mismatch")
        except Exception as exc:
            raise ConfirmTransitionRepositoryError("P9E_APPLY_REPLAY_MISMATCH") from exc

        status = evaluate_confirm_transition_status(evidence, reviews, policy=policy)
        return StoredConfirmTransitionApply(
            evidence=evidence,
            transition_lineage=transition_lineage,
            authorization_lineage=authorization_lineage,
            reviews=reviews,
            evidence_status=status,
            persisted_at=_as_kst(row.created_at),
        )

    async def list_reviews(self, apply_id: str) -> list[ConfirmTransitionReview]:
        rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.apply_id == apply_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        return [self._review_from_row(row) for row in rows]

    async def list_applies_for_authorization(
        self,
        authorization_id: str,
        *,
        policy: ConfirmTransitionReviewPolicy | None = None,
    ) -> list[StoredConfirmTransitionApply]:
        rows = (
            await self.session.execute(
                select(ApplyRow)
                .where(ApplyRow.authorization_id == authorization_id)
                .order_by(ApplyRow.created_at, ApplyRow.id)
            )
        ).scalars().all()
        stored: list[StoredConfirmTransitionApply] = []
        for row in rows:
            item = await self.get_apply(row.apply_id, policy=policy)
            if item is not None:
                stored.append(item)
        return stored

    async def list_applies_for_summary(
        self,
        summary_id: str,
        *,
        policy: ConfirmTransitionReviewPolicy | None = None,
    ) -> list[StoredConfirmTransitionApply]:
        """Walk the whole rollback chain back to the P8X monitoring summary."""
        rows = (
            await self.session.execute(
                select(ApplyRow)
                .where(ApplyRow.summary_id == summary_id)
                .order_by(ApplyRow.created_at, ApplyRow.id)
            )
        ).scalars().all()
        stored: list[StoredConfirmTransitionApply] = []
        for row in rows:
            item = await self.get_apply(row.apply_id, policy=policy)
            if item is not None:
                stored.append(item)
        return stored

    # -- replay parity ------------------------------------------------------

    def _assert_replay_parity(self, row: ApplyRow, lineage_rows: list[dict]) -> None:
        if not lineage_rows:
            raise ValueError("stored transition lineage is empty")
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
            if row.resulting_output_mode != _APPLIED_OUTPUT_MODE:
                raise ValueError("replayed resulting output mode mismatch")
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

    async def _lineage_query(self, apply_id: str):
        return (
            await self.session.execute(
                select(LineageRow)
                .where(LineageRow.apply_id == apply_id)
                .order_by(LineageRow.sequence_index)
            )
        ).scalars().all()

    async def _lineage_rows(self, apply_id: str) -> list[dict]:
        rows = await self._lineage_query(apply_id)
        return [{key: getattr(row, key) for key in _LINEAGE_COLUMN_KEYS} for row in rows]

    async def _lineage_json(self, apply_id: str) -> list[dict]:
        return [row.transition_json for row in await self._lineage_query(apply_id)]

    async def _auth_query(self, apply_id: str):
        return (
            await self.session.execute(
                select(AuthLineageRow)
                .where(AuthLineageRow.apply_id == apply_id)
                .order_by(AuthLineageRow.sequence_index)
            )
        ).scalars().all()

    async def _auth_rows(self, apply_id: str) -> list[dict]:
        rows = await self._auth_query(apply_id)
        return [{key: getattr(row, key) for key in _AUTH_COLUMN_KEYS} for row in rows]

    async def _auth_json(self, apply_id: str) -> list[dict]:
        return [row.action_json for row in await self._auth_query(apply_id)]

    @staticmethod
    def _review_from_row(row: ReviewRow) -> ConfirmTransitionReview:
        return ConfirmTransitionReview(
            review_id=row.review_id,
            apply_id=row.apply_id,
            operator_name=row.operator_name,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ConfirmTransitionRepositoryError("P9E_TIME_NOT_AWARE")
