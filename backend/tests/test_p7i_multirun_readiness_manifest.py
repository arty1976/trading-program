from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_multirun_readiness_builder import (
    build_multirun_readiness,
)
from backend.portfolio.kis_virtual_multirun_readiness_manifest import (
    VirtualMultirunReadinessManifestError,
    write_multirun_readiness_manifest,
)
from backend.tests.p7i_fixtures import P7I_NOW, ready_inputs


def test_manifest_append_is_idempotent(tmp_path):
    evidence = build_multirun_readiness(ready_inputs(), now=P7I_NOW)
    target = tmp_path / "readiness.jsonl"
    write_multirun_readiness_manifest(target, evidence)
    write_multirun_readiness_manifest(target, evidence)
    lines = target.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])["kis_virtual_multirun_readiness"]
    assert record["readiness_id"] == evidence.readiness_id
    assert record["submitted"] is False


def test_distinct_evidence_appends(tmp_path):
    first = build_multirun_readiness(ready_inputs(3), now=P7I_NOW)
    second = build_multirun_readiness(ready_inputs(4), now=P7I_NOW)
    target = tmp_path / "readiness.jsonl"
    write_multirun_readiness_manifest(target, first)
    write_multirun_readiness_manifest(target, second)
    assert len(target.read_text(encoding="utf-8").splitlines()) == 2


def test_manifest_corruption_fails_closed(tmp_path):
    target = tmp_path / "readiness.jsonl"
    target.write_text("not-json\n", encoding="utf-8")
    evidence = build_multirun_readiness(ready_inputs(), now=P7I_NOW)
    with pytest.raises(VirtualMultirunReadinessManifestError, match="CORRUPT"):
        write_multirun_readiness_manifest(target, evidence)


def test_manifest_idempotency_conflict_fails(tmp_path):
    evidence = build_multirun_readiness(ready_inputs(), now=P7I_NOW)
    target = tmp_path / "readiness.jsonl"
    target.write_text(
        json.dumps(
            {
                "kis_virtual_multirun_readiness": {
                    "readiness_id": evidence.readiness_id,
                    "output_fingerprint": "f" * 64,
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(VirtualMultirunReadinessManifestError, match="CONFLICT"):
        write_multirun_readiness_manifest(target, evidence)
