from __future__ import annotations

import json

import pytest

from backend.backtest.factor_comparison_manifest import (
    FactorComparisonManifestError,
    write_factor_comparison_manifest,
)
from backend.backtest.factor_comparison_report import (
    export_factor_comparison_json,
    render_factor_comparison_markdown,
)
from backend.tests.p8k_fixtures import improved_evidence


def test_json_and_markdown_are_secret_safe():
    evidence = improved_evidence()
    payload = export_factor_comparison_json(evidence)
    rendered = json.dumps(payload).lower()
    markdown = render_factor_comparison_markdown(evidence)
    for forbidden in ("broker_order_id", "account_no", "raw_payload", '"tr_id"', '"hashkey"'):
        assert forbidden not in rendered
    assert "grants no order permission" in markdown.lower()
    assert "## Per-seed comparison" in markdown
    assert "## Factor rank IC and weights" in markdown


def test_manifest_append_is_idempotent(tmp_path):
    evidence = improved_evidence()
    target = tmp_path / "comparison.jsonl"
    write_factor_comparison_manifest(target, evidence)
    write_factor_comparison_manifest(target, evidence)
    lines = target.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])["factor_comparison_evidence"]
    assert record["comparison_id"] == evidence.comparison_id
    assert record["order_submission_allowed"] is False


def test_manifest_conflict_fails(tmp_path):
    evidence = improved_evidence()
    target = tmp_path / "comparison.jsonl"
    target.write_text(
        json.dumps(
            {
                "factor_comparison_evidence": {
                    "comparison_id": evidence.comparison_id,
                    "output_fingerprint": "f" * 64,
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(FactorComparisonManifestError, match="CONFLICT"):
        write_factor_comparison_manifest(target, evidence)


def test_manifest_corruption_fails(tmp_path):
    target = tmp_path / "comparison.jsonl"
    target.write_text("not-json\n", encoding="utf-8")
    with pytest.raises(FactorComparisonManifestError, match="CORRUPT"):
        write_factor_comparison_manifest(target, improved_evidence())
