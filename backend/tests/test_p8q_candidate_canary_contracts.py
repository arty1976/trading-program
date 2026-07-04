from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_canary_builder import (
    build_candidate_scoring_canary_plan,
)
from backend.portfolio.factor_candidate_canary_contracts import (
    CandidateScoringCanaryContractError,
    assert_candidate_scoring_canary_payload_safe,
    assert_candidate_scoring_canary_safe,
    candidate_shadow_multiday_from_document,
)
from backend.portfolio.factor_candidate_shadow_multiday_export import (
    export_candidate_shadow_multiday_json,
)
from backend.tests.p8o_fixtures import P8O_NOW
from backend.tests.p8q_fixtures import canary_config, canary_source


@pytest.mark.asyncio
async def test_source_export_replays_and_plan_is_no_submit(p8o_database):
    source = await canary_source(p8o_database)
    restored = candidate_shadow_multiday_from_document(
        export_candidate_shadow_multiday_json(source)
    )
    evidence = build_candidate_scoring_canary_plan(
        restored, canary_config(restored), now=P8O_NOW
    )
    assert restored == source
    assert_candidate_scoring_canary_safe(evidence)
    assert not any(
        getattr(evidence, key)
        for key in (
            "virtual_execution_allowed",
            "order_submission_allowed",
            "hashkey_allowed",
            "signing_allowed",
            "cash_order_allowed",
            "oms_submit_allowed",
            "submitted",
            "order_endpoint_called",
            "signing_endpoint_called",
            "cash_order_endpoint_called",
            "oms_submit_attempted",
            "live_auto_enabled",
            "kis_real_order_enabled",
        )
    )


@pytest.mark.parametrize(
    "unsafe",
    [
        {"raw": "x"},
        {"account": "x"},
        {"token": "x"},
        {"secret": "x"},
        {"hashkey": "x"},
        {"tr_id": "x"},
        {"broker_order_id": "x"},
        {"submitted": True},
        {"ranking_replacement_allowed": True},
        {"target_weight_replacement_allowed": True},
        {"order_intent_allowed": True},
        {"paper_order_allowed": True},
        {"oms_draft_allowed": True},
        {"kis_path_allowed": True},
    ],
)
def test_sensitive_or_executable_payload_is_rejected(unsafe):
    with pytest.raises(CandidateScoringCanaryContractError, match="P8Q_UNSAFE_PAYLOAD"):
        assert_candidate_scoring_canary_payload_safe(unsafe)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field",
    [
        "ranking_replacement_allowed",
        "target_weight_replacement_allowed",
        "order_intent_allowed",
        "paper_order_allowed",
        "oms_draft_allowed",
        "submitted",
    ],
)
async def test_true_permission_flag_is_rejected(p8o_database, field):
    source = await canary_source(p8o_database)
    evidence = build_candidate_scoring_canary_plan(
        source, canary_config(source), now=P8O_NOW
    ).model_copy(update={field: True})
    with pytest.raises(CandidateScoringCanaryContractError):
        assert_candidate_scoring_canary_safe(evidence)
