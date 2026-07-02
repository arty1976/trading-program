from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_live_gate_design_builder import (
    build_virtual_live_gate_design,
)
from backend.portfolio.kis_virtual_live_gate_design_manifest import (
    VirtualLiveGateDesignManifestError,
    write_live_gate_design_manifest,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8a_fixtures import ready_operator_package


def test_manifest_append_is_idempotent(tmp_path):
    evidence = build_virtual_live_gate_design(ready_operator_package(), now=P7I_NOW)
    target = tmp_path / "live-gate-design.jsonl"
    write_live_gate_design_manifest(target, evidence)
    write_live_gate_design_manifest(target, evidence)
    lines = target.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])["kis_virtual_live_gate_design"]
    assert record["design_id"] == evidence.design_id
    assert record["order_submission_allowed"] is False


def test_manifest_corruption_fails_closed(tmp_path):
    target = tmp_path / "live-gate-design.jsonl"
    target.write_text("not-json\n", encoding="utf-8")
    evidence = build_virtual_live_gate_design(ready_operator_package(), now=P7I_NOW)
    with pytest.raises(VirtualLiveGateDesignManifestError, match="CORRUPT"):
        write_live_gate_design_manifest(target, evidence)


def test_manifest_idempotency_conflict_fails(tmp_path):
    evidence = build_virtual_live_gate_design(ready_operator_package(), now=P7I_NOW)
    target = tmp_path / "live-gate-design.jsonl"
    target.write_text(
        json.dumps(
            {
                "kis_virtual_live_gate_design": {
                    "design_id": evidence.design_id,
                    "output_fingerprint": "f" * 64,
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(VirtualLiveGateDesignManifestError, match="CONFLICT"):
        write_live_gate_design_manifest(target, evidence)
