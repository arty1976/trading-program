"""Append-only P9P NSAE/NSAA authorization repository with replay parity."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_new_rollout_start_authorization import (
    KisNewRolloutStartAuthorizationActionRecord as ActionRow,
    KisNewRolloutStartAuthorizationActivationLineageRecord as LineageRow,
    KisNewRolloutStartAuthorizationRecord as AuthorizationRow,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_models import (
    ArmDryRunTransitionPersistenceStatus,
    StoredArmDryRunTransitionApply,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_repository import (
    ArmDryRunTransitionRepository,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    StoredNewRolloutReadiness,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_repository import (
    NewRolloutReadinessRepository,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    REQUIRED_APPROVAL_COUNT,
    NewRolloutStartAuthorizationActionEvidence,
    NewRolloutStartAuthorizationEvidence,
    NewRolloutStartAuthorizationLifecycle,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_persistence_contracts import (
    assert_consumed_apply_consistent,
    assert_new_rollout_start_authorization_bindings,
    assert_new_rollout_start_authorization_persistable,
    assert_p9l_readiness_carry_through_valid,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_persistence_models import (
    NewRolloutStartAuthorizationConsumptionAudit,
    NewRolloutStartAuthorizationPersistenceReceipt,
    StoredNewRolloutStartAuthorization,
    build_snapshot,
    new_rollout_start_authorization_action_columns,
    new_rollout_start_authorization_action_from_storage_payload,
    new_rollout_start_authorization_columns,
    new_rollout_start_authorization_false_flags,
    new_rollout_start_authorization_from_storage_payload,
    new_rollout_start_authorization_lineage_columns,
    new_rollout_start_authorization_lineage_from_storage_payload,
    new_rollout_start_authorization_storage_payload,
    revocation_around_apply,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_review_rules import (
    evaluate_new_rollout_start_authorization_status,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)


KST = ZoneInfo("Asia/Seoul")

_ACTION_COLUMN_KEYS = (
    "sequence_index",
    "action_id",
    "previous_action_id",
    "readiness_id",
    "readiness_fingerprint",
    "action",
    "operator_name",
    "reason",
    "action_fingerprint",
    "post_evidence",
)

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


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


def _opt_kst(value: datetime | None) -> datetime | None:
    return None if value is None else _as_kst(value)


class NewRolloutStartAuthorizationRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P9P authorization rows."""


class NewRolloutStartAuthorizationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_authorization(
        self,
        evidence: NewRolloutStartAuthorizationEvidence,
        *,
        actions: list[NewRolloutStartAuthorizationActionEvidence],
        activation_lineage: list[RankingRolloutActivationTransitionEvidence],
        stored_readiness: StoredNewRolloutReadiness | None,
        consumed_applies: list[StoredArmDryRunTransitionApply] | None = None,
        now: datetime,
    ) -> NewRolloutStartAuthorizationPersistenceReceipt:
        _aware(now)
        assert_new_rollout_start_authorization_persistable(evidence)
        assert_p9l_readiness_carry_through_valid(evidence, stored_readiness)
        for stored_apply in consumed_applies or []:
            assert_consumed_apply_consistent(evidence, stored_apply)
        prefix = assert_new_rollout_start_authorization_bindings(
            evidence, actions, activation_lineage
        )
        build_snapshot(actions, prefix)

        existing = await self._authorization_row(evidence.authorization_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise NewRolloutStartAuthorizationRepositoryError(
                    "P9P_AUTHORIZATION_FINGERPRINT_CONFLICT"
                )
            if existing.snapshot_prefix_length != prefix:
                raise NewRolloutStartAuthorizationRepositoryError(
                    "P9P_SNAPSHOT_PREFIX_CONFLICT"
                )
            await self._assert_existing_lineage_matches(
                evidence.authorization_id, activation_lineage
            )
            appended = await self._append_new_actions(evidence, actions, prefix, now=now)
            await self.get_authorization(evidence.authorization_id, now=now)
            return NewRolloutStartAuthorizationPersistenceReceipt(
                authorization_id=evidence.authorization_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.status.value,
                action_row_count=len(actions),
                appended_action_count=appended,
                activation_lineage_row_count=len(activation_lineage),
                snapshot_prefix_length=prefix,
                stored=False,
                idempotent=appended == 0,
            )

        self.session.add(
            AuthorizationRow(
                evaluated_at=evidence.evaluated_at,
                first_approved_at=evidence.first_approved_at,
                expires_at=evidence.expires_at,
                snapshot_prefix_length=prefix,
                evidence_json=new_rollout_start_authorization_storage_payload(evidence),
                network_calls=evidence.network_calls,
                generated_at=evidence.generated_at,
                created_at=now,
                **new_rollout_start_authorization_columns(evidence),
                **new_rollout_start_authorization_false_flags(evidence),
            )
        )
        await self.session.flush()
        for index, action in enumerate(actions):
            self.session.add(
                ActionRow(
                    authorization_id=evidence.authorization_id,
                    action_json=action.model_dump(mode="json"),
                    created_at=now,
                    **new_rollout_start_authorization_action_columns(
                        action, post_evidence=index >= prefix
                    ),
                )
            )
        for transition in activation_lineage:
            self.session.add(
                LineageRow(
                    authorization_id=evidence.authorization_id,
                    transition_json=transition.model_dump(mode="json"),
                    created_at=now,
                    **new_rollout_start_authorization_lineage_columns(transition),
                )
            )
        await self.session.flush()
        return NewRolloutStartAuthorizationPersistenceReceipt(
            authorization_id=evidence.authorization_id,
            output_fingerprint=evidence.output_fingerprint,
            source_status=evidence.status.value,
            action_row_count=len(actions),
            appended_action_count=len(actions),
            activation_lineage_row_count=len(activation_lineage),
            snapshot_prefix_length=prefix,
            stored=True,
            idempotent=False,
        )

    async def get_authorization(
        self,
        authorization_id: str,
        *,
        now: datetime,
    ) -> StoredNewRolloutStartAuthorization | None:
        _aware(now)
        row = await self._authorization_row(authorization_id)
        if row is None:
            return None
        try:
            evidence = new_rollout_start_authorization_from_storage_payload(
                dict(row.evidence_json)
            )
            assert_new_rollout_start_authorization_persistable(evidence)

            columns = new_rollout_start_authorization_columns(evidence)
            if any(getattr(row, key) != columns[key] for key in columns):
                raise ValueError("persisted authorization column mismatch")
            flags = new_rollout_start_authorization_false_flags(evidence)
            if any(getattr(row, key) != flags[key] for key in flags):
                raise ValueError("persisted false flag mismatch")
            if row.network_calls != evidence.network_calls:
                raise ValueError("persisted network_calls mismatch")
            if _as_kst(row.evaluated_at) != evidence.evaluated_at.astimezone(KST):
                raise ValueError("persisted evaluated_at mismatch")
            if _opt_kst(row.first_approved_at) != (
                evidence.first_approved_at.astimezone(KST)
                if evidence.first_approved_at
                else None
            ):
                raise ValueError("persisted first_approved_at mismatch")
            if _opt_kst(row.expires_at) != (
                evidence.expires_at.astimezone(KST) if evidence.expires_at else None
            ):
                raise ValueError("persisted expires_at mismatch")
            if _as_kst(row.generated_at) != evidence.generated_at.astimezone(KST):
                raise ValueError("persisted generated_at mismatch")

            actions = [
                new_rollout_start_authorization_action_from_storage_payload(dict(item))
                for item in await self._action_json(authorization_id)
            ]
            activation_lineage = [
                new_rollout_start_authorization_lineage_from_storage_payload(dict(item))
                for item in await self._lineage_json(authorization_id)
            ]

            prefix = self._assert_action_replay_parity(
                row, await self._action_rows(authorization_id)
            )
            contract_prefix = assert_new_rollout_start_authorization_bindings(
                evidence, actions, activation_lineage
            )
            if contract_prefix != prefix:
                raise ValueError("replayed snapshot prefix mismatch")
            snapshot = build_snapshot(actions, prefix)
            if snapshot.snapshot_prefix_length != row.snapshot_prefix_length:
                raise ValueError("persisted snapshot prefix mismatch")

            lineage_rows = await self._lineage_rows(authorization_id)
            if lineage_rows != [
                new_rollout_start_authorization_lineage_columns(t)
                for t in activation_lineage
            ]:
                raise ValueError("persisted activation lineage column mismatch")
        except Exception as exc:
            raise NewRolloutStartAuthorizationRepositoryError(
                "P9P_AUTHORIZATION_REPLAY_MISMATCH"
            ) from exc

        readiness_status: str | None = None
        try:
            stored_readiness = await NewRolloutReadinessRepository(
                self.session
            ).get_readiness(evidence.readiness_id, now=now)
            assert_p9l_readiness_carry_through_valid(evidence, stored_readiness)
            readiness_status = stored_readiness.evidence_status.value
        except Exception as exc:
            raise NewRolloutStartAuthorizationRepositoryError(
                "P9P_READINESS_REPLAY_MISMATCH"
            ) from exc

        consumption = await self._derive_consumption_audit(
            evidence, actions, now=now
        )
        status = evaluate_new_rollout_start_authorization_status(
            evidence, snapshot, now=now
        )
        return StoredNewRolloutStartAuthorization(
            evidence=evidence,
            actions=actions,
            activation_lineage=activation_lineage,
            snapshot=snapshot,
            evidence_status=status,
            persisted_at=_as_kst(row.created_at),
            readiness_current_status=readiness_status,
            consumption=consumption,
        )

    async def list_authorizations_for_readiness(
        self, readiness_id: str, *, now: datetime
    ) -> list[StoredNewRolloutStartAuthorization]:
        rows = (
            await self.session.execute(
                select(AuthorizationRow)
                .where(AuthorizationRow.readiness_id == readiness_id)
                .order_by(AuthorizationRow.created_at, AuthorizationRow.id)
            )
        ).scalars().all()
        stored: list[StoredNewRolloutStartAuthorization] = []
        for row in rows:
            item = await self.get_authorization(row.authorization_id, now=now)
            if item is not None:
                stored.append(item)
        return stored

    async def list_revoked_authorizations(
        self, *, now: datetime
    ) -> list[StoredNewRolloutStartAuthorization]:
        revoked = (
            select(ActionRow.authorization_id)
            .where(
                ActionRow.post_evidence.is_(True),
                ActionRow.action.in_(("REJECT", "WITHDRAW")),
            )
            .distinct()
        )
        rows = (
            await self.session.execute(
                select(AuthorizationRow)
                .where(AuthorizationRow.authorization_id.in_(revoked))
                .order_by(AuthorizationRow.created_at, AuthorizationRow.id)
            )
        ).scalars().all()
        stored: list[StoredNewRolloutStartAuthorization] = []
        for row in rows:
            item = await self.get_authorization(row.authorization_id, now=now)
            if item is not None:
                stored.append(item)
        return stored

    async def _append_new_actions(
        self,
        evidence: NewRolloutStartAuthorizationEvidence,
        actions: list[NewRolloutStartAuthorizationActionEvidence],
        prefix: int,
        *,
        now: datetime,
    ) -> int:
        stored_rows = await self._action_rows(evidence.authorization_id)
        if len(actions) < len(stored_rows):
            raise NewRolloutStartAuthorizationRepositoryError(
                "P9P_JOURNAL_SHRANK_SINCE_RECORD"
            )
        for row, action in zip(stored_rows, actions):
            if row["action_id"] != action.action_id:
                raise NewRolloutStartAuthorizationRepositoryError(
                    "P9P_JOURNAL_DIVERGED"
                )
        appended = 0
        for index in range(len(stored_rows), len(actions)):
            action = actions[index]
            self.session.add(
                ActionRow(
                    authorization_id=evidence.authorization_id,
                    action_json=action.model_dump(mode="json"),
                    created_at=now,
                    **new_rollout_start_authorization_action_columns(
                        action, post_evidence=index >= prefix
                    ),
                )
            )
            appended += 1
        if appended:
            await self.session.flush()
        return appended

    async def _derive_consumption_audit(
        self,
        evidence: NewRolloutStartAuthorizationEvidence,
        actions: list[NewRolloutStartAuthorizationActionEvidence],
        *,
        now: datetime,
    ) -> NewRolloutStartAuthorizationConsumptionAudit:
        try:
            applies = await ArmDryRunTransitionRepository(
                self.session
            ).list_applies_for_authorization(evidence.authorization_id, now=now)
        except Exception as exc:
            raise NewRolloutStartAuthorizationRepositoryError(
                "P9P_CONSUMPTION_REPLAY_MISMATCH"
            ) from exc
        if not applies:
            return NewRolloutStartAuthorizationConsumptionAudit()

        stored = next((item for item in applies if item.evidence.transition_applied), applies[0])
        try:
            assert_consumed_apply_consistent(evidence, stored)
        except Exception as exc:
            raise NewRolloutStartAuthorizationRepositoryError(
                "P9P_CONSUMED_APPLY_CARRY_THROUGH_MISMATCH"
            ) from exc
        apply = stored.evidence
        applied_at = apply.applied_at or apply.evaluated_at
        revoked_before, revoked_after = revocation_around_apply(
            actions, applied_at=applied_at
        )
        expired_before = evidence.expires_at is not None and applied_at > evidence.expires_at
        expired_after = (
            evidence.expires_at is not None
            and applied_at <= evidence.expires_at
            and now > evidence.expires_at
        )
        fingerprint_match = apply.authorization_fingerprint == evidence.output_fingerprint
        applier_ok = apply.applier_operator_name in evidence.approver_ids
        replay_clean = stored.evidence_status in (
            ArmDryRunTransitionPersistenceStatus.ARM_DRY_RUN_TRANSITION_CLOSED,
            ArmDryRunTransitionPersistenceStatus.ARM_DRY_RUN_CLOSE_DISPUTED,
        )
        applied_transition_ok = (
            apply.transition_applied
            and apply.applied_transition_id is not None
            and apply.applied_transition_id
            == (
                stored.transition_lineage[-1].transition_id
                if stored.transition_lineage
                else None
            )
            and stored.transition_lineage[-1].action is RankingActivationAction.ARM_DRY_RUN
            and stored.transition_lineage[-1].from_state
            is RankingRolloutActivationState.DISABLED
            and stored.transition_lineage[-1].to_state
            is RankingRolloutActivationState.DRY_RUN_ARMED
            and stored.transition_lineage[-1].output_mode is RankingRolloutOutputMode.DRY_RUN
        )
        valid = all(
            (
                replay_clean,
                applied_transition_ok,
                fingerprint_match,
                apply.readiness_id == evidence.readiness_id,
                apply.readiness_fingerprint == evidence.readiness_fingerprint,
                not expired_before,
                not revoked_before,
                applier_ok,
                apply.authorization_within_ttl,
                apply.authorization_still_authorized,
                apply.authorization_journal_replay_verified,
            )
        )
        invalid_reason = None
        if not valid:
            invalid_reason = "P9P_INVALID_CONSUMED_AUTHORIZATION"
        return NewRolloutStartAuthorizationConsumptionAudit(
            consumed_by_arm_dry_run_apply=bool(valid),
            consumed_apply_id=apply.apply_id,
            consumed_transition_id=apply.applied_transition_id,
            consumed_at=applied_at,
            p9o_status=stored.evidence_status.value,
            authorization_valid_at_apply=bool(valid),
            authorization_expired_before_apply=expired_before,
            authorization_expired_after_apply=expired_after,
            authorization_revoked_before_apply=revoked_before,
            authorization_revoked_after_apply=revoked_after,
            applier_was_authorized_approver=applier_ok,
            apply_authorization_fingerprint_match=fingerprint_match,
            apply_replay_clean=replay_clean,
            invalid_reason=invalid_reason,
        )

    async def _assert_existing_lineage_matches(
        self,
        authorization_id: str,
        activation_lineage: list[RankingRolloutActivationTransitionEvidence],
    ) -> None:
        expected = [
            new_rollout_start_authorization_lineage_columns(t)
            for t in activation_lineage
        ]
        if await self._lineage_rows(authorization_id) != expected:
            raise NewRolloutStartAuthorizationRepositoryError(
                "P9P_ACTIVATION_LINEAGE_CONFLICT"
            )

    def _assert_action_replay_parity(
        self, row: AuthorizationRow, action_rows: list[dict]
    ) -> int:
        if [item["sequence_index"] for item in action_rows] != list(
            range(len(action_rows))
        ):
            raise ValueError("replayed action sequence mismatch")
        if action_rows and action_rows[0]["previous_action_id"] is not None:
            raise ValueError("replayed action root mismatch")
        for previous, current in zip(action_rows, action_rows[1:]):
            if current["previous_action_id"] != previous["action_id"]:
                raise ValueError("replayed action chain broken")
            if (
                current["readiness_id"] != previous["readiness_id"]
                or current["readiness_fingerprint"]
                != previous["readiness_fingerprint"]
            ):
                raise ValueError("replayed action readiness binding broken")

        seen: list[str] = []
        terminal = False
        for item in action_rows:
            if terminal:
                raise ValueError("replayed action after terminal")
            if item["action"] == "APPROVE":
                if item["operator_name"] in seen:
                    raise ValueError("replayed duplicate approver")
                if len(seen) >= REQUIRED_APPROVAL_COUNT:
                    raise ValueError("replayed approve after authorized")
                seen.append(item["operator_name"])
            else:
                terminal = True

        prefix = row.snapshot_prefix_length
        if prefix > len(action_rows):
            raise ValueError("replayed snapshot prefix out of range")

        approvers, rejected_by, withdrawn_by = _replay_prefix(action_rows[:prefix])
        if sorted(set(approvers)) != sorted(row.approver_ids):
            raise ValueError("replayed approver set mismatch")
        if len(set(approvers)) != row.approval_count:
            raise ValueError("replayed approval count mismatch")
        if rejected_by != row.rejected_by or withdrawn_by != row.withdrawn_by:
            raise ValueError("replayed terminal operator mismatch")
        if _lifecycle_of(approvers, rejected_by, withdrawn_by) != row.lifecycle:
            raise ValueError("replayed snapshot lifecycle mismatch")
        if any(item["post_evidence"] != (i >= prefix) for i, item in enumerate(action_rows)):
            raise ValueError("replayed post_evidence flag mismatch")
        return prefix

    async def _authorization_row(
        self, authorization_id: str
    ) -> AuthorizationRow | None:
        return await self.session.scalar(
            select(AuthorizationRow).where(
                AuthorizationRow.authorization_id == authorization_id
            )
        )

    async def _action_query(self, authorization_id: str):
        return (
            await self.session.execute(
                select(ActionRow)
                .where(ActionRow.authorization_id == authorization_id)
                .order_by(ActionRow.sequence_index)
            )
        ).scalars().all()

    async def _action_rows(self, authorization_id: str) -> list[dict]:
        rows = await self._action_query(authorization_id)
        return [{key: getattr(row, key) for key in _ACTION_COLUMN_KEYS} for row in rows]

    async def _action_json(self, authorization_id: str) -> list[dict]:
        return [row.action_json for row in await self._action_query(authorization_id)]

    async def _lineage_query(self, authorization_id: str):
        return (
            await self.session.execute(
                select(LineageRow)
                .where(LineageRow.authorization_id == authorization_id)
                .order_by(LineageRow.sequence_index)
            )
        ).scalars().all()

    async def _lineage_rows(self, authorization_id: str) -> list[dict]:
        rows = await self._lineage_query(authorization_id)
        return [{key: getattr(row, key) for key in _LINEAGE_COLUMN_KEYS} for row in rows]

    async def _lineage_json(self, authorization_id: str) -> list[dict]:
        return [row.transition_json for row in await self._lineage_query(authorization_id)]


def _replay_prefix(rows: list[dict]) -> tuple[list[str], str | None, str | None]:
    approvers: list[str] = []
    rejected_by: str | None = None
    withdrawn_by: str | None = None
    for item in rows:
        if item["action"] == "APPROVE":
            approvers.append(item["operator_name"])
        elif item["action"] == "REJECT":
            rejected_by = item["operator_name"]
            break
        else:
            withdrawn_by = item["operator_name"]
            break
    return approvers, rejected_by, withdrawn_by


def _lifecycle_of(
    approvers: list[str], rejected_by: str | None, withdrawn_by: str | None
) -> str:
    if rejected_by is not None:
        return NewRolloutStartAuthorizationLifecycle.REJECTED.value
    if withdrawn_by is not None:
        return NewRolloutStartAuthorizationLifecycle.WITHDRAWN.value
    if len(set(approvers)) >= REQUIRED_APPROVAL_COUNT:
        return NewRolloutStartAuthorizationLifecycle.AUTHORIZED.value
    if approvers:
        return NewRolloutStartAuthorizationLifecycle.PARTIALLY_APPROVED.value
    return NewRolloutStartAuthorizationLifecycle.PENDING.value


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise NewRolloutStartAuthorizationRepositoryError("P9P_TIME_NOT_AWARE")
