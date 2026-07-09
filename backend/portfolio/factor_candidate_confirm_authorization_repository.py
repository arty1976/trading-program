"""Append-only P9G rollback-authorization repository with lifecycle replay parity.

On write the repository stores the P9C ``CFAE`` evidence, its ``CFAA`` action
journal (flagging the post-evidence rows), and the P8U ``CRAT`` lineage it was
bound to. On read it reconstructs all three from the stored JSON, revalidates
them, checks every denormalised column, **independently replays the approval /
reject / withdraw lifecycle from the stored action rows alone**, re-derives the
snapshot prefix, and re-verifies the CRCC candidate binding and the CRAT / FSA /
CRRG activation binding. Any drift fails closed.

The post-evidence rows are the point of the phase: a WITHDRAW or REJECT recorded
after the authorization evidence was generated becomes an auditable fact rather
than something only P9A would notice at apply time.

Nothing here applies a P8U CONFIRM_ROLLBACK transition, executes a rollback, or
replaces the production P5C candidate ranking.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_confirm_rollback_authorization import (
    KisConfirmRollbackAuthorizationActionRecord as ActionRow,
    KisConfirmRollbackAuthorizationLineageRecord as LineageRow,
    KisConfirmRollbackAuthorizationRecord as AuthorizationRow,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationTransitionEvidence,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    REQUIRED_APPROVAL_COUNT,
    ConfirmRollbackAuthorizationEvidence,
    ConfirmAuthorizationActionEvidence,
    ConfirmAuthorizationLifecycle,
)
from backend.portfolio.factor_candidate_confirm_authorization_persistence_contracts import (
    assert_confirm_authorization_bindings,
    assert_confirm_authorization_persistable,
)
from backend.portfolio.factor_candidate_confirm_authorization_persistence_models import (
    ConfirmAuthorizationPersistenceReceipt,
    StoredConfirmAuthorization,
    build_snapshot,
    confirm_authorization_action_columns,
    confirm_authorization_action_from_storage_payload,
    confirm_authorization_columns,
    confirm_authorization_false_flags,
    confirm_authorization_from_storage_payload,
    confirm_authorization_lineage_columns,
    confirm_authorization_lineage_from_storage_payload,
    confirm_authorization_storage_payload,
)
from backend.portfolio.factor_candidate_confirm_authorization_review_rules import (
    evaluate_confirm_authorization_status,
)


KST = ZoneInfo("Asia/Seoul")

_ACTION_COLUMN_KEYS = (
    "sequence_index",
    "action_id",
    "previous_action_id",
    "confirm_candidate_id",
    "candidate_fingerprint",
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
    "adoption_id",
    "transition_fingerprint",
)


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


def _opt_kst(value: datetime | None) -> datetime | None:
    return None if value is None else _as_kst(value)


class ConfirmAuthorizationRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P9G authorization rows."""


class ConfirmAuthorizationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # -- writes -------------------------------------------------------------

    async def record_authorization(
        self,
        evidence: ConfirmRollbackAuthorizationEvidence,
        *,
        actions: list[ConfirmAuthorizationActionEvidence],
        activation_lineage: list[RankingRolloutActivationTransitionEvidence],
        now: datetime,
    ) -> ConfirmAuthorizationPersistenceReceipt:
        _aware(now)
        assert_confirm_authorization_persistable(evidence)
        prefix = assert_confirm_authorization_bindings(
            evidence, actions, activation_lineage
        )
        snapshot = build_snapshot(actions, prefix)

        existing = await self._authorization_row(evidence.authorization_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise ConfirmAuthorizationRepositoryError(
                    "P9G_AUTHORIZATION_FINGERPRINT_CONFLICT"
                )
            if existing.evidence_action_count != prefix:
                raise ConfirmAuthorizationRepositoryError("P9G_SNAPSHOT_PREFIX_CONFLICT")
            # The journal may have grown since the last record -- that growth is the
            # audit fact P9G exists to capture, so append the new rows rather than
            # refusing. The already-stored rows must be an exact prefix of what we
            # were handed.
            appended = await self._append_new_actions(evidence, actions, prefix, now=now)
            await self.get_authorization(evidence.authorization_id, now=now)
            return ConfirmAuthorizationPersistenceReceipt(
                authorization_id=evidence.authorization_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.status.value,
                action_row_count=len(actions),
                appended_action_count=appended,
                activation_lineage_row_count=len(activation_lineage),
                evidence_action_count=prefix,
                stored=False,
                idempotent=appended == 0,
            )

        self.session.add(
            AuthorizationRow(
                first_approved_at=evidence.first_approved_at,
                expires_at=evidence.expires_at,
                evidence_action_count=prefix,
                evidence_json=confirm_authorization_storage_payload(evidence),
                network_calls=evidence.network_calls,
                generated_at=evidence.generated_at,
                created_at=now,
                **confirm_authorization_columns(evidence),
                **confirm_authorization_false_flags(evidence),
            )
        )
        await self.session.flush()
        for index, action in enumerate(actions):
            self.session.add(
                ActionRow(
                    authorization_id=evidence.authorization_id,
                    action_json=action.model_dump(mode="json"),
                    created_at=now,
                    **confirm_authorization_action_columns(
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
                    **confirm_authorization_lineage_columns(transition),
                )
            )
        await self.session.flush()
        return ConfirmAuthorizationPersistenceReceipt(
            authorization_id=evidence.authorization_id,
            output_fingerprint=evidence.output_fingerprint,
            source_status=evidence.status.value,
            action_row_count=len(actions),
            appended_action_count=len(actions),
            activation_lineage_row_count=len(activation_lineage),
            evidence_action_count=prefix,
            stored=True,
            idempotent=False,
        )

    async def _append_new_actions(
        self,
        evidence: ConfirmRollbackAuthorizationEvidence,
        actions: list[ConfirmAuthorizationActionEvidence],
        prefix: int,
        *,
        now: datetime,
    ) -> int:
        stored_rows = await self._action_rows(evidence.authorization_id)
        if len(actions) < len(stored_rows):
            raise ConfirmAuthorizationRepositoryError("P9G_JOURNAL_SHRANK_SINCE_RECORD")
        for row, action in zip(stored_rows, actions):
            if row["action_id"] != action.action_id:
                raise ConfirmAuthorizationRepositoryError("P9G_JOURNAL_DIVERGED")
        appended = 0
        for index in range(len(stored_rows), len(actions)):
            action = actions[index]
            self.session.add(
                ActionRow(
                    authorization_id=evidence.authorization_id,
                    action_json=action.model_dump(mode="json"),
                    created_at=now,
                    **confirm_authorization_action_columns(
                        action, post_evidence=index >= prefix
                    ),
                )
            )
            appended += 1
        if appended:
            await self.session.flush()
        return appended

    # -- reads --------------------------------------------------------------

    async def get_authorization(
        self,
        authorization_id: str,
        *,
        now: datetime,
    ) -> StoredConfirmAuthorization | None:
        _aware(now)
        row = await self._authorization_row(authorization_id)
        if row is None:
            return None
        try:
            evidence = confirm_authorization_from_storage_payload(dict(row.evidence_json))
            assert_confirm_authorization_persistable(evidence)

            columns = confirm_authorization_columns(evidence)
            if any(getattr(row, key) != columns[key] for key in columns):
                raise ValueError("persisted authorization column mismatch")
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

            actions = [
                confirm_authorization_action_from_storage_payload(dict(item))
                for item in await self._action_json(authorization_id)
            ]
            activation_lineage = [
                confirm_authorization_lineage_from_storage_payload(dict(item))
                for item in await self._lineage_json(authorization_id)
            ]

            # Independent lifecycle replay from the stored action rows alone.
            prefix = self._assert_replay_parity(row, await self._action_rows(authorization_id))
            # Re-derive bindings and the snapshot from the reconstructed objects.
            contract_prefix = assert_confirm_authorization_bindings(
                evidence, actions, activation_lineage
            )
            if contract_prefix != prefix:
                raise ValueError("replayed snapshot prefix mismatch")

            # The snapshot's post-evidence facts are derived from the stored action
            # rows, never denormalised -- so the journal may keep growing.
            snapshot = build_snapshot(actions, prefix)
            if snapshot.evidence_action_count != row.evidence_action_count:
                raise ValueError("persisted snapshot prefix mismatch")

            if await self._lineage_rows(authorization_id) != [
                confirm_authorization_lineage_columns(t) for t in activation_lineage
            ]:
                raise ValueError("persisted activation lineage column mismatch")
            if _as_kst(row.generated_at) != evidence.generated_at.astimezone(KST):
                raise ValueError("persisted authorization timestamp mismatch")
        except Exception as exc:
            raise ConfirmAuthorizationRepositoryError(
                "P9G_AUTHORIZATION_REPLAY_MISMATCH"
            ) from exc

        status = evaluate_confirm_authorization_status(evidence, snapshot, now=now)
        return StoredConfirmAuthorization(
            evidence=evidence,
            actions=actions,
            activation_lineage=activation_lineage,
            snapshot=snapshot,
            evidence_status=status,
            persisted_at=_as_kst(row.created_at),
        )

    async def list_authorizations_for_candidate(
        self,
        confirm_candidate_id: str,
        *,
        now: datetime,
    ) -> list[StoredConfirmAuthorization]:
        rows = (
            await self.session.execute(
                select(AuthorizationRow)
                .where(AuthorizationRow.confirm_candidate_id == confirm_candidate_id)
                .order_by(AuthorizationRow.created_at, AuthorizationRow.id)
            )
        ).scalars().all()
        stored: list[StoredConfirmAuthorization] = []
        for row in rows:
            item = await self.get_authorization(row.authorization_id, now=now)
            if item is not None:
                stored.append(item)
        return stored

    async def list_revoked_authorizations(
        self, *, now: datetime
    ) -> list[StoredConfirmAuthorization]:
        """Audit query: every authorization revoked after its evidence was cut.

        Revocation is not denormalised on the authorization row -- it is a fact about
        the action rows -- so this selects the authorizations that own a
        ``post_evidence`` REJECT / WITHDRAW.
        """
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
        stored: list[StoredConfirmAuthorization] = []
        for row in rows:
            item = await self.get_authorization(row.authorization_id, now=now)
            if item is not None:
                stored.append(item)
        return stored

    # -- replay parity ------------------------------------------------------

    def _assert_replay_parity(self, row: AuthorizationRow, action_rows: list[dict]) -> int:
        """Replay the approve/reject/withdraw lifecycle from the stored rows alone."""
        # 1. Chain integrity over the whole journal.
        if [item["sequence_index"] for item in action_rows] != list(
            range(len(action_rows))
        ):
            raise ValueError("replayed action sequence mismatch")
        if action_rows and action_rows[0]["previous_action_id"] is not None:
            raise ValueError("replayed action root mismatch")
        for previous, current in zip(action_rows, action_rows[1:]):
            if current["previous_action_id"] != previous["action_id"]:
                raise ValueError("replayed action chain broken")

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

        prefix = row.evidence_action_count
        if prefix > len(action_rows):
            raise ValueError("replayed snapshot prefix out of range")

        # 2. Lifecycle replay of the prefix the evidence was cut from.
        approvers, rejected_by, withdrawn_by = _replay_prefix(action_rows[:prefix])
        if len(approvers) != row.approval_count:
            raise ValueError("replayed approval count mismatch")
        if rejected_by != row.rejected_by or withdrawn_by != row.withdrawn_by:
            raise ValueError("replayed terminal operator mismatch")
        if _lifecycle_of(approvers, rejected_by, withdrawn_by) != row.lifecycle:
            raise ValueError("replayed snapshot lifecycle mismatch")

        # 3. The post_evidence flag on each row must agree with the snapshot position.
        if any(item["post_evidence"] != (i >= prefix) for i, item in enumerate(action_rows)):
            raise ValueError("replayed post_evidence flag mismatch")
        return prefix

    # -- row helpers --------------------------------------------------------

    async def _authorization_row(self, authorization_id: str) -> AuthorizationRow | None:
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
        return ConfirmAuthorizationLifecycle.REJECTED.value
    if withdrawn_by is not None:
        return ConfirmAuthorizationLifecycle.WITHDRAWN.value
    if len(approvers) >= REQUIRED_APPROVAL_COUNT:
        return ConfirmAuthorizationLifecycle.AUTHORIZED.value
    if approvers:
        return ConfirmAuthorizationLifecycle.PARTIALLY_APPROVED.value
    return ConfirmAuthorizationLifecycle.PENDING.value


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ConfirmAuthorizationRepositoryError("P9G_TIME_NOT_AWARE")
