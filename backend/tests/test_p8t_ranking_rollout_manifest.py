from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_ranking_rollout_contracts import (
    ranking_rollout_p8r_execution_from_document,
    ranking_rollout_p8s_source_from_document,
)
from backend.portfolio.factor_candidate_ranking_rollout_gate import (
    build_candidate_ranking_rollout_gate,
)
from backend.portfolio.factor_candidate_ranking_rollout_manifest import (
    CandidateRankingRolloutManifestError,
    write_candidate_ranking_rollout_manifest,
)
from backend.tests.p8t_fixtures import P8T_NOW, rollout_context


def _evidence(**config_updates):
    ctx = rollout_context(**config_updates)
    return build_candidate_ranking_rollout_gate(
        ranking_rollout_p8s_source_from_document(ctx.p8s_document),
        ranking_rollout_p8r_execution_from_document(ctx.p8r_document),
        ctx.config,
        now=P8T_NOW,
    )


def test_write_and_idempotent_replay(tmp_path):
    path = tmp_path / "p8t_manifest.jsonl"
    evidence = _evidence()
    write_candidate_ranking_rollout_manifest(path, evidence)
    write_candidate_ranking_rollout_manifest(path, evidence)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 1
    record = json.loads(lines[0])["candidate_ranking_rollout_gate"]
    assert record["gate_id"] == evidence.gate_id


def test_conflicting_fingerprint_same_id_raises(tmp_path):
    path = tmp_path / "p8t_manifest.jsonl"
    evidence = _evidence()
    write_candidate_ranking_rollout_manifest(path, evidence)
    forged = (
        json.dumps(
            {
                "schema_version": "p8t.v1",
                "candidate_ranking_rollout_gate": {
                    "gate_id": evidence.gate_id,
                    "output_fingerprint": "0" * 64,
                },
                "ranking_application_blocked": True,
            }
        )
        + "\n"
    )
    path.write_text(forged, encoding="utf-8")
    with pytest.raises(CandidateRankingRolloutManifestError, match="IDEMPOTENCY_CONFLICT"):
        write_candidate_ranking_rollout_manifest(path, evidence)


def test_corrupt_line_raises(tmp_path):
    path = tmp_path / "p8t_manifest.jsonl"
    path.write_text("{not valid json\n", encoding="utf-8")
    with pytest.raises(CandidateRankingRolloutManifestError, match="CORRUPT"):
        write_candidate_ranking_rollout_manifest(path, _evidence())


def test_distinct_gate_ids_append(tmp_path):
    path = tmp_path / "p8t_manifest.jsonl"
    ready = _evidence()
    blocked = _evidence(min_approved_canary_days=20)
    assert ready.gate_id != blocked.gate_id
    write_candidate_ranking_rollout_manifest(path, ready)
    write_candidate_ranking_rollout_manifest(path, blocked)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 2
