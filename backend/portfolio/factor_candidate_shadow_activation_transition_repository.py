"""Append-only P9T ACTIVATE_SHADOW transition repository with replay parity.

Reads never trust a stored status column: the evidence JSON, the denormalized
columns, the P8U lineage, the P9R SHAA lineage, and the governance proof are all
re-derived and re-fingerprinted, and P9Q/P9O/P9P are fresh-read, before a current
close status is derived.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_shadow_activation_transition import (
    KisShadowActivationAuthorizationLineageRecord as AuthLineageRow,
    KisShadowActivationGovernanceProofRecord as ProofRow,
    KisShadowActivationTransitionApplyRecord as ApplyRow,
    KisShadowActivationTransitionLineageRecord as LineageRow,
    KisShadowActivationTransitionReviewRecord as ReviewRow,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ShadowActivationTransitionApplyEvidence,
    ShadowActivationTransitionApplyStatus,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationTransitionEvidence,
    SingleOperatorTwoStepActivationProof,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    ShadowActivationAuthorizationAction,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
    ShadowActivationReadinessStatus,
    StoredShadowActivationReadiness,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_repository import (
    ShadowActivationReadinessRepository,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_contracts import (
    assert_authorization_lineage_valid,
    assert_authorization_snapshot_valid,
    assert_governance_proof_valid,
    assert_readiness_carry_through_valid,
    assert_shadow_activation_carry_through_complete,
    assert_shadow_activation_transition_persistable,
    assert_source_gate_binding_valid,
    assert_transition_lineage_valid,
    evaluate_live_activation,
    pre_apply_transition_lineage,
    readiness_source_snapshot,
    reconstruct_governance_proof,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_models import (
    SHADOW_ACTIVATION_CARRY_THROUGH_KEYS,
    ShadowActivationTransitionPersistenceReceipt,
    ShadowActivationTransitionReview,
    ShadowActivationTransitionReviewDecision,
    StoredShadowActivationTransitionApply,
    derive_authorization_snapshot_facts,
    shadow_activation_authorization_lineage_columns,
    shadow_activation_authorization_lineage_from_storage_payload,
    shadow_activation_governance_proof_columns,
    shadow_activation_source_gate_from_storage_payload,
    shadow_activation_transition_apply_columns,
    shadow_activation_transition_false_flags,
    shadow_activation_transition_from_storage_payload,
    shadow_activation_transition_lineage_columns,
    shadow_activation_transition_lineage_from_storage_payload,
    shadow_activation_transition_review_fingerprint,
    shadow_activation_transition_storage_payload,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_review_rules import (
    ShadowActivationTransitionReviewPolicy,
    derive_shadow_activation_close_status,
)


KST = ZoneInfo("Asia/Seoul")

_LINEAGE_COLUMN_KEYS = (
    "sequence_index",
    "transition_id",
    "schema_version",
    "previous_transition_id",
    "action",
    "from_state",
    "to_state",
    "output_mode",
    "source_gate_id",
    "source_gate_fingerprint",
    "adoption_id",
    "policy_fingerprint",
    "governance_mode",
    "governance_authorization_id",
    "governance_authorization_fingerprint",
    "acting_operator_principal_id",
    "initiate_action_id",
    "confirm_action_id",
    "governance_proof_fingerprint",
    "has_co_operator",
    "transition_fingerprint",
)

_AUTH_COLUMN_KEYS = (
    "sequence_index",
    "action_id",
    "previous_action_id",
    "action",
    "operator_principal_id",
    "operator_display_name",
    "reason",
    "readiness_id",
    "readiness_fingerprint",
    "observed_activation_head",
    "adoption_id",
    "source_gate_id",
    "source_gate_fingerprint",
    "policy_fingerprint",
    "designated_operator_principal_id",
    "minimum_confirmation_delay_seconds",
    "authorization_ttl_seconds",
    "action_fingerprint",
)

_PROOF_COLUMN_KEYS = (
    "governance_mode",
    "authorization_id",
    "authorization_fingerprint",
    "designated_operator_principal_id",
    "initiate_action_id",
    "initiate_action_fingerprint",
    "confirm_action_id",
    "confirm_action_fingerprint",
    "readiness_id",
    "readiness_fingerprint",
    "observed_activation_head",
    "adoption_id",
    "source_gate_id",
    "source_gate_fingerprint",
    "policy_fingerprint",
    "proof_fingerprint",
)


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class ShadowActivationTransitionRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P9T rows."""


class ShadowActivationTransitionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_shadow_activation_transition_apply(
        self,
        evidence: ShadowActivationTransitionApplyEvidence,
        *,
        transition_lineage: list[RankingRolloutActivationTransitionEvidence],
        authorization_lineage: list[ShadowActivationAuthorizationAction],
        source_gate: CandidateRankingRolloutGateEvidence | None,
        now: datetime,
    ) -> ShadowActivationTransitionPersistenceReceipt:
        _aware(now)
        assert_shadow_activation_transition_persistable(evidence)
        assert_shadow_activation_carry_through_complete(evidence)
        assert_transition_lineage_valid(evidence, transition_lineage)
        assert_authorization_lineage_valid(evidence, authorization_lineage)
        assert_source_gate_binding_valid(evidence, source_gate, transition_lineage)

        applied = (
            evidence.status
            is ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED
        )
        proof: SingleOperatorTwoStepActivationProof | None = None
        if applied:
            proof = reconstruct_governance_proof(evidence, authorization_lineage)
            assert_governance_proof_valid(evidence, proof, transition_lineage)

        stored_readiness = await self._load_readiness(
            evidence,
            transition_lineage=transition_lineage,
            now=evidence.evaluated_at,
        )
        assert_readiness_carry_through_valid(evidence, stored_readiness)
        assert_authorization_snapshot_valid(
            evidence,
            readiness_source_snapshot(stored_readiness),
            transition_lineage,
            authorization_lineage,
        )

        existing = await self._apply_row(evidence.apply_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise ShadowActivationTransitionRepositoryError(
                    "P9T_APPLY_FINGERPRINT_CONFLICT"
                )
            await self.get_shadow_activation_transition_apply(
                evidence.apply_id, now=now
            )
            return ShadowActivationTransitionPersistenceReceipt(
                apply_id=evidence.apply_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.status.value,
                transition_lineage_row_count=len(
                    await self._lineage_rows(evidence.apply_id)
                ),
                authorization_lineage_row_count=len(
                    await self._auth_rows(evidence.apply_id)
                ),
                governance_proof_stored=await self._proof_row(evidence.apply_id)
                is not None,
                stored=False,
                idempotent=True,
            )

        self.session.add(
            ApplyRow(
                evidence_json=shadow_activation_transition_storage_payload(evidence),
                source_gate_json=(
                    source_gate.model_dump(mode="json")
                    if source_gate is not None
                    else None
                ),
                network_calls=evidence.network_calls,
                evaluated_at=evidence.evaluated_at,
                applied_at=evidence.applied_at,
                generated_at=evidence.generated_at,
                created_at=now,
                **shadow_activation_transition_apply_columns(evidence),
                **shadow_activation_transition_false_flags(evidence),
            )
        )
        await self.session.flush()

        for transition in transition_lineage:
            self.session.add(
                LineageRow(
                    apply_id=evidence.apply_id,
                    transition_json=transition.model_dump(mode="json"),
                    created_at=now,
                    **shadow_activation_transition_lineage_columns(transition),
                )
            )
        for action in authorization_lineage:
            self.session.add(
                AuthLineageRow(
                    apply_id=evidence.apply_id,
                    action_json=action.model_dump(mode="json"),
                    created_at=now,
                    **shadow_activation_authorization_lineage_columns(action),
                )
            )
        if proof is not None:
            self.session.add(
                ProofRow(
                    apply_id=evidence.apply_id,
                    created_at=now,
                    **shadow_activation_governance_proof_columns(proof),
                )
            )
        await self.session.flush()
        return ShadowActivationTransitionPersistenceReceipt(
            apply_id=evidence.apply_id,
            output_fingerprint=evidence.output_fingerprint,
            source_status=evidence.status.value,
            transition_lineage_row_count=len(transition_lineage),
            authorization_lineage_row_count=len(authorization_lineage),
            governance_proof_stored=proof is not None,
            stored=True,
            idempotent=False,
        )

    async def record_shadow_activation_transition_review(
        self,
        apply_id: str,
        *,
        reviewer_principal_id: str,
        decision: ShadowActivationTransitionReviewDecision | str,
        reason: str,
        now: datetime,
        live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
        | None = None,
        policy: ShadowActivationTransitionReviewPolicy | None = None,
    ) -> ShadowActivationTransitionReview:
        _aware(now)
        normalized = ShadowActivationTransitionReviewDecision(decision)
        payload = {
            "apply_id": apply_id,
            "reviewer_principal_id": reviewer_principal_id.strip(),
            "decision": normalized.value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        review = ShadowActivationTransitionReview(
            review_id="SATR-"
            + shadow_activation_transition_review_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            return self._review_from_row(existing)

        stored = await self.get_shadow_activation_transition_apply(
            apply_id,
            now=now,
            live_activation_lineage=live_activation_lineage,
            policy=policy,
        )
        if stored is None:
            raise ShadowActivationTransitionRepositoryError("P9T_APPLY_NOT_FOUND")
        if (
            normalized is ShadowActivationTransitionReviewDecision.DISPUTE
            and not stored.evidence.activate_shadow_applied
        ):
            raise ShadowActivationTransitionRepositoryError(
                "P9T_ACTIVATE_SHADOW_NOT_APPLIED"
            )

        self.session.add(
            ReviewRow(
                review_id=review.review_id,
                apply_id=apply_id,
                reviewer_principal_id=review.reviewer_principal_id,
                decision=review.decision.value,
                reason=review.reason,
                reviewed_at=review.reviewed_at,
                created_at=now,
            )
        )
        await self.session.flush()
        return review

    async def get_shadow_activation_transition_apply(
        self,
        apply_id: str,
        *,
        now: datetime,
        live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
        | None = None,
        policy: ShadowActivationTransitionReviewPolicy | None = None,
    ) -> StoredShadowActivationTransitionApply | None:
        _aware(now)
        row = await self._apply_row(apply_id)
        if row is None:
            return None
        reviews = await self.list_shadow_activation_transition_reviews(apply_id)

        try:
            evidence = shadow_activation_transition_from_storage_payload(
                dict(row.evidence_json)
            )
            assert_shadow_activation_transition_persistable(evidence)
            assert_shadow_activation_carry_through_complete(evidence)

            columns = shadow_activation_transition_apply_columns(evidence)
            if any(getattr(row, key) != columns[key] for key in columns):
                raise ValueError("persisted apply column mismatch")
            flags = shadow_activation_transition_false_flags(evidence)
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
            for key in SHADOW_ACTIVATION_CARRY_THROUGH_KEYS:
                if getattr(row, key) != getattr(evidence, key):
                    raise ValueError(f"persisted carry-through mismatch: {key}")

            transition_lineage = [
                shadow_activation_transition_lineage_from_storage_payload(dict(item))
                for item in await self._lineage_json(apply_id)
            ]
            if await self._lineage_rows(apply_id) != [
                {
                    key: value
                    for key, value in shadow_activation_transition_lineage_columns(
                        item
                    ).items()
                    if key in _LINEAGE_COLUMN_KEYS
                }
                for item in transition_lineage
            ]:
                raise ValueError("persisted transition lineage column mismatch")

            authorization_lineage = [
                shadow_activation_authorization_lineage_from_storage_payload(dict(item))
                for item in await self._auth_json(apply_id)
            ]
            if await self._auth_rows(apply_id) != [
                {
                    key: value
                    for key, value in shadow_activation_authorization_lineage_columns(
                        item
                    ).items()
                    if key in _AUTH_COLUMN_KEYS
                }
                for item in authorization_lineage
            ]:
                raise ValueError("persisted authorization lineage column mismatch")

            assert_transition_lineage_valid(evidence, transition_lineage)
            assert_authorization_lineage_valid(evidence, authorization_lineage)

            source_gate = shadow_activation_source_gate_from_storage_payload(
                dict(row.source_gate_json) if row.source_gate_json is not None else None
            )
            assert_source_gate_binding_valid(evidence, source_gate, transition_lineage)

            proof: SingleOperatorTwoStepActivationProof | None = None
            proof_row = await self._proof_row(apply_id)
            applied = (
                evidence.status
                is ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED
            )
            if applied:
                if proof_row is None:
                    raise ValueError("stored governance proof missing")
                proof = reconstruct_governance_proof(evidence, authorization_lineage)
                stored_proof_columns = {
                    key: getattr(proof_row, key) for key in _PROOF_COLUMN_KEYS
                }
                expected = {
                    key: value
                    for key, value in shadow_activation_governance_proof_columns(
                        proof
                    ).items()
                    if key in _PROOF_COLUMN_KEYS
                }
                if stored_proof_columns != expected:
                    raise ValueError("persisted governance proof column mismatch")
                assert_governance_proof_valid(evidence, proof, transition_lineage)
            elif proof_row is not None:
                raise ValueError("blocked apply must not carry a governance proof")

            live, live_consistent = evaluate_live_activation(
                evidence, transition_lineage, live_activation_lineage
            )
        except Exception as exc:
            raise ShadowActivationTransitionRepositoryError(
                "P9T_APPLY_REPLAY_MISMATCH"
            ) from exc

        readiness_status: ShadowActivationReadinessStatus | None
        try:
            stored_readiness = await self._load_readiness(
                evidence, transition_lineage=transition_lineage, now=now
            )
            assert_readiness_carry_through_valid(evidence, stored_readiness)
            assert_authorization_snapshot_valid(
                evidence,
                readiness_source_snapshot(stored_readiness),
                transition_lineage,
                authorization_lineage,
            )
            readiness_status = stored_readiness.evidence_status
        except Exception:
            readiness_status = (
                ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READINESS_BLOCKED
            )

        authorization_facts = derive_authorization_snapshot_facts(
            evidence, authorization_lineage, now=now
        )
        status = derive_shadow_activation_close_status(
            evidence,
            reviews,
            readiness_current_status=readiness_status,
            authorization_revoked_after_apply=authorization_facts.revoked_after_apply,
            live_chain_consistent=live_consistent,
            policy=policy,
        )
        return StoredShadowActivationTransitionApply(
            evidence=evidence,
            transition_lineage=transition_lineage,
            authorization_lineage=authorization_lineage,
            governance_proof=proof,
            source_gate=source_gate,
            reviews=reviews,
            evidence_status=status,
            persisted_at=_as_kst(row.created_at),
            readiness_current_status=readiness_status,
            authorization=authorization_facts,
            live=live,
        )

    async def list_shadow_activation_transition_applies(
        self,
        *,
        now: datetime,
        authorization_id: str | None = None,
        live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
        | None = None,
        policy: ShadowActivationTransitionReviewPolicy | None = None,
    ) -> list[StoredShadowActivationTransitionApply]:
        query = select(ApplyRow).order_by(ApplyRow.created_at, ApplyRow.id)
        if authorization_id is not None:
            query = query.where(ApplyRow.authorization_id == authorization_id)
        rows = (await self.session.execute(query)).scalars().all()
        stored: list[StoredShadowActivationTransitionApply] = []
        for row in rows:
            item = await self.get_shadow_activation_transition_apply(
                row.apply_id,
                now=now,
                live_activation_lineage=live_activation_lineage,
                policy=policy,
            )
            if item is not None:
                stored.append(item)
        return stored

    async def list_shadow_activation_transition_reviews(
        self, apply_id: str
    ) -> list[ShadowActivationTransitionReview]:
        rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.apply_id == apply_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        return [self._review_from_row(row) for row in rows]

    async def _load_readiness(
        self,
        evidence: ShadowActivationTransitionApplyEvidence,
        *,
        transition_lineage: list[RankingRolloutActivationTransitionEvidence],
        now: datetime,
    ) -> StoredShadowActivationReadiness | None:
        return await ShadowActivationReadinessRepository(
            self.session
        ).get_shadow_activation_readiness(
            evidence.readiness_id,
            now=now,
            live_activation_lineage=pre_apply_transition_lineage(
                evidence, transition_lineage
            ),
        )

    async def _apply_row(self, apply_id: str) -> ApplyRow | None:
        return await self.session.scalar(
            select(ApplyRow).where(ApplyRow.apply_id == apply_id)
        )

    async def _proof_row(self, apply_id: str) -> ProofRow | None:
        return await self.session.scalar(
            select(ProofRow).where(ProofRow.apply_id == apply_id)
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
    def _review_from_row(row: ReviewRow) -> ShadowActivationTransitionReview:
        return ShadowActivationTransitionReview(
            review_id=row.review_id,
            apply_id=row.apply_id,
            reviewer_principal_id=row.reviewer_principal_id,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ShadowActivationTransitionRepositoryError("P9T_TIME_NOT_AWARE")
