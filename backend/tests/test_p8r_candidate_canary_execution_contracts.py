from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_canary_execution_contracts import (
    CandidateCanaryExecutionContractError,
    assert_candidate_canary_execution_safe,
)
from backend.portfolio.factor_candidate_canary_execution_runner import run_candidate_scoring_canary_execution
from backend.tests.p8o_fixtures import P8O_NOW
from backend.tests.p8r_execution_fixtures import execution_context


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
async def test_true_permission_is_rejected(p8o_database, field):
    plan, days, config = await execution_context(p8o_database)
    evidence = run_candidate_scoring_canary_execution(plan, days, config, now=P8O_NOW).model_copy(update={field: True})
    with pytest.raises(CandidateCanaryExecutionContractError):
        assert_candidate_canary_execution_safe(evidence)


@pytest.mark.asyncio
async def test_no_submit_violation_in_daily_source_fails(p8o_database):
    plan, days, config = await execution_context(p8o_database)
    document = dict(days[0].candidate_evidence_json)
    payload = dict(document["factor_candidate_shadow_validation"])
    payload["submitted"] = True
    document["factor_candidate_shadow_validation"] = payload
    days[0] = days[0].model_copy(update={"candidate_evidence_json": document})
    evidence = run_candidate_scoring_canary_execution(plan, days, config, now=P8O_NOW)
    assert evidence.status.value == "FAIL"
    assert "P8R_NO_SUBMIT_VIOLATION" in evidence.reason_codes
