from __future__ import annotations

import json

from backend.backtest.walkforward_manifest import (
    WalkForwardManifestError,
    write_walkforward_manifest,
)
from backend.backtest.walkforward_report import (
    export_walkforward_json,
    render_walkforward_markdown,
)
from backend.tests.p8j_fixtures import run_robust

import pytest


def test_json_and_markdown_are_secret_safe():
    evidence = run_robust()
    payload = export_walkforward_json(evidence)
    rendered = json.dumps(payload).lower()
    markdown = render_walkforward_markdown(evidence)
    for forbidden in ("broker_order_id", "account_no", "raw_payload", '"tr_id"', '"hashkey"'):
        assert forbidden not in rendered
    assert "grants no order permission" in markdown.lower()
    assert "## Walk-forward splits" in markdown
    assert "## Parameter sensitivity" in markdown


def test_manifest_append_is_idempotent(tmp_path):
    evidence = run_robust()
    target = tmp_path / "walkforward.jsonl"
    write_walkforward_manifest(target, evidence)
    write_walkforward_manifest(target, evidence)
    lines = target.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])["walkforward_evidence"]
    assert record["walkforward_id"] == evidence.walkforward_id
    assert record["order_submission_allowed"] is False


def test_manifest_conflict_fails(tmp_path):
    evidence = run_robust()
    target = tmp_path / "walkforward.jsonl"
    target.write_text(
        json.dumps(
            {
                "walkforward_evidence": {
                    "walkforward_id": evidence.walkforward_id,
                    "output_fingerprint": "f" * 64,
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(WalkForwardManifestError, match="CONFLICT"):
        write_walkforward_manifest(target, evidence)


def test_manifest_corruption_fails(tmp_path):
    target = tmp_path / "walkforward.jsonl"
    target.write_text("not-json\n", encoding="utf-8")
    with pytest.raises(WalkForwardManifestError, match="CORRUPT"):
        write_walkforward_manifest(target, run_robust())
