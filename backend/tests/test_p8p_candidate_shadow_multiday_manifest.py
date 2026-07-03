from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_shadow_multiday_aggregator import (
    build_candidate_shadow_multiday_evidence,
)
from backend.portfolio.factor_candidate_shadow_multiday_manifest import (
    CandidateShadowMultidayManifestError,
    write_candidate_shadow_multiday_manifest,
)
from backend.tests.p8o_fixtures import P8O_NOW, shadow_evidence
from backend.tests.p8p_fixtures import permissive_multiday_config, stored_window


@pytest.mark.asyncio
async def test_manifest_append_is_idempotent_and_conflict_safe(p8o_database, tmp_path):
    async with p8o_database["factory"]() as session:
        base = await shadow_evidence(session)
    evidence = build_candidate_shadow_multiday_evidence(
        stored_window(base, 2), permissive_multiday_config(base, count=2), now=P8O_NOW
    )
    path = tmp_path / "p8p.jsonl"
    write_candidate_shadow_multiday_manifest(path, evidence)
    write_candidate_shadow_multiday_manifest(path, evidence)
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1

    document = json.loads(path.read_text(encoding="utf-8"))
    document["candidate_shadow_multiday_aggregation"]["output_fingerprint"] = "0" * 64
    path.write_text(json.dumps(document) + "\n", encoding="utf-8")
    with pytest.raises(CandidateShadowMultidayManifestError, match="CONFLICT"):
        write_candidate_shadow_multiday_manifest(path, evidence)


@pytest.mark.asyncio
async def test_corrupt_manifest_fails_closed(p8o_database, tmp_path):
    async with p8o_database["factory"]() as session:
        base = await shadow_evidence(session)
    evidence = build_candidate_shadow_multiday_evidence(
        stored_window(base, 1), permissive_multiday_config(base, count=1), now=P8O_NOW
    )
    path = tmp_path / "corrupt.jsonl"
    path.write_text("{broken\n", encoding="utf-8")
    with pytest.raises(CandidateShadowMultidayManifestError, match="CORRUPT"):
        write_candidate_shadow_multiday_manifest(path, evidence)
