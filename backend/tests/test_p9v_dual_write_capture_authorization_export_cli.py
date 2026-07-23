from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_dual_write_capture_authorization_export import (
    export_dual_write_capture_authorization_action_json,
    export_dual_write_capture_authorization_json,
    render_dual_write_capture_authorization_markdown,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_gate import (
    evaluate_dual_write_capture_authorization,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_manifest import (
    replay_dual_write_capture_authorization_journal,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_models import (
    DualWriteCaptureAuthorizationActionType,
)
from backend.portfolio.run_factor_candidate_dual_write_capture_authorization import (
    build_parser,
)
from backend.tests.p9v_fixtures import (
    P9V_AFTER_COOLDOWN,
    P9V_NOW,
    clean_context_p9v,
    confirm,
    initiate,
    make_action,
)


def _evaluate(ctx, *, now=P9V_NOW):
    return evaluate_dual_write_capture_authorization(
        ctx.stored,
        journal_state=replay_dual_write_capture_authorization_journal(
            ctx.journal_path
        ),
        prerequisites=ctx.prerequisites,
        now=now,
        policy=ctx.policy,
    )


@pytest.mark.asyncio
async def test_action_export_is_secret_safe_and_no_capture(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        action = make_action(
            ctx, DualWriteCaptureAuthorizationActionType.INITIATE, now=P9V_NOW
        )
        payload = export_dual_write_capture_authorization_action_json(action)

    assert payload["dual_write_capture_authorized"] is False
    assert payload["p8v_called"] is False
    assert payload["p8w_called"] is False
    assert "account" not in str(payload).lower()
    assert "token" not in str(payload).lower()


@pytest.mark.asyncio
async def test_authorized_export_names_future_p9w_only(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9V_AFTER_COOLDOWN)
        evidence = _evaluate(ctx, now=P9V_AFTER_COOLDOWN)
        payload = export_dual_write_capture_authorization_json(evidence)
        markdown = render_dual_write_capture_authorization_markdown(evidence)

    assert payload["future_p9w_may_attempt_capture"] is True
    assert payload["capture_execution_blocked"] is True
    assert payload["p8v_called"] is False
    assert payload["p8w_called"] is False
    assert "future P9W may attempt capture" in markdown
    assert "P8V/P8W were not called" in markdown


def test_cli_parser_has_no_live_approval_or_auto_flags():
    help_text = build_parser().format_help()

    assert "live_approval" not in help_text
    assert "live-auto" not in help_text
    assert "live_auto" not in help_text
