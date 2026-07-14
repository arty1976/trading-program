"""Append-only hash-chained JSONL journal for P9R authorization actions.

Structural corruption (bad JSON, unsafe row, broken previous-action link, sequence
gap, duplicate action ID, conflicting duplicate fingerprint) raises on read. The
single-operator two-step rules (one INITIATE, one CONFIRM by the same principal,
after the cooldown, inside the TTL, with a stable P9Q/P8U/P8T binding) are checked
before every append *and* re-derived on replay as ``violations`` so a hand-edited
journal can only ever downgrade the derived status -- never authorize.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_shadow_activation_authorization_contracts import (
    assert_shadow_activation_authorization_action_safe,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    TERMINAL_LIFECYCLES,
    ShadowActivationAuthorizationAction,
    ShadowActivationAuthorizationActionType,
    ShadowActivationAuthorizationBinding,
    ShadowActivationAuthorizationLifecycle,
    ShadowActivationAuthorizationPolicy,
    authorization_expires_at,
    earliest_confirm_at,
)


class ShadowActivationAuthorizationManifestError(RuntimeError):
    """Raised when the P9R journal is unsafe, corrupt, or chain-broken."""


VIOLATION_DUPLICATE_INITIATE = "P9R_DUPLICATE_INITIATE"
VIOLATION_CONFIRM_WITHOUT_INITIATE = "P9R_CONFIRM_WITHOUT_INITIATE"
VIOLATION_DUPLICATE_CONFIRM = "P9R_DUPLICATE_CONFIRM"
VIOLATION_ACTION_AFTER_TERMINAL = "P9R_ACTION_AFTER_TERMINAL"
VIOLATION_PRINCIPAL_MISMATCH = "P9R_PRINCIPAL_MISMATCH"
VIOLATION_COOLDOWN_NOT_ELAPSED = "P9R_COOLDOWN_NOT_ELAPSED"
VIOLATION_TIMESTAMP_NOT_SEPARATED = "P9R_TIMESTAMP_NOT_SEPARATED"
VIOLATION_BINDING_DRIFT = "P9R_BINDING_DRIFT"
VIOLATION_POLICY_DRIFT = "P9R_POLICY_DRIFT"


class ShadowActivationAuthorizationJournalState(BaseModel):
    """Derived (non-persisted) state of one P9R authorization journal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    lifecycle: ShadowActivationAuthorizationLifecycle
    action_count: int
    last_action_id: str | None = None
    governance_policy: ShadowActivationAuthorizationPolicy | None = None
    binding: ShadowActivationAuthorizationBinding | None = None
    readiness_status: str | None = None
    initiated_by_principal_id: str | None = None
    initiated_at: datetime | None = None
    earliest_confirm_at: datetime | None = None
    expires_at: datetime | None = None
    confirmed_by_principal_id: str | None = None
    confirmed_at: datetime | None = None
    rejected_by_principal_id: str | None = None
    withdrawn_by_principal_id: str | None = None
    confirm_within_ttl: bool = True
    violations: list[str] = []
    transition_applied: bool = False
    activate_shadow_applied: bool = False
    ranking_replacement_blocked: bool = True
    order_path_blocked: bool = True

    @property
    def readiness_id(self) -> str | None:
        return self.binding.readiness_id if self.binding else None

    @property
    def readiness_fingerprint(self) -> str | None:
        return self.binding.readiness_fingerprint if self.binding else None

    @property
    def completed_confirmation_count(self) -> int:
        return (1 if self.initiated_at else 0) + (1 if self.confirmed_at else 0)


def _empty_state() -> ShadowActivationAuthorizationJournalState:
    return ShadowActivationAuthorizationJournalState(
        lifecycle=ShadowActivationAuthorizationLifecycle.PENDING,
        action_count=0,
    )


def read_shadow_activation_authorization_journal(
    path: str | Path,
) -> list[ShadowActivationAuthorizationAction]:
    target = Path(path)
    if not target.exists():
        return []
    actions: list[ShadowActivationAuthorizationAction] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document["shadow_activation_authorization_action"]
            action = ShadowActivationAuthorizationAction.model_validate(record)
        except Exception as exc:
            raise ShadowActivationAuthorizationManifestError("P9R_JOURNAL_CORRUPT") from exc
        try:
            assert_shadow_activation_authorization_action_safe(action)
        except Exception as exc:
            raise ShadowActivationAuthorizationManifestError("P9R_JOURNAL_UNSAFE") from exc
        if any(item.action_id == action.action_id for item in actions):
            raise ShadowActivationAuthorizationManifestError(
                "P9R_JOURNAL_DUPLICATE_ACTION"
            )
        _assert_chain_link(actions, action)
        actions.append(action)
    return actions


