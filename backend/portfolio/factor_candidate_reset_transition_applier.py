"""P9I applier: drive the P8U RESET transition, and nothing else.

Preconditions, all re-derived from live sources at apply time:

* the P9H evidence is a valid ``RESET_AUTHORIZED`` payload
* ``now`` is still inside the P9H authorization TTL
* the P9H authorization journal still replays to ``AUTHORIZED`` for this exact
  close evidence and approver set
* the P9E stored close still evaluates to ``ROLLBACK_CHAIN_CLOSED``
* the P8U journal currently sits at ``ROLLED_BACK`` / ``NONE``
* the live journal head is the P9D ``CONFIRM_ROLLBACK`` CRAT bound to P9H
* the CRAT / FSA / CRRG binding still matches the live P8U journal head
* the applying operator is one of the P9H approvers

Only when every precondition holds does this module build the P8U ``RESET``
transition via ``build_ranking_activation_transition`` and append it to the P8U
journal. It never executes a system rollback, replaces ranking output, or touches
an order / OMS / KIS path.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from backend.portfolio.factor_candidate_confirm_transition_persistence_models import (
    StoredConfirmTransitionApply,
)
from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_machine import (
    build_ranking_activation_transition,
    make_ranking_activation_operator_action,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    append_ranking_activation_transition,
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    ACTIVATION_OUTPUT_MODES,
    INITIAL_ACTIVATION_STATE,
    RankingActivationAction,
    RankingRolloutActivationTransitionEvidence,
)
from backend.portfolio.factor_candidate_reset_authorization_contracts import (
    reset_source_from_stored,
)
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    replay_reset_authorization_journal,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    ResetAuthorizationEvidence,
    ResetAuthorizationLifecycle,
)
from backend.portfolio.factor_candidate_reset_transition_contracts import (
    assert_reset_transition_apply_safe,
    reset_transition_authorization_from_document as parse_reset_transition_authorization,
)
from backend.portfolio.factor_candidate_reset_transition_models import (
    APPLIED_ACTION,
    APPLIED_FROM_STATE,
    APPLIED_TO_STATE,
    REQUIRED_SOURCE_ACTION,
    REQUIRED_SOURCE_OUTPUT_MODE,
    REQUIRED_SOURCE_STATE,
    ResetTransitionApplyEvidence,
    ResetTransitionApplyResult,
    ResetTransitionApplyStatus,
    reset_transition_apply_fingerprint,
)


class CandidateResetTransitionApplyError(RuntimeError):
    """Raised when a P9I apply cannot even be attempted safely."""


_NO_EXECUTION_PINS = {
    "network_calls": 0,
    "rollback_executed": False,
    "rollback_execution_allowed": False,
    "ranking_application_allowed": False,
    "ranking_replacement_allowed": False,
    "candidate_selection_replacement_allowed": False,
    "adopted_ranking_authoritative": False,
    "target_weight_replacement_allowed": False,
    "virtual_execution_allowed": False,
    "order_submission_allowed": False,
    "hashkey_allowed": False,
    "signing_allowed": False,
    "cash_order_allowed": False,
    "oms_submit_allowed": False,
    "submitted": False,
    "order_endpoint_called": False,
    "signing_endpoint_called": False,
    "cash_order_endpoint_called": False,
    "oms_submit_attempted": False,
    "live_auto_enabled": False,
    "kis_real_order_enabled": False,
    "kis_path_allowed": False,
    "order_intent_allowed": False,
    "paper_order_allowed": False,
    "oms_draft_allowed": False,
}


class ResetTransitionPreflight:
    """Precondition outcome, shared by preflight and apply."""

    def __init__(
        self,
        *,
        last_transition: RankingRolloutActivationTransitionEvidence | None,
        reason_codes: set[str],
        missing_inputs: list[str],
        binding_verified: bool,
        still_authorized: bool,
        within_ttl: bool,
        close_still_closed: bool,
        source_state_ok: bool,
        head_is_confirm_rollback: bool,
        applier_is_approver: bool,
    ) -> None:
        self.last_transition = last_transition
        self.reason_codes = reason_codes
        self.missing_inputs = missing_inputs
        self.binding_verified = binding_verified
        self.still_authorized = still_authorized
        self.within_ttl = within_ttl
        self.close_still_closed = close_still_closed
        self.source_state_ok = source_state_ok
        self.head_is_confirm_rollback = head_is_confirm_rollback
        self.applier_is_approver = applier_is_approver

    @property
    def blocked(self) -> bool:
        return not (
            self.binding_verified
            and self.still_authorized
            and self.within_ttl
            and self.close_still_closed
            and self.source_state_ok
            and self.head_is_confirm_rollback
            and self.applier_is_approver
        )

    @property
    def observed_state(self):
        if self.last_transition is None:
            return INITIAL_ACTIVATION_STATE
        return self.last_transition.to_state

    @property
    def observed_output_mode(self):
        if self.last_transition is None:
            return ACTIVATION_OUTPUT_MODES[INITIAL_ACTIVATION_STATE]
        return self.last_transition.output_mode


def preflight_reset_transition_apply(
    authorization: ResetAuthorizationEvidence,
    *,
    activation_transitions: list[RankingRolloutActivationTransitionEvidence],
    authorization_state,
    stored_close: StoredConfirmTransitionApply | None,
    applier_operator_name: str,
    now: datetime,
) -> ResetTransitionPreflight:
    reason_codes: set[str] = {"P9I_APPLY_EVALUATED"}
    missing_inputs: list[str] = []

    last = activation_transitions[-1] if activation_transitions else None

    # 1. Authorization TTL, re-checked at apply time.
    within_ttl = (
        authorization.expires_at is not None and now <= authorization.expires_at
    )
    if not within_ttl:
        reason_codes.add("P9I_AUTHORIZATION_EXPIRED")

    # 2. The P9H journal must still replay to AUTHORIZED for this close evidence.
    still_authorized = (
        authorization_state.lifecycle is ResetAuthorizationLifecycle.AUTHORIZED
        and authorization_state.close_apply_id == authorization.close_apply_id
        and authorization_state.close_fingerprint == authorization.close_fingerprint
        and sorted(set(authorization_state.approver_names))
        == authorization.approver_ids
    )
    if not still_authorized:
        reason_codes.add("P9I_AUTHORIZATION_REVOKED_OR_MISMATCHED")
        missing_inputs.append("reset_authorization_journal")

    # 3. The P9E close must still be cleanly closed and bound to this RSAE.
    close_still_closed = _close_still_closed(stored_close, authorization)
    if not close_still_closed:
        reason_codes.add("P9I_CLOSE_STATUS_REVOKED_OR_MISMATCHED")
        missing_inputs.append("confirm_transition_close_status")

    # 4. The live P8U journal must still sit at ROLLED_BACK / NONE.
    source_state_ok = last is not None and (
        last.to_state is REQUIRED_SOURCE_STATE
        and last.output_mode is REQUIRED_SOURCE_OUTPUT_MODE
    )
    if not source_state_ok:
        reason_codes.add("P9I_ACTIVATION_STATE_NOT_ROLLED_BACK")

    # 5. The live head must be the P9D CONFIRM_ROLLBACK CRAT.
    head_is_confirm_rollback = last is not None and (
        last.action is REQUIRED_SOURCE_ACTION
        and last.transition_id == authorization.current_activation_transition_id
        and last.previous_transition_id == authorization.source_activation_transition_id
    )
    if not head_is_confirm_rollback:
        reason_codes.add("P9I_HEAD_NOT_P9D_CONFIRM_ROLLBACK")
        missing_inputs.append("current_activation_transition_id")

    # 6. Re-verify CRAT / FSA / CRRG binding against the current P8U head.
    crat_ok = last is not None and last.transition_id == (
        authorization.current_activation_transition_id
    )
    fsa_ok = last is not None and last.adoption_id == authorization.adoption_id
    crrg_ok = last is not None and last.source_gate_id == authorization.source_gate_id
    binding_verified = bool(crat_ok and fsa_ok and crrg_ok)
    if not crat_ok:
        reason_codes.add("P9I_ACTIVATION_TRANSITION_BINDING_MISMATCH")
        missing_inputs.append("current_activation_transition_id")
    if not fsa_ok:
        reason_codes.add("P9I_ADOPTION_BINDING_MISMATCH")
        missing_inputs.append("adoption_id")
    if not crrg_ok:
        reason_codes.add("P9I_SOURCE_GATE_BINDING_MISMATCH")
        missing_inputs.append("source_gate_id")

    # 7. The applier must be one of the two P9H approvers.
    applier_is_approver = applier_operator_name.strip() in authorization.approver_ids
    if not applier_is_approver:
        reason_codes.add("P9I_APPLIER_NOT_APPROVER")

    preflight = ResetTransitionPreflight(
        last_transition=last,
        reason_codes=reason_codes,
        missing_inputs=missing_inputs,
        binding_verified=binding_verified,
        still_authorized=still_authorized,
        within_ttl=within_ttl,
        close_still_closed=close_still_closed,
        source_state_ok=source_state_ok,
        head_is_confirm_rollback=head_is_confirm_rollback,
        applier_is_approver=applier_is_approver,
    )
    if preflight.blocked:
        reason_codes.add("P9I_APPLY_BLOCKED")
    else:
        reason_codes.add("P9I_APPLY_PRECONDITIONS_MET")
    return preflight


def _close_still_closed(
    stored_close: StoredConfirmTransitionApply | None,
    authorization: ResetAuthorizationEvidence,
) -> bool:
    if stored_close is None:
        return False
    try:
        close = reset_source_from_stored(stored_close)
    except Exception:
        return False
    checks = (
        close.apply_id == authorization.close_apply_id,
        close.output_fingerprint == authorization.close_fingerprint,
        close.authorization_id == authorization.confirm_authorization_id,
        close.confirm_candidate_id == authorization.confirm_candidate_id,
        close.source_apply_id == authorization.rollback_apply_id,
        close.request_authorization_id == authorization.request_authorization_id,
        close.monitoring_candidate_id == authorization.monitoring_candidate_id,
        close.summary_id == authorization.summary_id,
        close.source_transition_id == authorization.source_activation_transition_id,
        close.applied_transition_id == authorization.current_activation_transition_id,
        close.adoption_id == authorization.adoption_id,
        close.source_gate_id == authorization.source_gate_id,
        close.transition_applied is True,
    )
    return all(checks)


async def load_stored_close(
    session: AsyncSession, authorization: ResetAuthorizationEvidence
) -> StoredConfirmTransitionApply | None:
    """Load the P9E close fresh; replay parity and status are re-checked there."""
    return await ConfirmTransitionRepository(session).get_apply(authorization.close_apply_id)


async def apply_reset_transition(
    session: AsyncSession,
    authorization: ResetAuthorizationEvidence,
    *,
    activation_journal_path: str | Path,
    authorization_journal_path: str | Path,
    applier_operator_name: str,
    reason: str,
    now: datetime,
    apply_manifest_path: str | Path | None = None,
    rollback_execution_requested: bool = False,
    candidate_selection_replacement_requested: bool = False,
    ranking_replacement_requested: bool = False,
) -> ResetTransitionApplyResult:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateResetTransitionApplyError("P9I_TIME_NOT_AWARE")
    if rollback_execution_requested:
        raise CandidateResetTransitionApplyError("P9I_ROLLBACK_EXECUTION_FORBIDDEN")
    if candidate_selection_replacement_requested:
        raise CandidateResetTransitionApplyError("P9I_SELECTION_REPLACEMENT_FORBIDDEN")
    if ranking_replacement_requested:
        raise CandidateResetTransitionApplyError("P9I_RANKING_REPLACEMENT_FORBIDDEN")

    try:
        parse_reset_transition_authorization(
            {"reset_authorization": authorization.model_dump(mode="python")}
        )
    except Exception as exc:
        raise CandidateResetTransitionApplyError("P9I_NOT_AUTHORIZED") from exc

    transitions = read_ranking_activation_journal(activation_journal_path)
    authorization_state = replay_reset_authorization_journal(authorization_journal_path)
    stored_close = await load_stored_close(session, authorization)

    preflight = preflight_reset_transition_apply(
        authorization,
        activation_transitions=transitions,
        authorization_state=authorization_state,
        stored_close=stored_close,
        applier_operator_name=applier_operator_name,
        now=now,
    )

    if preflight.blocked:
        evidence = _build_evidence(
            authorization,
            preflight,
            applier_operator_name=applier_operator_name,
            now=now,
            transition=None,
        )
        _record(apply_manifest_path, evidence)
        return ResetTransitionApplyResult(evidence=evidence, transition=None)

    # The transition is built by the P8U machine and by nothing else.
    operator_action = make_ranking_activation_operator_action(
        RankingActivationAction.RESET,
        operator_name=applier_operator_name,
        reason=reason,
        approved_at=now,
    )
    transition = build_ranking_activation_transition(
        RankingActivationAction.RESET,
        now=now,
        operator_action=operator_action,
        previous_transition=preflight.last_transition,
    )
    append_ranking_activation_transition(activation_journal_path, transition)

    evidence = _build_evidence(
        authorization,
        preflight,
        applier_operator_name=applier_operator_name,
        now=now,
        transition=transition,
    )
    _record(apply_manifest_path, evidence)
    return ResetTransitionApplyResult(evidence=evidence, transition=transition)


def _build_evidence(
    authorization: ResetAuthorizationEvidence,
    preflight: ResetTransitionPreflight,
    *,
    applier_operator_name: str,
    now: datetime,
    transition: RankingRolloutActivationTransitionEvidence | None,
) -> ResetTransitionApplyEvidence:
    applied = transition is not None
    reason_codes = set(preflight.reason_codes)
    if applied:
        reason_codes.add("P9I_RESET_APPLIED")
        reason_codes.add("P9I_NO_SYSTEM_ROLLBACK_EXECUTED")
        reason_codes.add("P9I_RANKING_REPLACEMENT_BLOCKED")

    payload = {
        "status": (
            ResetTransitionApplyStatus.RESET_APPLIED.value
            if applied
            else ResetTransitionApplyStatus.RESET_APPLY_BLOCKED.value
        ),
        "authorization_id": authorization.authorization_id,
        "authorization_fingerprint": authorization.output_fingerprint,
        "close_apply_id": authorization.close_apply_id,
        "close_fingerprint": authorization.close_fingerprint,
        "confirm_authorization_id": authorization.confirm_authorization_id,
        "confirm_candidate_id": authorization.confirm_candidate_id,
        "rollback_apply_id": authorization.rollback_apply_id,
        "request_authorization_id": authorization.request_authorization_id,
        "monitoring_candidate_id": authorization.monitoring_candidate_id,
        "summary_id": authorization.summary_id,
        "source_activation_transition_id": authorization.source_activation_transition_id,
        "current_activation_transition_id": authorization.current_activation_transition_id,
        "adoption_id": authorization.adoption_id,
        "source_gate_id": authorization.source_gate_id,
        "applied_transition_id": transition.transition_id if applied else None,
        "applier_operator_name": applier_operator_name.strip(),
        "approver_names": list(authorization.approver_ids),
        "authorization_expires_at": authorization.expires_at,
        "observed_activation_state": preflight.observed_state.value,
        "observed_output_mode": preflight.observed_output_mode.value,
        "resulting_activation_state": transition.to_state.value if applied else None,
        "resulting_output_mode": transition.output_mode.value if applied else None,
        "activation_binding_verified": preflight.binding_verified,
        "authorization_still_authorized": preflight.still_authorized,
        "authorization_within_ttl": preflight.within_ttl,
        "close_still_closed": preflight.close_still_closed,
        "source_state_ok": preflight.source_state_ok,
        "head_is_confirm_rollback": preflight.head_is_confirm_rollback,
        "applier_is_approver": preflight.applier_is_approver,
        "transition_applied": applied,
        "reset_applied": applied,
        "applied_action": APPLIED_ACTION,
        "applied_from_state": APPLIED_FROM_STATE,
        "applied_to_state": APPLIED_TO_STATE,
        "reason_codes": sorted(reason_codes),
        "missing_inputs": sorted(set(preflight.missing_inputs)),
        **_NO_EXECUTION_PINS,
    }
    fingerprint = reset_transition_apply_fingerprint(payload)
    evidence = ResetTransitionApplyEvidence(
        apply_id="RSTE-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )
    assert_reset_transition_apply_safe(evidence)
    return evidence


def _record(path: str | Path | None, evidence: ResetTransitionApplyEvidence) -> None:
    if path is None:
        return
    from backend.portfolio.factor_candidate_reset_transition_manifest import (
        append_reset_transition_apply_evidence,
    )

    append_reset_transition_apply_evidence(path, evidence)
