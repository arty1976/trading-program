from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_exit_policy_manifest import (
    VirtualExitPolicyManifestError,
    write_exit_policy_manifest,
)
from backend.tests.p8g_fixtures import evaluate


def test_manifest_append_is_idempotent(tmp_path):
    evidence = evaluate()
    target = tmp_path / "exit-evaluation.jsonl"
    write_exit_policy_manifest(target, evidence)
    write_exit_policy_manifest(target, evidence)
    lines = target.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])["kis_virtual_exit_evaluation"]
    assert record["exit_evaluation_id"] == evidence.exit_evaluation_id
    assert record["order_submission_allowed"] is False


def test_manifest_corruption_fails_closed(tmp_path):
    target = tmp_path / "exit-evaluation.jsonl"
    target.write_text("not-json\n", encoding="utf-8")
    with pytest.raises(VirtualExitPolicyManifestError, match="CORRUPT"):
        write_exit_policy_manifest(target, evaluate())


def test_manifest_idempotency_conflict_fails(tmp_path):
    evidence = evaluate()
    target = tmp_path / "exit-evaluation.jsonl"
    target.write_text(
        json.dumps(
            {
                "kis_virtual_exit_evaluation": {
                    "exit_evaluation_id": evidence.exit_evaluation_id,
                    "output_fingerprint": "f" * 64,
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(VirtualExitPolicyManifestError, match="CONFLICT"):
        write_exit_policy_manifest(target, evidence)
