"""P9D applier: drive the P8U CONFIRM_ROLLBACK transition, and nothing else.

``preflight_confirm_transition_apply`` is pure: it reports every precondition
failure from already-loaded state without touching any journal.
``apply_confirm_rollback_transition`` is async because one precondition -- the P9B
apply/review state -- lives in the database. It loads that state **itself, fresh,
at apply time**, so a caller cannot slip in a stale snapshot. Only when every
precondition holds does it build the transition with the P8U machine
(``build_ranking_activation_transition``) and append it to the P8U journal.

Preconditions, all re-derived from live sources at apply time:

* the P9C evidence is a valid ``CONFIRM_ROLLBACK_AUTHORIZED``
* ``now`` is still inside the authorization TTL (``expires_at``)
* the P9C authorization journal still replays to ``AUTHORIZED`` for this exact
  candidate and approver set (a later WITHDRAW/REJECT blocks the apply)
* the P9B apply still evaluates to ``CONFIRM_ROLLBACK_CANDIDATE`` and still holds
  this exact CRCC candidate (a later DISPUTE blocks the apply)
* the P8U journal currently sits at ``ROLLBACK_REQUESTED`` / ``LEGACY_ONLY``
* the CRAT / FSA / CRRG binding still matches the live P8U journal head
* the applying operator is one of the two P9C approvers

Nothing here executes a system rollback, replaces a candidate ranking, or touches
an order / OMS / KIS path.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from backend.portfolio.factor_candidate_confirm_authorization_contracts import (
    assert_confirm_rollback_authorized,
)
from backend.portfolio.factor_candidate_confirm_authorization_manifest import (
    replay_confirm_authorization_journal,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    ConfirmAuthorizationLifecycle,
    ConfirmRollbackAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_confirm_transition_models import (
    APPLIED_ACTION,
    APPLIED_FROM_STATE,
    APPLIED_TO_STATE,
    REQUIRED_SOURCE_OUTPUT_MODE,
    REQUIRED_SOURCE_STATE,
    ConfirmTransitionApplyEvidence,
    ConfirmTransitionApplyResult,
    ConfirmTransitionApplyStatus,
    confirm_transition_apply_fingerprint,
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
from backend.portfolio.factor_candidate_rollback_transition_persistence_models import (
    RollbackTransitionPersistenceStatus,
    StoredRollbackTransitionApply,
)
from backend.portfolio.factor_candidate_rollback_transition_repository import (
    RollbackTransitionRepository,
)


class CandidateConfirmTransitionApplyError(RuntimeError):
    """Raised when a P9D apply cannot even be attempted safely."""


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


class ConfirmTransitionPreflight:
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
        candidate_still_valid: bool,
        source_state_ok: bool,
        applier_is_approver: bool,
    ) -> None:
        self.last_transition = last_transition
        self.reason_codes = reason_codes
        self.missing_inputs = missing_inputs
        self.binding_verified = binding_verified
        self.still_authorized = still_authorized
        self.within_ttl = within_ttl
        self.candidate_still_valid = candidate_still_valid
        self.source_state_ok = source_state_ok
        self.applier_is_approver = applier_is_approver

    @property
    def blocked(self) -> bool:
        return not (
            self.binding_verified
            and self.still_authorized
            and self.within_ttl
            and self.candidate_still_valid
            and self.source_state_ok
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


def preflight_confirm_transition_apply(
    authorization: ConfirmRollbackAuthorizationEvidence,
    *,
    activation_transitions: list[RankingRolloutActivationTransitionEvidence],
    authorization_state,
    stored_apply: StoredRollbackTransitionApply | None,
    applier_operator_name: str,
    now: datetime,
) -> ConfirmTransitionPreflight:
    reason_codes: set[str] = {"P9D_APPLY_EVALUATED"}
    missing_inputs: list[str] = []

    last = activation_transitions[-1] if activation_transitions else None

    # 1. Authorization TTL, re-checked at apply time.
    within_ttl = (
        authorization.expires_at is not None and now <= authorization.expires_at
    )
    if not within_ttl:
        reason_codes.add("P9D_AUTHORIZATION_EXPIRED")

    # 2. The P9C journal must still replay to AUTHORIZED for this candidate.
    still_authorized = (
        authorization_state.lifecycle is ConfirmAuthorizationLifecycle.AUTHORIZED
        and authorization_state.confirm_candidate_id == authorization.confirm_candidate_id
        and authorization_state.candidate_fingerprint == authorization.candidate_fingerprint
        and sorted(set(authorization_state.approver_names)) == authorization.approver_names
    )
    if not still_authorized:
        reason_codes.add("P9D_AUTHORIZATION_REVOKED_OR_MISMATCHED")
        missing_inputs.append("confirm_authorization_journal")

    # 3. The P9B apply must still be a CONFIRM_ROLLBACK_CANDIDATE holding this CRCC.
    #    A DISPUTE recorded after the P9C approvals lands here.
    candidate_still_valid = _candidate_still_valid(stored_apply, authorization)
    if not candidate_still_valid:
        reason_codes.add("P9D_CONFIRM_CANDIDATE_REVOKED_OR_MISMATCHED")
        missing_inputs.append("confirm_rollback_candidate")

    # 4. The live P8U journal must still sit at ROLLBACK_REQUESTED / LEGACY_ONLY.
    source_state_ok = last is not None and (
        last.to_state is REQUIRED_SOURCE_STATE
        and last.output_mode is REQUIRED_SOURCE_OUTPUT_MODE
    )
    if not source_state_ok:
        reason_codes.add("P9D_ACTIVATION_STATE_NOT_ROLLBACK_REQUESTED")

    # 5. The CRAT / FSA / CRRG binding must still match the live journal head.
    crat_ok = last is not None and last.transition_id == authorization.source_transition_id
    fsa_ok = last is not None and last.adoption_id == authorization.adoption_id
    crrg_ok = last is not None and last.source_gate_id == authorization.source_gate_id
    binding_verified = bool(crat_ok and fsa_ok and crrg_ok)
    if not crat_ok:
        reason_codes.add("P9D_ACTIVATION_TRANSITION_BINDING_MISMATCH")
        missing_inputs.append("source_transition_id")
    if not fsa_ok:
        reason_codes.add("P9D_ADOPTION_BINDING_MISMATCH")
        missing_inputs.append("adoption_id")
    if not crrg_ok:
        reason_codes.add("P9D_SOURCE_GATE_BINDING_MISMATCH")
        missing_inputs.append("source_gate_id")

    # 6. The applier must be one of the two P9C approvers.
    applier_is_approver = applier_operator_name.strip() in authorization.approver_names
    if not applier_is_approver:
        reason_codes.add("P9D_APPLIER_NOT_APPROVER")

    preflight = ConfirmTransitionPreflight(
        last_transition=last,
        reason_codes=reason_codes,
        missing_inputs=missing_inputs,
        binding_verified=binding_verified,
        still_authorized=still_authorized,
        within_ttl=within_ttl,
        candidate_still_valid=candidate_still_valid,
        source_state_ok=source_state_ok,
        applier_is_approver=applier_is_approver,
    )
    if preflight.blocked:
        reason_codes.add("P9D_APPLY_BLOCKED")
    else:
        reason_codes.add("P9D_APPLY_PRECONDITIONS_MET")
    return preflight


def _candidate_still_valid(
    stored_apply: StoredRollbackTransitionApply | None,
    authorization: ConfirmRollbackAuthorizationEvidence,
) -> bool:
    if stored_apply is None:
        return False
    if stored_apply.evidence.apply_id != authorization.apply_id:
        return False
    if (
        stored_apply.evidence_status
        is not RollbackTransitionPersistenceStatus.CONFIRM_ROLLBACK_CANDIDATE
    ):
        return False
    return any(
        candidate.confirm_candidate_id == authorization.confirm_candidate_id
        and candidate.output_fingerprint == authorization.candidate_fingerprint
        for candidate in stored_apply.confirm_candidates
    )


async def load_stored_apply(
    session: AsyncSession, authorization: ConfirmRollbackAuthorizationEvidence
) -> StoredRollbackTransitionApply | None:
    """Load the P9B apply fresh; replay parity and binding are re-checked there."""
    return await RollbackTransitionRepository(session).get_apply(authorization.apply_id)


async def apply_confirm_rollback_transition(
    session: AsyncSession,
    authorization: ConfirmRollbackAuthorizationEvidence,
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
) -> ConfirmTransitionApplyResult:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateConfirmTransitionApplyError("P9D_TIME_NOT_AWARE")
    if rollback_execution_requested:
        raise CandidateConfirmTransitionApplyError("P9D_ROLLBACK_EXECUTION_FORBIDDEN")
    if candidate_selection_replacement_requested:
        raise CandidateConfirmTransitionApplyError("P9D_SELECTION_REPLACEMENT_FORBIDDEN")
    if ranking_replacement_requested:
        raise CandidateConfirmTransitionApplyError("P9D_RANKING_REPLACEMENT_FORBIDDEN")

    try:
        assert_confirm_rollback_authorized(authorization)
    except Exception as exc:
        raise CandidateConfirmTransitionApplyError("P9D_NOT_AUTHORIZED") from exc

    transitions = read_ranking_activation_journal(activation_journal_path)
    authorization_state = replay_confirm_authorization_journal(
        authorization_journal_path
    )
    # Always loaded here, never handed in: a caller cannot supply a stale snapshot.
    stored_apply = await load_stored_apply(session, authorization)

    preflight = preflight_confirm_transition_apply(
        authorization,
        activation_transitions=transitions,
        authorization_state=authorization_state,
        stored_apply=stored_apply,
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
        return ConfirmTransitionApplyResult(evidence=evidence, transition=None)

    # The transition is built by the P8U machine and by nothing else.
    operator_action = make_ranking_activation_operator_action(
        RankingActivationAction.CONFIRM_ROLLBACK,
        operator_name=applier_operator_name,
        reason=reason,
        approved_at=now,
    )
    transition = build_ranking_activation_transition(
        RankingActivationAction.CONFIRM_ROLLBACK,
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
    return ConfirmTransitionApplyResult(evidence=evidence, transition=transition)


def _build_evidence(
    authorization: ConfirmRollbackAuthorizationEvidence,
    preflight: ConfirmTransitionPreflight,
    *,
    applier_operator_name: str,
    now: datetime,
    transition: RankingRolloutActivationTransitionEvidence | None,
) -> ConfirmTransitionApplyEvidence:
    applied = transition is not None
    reason_codes = set(preflight.reason_codes)
    if applied:
        reason_codes.add("P9D_ROLLED_BACK_APPLIED")
        reason_codes.add("P9D_NO_SYSTEM_ROLLBACK_EXECUTED")
        reason_codes.add("P9D_SHADOW_DUAL_WRITE_CLOSED")

    payload = {
        "status": (
            ConfirmTransitionApplyStatus.ROLLED_BACK_APPLIED.value
            if applied
            else ConfirmTransitionApplyStatus.CONFIRM_APPLY_BLOCKED.value
        ),
        "authorization_id": authorization.authorization_id,
        "authorization_fingerprint": authorization.output_fingerprint,
        "confirm_candidate_id": authorization.confirm_candidate_id,
        "candidate_fingerprint": authorization.candidate_fingerprint,
        "source_apply_id": authorization.apply_id,
        "request_authorization_id": authorization.request_authorization_id,
        "monitoring_candidate_id": authorization.monitoring_candidate_id,
        "summary_id": authorization.summary_id,
        "source_transition_id": authorization.source_transition_id,
        "adoption_id": authorization.adoption_id,
        "source_gate_id": authorization.source_gate_id,
        "applied_transition_id": transition.transition_id if applied else None,
        "applier_operator_name": applier_operator_name.strip(),
        "approver_names": list(authorization.approver_names),
        "authorization_expires_at": authorization.expires_at,
        "observed_activation_state": preflight.observed_state.value,
        "observed_output_mode": preflight.observed_output_mode.value,
        "resulting_activation_state": transition.to_state.value if applied else None,
        "resulting_output_mode": transition.output_mode.value if applied else None,
        "activation_binding_verified": preflight.binding_verified,
        "authorization_still_authorized": preflight.still_authorized,
        "authorization_within_ttl": preflight.within_ttl,
        "confirm_candidate_still_valid": preflight.candidate_still_valid,
        "transition_applied": applied,
        "applied_action": APPLIED_ACTION,
        "applied_from_state": APPLIED_FROM_STATE,
        "applied_to_state": APPLIED_TO_STATE,
        "reason_codes": sorted(reason_codes),
        "missing_inputs": sorted(set(preflight.missing_inputs)),
        **_NO_EXECUTION_PINS,
    }
    fingerprint = confirm_transition_apply_fingerprint(payload)
    return ConfirmTransitionApplyEvidence(
        apply_id="CTAE-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def _record(path: str | Path | None, evidence: ConfirmTransitionApplyEvidence) -> None:
    if path is None:
        return
    from backend.portfolio.factor_candidate_confirm_transition_manifest import (
        append_confirm_transition_apply_evidence,
    )

    append_confirm_transition_apply_evidence(path, evidence)
