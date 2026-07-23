from __future__ import annotations

import pytest
from decimal import Decimal

from backend.portfolio.factor_candidate_dual_write_capture_apply_manifest import (
    read_dual_write_capture_apply_journal,
    replay_dual_write_capture_apply_journal,
)
from backend.portfolio.factor_candidate_dual_write_capture_apply_models import (
    DualWriteCaptureApplyEventType,
    DualWriteCaptureApplyRecoveryMode,
    DualWriteCaptureApplyStatus,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_manifest import (
    read_shadow_daily_comparisons,
    read_shadow_ranking_outputs,
)
from backend.tests.p9v_fixtures import OTHER_OPERATOR, P9V_AFTER_TTL
from backend.tests.p9w_fixtures import (
    DESIGNATED_OPERATOR,
    apply_p9w,
    authorized_context_p9w,
    p9w_rows,
)


pytestmark = pytest.mark.asyncio


async def test_authorized_apply_runs_p8w_once_and_records_p9w_journal(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9w(session, tmp_path)
        evidence = apply_p9w(ctx)

    assert evidence.status is DualWriteCaptureApplyStatus.DUAL_WRITE_CAPTURE_APPLIED, (
        evidence.reason_codes,
        evidence.missing_inputs,
    )
    assert evidence.recovery_mode is DualWriteCaptureApplyRecoveryMode.NEW_ATTEMPT
    assert evidence.p8w_called_this_invocation is True
    assert evidence.authorization_id == ctx.authorization.authorization_id
    assert evidence.apply_operator_principal_id == DESIGNATED_OPERATOR
    assert evidence.network_calls == 0
    assert evidence.ranking_replacement_allowed is False
    assert evidence.target_order_path_allowed is False
    assert evidence.kis_path_allowed is False
    assert evidence.p8w_capture_id.startswith("CDWC-")
    assert len(read_shadow_ranking_outputs(ctx.store_path)) == 2
    assert len(read_shadow_daily_comparisons(ctx.report_path)) == 1
    events = read_dual_write_capture_apply_journal(ctx.apply_journal_path)
    assert [event.event_type for event in events] == [
        DualWriteCaptureApplyEventType.PREPARED,
        DualWriteCaptureApplyEventType.APPLIED,
    ]
    assert replay_dual_write_capture_apply_journal(ctx.apply_journal_path).is_applied


async def test_reapply_same_authorization_is_idempotent_without_second_p8w_call(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9w(session, tmp_path)
        first = apply_p9w(ctx)
        second = apply_p9w(ctx)

    assert second.status is DualWriteCaptureApplyStatus.DUAL_WRITE_CAPTURE_APPLIED
    assert second.p8w_capture_id == first.p8w_capture_id
    assert second.p8w_called_this_invocation is False
    assert second.recovered_existing_authorized_capture is True
    assert len(read_dual_write_capture_apply_journal(ctx.apply_journal_path)) == 2
    assert len(read_shadow_ranking_outputs(ctx.store_path)) == 2
    assert len(read_shadow_daily_comparisons(ctx.report_path)) == 1


async def test_missing_p5c_engine_output_blocks_by_default(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9w(session, tmp_path)
        evidence = apply_p9w(ctx, legacy_scores=None)

    assert evidence.status is DualWriteCaptureApplyStatus.DUAL_WRITE_CAPTURE_APPLY_BLOCKED
    assert "legacy_scores" in evidence.missing_inputs
    assert "P9W_P5C_ENGINE_OUTPUT_REQUIRED" in evidence.reason_codes
    assert not ctx.apply_journal_path.exists()
    assert not ctx.capture_manifest_path.exists()


async def test_explicit_proxy_reason_allows_local_capture(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9w(session, tmp_path)
        evidence = apply_p9w(
            ctx,
            legacy_scores=None,
            allow_p5c_composite_proxy=True,
            p5c_composite_proxy_reason="macOS validation fixture only",
        )

    assert evidence.status is DualWriteCaptureApplyStatus.DUAL_WRITE_CAPTURE_APPLIED
    assert evidence.proxy_explicitly_allowed is True
    assert evidence.legacy_capture_source.value == "P5C_COMPOSITE_PROXY"


async def test_authorization_ttl_expiry_blocks_apply(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9w(session, tmp_path)
        evidence = apply_p9w(ctx, now=P9V_AFTER_TTL)

    assert evidence.status is DualWriteCaptureApplyStatus.DUAL_WRITE_CAPTURE_APPLY_BLOCKED
    assert "authorization_window" in evidence.missing_inputs
    assert "P9W_AUTHORIZATION_EXPIRED_AT_APPLY" in evidence.reason_codes
    assert not ctx.apply_journal_path.exists()


async def test_apply_principal_must_match_p9v_operator(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9w(session, tmp_path)
        evidence = apply_p9w(ctx, apply_operator_principal_id=OTHER_OPERATOR)

    assert evidence.status is DualWriteCaptureApplyStatus.DUAL_WRITE_CAPTURE_APPLY_BLOCKED
    assert "apply_operator_principal_id" in evidence.missing_inputs
    assert "P9W_APPLY_PRINCIPAL_MISMATCH" in evidence.reason_codes


async def test_skip_comparison_is_blocked_before_capture(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9w(session, tmp_path)
        evidence = apply_p9w(ctx, comparison_policy=None, run_compare=False)

    assert evidence.status is DualWriteCaptureApplyStatus.DUAL_WRITE_CAPTURE_APPLY_BLOCKED
    assert "comparison_policy" in evidence.missing_inputs
    assert "P9W_COMPARISON_REQUIRED" in evidence.reason_codes
    assert not ctx.store_path.exists()


async def test_changed_binding_on_same_authorization_blocks(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9w(session, tmp_path)
        apply_p9w(ctx)
        changed_rows = p9w_rows()
        changed_rows[0] = changed_rows[0].model_copy(update={"value": Decimal("999")})
        evidence = apply_p9w(ctx, rows=changed_rows)

    assert evidence.status is DualWriteCaptureApplyStatus.DUAL_WRITE_CAPTURE_APPLY_BLOCKED
    assert "apply_journal" in evidence.missing_inputs
    assert "P9W_APPLY_BINDING_DRIFT" in evidence.reason_codes