def derive_shadow_activation_authorization_state(
    actions: list[ShadowActivationAuthorizationAction],
) -> ShadowActivationAuthorizationJournalState:
    if not actions:
        return _empty_state()

    violations: list[str] = []
    policy = actions[0].governance_policy
    binding = actions[0].binding
    initiated_by: str | None = None
    initiated_at: datetime | None = None
    confirmed_by: str | None = None
    confirmed_at: datetime | None = None
    rejected_by: str | None = None
    withdrawn_by: str | None = None
    terminal = False

    for action in actions:
        operator = action.operator_action
        if terminal:
            violations.append(VIOLATION_ACTION_AFTER_TERMINAL)
            break
        if action.governance_policy != policy:
            violations.append(VIOLATION_POLICY_DRIFT)
        if action.binding != binding:
            violations.append(VIOLATION_BINDING_DRIFT)
        if (
            operator.operator_principal_id
            != policy.designated_operator_principal_id
        ):
            violations.append(VIOLATION_PRINCIPAL_MISMATCH)

        if operator.action is ShadowActivationAuthorizationActionType.INITIATE:
            if initiated_at is not None:
                violations.append(VIOLATION_DUPLICATE_INITIATE)
                continue
            initiated_by = operator.operator_principal_id
            initiated_at = operator.recorded_at
        elif operator.action is ShadowActivationAuthorizationActionType.CONFIRM:
            if initiated_at is None:
                violations.append(VIOLATION_CONFIRM_WITHOUT_INITIATE)
                continue
            if confirmed_at is not None:
                violations.append(VIOLATION_DUPLICATE_CONFIRM)
                continue
            if operator.operator_principal_id != initiated_by:
                violations.append(VIOLATION_PRINCIPAL_MISMATCH)
            if operator.recorded_at <= initiated_at:
                violations.append(VIOLATION_TIMESTAMP_NOT_SEPARATED)
            if operator.recorded_at < earliest_confirm_at(
                initiated_at, policy.minimum_confirmation_delay_seconds
            ):
                violations.append(VIOLATION_COOLDOWN_NOT_ELAPSED)
            confirmed_by = operator.operator_principal_id
            confirmed_at = operator.recorded_at
        elif operator.action is ShadowActivationAuthorizationActionType.REJECT:
            rejected_by = operator.operator_principal_id
            terminal = True
        else:
            withdrawn_by = operator.operator_principal_id
            terminal = True

    confirm_deadline = (
        authorization_expires_at(initiated_at, policy.authorization_ttl_seconds)
        if initiated_at is not None
        else None
    )
    confirm_within_ttl = not (
        confirmed_at is not None
        and confirm_deadline is not None
        and confirmed_at > confirm_deadline
    )

    if rejected_by is not None:
        lifecycle = ShadowActivationAuthorizationLifecycle.REJECTED
    elif withdrawn_by is not None:
        lifecycle = ShadowActivationAuthorizationLifecycle.WITHDRAWN
    elif confirmed_at is not None:
        lifecycle = ShadowActivationAuthorizationLifecycle.AUTHORIZED
    elif initiated_at is not None:
        lifecycle = ShadowActivationAuthorizationLifecycle.INITIATED
    else:
        lifecycle = ShadowActivationAuthorizationLifecycle.PENDING

    last = actions[-1]
    return ShadowActivationAuthorizationJournalState(
        lifecycle=lifecycle,
        action_count=len(actions),
        last_action_id=last.action_id,
        governance_policy=policy,
        binding=binding,
        readiness_status=actions[0].readiness_status,
        initiated_by_principal_id=initiated_by,
        initiated_at=initiated_at,
        earliest_confirm_at=(
            earliest_confirm_at(
                initiated_at, policy.minimum_confirmation_delay_seconds
            )
            if initiated_at is not None
            else None
        ),
        expires_at=confirm_deadline,
        confirmed_by_principal_id=confirmed_by,
        confirmed_at=confirmed_at,
        rejected_by_principal_id=rejected_by,
        withdrawn_by_principal_id=withdrawn_by,
        confirm_within_ttl=confirm_within_ttl,
        violations=sorted(set(violations)),
    )


def replay_shadow_activation_authorization_journal(
    path: str | Path,
) -> ShadowActivationAuthorizationJournalState:
    return derive_shadow_activation_authorization_state(
        read_shadow_activation_authorization_journal(path)
    )


