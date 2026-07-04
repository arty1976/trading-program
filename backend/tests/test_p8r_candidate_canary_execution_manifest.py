from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_canary_execution_manifest import (
    CandidateCanaryExecutionManifestError,
    write_candidate_canary_execution_manifest,
)
from backend.portfolio.factor_candidate_canary_execution_runner import run_candidate_scoring_canary_execution
from backend.tests.p8o_fixtures import P8O_NOW
from backend.tests.p8r_execution_fixtures import execution_context


@pytest.mark.asyncio
async def test_manifest_idempotency_and_conflict(p8o_database, tmp_path):
    plan, days, config = await execution_context(p8o_database)
    evidence = run_candidate_scoring_canary_execution(plan, days, config, now=P8O_NOW)
    path = tmp_path / "p8r.jsonl"
    write_candidate_canary_execution_manifest(path, evidence)
    write_candidate_canary_execution_manifest(path, evidence)
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1
    document = json.loads(path.read_text(encoding="utf-8"))
    document["candidate_scoring_canary_execution"]["output_fingerprint"] = "0" * 64
    path.write_text(json.dumps(document) + "\n", encoding="utf-8")
    with pytest.raises(CandidateCanaryExecutionManifestError, match="CONFLICT"):
        write_candidate_canary_execution_manifest(path, evidence)


@pytest.mark.asyncio
async def test_corrupt_manifest_fails(p8o_database, tmp_path):
    plan, days, config = await execution_context(p8o_database)
    evidence = run_candidate_scoring_canary_execution(plan, days, config, now=P8O_NOW)
    path = tmp_path / "broken.jsonl"
    path.write_text("{broken\n", encoding="utf-8")
    with pytest.raises(CandidateCanaryExecutionManifestError, match="CORRUPT"):
        write_candidate_canary_execution_manifest(path, evidence)
