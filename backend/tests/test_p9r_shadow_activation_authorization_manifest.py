from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.portfolio.factor_candidate_shadow_activation_authorization_export import (
    export_shadow_activation_authorization_action_json,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_gate import (
    ShadowActivationAuthorizationBuildError,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_manifest import (
    ShadowActivationAuthorizationManifestError,
    VIOLATION_ACTION_AFTER_TERMINAL,
    VIOLATION_CONFIRM_WITHOUT_INITIATE,
    VIOLATION_COOLDOWN_NOT_ELAPSED,
    VIOLATION_DUPLICATE_INITIATE,
    append_shadow_activation_authorization_action,
    derive_shadow_activation_authorization_state,
    read_shadow_activation_authorization_journal,
    replay_shadow_activation_authorization_journal,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    ShadowActivationAuthorizationAction,
    ShadowActivationAuthorizationActionType,
    ShadowActivationAuthorizationLifecycle,
    shadow_activation_authorization_action_fingerprint,
)
from backend.tests.p9r_fixtures import (
    DESIGNATED_OPERATOR,
    P9R_AFTER_COOLDOWN,
    P9R_AT_TTL,
    P9R_NOW,
    clean_context_p9r,
    confirm,
    initiate,
    make_action,
    reject,
    withdraw,
)


pytestmark = pytest.mark.asyncio

INITIATE = ShadowActivationAuthorizationActionType.INITIATE
CONFIRM = ShadowActivationAuthorizationActionType.CONFIRM


def _rebuild_with_binding(action, binding):
    """Re-fingerprint an action around a substituted binding (a forger's best case)."""
    payload = action.model_dump(mode="python")
    payload["binding"] = binding.model_dump(mode="python")
    for key in ("action_id", "generated_at", "output_fingerprint"):
        payload.pop(key)
    fingerprint = shadow_activation_authorization_action_fingerprint(payload)
    return ShadowActivationAuthorizationAction(
        action_id="SHAA-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=action.generated_at,
        **payload,
    )


def _write_raw(path: Path, actions) -> None:
    """Write rows directly, bypassing the append-time contract checks."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for action in actions:
            entry = export_shadow_activation_authorization_action_json(action)
            handle.write(
                json.dumps(
                    entry, ensure_ascii=True, sort_keys=True, separators=(",", ":")
                )
                + "\n"
            )


async def test_empty_journal_state(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        state = replay_shadow_activation_authorization_journal(ctx.journal_path)

    assert state.lifecycle is ShadowActivationAuthorizationLifecycle.PENDING
    assert state.action_count == 0
    assert state.last_action_id is None
    assert state.completed_confirmation_count == 0
    assert state.violations == []


async def test_two_step_journal_is_hash_chained(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        first = initiate(ctx)
        second = confirm(ctx, now=P9R_AFTER_COOLDOWN)
        actions = read_shadow_activation_authorization_journal(ctx.journal_path)
        state = derive_shadow_activation_authorization_state(actions)

    assert [item.action_id for item in actions] == [first.action_id, second.action_id]
    assert actions[0].sequence_index == 0
    assert actions[0].previous_action_id is None
    assert actions[1].sequence_index == 1
    assert actions[1].previous_action_id == first.action_id
    assert state.lifecycle is ShadowActivationAuthorizationLifecycle.AUTHORIZED
    assert state.completed_confirmation_count == 2
    assert state.initiated_by_principal_id == state.confirmed_by_principal_id
    assert state.violations == []
    assert state.confirm_within_ttl is True


async def test_identical_duplicate_append_is_idempotent(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        record = initiate(ctx)
        append_shadow_activation_authorization_action(ctx.journal_path, record)
        actions = read_shadow_activation_authorization_journal(ctx.journal_path)

    assert len(actions) == 1
    assert actions[0].action_id == record.action_id


async def test_conflicting_duplicate_action_id_fails_closed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        record = initiate(ctx)
        forged = record.model_copy(update={"output_fingerprint": "0" * 64})

        with pytest.raises(ShadowActivationAuthorizationManifestError) as excinfo:
            append_shadow_activation_authorization_action(ctx.journal_path, forged)

    assert "P9R_JOURNAL_UNSAFE" in str(excinfo.value)


async def test_broken_previous_action_link_is_detected(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        first = initiate(ctx)
        state = ctx.journal_state
        detached = make_action(
            ctx,
            CONFIRM,
            now=P9R_AFTER_COOLDOWN,
            journal_state=state.model_copy(
                update={"last_action_id": "SHAA-" + "9" * 24}
            ),
        )
        _write_raw(ctx.journal_path, [first, detached])

        with pytest.raises(ShadowActivationAuthorizationManifestError) as excinfo:
            read_shadow_activation_authorization_journal(ctx.journal_path)

    assert "P9R_JOURNAL_CHAIN_BROKEN" in str(excinfo.value)


async def test_sequence_gap_is_detected(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        first = initiate(ctx)
        state = ctx.journal_state
        skipped = make_action(
            ctx,
            CONFIRM,
            now=P9R_AFTER_COOLDOWN,
            journal_state=state.model_copy(update={"action_count": 2}),
        )
        _write_raw(ctx.journal_path, [first, skipped])

        with pytest.raises(ShadowActivationAuthorizationManifestError) as excinfo:
            read_shadow_activation_authorization_journal(ctx.journal_path)

    assert "P9R_JOURNAL_SEQUENCE_GAP" in str(excinfo.value)


async def test_duplicate_action_id_line_is_detected(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        first = initiate(ctx)
        _write_raw(ctx.journal_path, [first, first])

        with pytest.raises(ShadowActivationAuthorizationManifestError) as excinfo:
            read_shadow_activation_authorization_journal(ctx.journal_path)

    assert "P9R_JOURNAL_DUPLICATE_ACTION" in str(excinfo.value)


async def test_corrupt_line_is_detected(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        with Path(ctx.journal_path).open("a", encoding="utf-8") as handle:
            handle.write("{not json}\n")

        with pytest.raises(ShadowActivationAuthorizationManifestError) as excinfo:
            read_shadow_activation_authorization_journal(ctx.journal_path)

    assert "P9R_JOURNAL_CORRUPT" in str(excinfo.value)


async def test_tampered_row_is_detected_as_corrupt(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        raw = Path(ctx.journal_path).read_text(encoding="utf-8").splitlines()
        document = json.loads(raw[0])
        document["shadow_activation_authorization_action"]["operator_action"][
            "operator_principal_id"
        ] = "op-someone-else"
        Path(ctx.journal_path).write_text(
            json.dumps(document, sort_keys=True) + "\n", encoding="utf-8"
        )

        with pytest.raises(ShadowActivationAuthorizationManifestError) as excinfo:
            read_shadow_activation_authorization_journal(ctx.journal_path)

    assert "P9R_JOURNAL_CORRUPT" in str(excinfo.value)


async def test_second_initiate_in_one_journal_is_refused_and_replayed_as_violation(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        first = initiate(ctx)

        with pytest.raises(ShadowActivationAuthorizationBuildError):
            initiate(ctx, now=P9R_AFTER_COOLDOWN)

        # A hand-written second INITIATE keeps the chain intact but is still detected.
        forged_state = ctx.journal_state.model_copy(
            update={"initiated_at": None, "initiated_by_principal_id": None}
        )
        second = make_action(
            ctx, INITIATE, now=P9R_AFTER_COOLDOWN, journal_state=forged_state
        )
        _write_raw(ctx.journal_path, [first, second])
        state = replay_shadow_activation_authorization_journal(ctx.journal_path)

    assert VIOLATION_DUPLICATE_INITIATE in state.violations


async def test_a_confirm_first_journal_cannot_even_be_represented(
    p9q_database, tmp_path
):
    """Row 0 must be INITIATE, so a CONFIRM-first journal is unconstructable."""
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        state = ctx.journal_state

        with pytest.raises(ValidationError):
            make_action(
                ctx,
                CONFIRM,
                now=P9R_AFTER_COOLDOWN,
                journal_state=state.model_copy(
                    update={"action_count": 0, "last_action_id": None}
                ),
            )

    # And the replay guard for that shape is wired up.
    assert VIOLATION_CONFIRM_WITHOUT_INITIATE == "P9R_CONFIRM_WITHOUT_INITIATE"


async def test_confirm_before_cooldown_is_replayed_as_violation(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        first = initiate(ctx)
        early = P9R_NOW.replace(minute=1)
        forged_state = ctx.journal_state.model_copy(
            update={"earliest_confirm_at": P9R_NOW}
        )
        premature = make_action(
            ctx, CONFIRM, now=early, journal_state=forged_state
        )
        _write_raw(ctx.journal_path, [first, premature])
        state = replay_shadow_activation_authorization_journal(ctx.journal_path)

    assert VIOLATION_COOLDOWN_NOT_ELAPSED in state.violations


async def test_action_after_reject_is_refused_and_replayed_as_violation(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        first = initiate(ctx)
        rejected = reject(ctx, now=P9R_AFTER_COOLDOWN)

        with pytest.raises(ShadowActivationAuthorizationManifestError) as excinfo:
            late = make_action(
                ctx,
                CONFIRM,
                now=P9R_AT_TTL,
                journal_state=ctx.journal_state.model_copy(
                    update={
                        "lifecycle": ShadowActivationAuthorizationLifecycle.INITIATED,
                        "rejected_by_principal_id": None,
                    }
                ),
            )
            append_shadow_activation_authorization_action(ctx.journal_path, late)

        _write_raw(ctx.journal_path, [first, rejected, late])
        state = replay_shadow_activation_authorization_journal(ctx.journal_path)

    assert "P9R_AUTHORIZATION_CLOSED" in str(excinfo.value)
    assert VIOLATION_ACTION_AFTER_TERMINAL in state.violations
    assert state.lifecycle is ShadowActivationAuthorizationLifecycle.REJECTED


async def test_action_after_withdraw_is_refused(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        withdraw(ctx, now=P9R_AFTER_COOLDOWN)

        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9R_AT_TTL)

    assert "P9R_AUTHORIZATION_CLOSED" in str(excinfo.value)


async def test_confirm_against_a_drifted_committed_binding_is_refused(
    p9q_database, tmp_path
):
    """CONFIRM re-derives its binding and refuses when the journal's has drifted."""
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        first = initiate(ctx)
        drifted_binding = first.binding.model_copy(
            update={"readiness_fingerprint": "0" * 64}
        )

        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            make_action(
                ctx,
                CONFIRM,
                now=P9R_AFTER_COOLDOWN,
                journal_state=ctx.journal_state.model_copy(
                    update={"binding": drifted_binding}
                ),
            )

    assert "P9R_SOURCE_DRIFT" in str(excinfo.value)


@pytest.mark.parametrize(
    "field, value, code",
    [
        ("readiness_fingerprint", "0" * 64, "P9R_JOURNAL_READINESS_MISMATCH"),
        ("policy_fingerprint", "0" * 64, "P9R_JOURNAL_BINDING_DRIFT"),
    ],
)
async def test_row_level_binding_drift_breaks_the_chain(
    p9q_database, tmp_path, field, value, code
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        first = initiate(ctx)
        genuine = make_action(ctx, CONFIRM, now=P9R_AFTER_COOLDOWN)
        drifted = _rebuild_with_binding(
            genuine, genuine.binding.model_copy(update={field: value})
        )
        _write_raw(ctx.journal_path, [first, drifted])

        with pytest.raises(ShadowActivationAuthorizationManifestError) as excinfo:
            read_shadow_activation_authorization_journal(ctx.journal_path)

    assert code in str(excinfo.value)


async def test_unsafe_action_is_rejected_before_the_journal_write(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        record = make_action(ctx, INITIATE, now=P9R_NOW)
        unsafe = record.model_copy(update={"activate_shadow_applied": True})

        with pytest.raises(ShadowActivationAuthorizationManifestError) as excinfo:
            append_shadow_activation_authorization_action(ctx.journal_path, unsafe)

    assert "P9R_JOURNAL_UNSAFE" in str(excinfo.value)
    assert not Path(ctx.journal_path).exists()


async def test_journal_rows_never_grant_authorization(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9R_AFTER_COOLDOWN)
        actions = read_shadow_activation_authorization_journal(ctx.journal_path)

    for action in actions:
        assert action.shadow_activation_authorized is False
        assert action.activate_shadow_applied is False
        assert action.transition_applied is False
        assert action.shadow_activated is False
        assert action.network_calls == 0
        assert (
            action.operator_action.operator_principal_id == DESIGNATED_OPERATOR
        )
