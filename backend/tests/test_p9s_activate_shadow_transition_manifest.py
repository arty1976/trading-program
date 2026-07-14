from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.portfolio.factor_candidate_activate_shadow_transition_applier import (
    apply_activate_shadow_transition,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_manifest import (
    CandidateActivateShadowTransitionManifestError,
    append_activate_shadow_transition_apply_evidence,
    read_activate_shadow_transition_apply_manifest,
    read_applied_activate_shadow_transition_ids,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ShadowActivationTransitionApplyStatus,
)
from backend.tests.p9s_fixtures import (
    APPLY_REASON,
    DESIGNATED_OPERATOR,
    OTHER_OPERATOR,
    P9S_NOW,
    authorized_context_p9s,
)


pytestmark = pytest.mark.asyncio

APPLIED = ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED
BLOCKED = ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLY_BLOCKED


async def _apply(session, ctx, *, principal=DESIGNATED_OPERATOR):
    return await apply_activate_shadow_transition(
        session,
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        source_gate=ctx.source_gate,
        apply_operator_principal_id=principal,
        reason=APPLY_REASON,
        now=P9S_NOW,
        apply_manifest_path=ctx.apply_manifest,
    )


async def test_applied_evidence_is_recorded_once(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)
        records = read_activate_shadow_transition_apply_manifest(ctx.apply_manifest)
        applied_ids = read_applied_activate_shadow_transition_ids(ctx.apply_manifest)

    assert len(records) == 1
    assert records[0].apply_id == result.evidence.apply_id
    assert records[0].status is APPLIED
    assert applied_ids == [result.evidence.applied_transition_id]


async def test_blocked_evidence_records_no_applied_crat(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        await _apply(session, ctx, principal=OTHER_OPERATOR)
        records = read_activate_shadow_transition_apply_manifest(ctx.apply_manifest)
        applied_ids = read_applied_activate_shadow_transition_ids(ctx.apply_manifest)

    assert len(records) == 1
    assert records[0].status is BLOCKED
    assert records[0].applied_transition_id is None
    assert applied_ids == []


async def test_identical_duplicate_append_is_idempotent(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)
        append_activate_shadow_transition_apply_evidence(
            ctx.apply_manifest, result.evidence
        )
        records = read_activate_shadow_transition_apply_manifest(ctx.apply_manifest)

    assert len(records) == 1


async def test_conflicting_duplicate_fails_closed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)
        forged = result.evidence.model_copy(update={"output_fingerprint": "0" * 64})

        with pytest.raises(CandidateActivateShadowTransitionManifestError) as excinfo:
            append_activate_shadow_transition_apply_evidence(ctx.apply_manifest, forged)

    assert "P9S_MANIFEST_UNSAFE" in str(excinfo.value)


async def test_unsafe_evidence_is_refused_before_the_write(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)
        unsafe = result.evidence.model_copy(
            update={"adopted_ranking_authoritative": True}
        )
        target = tmp_path / "unsafe.jsonl"

        with pytest.raises(CandidateActivateShadowTransitionManifestError) as excinfo:
            append_activate_shadow_transition_apply_evidence(target, unsafe)

    assert "P9S_MANIFEST_UNSAFE" in str(excinfo.value)
    assert not target.exists()


async def test_corrupt_manifest_line_is_detected(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        await _apply(session, ctx)
        with Path(ctx.apply_manifest).open("a", encoding="utf-8") as handle:
            handle.write("{not json}\n")

        with pytest.raises(CandidateActivateShadowTransitionManifestError) as excinfo:
            read_activate_shadow_transition_apply_manifest(ctx.apply_manifest)

    assert "P9S_MANIFEST_CORRUPT" in str(excinfo.value)


async def test_tampered_manifest_row_is_detected(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        await _apply(session, ctx)
        raw = Path(ctx.apply_manifest).read_text(encoding="utf-8").splitlines()
        document = json.loads(raw[0])
        document["activate_shadow_transition_apply"][
            "apply_operator_principal_id"
        ] = OTHER_OPERATOR
        Path(ctx.apply_manifest).write_text(
            json.dumps(document, sort_keys=True) + "\n", encoding="utf-8"
        )

        with pytest.raises(CandidateActivateShadowTransitionManifestError) as excinfo:
            read_activate_shadow_transition_apply_manifest(ctx.apply_manifest)

    assert "P9S_MANIFEST_CORRUPT" in str(excinfo.value)


async def test_missing_manifest_reads_empty(tmp_path):
    assert read_activate_shadow_transition_apply_manifest(tmp_path / "nope.jsonl") == []
    assert read_applied_activate_shadow_transition_ids(tmp_path / "nope.jsonl") == []
