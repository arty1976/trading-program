from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_shadow_activation_authorization_contracts import (
    ShadowActivationAuthorizationContractError,
    assert_shadow_activation_authorization_action_safe,
    assert_shadow_activation_authorization_payload_safe,
    assert_shadow_activation_authorization_safe,
    assert_shadow_activation_authorized,
    readiness_source_from_stored,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_gate import (
    evaluate_shadow_activation_authorization,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_manifest import (
    replay_shadow_activation_authorization_journal,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    SHADOW_ACTIVATION_AUTHORIZATION_FALSE_FLAG_KEYS,
    ShadowActivationAuthorizationActionType,
)
from backend.tests.p9r_fixtures import (
    P9R_AFTER_COOLDOWN,
    P9R_AFTER_TTL,
    P9R_NOW,
    blocked_context_p9r,
    clean_context_p9r,
    confirm,
    initiate,
    make_action,
    reject,
    withdraw,
)


pytestmark = pytest.mark.asyncio


def _evaluate(ctx, *, now=P9R_NOW, stored=None, live_lineage=None):
    return evaluate_shadow_activation_authorization(
        ctx.stored if stored is None else stored,
        journal_state=replay_shadow_activation_authorization_journal(ctx.journal_path),
        activation_lineage=(
            ctx.live_lineage if live_lineage is None else live_lineage
        ),
        now=now,
        policy=ctx.policy,
    )


def _authorize(ctx):
    initiate(ctx)
    confirm(ctx, now=P9R_AFTER_COOLDOWN)
    return _evaluate(ctx, now=P9R_AFTER_COOLDOWN)


async def test_valid_action_and_evidence_pass_the_contracts(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        record = initiate(ctx)
        assert_shadow_activation_authorization_action_safe(record)
        confirm(ctx, now=P9R_AFTER_COOLDOWN)
        evidence = _evaluate(ctx, now=P9R_AFTER_COOLDOWN)

    assert_shadow_activation_authorization_safe(evidence)
    assert_shadow_activation_authorized(evidence)
    assert evidence.shadow_activation_authorized is True


async def test_action_fingerprint_tamper_is_rejected(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        record = make_action(
            ctx, ShadowActivationAuthorizationActionType.INITIATE, now=P9R_NOW
        )
        forged = record.model_copy(update={"output_fingerprint": "0" * 64})

    with pytest.raises(ShadowActivationAuthorizationContractError):
        assert_shadow_activation_authorization_action_safe(forged)


async def test_evidence_fingerprint_tamper_is_rejected(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        evidence = _authorize(ctx)
        forged = evidence.model_copy(update={"output_fingerprint": "0" * 64})

    with pytest.raises(ShadowActivationAuthorizationContractError):
        assert_shadow_activation_authorization_safe(forged)


@pytest.mark.parametrize("flag", SHADOW_ACTIVATION_AUTHORIZATION_FALSE_FLAG_KEYS)
async def test_no_apply_violation_is_rejected(p9q_database, tmp_path, flag):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        evidence = _authorize(ctx)
        forged = evidence.model_copy(update={flag: True})

    with pytest.raises(ShadowActivationAuthorizationContractError):
        assert_shadow_activation_authorization_safe(forged)


async def test_action_carrying_a_grant_is_rejected(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        record = make_action(
            ctx, ShadowActivationAuthorizationActionType.INITIATE, now=P9R_NOW
        )
        forged = record.model_copy(update={"shadow_activation_authorized": True})

    with pytest.raises(ShadowActivationAuthorizationContractError):
        assert_shadow_activation_authorization_action_safe(forged)


async def test_awaiting_confirmation_is_not_authorized(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        evidence = _evaluate(ctx)

    with pytest.raises(ShadowActivationAuthorizationContractError) as excinfo:
        assert_shadow_activation_authorized(evidence)

    assert "P9R_NOT_AUTHORIZED" in str(excinfo.value)


async def test_pending_is_not_authorized(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        evidence = _evaluate(ctx)

    with pytest.raises(ShadowActivationAuthorizationContractError):
        assert_shadow_activation_authorized(evidence)


async def test_blocked_readiness_is_not_authorized(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await blocked_context_p9r(session, tmp_path)
        evidence = _evaluate(ctx)

    with pytest.raises(ShadowActivationAuthorizationContractError):
        assert_shadow_activation_authorized(evidence)
    assert evidence.shadow_activation_authorized is False


async def test_rejected_is_not_authorized(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        reject(ctx, now=P9R_AFTER_COOLDOWN)
        evidence = _evaluate(ctx, now=P9R_AFTER_COOLDOWN)

    with pytest.raises(ShadowActivationAuthorizationContractError):
        assert_shadow_activation_authorized(evidence)


async def test_withdrawal_after_authorization_is_not_authorized(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        authorized = _authorize(ctx)
        assert_shadow_activation_authorized(authorized)

        withdraw(ctx, now=P9R_AFTER_TTL)
        revoked = _evaluate(ctx, now=P9R_AFTER_TTL)

    with pytest.raises(ShadowActivationAuthorizationContractError) as excinfo:
        assert_shadow_activation_authorized(revoked)

    assert "P9R_NOT_AUTHORIZED" in str(excinfo.value)


async def test_expired_pending_confirmation_is_not_authorized(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        evidence = _evaluate(ctx, now=P9R_AFTER_TTL)

    assert evidence.status.value == "AUTHORIZATION_EXPIRED"
    with pytest.raises(ShadowActivationAuthorizationContractError):
        assert_shadow_activation_authorized(evidence)


async def test_readiness_source_accepts_a_ready_candidate(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        clean = await clean_context_p9r(session, tmp_path)

    assert readiness_source_from_stored(clean.stored).readiness_id == (
        clean.readiness_id
    )


async def test_readiness_source_rejects_a_blocked_candidate(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        blocked = await blocked_context_p9r(session, tmp_path)

    with pytest.raises(ShadowActivationAuthorizationContractError) as excinfo:
        readiness_source_from_stored(blocked.stored)

    assert "P9R_READINESS_NOT_READY" in str(excinfo.value)


async def test_nested_unsafe_permission_is_rejected_recursively():
    payload = {
        "authorization": {
            "nested": [{"deep": {"activate_shadow_applied": True}}],
        }
    }
    with pytest.raises(ShadowActivationAuthorizationContractError):
        assert_shadow_activation_authorization_payload_safe(payload)


async def test_nested_secret_is_rejected():
    payload = {"authorization": {"nested": {"app_secret": "abcd1234"}}}
    with pytest.raises(ShadowActivationAuthorizationContractError):
        assert_shadow_activation_authorization_payload_safe(payload)


async def test_clean_payload_passes():
    assert_shadow_activation_authorization_payload_safe(
        {
            "authorization": {
                "status": "SHADOW_ACTIVATION_AUTHORIZED",
                "activate_shadow_applied": False,
                "shadow_activated": False,
            }
        }
    )
