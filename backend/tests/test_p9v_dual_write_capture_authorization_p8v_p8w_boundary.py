from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_dual_write_capture_authorization_gate import (
    evaluate_dual_write_capture_authorization,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_manifest import (
    replay_dual_write_capture_authorization_journal,
)
from backend.tests.p9v_fixtures import (
    P9V_AFTER_COOLDOWN,
    clean_context_p9v,
    confirm,
    initiate,
)


pytestmark = pytest.mark.asyncio


async def test_p9v_authorization_never_calls_p8v_or_p8w(
    p9q_database, tmp_path, monkeypatch
):
    called: list[str] = []

    def forbidden(*_args, **_kwargs):
        called.append("capture")
        raise AssertionError("P9V must not execute capture")

    import backend.run_factor_candidate_dualwrite_capture as p8w_capture

    monkeypatch.setattr(p8w_capture, "main", forbidden, raising=False)

    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9V_AFTER_COOLDOWN)
        evidence = evaluate_dual_write_capture_authorization(
            ctx.stored,
            journal_state=replay_dual_write_capture_authorization_journal(
                ctx.journal_path
            ),
            prerequisites=ctx.prerequisites,
            now=P9V_AFTER_COOLDOWN,
            policy=ctx.policy,
        )

    assert evidence.dual_write_capture_authorized is True
    assert evidence.p8v_called is False
    assert evidence.p8w_called is False
    assert evidence.capture_started is False
    assert called == []
