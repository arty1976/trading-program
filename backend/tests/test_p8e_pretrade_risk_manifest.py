from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_pretrade_risk_manifest import (
    VirtualPretradeRiskManifestError,
    write_pretrade_risk_manifest,
)
from backend.tests.p8e_fixtures import evaluate


def test_manifest_append_is_idempotent(tmp_path):
    evidence = evaluate()
    target = tmp_path / "pretrade-risk.jsonl"
    write_pretrade_risk_manifest(target, evidence)
    write_pretrade_risk_manifest(target, evidence)
    lines = target.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])["kis_virtual_pretrade_risk"]
    assert record["pretrade_risk_id"] == evidence.pretrade_risk_id
    assert record["order_submission_allowed"] is False


def test_manifest_corruption_fails_closed(tmp_path):
    target = tmp_path / "pretrade-risk.jsonl"
    target.write_text("not-json\n", encoding="utf-8")
    with pytest.raises(VirtualPretradeRiskManifestError, match="CORRUPT"):
        write_pretrade_risk_manifest(target, evaluate())


def test_manifest_idempotency_conflict_fails(tmp_path):
    evidence = evaluate()
    target = tmp_path / "pretrade-risk.jsonl"
    target.write_text(
        json.dumps(
            {
                "kis_virtual_pretrade_risk": {
                    "pretrade_risk_id": evidence.pretrade_risk_id,
                    "output_fingerprint": "f" * 64,
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(VirtualPretradeRiskManifestError, match="CONFLICT"):
        write_pretrade_risk_manifest(target, evidence)
