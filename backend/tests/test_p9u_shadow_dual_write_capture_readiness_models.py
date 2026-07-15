"""P9U evidence and review model invariants."""

from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    CAPTURE_READINESS_FALSE_FLAG_KEYS,
    ShadowDualWriteCaptureReadinessStatus,
    shadow_dual_write_capture_readiness_fingerprint,
)
from backend.tests.p9u_fixtures import (
    build_and_record_p9u,
    ready_context_p9u,
)

pytestmark = pytest.mark.asyncio

READY = ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READY_CANDIDATE


async def test_ready_evidence_fingerprint_and_id(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
    assert evidence.readiness_id == "DCRE-" + evidence.output_fingerprint[:24]
    assert (
        shadow_dual_write_capture_readiness_fingerprint(evidence)
        == evidence.output_fingerprint
    )
    assert evidence.schema_version == "p9u.v1"


async def test_ready_evidence_pins_all_false_flags(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
    for key in CAPTURE_READINESS_FALSE_FLAG_KEYS:
        assert getattr(evidence, key) is False, key
    assert evidence.network_calls == 0


async def test_ready_requires_shadow_active_head(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
    assert evidence.readiness_status is READY
    assert evidence.observed_activation_state.value == "SHADOW_ACTIVE"
    assert evidence.observed_output_mode.value == "DUAL_WRITE_SHADOW"
    assert evidence.observed_activation_head == evidence.shadow_activation_transition_id
    assert evidence.capture_bound_transition_id == evidence.shadow_activation_transition_id


async def test_ready_evidence_setting_execution_flag_raises(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
    payload = evidence.model_dump()
    payload["capture_execution_started"] = True
    with pytest.raises(ValueError):
        type(evidence).model_validate(payload)


async def test_ready_candidate_cannot_be_claimed_when_blocked_status(
    p9u_database, tmp_path
):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
    payload = evidence.model_dump()
    payload["readiness_status"] = "DUAL_WRITE_CAPTURE_READINESS_BLOCKED"
    with pytest.raises(ValueError):
        type(evidence).model_validate(payload)