def append_shadow_activation_authorization_action(
    path: str | Path,
    action: ShadowActivationAuthorizationAction,
) -> Path:
    try:
        assert_shadow_activation_authorization_action_safe(action)
    except Exception as exc:
        raise ShadowActivationAuthorizationManifestError("P9R_JOURNAL_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    actions = read_shadow_activation_authorization_journal(target)
    for existing in actions:
        if existing.action_id != action.action_id:
            continue
        if existing.output_fingerprint != action.output_fingerprint:
            raise ShadowActivationAuthorizationManifestError(
                "P9R_JOURNAL_IDEMPOTENCY_CONFLICT"
            )
        return target
    _assert_chain_link(actions, action)
    _assert_step_allowed(actions, action)

    from backend.portfolio.factor_candidate_shadow_activation_authorization_export import (
        export_shadow_activation_authorization_action_json,
    )

    entry = export_shadow_activation_authorization_action_json(action)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target


def _assert_chain_link(
    actions: list[ShadowActivationAuthorizationAction],
    action: ShadowActivationAuthorizationAction,
) -> None:
    if not actions:
        if action.sequence_index != 0 or action.previous_action_id is not None:
            raise ShadowActivationAuthorizationManifestError("P9R_JOURNAL_CHAIN_BROKEN")
        return
    last = actions[-1]
    if action.sequence_index != last.sequence_index + 1:
        raise ShadowActivationAuthorizationManifestError("P9R_JOURNAL_SEQUENCE_GAP")
    if action.previous_action_id != last.action_id:
        raise ShadowActivationAuthorizationManifestError("P9R_JOURNAL_CHAIN_BROKEN")
    if action.binding.readiness_id != last.binding.readiness_id or (
        action.binding.readiness_fingerprint != last.binding.readiness_fingerprint
    ):
        raise ShadowActivationAuthorizationManifestError("P9R_JOURNAL_READINESS_MISMATCH")
    if action.binding != last.binding:
        raise ShadowActivationAuthorizationManifestError("P9R_JOURNAL_BINDING_DRIFT")
    if action.governance_policy != last.governance_policy:
        raise ShadowActivationAuthorizationManifestError("P9R_JOURNAL_POLICY_DRIFT")


def _assert_step_allowed(
    actions: list[ShadowActivationAuthorizationAction],
    action: ShadowActivationAuthorizationAction,
) -> None:
    """Enforce the single-operator two-step contract before writing a row."""
    state = derive_shadow_activation_authorization_state(actions)
    if state.violations:
        raise ShadowActivationAuthorizationManifestError(state.violations[0])
    if state.lifecycle in TERMINAL_LIFECYCLES:
        raise ShadowActivationAuthorizationManifestError("P9R_AUTHORIZATION_CLOSED")

    operator = action.operator_action
    policy = action.governance_policy
    if operator.operator_principal_id != policy.designated_operator_principal_id:
        raise ShadowActivationAuthorizationManifestError("P9R_PRINCIPAL_MISMATCH")

    if operator.action is ShadowActivationAuthorizationActionType.INITIATE:
        if state.initiated_at is not None:
            raise ShadowActivationAuthorizationManifestError("P9R_DUPLICATE_INITIATE")
        return

    if operator.action is ShadowActivationAuthorizationActionType.CONFIRM:
        if state.initiated_at is None:
            raise ShadowActivationAuthorizationManifestError(
                "P9R_CONFIRM_WITHOUT_INITIATE"
            )
        if state.confirmed_at is not None:
            raise ShadowActivationAuthorizationManifestError("P9R_ALREADY_AUTHORIZED")
        if operator.operator_principal_id != state.initiated_by_principal_id:
            raise ShadowActivationAuthorizationManifestError("P9R_PRINCIPAL_MISMATCH")
        if operator.recorded_at <= state.initiated_at:
            raise ShadowActivationAuthorizationManifestError(
                "P9R_TIMESTAMP_NOT_SEPARATED"
            )
        if state.earliest_confirm_at is not None and (
            operator.recorded_at < state.earliest_confirm_at
        ):
            raise ShadowActivationAuthorizationManifestError("P9R_COOLDOWN_NOT_ELAPSED")
        if state.expires_at is not None and operator.recorded_at > state.expires_at:
            raise ShadowActivationAuthorizationManifestError("P9R_AUTHORIZATION_EXPIRED")
        return

    # REJECT / WITHDRAW: REJECT is only meaningful before authorization; WITHDRAW may
    # revoke an existing authorization. Neither touches P8U.
    if (
        operator.action is ShadowActivationAuthorizationActionType.REJECT
        and state.lifecycle is ShadowActivationAuthorizationLifecycle.AUTHORIZED
    ):
        raise ShadowActivationAuthorizationManifestError(
            "P9R_REJECT_AFTER_AUTHORIZATION_FORBIDDEN"
        )
