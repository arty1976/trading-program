from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_canary_builder import (
    build_candidate_scoring_canary_plan,
)
from backend.portfolio.factor_candidate_canary_manifest import (
    CandidateScoringCanaryManifestError,
    write_candidate_scoring_canary_manifest,
)
from backend.tests.p8o_fixtures import P8O_NOW
from backend.tests.p8q_fixtures import canary_config, canary_source


@pytest.mark.asyncio
async def test_manifest_is_idempotent_and_blocks_conflict(p8o_database, tmp_path):
    source = await canary_source(p8o_database)
    evidence = build_candidate_scoring_canary_plan(
        source, canary_config(source), now=P8O_NOW
    )
    path = tmp_path / "p8q.jsonl"
    write_candidate_scoring_canary_manifest(path, evidence)
    write_candidate_scoring_canary_manifest(path, evidence)
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1
    document = json.loads(path.read_text(encoding="utf-8"))
    document["candidate_scoring_canary_plan"]["output_fingerprint"] = "0" * 64
    path.write_text(json.dumps(document) + "\n", encoding="utf-8")
    with pytest.raises(CandidateScoringCanaryManifestError, match="CONFLICT"):
        write_candidate_scoring_canary_manifest(path, evidence)


@pytest.mark.asyncio
async def test_corrupted_manifest_fails_closed(p8o_database, tmp_path):
    source = await canary_source(p8o_database)
    evidence = build_candidate_scoring_canary_plan(
        source, canary_config(source), now=P8O_NOW
    )
    path = tmp_path / "corrupt.jsonl"
    path.write_text("{broken\n", encoding="utf-8")
    with pytest.raises(CandidateScoringCanaryManifestError, match="CORRUPT"):
        write_candidate_scoring_canary_manifest(path, evidence)
