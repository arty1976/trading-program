"""P9U contract builders and validation-only capture-prerequisite checks."""

from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_shadow_activation_transition_repository import (
    ShadowActivationTransitionRepository,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_contracts import (
    CODE_CAPTURE_BINDING_MISMATCH,
    CODE_CAPTURE_PREREQ_MISSING,
    CODE_CAPTURE_SCHEMA_INVALID,
    build_dual_write_capture_readiness_observation,
    validate_capture_prerequisites,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    ShadowDualWriteCaptureReadinessStatus,
)
from backend.tests.p9u_fixtures import (
    P9U_NOW,
    capture_prerequisites,
    ready_context_p9u,
)

pytestmark = pytest.mark.asyncio

READY = ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READY_CANDIDATE


async def _stored_p9t(session, ctx, *, live_lineage=None):
    return await ShadowActivationTransitionRepository(
        session
    ).get_shadow_activation_transition_apply(
        ctx.apply_id, now=P9U_NOW,
        live_activation_lineage=ctx.live_lineage if live_lineage is None else live_lineage,
    )


async def test_observation_ready_when_live_shadow_active(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        stored = await _stored_p9t(session, ctx)
        observation, codes = build_dual_write_capture_readiness_observation(
            stored, ctx.prerequisites
        )
    assert observation.p9t_close_verified is True
    assert observation.p8u_live_replay_verified is True
    assert observation.governance_verified is True
    assert observation.source_gate_verified is True
    assert observation.capture_contract_verified is True
    assert observation.capture_schema_verified is True
    assert observation.capture_policy_verified is True
    assert observation.lineage_verified is True
    assert observation.shadow_currently_active is True


async def test_missing_prerequisites_block(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        stored = await _stored_p9t(session, ctx)
        observation, codes = build_dual_write_capture_readiness_observation(
            stored, None
        )
    assert observation.capture_contract_verified is False
    assert CODE_CAPTURE_PREREQ_MISSING in codes


async def test_capture_schema_mismatch_blocks(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        prereq = capture_prerequisites(
            ctx.sate, capture_schema_version="p8w.vBOGUS"
        )
        stored = await _stored_p9t(session, ctx)
        observation, codes = build_dual_write_capture_readiness_observation(
            stored, prereq
        )
    assert observation.capture_schema_verified is False
    assert CODE_CAPTURE_SCHEMA_INVALID in codes


async def test_capture_binding_mismatch_blocks(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        prereq = capture_prerequisites(
            ctx.sate, bound_activation_transition_id="CRAT-" + "0" * 24
        )
        stored = await _stored_p9t(session, ctx)
        observation, codes = build_dual_write_capture_readiness_observation(
            stored, prereq
        )
    assert observation.capture_policy_verified is False
    assert CODE_CAPTURE_BINDING_MISMATCH in codes


async def test_validate_capture_prerequisites_direct():
    ok, schema, policy, codes = validate_capture_prerequisites(
        None,
        applied_transition_id="CRAT-" + "1" * 24,
        source_gate_id=None,
        adoption_id=None,
        policy_fingerprint=None,
    )
    assert ok is False and schema is False and policy is False
    assert CODE_CAPTURE_PREREQ_MISSING in codes
