from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_risk_policy_builder import (
    build_versioned_risk_policy,
)
from backend.portfolio.kis_virtual_risk_policy_manifest import (
    VirtualRiskPolicyManifestError,
    write_risk_policy_manifest,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8c_fixtures import complete_policy, ready_design_source


def _evidence():
    return build_versioned_risk_policy(
        ready_design_source(), complete_policy(), now=P7I_NOW
    )


def test_manifest_append_is_idempotent(tmp_path):
    evidence = _evidence()
    target = tmp_path / "risk-policy.jsonl"
    write_risk_policy_manifest(target, evidence)
    write_risk_policy_manifest(target, evidence)
    lines = target.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])["kis_virtual_risk_policy"]
    assert record["risk_policy_id"] == evidence.risk_policy_id
    assert record["order_submission_allowed"] is False


def test_manifest_corruption_fails_closed(tmp_path):
    target = tmp_path / "risk-policy.jsonl"
    target.write_text("not-json\n", encoding="utf-8")
    with pytest.raises(VirtualRiskPolicyManifestError, match="CORRUPT"):
        write_risk_policy_manifest(target, _evidence())


def test_manifest_idempotency_conflict_fails(tmp_path):
    evidence = _evidence()
    target = tmp_path / "risk-policy.jsonl"
    target.write_text(
        json.dumps(
            {
                "kis_virtual_risk_policy": {
                    "risk_policy_id": evidence.risk_policy_id,
                    "output_fingerprint": "f" * 64,
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(VirtualRiskPolicyManifestError, match="CONFLICT"):
        write_risk_policy_manifest(target, evidence)
