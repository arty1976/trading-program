from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_shadow_export import (
    export_stored_candidate_shadow_json,
    render_stored_candidate_shadow_markdown,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowPersistenceStatus,
)
from backend.portfolio.factor_candidate_shadow_repository import (
    CandidateShadowRepository,
)
from backend.tests.p8o_fixtures import (
    P8O_NOW,
    legacy_used_evidence,
    record_shadow_evidence,
    shadow_validated_evidence,
)


@pytest.mark.asyncio
async def test_export_json_shadow_validated(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        repository = CandidateShadowRepository(session)
        await repository.record_review(
            evidence.validation_id,
            operator_name="alice",
            decision="APPROVED",
            reason="ok",
            now=P8O_NOW,
        )
        stored = await repository.get_evidence(evidence.validation_id)
    payload = export_stored_candidate_shadow_json(stored)
    assert "factor_candidate_shadow_validation" in payload
    assert "candidate_shadow_persistence" in payload
    persistence = payload["candidate_shadow_persistence"]
    assert persistence["review_count"] == 1
    serialized = json.dumps(payload, ensure_ascii=False)
    assert '"hashkey"' not in serialized
    assert "token" not in serialized.lower()
    assert "secret" not in serialized.lower()
    assert "raw" not in serialized.lower() or '"hashkey_allowed"' in serialized


@pytest.mark.asyncio
async def test_export_json_legacy_used(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await legacy_used_evidence()
        await record_shadow_evidence(session, evidence)
        repository = CandidateShadowRepository(session)
        stored = await repository.get_evidence(evidence.validation_id)
    payload = export_stored_candidate_shadow_json(stored)
    persistence = payload["candidate_shadow_persistence"]
    assert persistence["evidence_status"] == "REVIEW_ONLY"
    assert persistence["review_count"] == 0


@pytest.mark.asyncio
async def test_render_markdown_shadow_validated(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        repository = CandidateShadowRepository(session)
        stored = await repository.get_evidence(evidence.validation_id)
    md = render_stored_candidate_shadow_markdown(stored)
    assert "P8O Candidate Shadow Persistence Rollout Review" in md
    assert "SHADOW_VALIDATED" in md
    assert "ROLLOUT_REVIEW_CANDIDATE" in md or "NOT_READY" in md or "ROLLOUT_BLOCKED" in md


@pytest.mark.asyncio
async def test_export_secret_safe(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        repository = CandidateShadowRepository(session)
        stored = await repository.get_evidence(evidence.validation_id)
    payload = export_stored_candidate_shadow_json(stored)
    flat = json.dumps(payload, ensure_ascii=False)
    for forbidden in ("account", "token", "secret", "tr_id", "broker_order_id"):
        assert forbidden not in flat.lower() or forbidden in (
            "hashkey_allowed",
        )


@pytest.mark.asyncio
async def test_markdown_mentions_no_ranking_authority(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        repository = CandidateShadowRepository(session)
        stored = await repository.get_evidence(evidence.validation_id)
    md = render_stored_candidate_shadow_markdown(stored)
    assert "ranking replacement authority" in md.lower() or "analysis-only" in md.lower()
