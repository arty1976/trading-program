"""P9U capture-boundary: validation only, never P8V/P8W execution.

P9U validates the capture prerequisites read-only. It must never call a P8V builder or
writer, a P8W runner, or any capture-manifest append, and it must create no capture
artifact -- even across the full record / status / review / export flow.
"""

from __future__ import annotations

import pytest

import backend.portfolio.factor_candidate_dualwrite_capture_manifest as p8w_manifest
import backend.portfolio.factor_candidate_dualwrite_capture_runner as p8w_runner
import backend.portfolio.factor_candidate_shadow_dualwrite_builder as p8v_builder
import backend.portfolio.factor_candidate_shadow_dualwrite_manifest as p8v_manifest
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_export import (
    export_stored_shadow_dual_write_capture_readiness_json,
    render_stored_shadow_dual_write_capture_readiness_markdown,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    ShadowDualWriteCaptureReadinessReviewDecision,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_repository import (
    ShadowDualWriteCaptureReadinessRepository,
)
from backend.tests.p9u_fixtures import (
    OPERATOR_PRINCIPAL,
    P9U_NOW,
    build_and_record_p9u,
    get_p9u,
    ready_context_p9u,
)

pytestmark = pytest.mark.asyncio


_FORBIDDEN = (
    (p8v_builder, "build_shadow_ranking_output_record"),
    (p8v_builder, "build_shadow_daily_comparison_report"),
    (p8v_manifest, "write_shadow_ranking_output"),
    (p8v_manifest, "write_shadow_daily_comparison"),
    (p8w_runner, "capture_p5c_dualwrite"),
    (p8w_manifest, "write_dualwrite_capture_manifest"),
)


def _install_forbidden(monkeypatch):
    def _forbidden(name):
        def _raise(*_args, **_kwargs):
            raise AssertionError(f"P9U called a capture executor: {name}")

        return _raise

    for module, attr in _FORBIDDEN:
        monkeypatch.setattr(module, attr, _forbidden(attr))


async def test_full_flow_never_calls_capture_executors(
    p9u_database, tmp_path, monkeypatch
):
    _install_forbidden(monkeypatch)
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)

        repo = ShadowDualWriteCaptureReadinessRepository(session)
        await repo.record_shadow_dual_write_capture_readiness_review(
            evidence.readiness_id,
            operator_principal_id=OPERATOR_PRINCIPAL,
            decision=ShadowDualWriteCaptureReadinessReviewDecision.ACK,
            reason="reviewed",
            now=P9U_NOW,
            live_activation_lineage=ctx.live_lineage,
            prerequisites=ctx.prerequisites,
        )
        stored = await get_p9u(
            session, evidence.readiness_id, live_lineage=ctx.live_lineage,
            prerequisites=ctx.prerequisites,
        )
        export_stored_shadow_dual_write_capture_readiness_json(stored)
        render_stored_shadow_dual_write_capture_readiness_markdown(stored)

    # Reaching here means none of the forbidden executors raised.
    assert stored.evidence.capture_readiness_candidate is True
    assert stored.evidence.capture_execution_started is False
    assert stored.evidence.p8v_called is False
    assert stored.evidence.p8w_called is False


async def test_readiness_creates_no_capture_artifact(
    p9u_database, tmp_path, monkeypatch
):
    _install_forbidden(monkeypatch)
    before = set(tmp_path.rglob("*"))
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        await build_and_record_p9u(session, ctx)
    after = set(tmp_path.rglob("*"))
    # No .jsonl capture dataset / manifest was written by P9U.
    new_files = {p for p in (after - before) if p.is_file()}
    assert not any(
        p.suffix == ".jsonl" and "capture" in p.name.lower() for p in new_files
    )
