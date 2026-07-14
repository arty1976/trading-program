"""Append-only P9O ARM_DRY_RUN transition repository with replay parity."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_arm_dry_run_transition import (
    KisArmDryRunAuthorizationLineageRecord as AuthLineageRow,
    KisArmDryRunTransitionApplyRecord as ApplyRow,
    KisArmDryRunTransitionLineageRecord as LineageRow,
    KisArmDryRunTransitionReviewRecord as ReviewRow,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_models import (
    ArmDryRunTransitionApplyEvidence,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_contracts import (
    assert_apply_binding_valid,
    assert_arm_dry_run_carry_through_complete,
    assert_arm_dry_run_transition_persistable,
    assert_authorization_snapshot_valid,
    assert_readiness_carry_through_valid,
    assert_source_gate_binding_valid,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_models import (
    ARM_DRY_RUN_CARRY_THROUGH_KEYS,
    ArmDryRunTransitionPersistenceReceipt,
    ArmDryRunTransitionReview,
    ArmDryRunTransitionReviewDecision,
    StoredArmDryRunTransitionApply,
    arm_dry_run_authorization_lineage_columns,
    arm_dry_run_authorization_lineage_from_storage_payload,
    arm_dry_run_source_gate_from_storage_payload,
    arm_dry_run_transition_apply_columns,
    arm_dry_run_transition_false_flags,
    arm_dry_run_transition_from_storage_payload,
    arm_dry_run_transition_lineage_columns,
    arm_dry_run_transition_lineage_from_storage_payload,
    arm_dry_run_transition_review_fingerprint,
    arm_dry_run_transition_storage_payload,
    authorization_revocation_after_apply,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_review_rules import (
    ArmDryRunTransitionReviewPolicy,
    evaluate_arm_dry_run_transition_status,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessStatus,
    StoredNewRolloutReadiness,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_repository import (
    NewRolloutReadinessRepository,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationActionEvidence,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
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
    "source_gate_fingerprint",
    "adoption_id",
    "policy_fingerprint",
    "transition_fingerprint",
)

_AUTH_COLUMN_KEYS = (
    "sequence_index",
    "action_id",
    "previous_action_id",
    "readiness_id",
    "readiness_fingerprint",
    "action",
    "operator_name",
    "reason",
    "action_fingerprint",
)

_ARM_DRY_RUN = RankingActivationAction.ARM_DRY_RUN.value
_RESET = RankingActivationAction.RESET.value
_DISABLED = RankingRolloutActivationState.DISABLED.value
_DRY_RUN_ARMED = RankingRolloutActivationState.DRY_RUN_ARMED.value
_NONE = RankingRolloutOutputMode.NONE.value
_DRY_RUN = RankingRolloutOutputMode.DRY_RUN.value


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class ArmDryRunTransitionRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P9O rows."""


class ArmDryRunTransitionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_apply(
        self,
        evidence: ArmDryRunTransitionApplyEvidence,
        *,
        transition_lineage: list[RankingRolloutActivationTransitionEvidence],
        authorization_lineage: list[NewRolloutStartAuthorizationActionEvidence],
        source_gate: CandidateRankingRolloutGateEvidence | None,
        now: datetime,
    ) -> ArmDryRunTransitionPersistenceReceipt:
        _aware(now)
        assert_arm_dry_run_transition_persistable(evidence)
        assert_apply_binding_valid(evidence, transition_lineage, authorization_lineage)
        assert_source_gate_binding_valid(evidence, source_gate, transition_lineage)
        stored_readiness = await self._load_readiness(
            evidence,
            transition_lineage=transition_lineage,
            now=evidence.evaluated_at,
        )
        assert_readiness_carry_through_valid(evidence, stored_readiness)
        assert_authorization_snapshot_valid(
            evidence,
            self._readiness_source_snapshot(stored_readiness),
            transition_lineage,
            authorization_lineage,
        )

        existing = await self._apply_row(evidence.apply_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise ArmDryRunTransitionRepositoryError(
                    "P9O_APPLY_FINGERPRINT_CONFLICT"
                )
            await self.get_apply(evidence.apply_id, now=now)
            return ArmDryRunTransitionPersistenceReceipt(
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
                evidence_json=arm_dry_run_transition_storage_payload(evidence),
                source_gate_json=(
                    source_gate.model_dump(mode="json") if source_gate is not None else None
                ),
                network_calls=evidence.network_calls,
                evaluated_at=evidence.evaluated_at,
                applied_at=evidence.applied_at,
                generated_at=evidence.generated_at,
                created_at=now,
                **arm_dry_run_transition_apply_columns(evidence),
                **arm_dry_run_transition_false_flags(evidence),
            )
        )
        await self.session.flush()
        for transition in transition_lineage:
            self.session.add(
                LineageRow(
                    apply_id=evidence.apply_id,
                    transition_json=transition.model_dump(mode="json"),
                    created_at=now,
                    **arm_dry_run_transition_lineage_columns(transition),
                )
            )
        for action in authorization_lineage:
            self.session.add(
                AuthLineageRow(
                    apply_id=evidence.apply_id,
                    action_json=action.model_dump(mode="json"),
                    created_at=now,
                    **arm_dry_run_authorization_lineage_columns(action),
                )
            )
        await self.session.flush()
        return ArmDryRunTransitionPersistenceReceipt(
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
        decision: ArmDryRunTransitionReviewDecision | str,
        reason: str,
        now: datetime,
        policy: ArmDryRunTransitionReviewPolicy | None = None,
    ) -> ArmDryRunTransitionReview:
        _aware(now)
        normalized = ArmDryRunTransitionReviewDecision(decision)
        payload = {
            "apply_id": apply_id,
            "operator_name": operator_name.strip(),
            "decision": normalized.value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        review = ArmDryRunTransitionReview(
            review_id="ADTR-" + arm_dry_run_transition_review_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            return self._review_from_row(existing)

        stored = await self.get_apply(apply_id, now=now, policy=policy)
        if stored is None:
            raise ArmDryRunTransitionRepositoryError("P9O_APPLY_NOT_FOUND")
        if (
            normalized is ArmDryRunTransitionReviewDecision.DISPUTE
            and not stored.evidence.transition_applied
        ):
            raise ArmDryRunTransitionRepositoryError("P9O_ARM_DRY_RUN_NOT_APPLIED")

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

    async def get_apply(
        self,
        apply_id: str,
        *,
        now: datetime,
        policy: ArmDryRunTransitionReviewPolicy | None = None,
    ) -> StoredArmDryRunTransitionApply | None:
        _aware(now)
        row = await self._apply_row(apply_id)
        if row is None:
            return None
        reviews = await self.list_reviews(apply_id)
        try:
            evidence = arm_dry_run_transition_from_storage_payload(
                dict(row.evidence_json)
            )
            assert_arm_dry_run_transition_persistable(evidence)
            assert_arm_dry_run_carry_through_complete(evidence)

            columns = arm_dry_run_transition_apply_columns(evidence)
            if any(getattr(row, key) != columns[key] for key in columns):
                raise ValueError("persisted apply column mismatch")
            flags = arm_dry_run_transition_false_flags(evidence)
            if any(getattr(row, key) != flags[key] for key in flags):
                raise ValueError("persisted false flag mismatch")
            if row.network_calls != evidence.network_calls:
                raise ValueError("persisted network_calls mismatch")
            if _as_kst(row.evaluated_at) != evidence.evaluated_at.astimezone(KST):
                raise ValueError("persisted evaluated_at mismatch")
            if evidence.applied_at is None:
                if row.applied_at is not None:
                    raise ValueError("persisted applied_at mismatch")
            elif _as_kst(row.applied_at) != evidence.applied_at.astimezone(KST):
                raise ValueError("persisted applied_at mismatch")
            if _as_kst(row.generated_at) != evidence.generated_at.astimezone(KST):
                raise ValueError("persisted generated_at mismatch")
            for key in ARM_DRY_RUN_CARRY_THROUGH_KEYS:
                if getattr(row, key) != getattr(evidence, key):
                    raise ValueError(f"persisted carry-through mismatch: {key}")

            lineage_rows = await self._lineage_rows(apply_id)
            transition_lineage = [
                arm_dry_run_transition_lineage_from_storage_payload(dict(item))
                for item in await self._lineage_json(apply_id)
            ]
            if lineage_rows != [
                arm_dry_run_transition_lineage_columns(t) for t in transition_lineage
            ]:
                raise ValueError("persisted transition lineage column mismatch")

            auth_rows = await self._auth_rows(apply_id)
            authorization_lineage = [
                arm_dry_run_authorization_lineage_from_storage_payload(dict(item))
                for item in await self._auth_json(apply_id)
            ]
            expected_auth = [
                {
                    k: v
                    for k, v in arm_dry_run_authorization_lineage_columns(a).items()
                    if k in _AUTH_COLUMN_KEYS
                }
                for a in authorization_lineage
            ]
            if auth_rows != expected_auth:
                raise ValueError("persisted authorization lineage column mismatch")

            source_gate = arm_dry_run_source_gate_from_storage_payload(
                dict(row.source_gate_json) if row.source_gate_json is not None else None
            )
            self._assert_replay_parity(row, lineage_rows)
            assert_apply_binding_valid(
                evidence, transition_lineage, authorization_lineage
            )
            assert_source_gate_binding_valid(evidence, source_gate, transition_lineage)
        except Exception as exc:
            raise ArmDryRunTransitionRepositoryError(
                "P9O_APPLY_REPLAY_MISMATCH"
            ) from exc

        readiness_status: NewRolloutReadinessStatus | None
        try:
            stored_readiness = await self._load_readiness(
                evidence,
                transition_lineage=transition_lineage,
                now=now,
            )
            assert_readiness_carry_through_valid(evidence, stored_readiness)
            assert_authorization_snapshot_valid(
                evidence,
                self._readiness_source_snapshot(stored_readiness),
                transition_lineage,
                authorization_lineage,
            )
            readiness_status = stored_readiness.evidence_status
        except Exception:
            readiness_status = NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_BLOCKED

        revoked, revoking_action_id, revoking_action_type = (
            authorization_revocation_after_apply(evidence, authorization_lineage)
        )
        status = evaluate_arm_dry_run_transition_status(
            evidence,
            reviews,
            readiness_current_status=readiness_status,
            authorization_revoked_after_apply=revoked,
            policy=policy,
        )
        return StoredArmDryRunTransitionApply(
            evidence=evidence,
            transition_lineage=transition_lineage,
            authorization_lineage=authorization_lineage,
            source_gate=source_gate,
            reviews=reviews,
            evidence_status=status,
            persisted_at=_as_kst(row.created_at),
            readiness_current_status=readiness_status,
            authorization_action_count=len(authorization_lineage),
            authorization_revoked_after_apply=revoked,
            revoking_action_id=revoking_action_id,
            revoking_action_type=revoking_action_type,
        )

    async def list_reviews(self, apply_id: str) -> list[ArmDryRunTransitionReview]:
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
        now: datetime,
        policy: ArmDryRunTransitionReviewPolicy | None = None,
    ) -> list[StoredArmDryRunTransitionApply]:
        rows = (
            await self.session.execute(
                select(ApplyRow)
                .where(ApplyRow.authorization_id == authorization_id)
                .order_by(ApplyRow.created_at, ApplyRow.id)
            )
        ).scalars().all()
        stored: list[StoredArmDryRunTransitionApply] = []
        for row in rows:
            item = await self.get_apply(row.apply_id, now=now, policy=policy)
            if item is not None:
                stored.append(item)
        return stored

    async def _load_readiness(
        self,
        evidence: ArmDryRunTransitionApplyEvidence,
        *,
        transition_lineage: list[RankingRolloutActivationTransitionEvidence],
        now: datetime,
    ) -> StoredNewRolloutReadiness | None:
        return await NewRolloutReadinessRepository(self.session).get_readiness(
            evidence.readiness_id,
            now=now,
            live_activation_lineage=self._pre_apply_lineage(evidence, transition_lineage),
        )

    @staticmethod
    def _readiness_source_snapshot(
        stored_readiness: StoredNewRolloutReadiness,
    ) -> StoredNewRolloutReadiness:
        return stored_readiness.model_copy(
            update={
                "evidence_status": NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE,
                "reviews": [],
            }
        )

    @staticmethod
    def _pre_apply_lineage(
        evidence: ArmDryRunTransitionApplyEvidence,
        transition_lineage: list[RankingRolloutActivationTransitionEvidence],
    ) -> list[RankingRolloutActivationTransitionEvidence]:
        if evidence.transition_applied:
            return transition_lineage[:-1]
        return transition_lineage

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
                raise ValueError("replayed ARM transition mismatch")
            if head["action"] != _ARM_DRY_RUN:
                raise ValueError("replayed ARM action mismatch")
            if head["from_state"] != _DISABLED or head["to_state"] != _DRY_RUN_ARMED:
                raise ValueError("replayed ARM state mismatch")
            if head["output_mode"] != _DRY_RUN:
                raise ValueError("replayed ARM output mismatch")
            if head["previous_transition_id"] != row.source_reset_transition_id:
                raise ValueError("replayed reset head mismatch")
            if len(lineage_rows) < 2:
                raise ValueError("replayed reset source missing")
            reset_head = lineage_rows[-2]
            if reset_head["transition_id"] != row.source_reset_transition_id:
                raise ValueError("replayed reset transition mismatch")
            if reset_head["action"] != _RESET:
                raise ValueError("replayed reset action mismatch")
            if reset_head["to_state"] != _DISABLED or reset_head["output_mode"] != _NONE:
                raise ValueError("replayed reset state mismatch")
            if reset_head["previous_transition_id"] != row.source_confirm_transition_id:
                raise ValueError("replayed confirm source mismatch")
        else:
            if head["to_state"] != row.observed_pre_apply_state:
                raise ValueError("replayed observed state mismatch")
            if head["output_mode"] != row.observed_pre_apply_output_mode:
                raise ValueError("replayed observed output mismatch")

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
    def _review_from_row(row: ReviewRow) -> ArmDryRunTransitionReview:
        return ArmDryRunTransitionReview(
            review_id=row.review_id,
            apply_id=row.apply_id,
            operator_name=row.operator_name,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ArmDryRunTransitionRepositoryError("P9O_TIME_NOT_AWARE")
