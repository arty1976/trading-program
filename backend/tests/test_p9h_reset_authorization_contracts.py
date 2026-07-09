from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
)
from backend.portfolio.factor_candidate_reset_authorization_contracts import (
    CandidateResetAuthorizationContractError,
    assert_reset_authorization_safe,
    assert_reset_authorized,
    reset_source_from_stored,
)
from backend.portfolio.factor_candidate_reset_authorization_gate import (
    evaluate_reset_authorization,
)
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    replay_reset_authorization_journal,
)
from backend.tests.p9e_fixtures import blocked_context, record_apply
from backend.tests.p9h_fixtures import (
    P9H_NOW,
    ResetContext,
    authorize,
    live_activation_state,
    persist_disputed,
    reset_context,
)


pytestmark = pytest.mark.asyncio


def _authorized_evidence(ctx):
    authorize(ctx)
    return evaluate_reset_authorization(
        ctx.close_evidence,
        chain_close_verified=True,
        journal_state=replay_reset_authorization_journal(ctx.journal_path),
        activation_state=live_activation_state(ctx),
        now=P9H_NOW,
    )


async def test_clean_close_is_accepted_as_source(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await reset_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, ctx.closed)
        await session.commit()
        stored = await ConfirmTransitionRepository(session).get_apply(ctx.close_apply_id)
    close_evidence = reset_source_from_stored(stored)
    assert close_evidence.apply_id == ctx.close_apply_id


async def test_disputed_close_is_rejected_as_source(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await reset_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await persist_disputed(session, ctx)
        stored = await ConfirmTransitionRepository(session).get_apply(ctx.close_apply_id)
    assert stored.evidence_status.value == "CLOSE_DISPUTED"
    with pytest.raises(CandidateResetAuthorizationContractError) as exc:
        reset_source_from_stored(stored)
    assert "CHAIN_NOT_CLOSED" in str(exc.value)


async def test_blocked_close_is_rejected_as_source(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        blocked = await blocked_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, blocked)
        await session.commit()
        stored = await ConfirmTransitionRepository(session).get_apply(blocked.apply_id)
    assert stored.evidence_status.value == "CLOSE_BLOCKED"
    with pytest.raises(CandidateResetAuthorizationContractError) as exc:
        reset_source_from_stored(stored)
    assert "CHAIN_NOT_CLOSED" in str(exc.value)


async def test_missing_apply_is_none(p9e_database):
    async with p9e_database["factory"]() as session:
        stored = await ConfirmTransitionRepository(session).get_apply("CTAE-" + "0" * 24)
    assert stored is None


async def test_authorized_evidence_passes_the_downstream_contract(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    evidence = _authorized_evidence(ctx)
    assert_reset_authorized(evidence)


async def test_pending_evidence_fails_the_downstream_contract(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    evidence = evaluate_reset_authorization(
        ctx.close_evidence,
        chain_close_verified=True,
        journal_state=replay_reset_authorization_journal(ctx.journal_path),
        activation_state=live_activation_state(ctx),
        now=P9H_NOW,
    )
    with pytest.raises(CandidateResetAuthorizationContractError) as exc:
        assert_reset_authorized(evidence)
    assert "NOT_AUTHORIZED" in str(exc.value)


async def test_unsafe_flag_rejected(p9b_database, tmp_path):
    """A hand-tampered evidence with an execution flag true must not validate."""
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    evidence = _authorized_evidence(ctx)
    payload = evidence.model_dump(mode="python")
    payload["kis_path_allowed"] = True
    with pytest.raises(Exception):
        # The model itself pins the flag false (Literal[False]); model_validate
        # rejects the tampered payload before the contract even runs.
        type(evidence).model_validate(payload)


async def test_no_execution_paths_in_authorized_evidence(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    evidence = _authorized_evidence(ctx)
    assert_reset_authorization_safe(evidence)
    # Every order / OMS / KIS / broker / network path is closed.
    assert evidence.network_calls == 0
    assert evidence.target_order_path_allowed is False
    assert evidence.oms_submit_allowed is False
    assert evidence.broker_order_allowed is False
    assert evidence.kis_path_allowed is False
    assert evidence.order_intent_allowed is False
    assert evidence.reset_applied is False
    assert evidence.transition_applied is False
    assert evidence.rollback_executed is False


async def test_no_order_oms_kis_broker_symbols_in_module():
    """P9H must not reference any live order / OMS / KIS / broker call path."""
    import backend.portfolio.factor_candidate_reset_authorization_gate as gate
    import backend.portfolio.factor_candidate_reset_authorization_manifest as manifest
    import inspect

    for module in (gate, manifest):
        source = inspect.getsource(module)
        for banned in ("submit_order", "place_order", "hashkey", "OMSClient", "KISClient"):
            assert banned not in source
