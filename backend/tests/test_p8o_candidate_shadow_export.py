from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_shadow_export import (
    export_candidate_shadow_rollout_json,
    render_candidate_shadow_rollout_markdown,
)
from backend.portfolio.factor_candidate_shadow_repository import (
    CandidateShadowRepository,
)
from backend.tests.p8o_fixtures import P8O_NOW, permissive_policy, shadow_evidence


@pytest.mark.asyncio
async def test_json_and_markdown_export_are_secret_safe_and_review_only(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_evidence(session)
        repository = CandidateShadowRepository(session)
        await repository.record_validation(evidence, now=P8O_NOW)
        await repository.record_review(
            evidence.validation_id,
            operator_name="alice",
            decision="APPROVED",
            reason="reviewed",
            now=P8O_NOW,
        )
        stored = await repository.get_validation(
            evidence.validation_id, rollout_policy=permissive_policy()
        )
    payload = export_candidate_shadow_rollout_json(stored)
    rendered = json.dumps(payload).lower()
    for forbidden in (
        "raw_payload",
        "account_no",
        '"token"',
        '"secret"',
        '"tr_id"',
        '"broker_order_id"',
    ):
        assert forbidden not in rendered
    assert payload["candidate_ranking_apply_allowed"] is False
    assert payload["target_weight_generation_allowed"] is False
    assert payload["order_intent_generation_allowed"] is False
    markdown = render_candidate_shadow_rollout_markdown(stored)
    assert "grants no ranking or order permission" in markdown.lower()
    assert "NEW_TOP_N" in markdown or "DROPPED_FROM_TOP_N" in markdown
