from __future__ import annotations

import json

import pytest

from backend.paper_trading.report_manifest import (
    PaperReportManifest,
    PaperReportManifestError,
    build_paper_report_manifest,
    write_paper_report_manifest,
)


def test_report_manifest_is_pass_and_secret_safe(p6d_report):
    manifest = build_paper_report_manifest(
        report=p6d_report["report"],
        now=p6d_report["generated_at"],
    )
    serialized = json.dumps(manifest.model_dump(mode="json")).lower()
    assert manifest.status == "PASS"
    assert manifest.network_calls == 0
    assert manifest.oms_submit_attempted is False
    assert manifest.contains_broker_identifiers is False
    assert "broker_order_id" not in serialized
    assert "account_no" not in serialized
    assert "raw_openrouter" not in serialized


def test_report_manifest_appends_jsonl(tmp_path, p6d_report):
    manifest = build_paper_report_manifest(
        report=p6d_report["report"],
        now=p6d_report["generated_at"],
    )
    path = tmp_path / "paper-daily-report.jsonl"
    write_paper_report_manifest(path, manifest)
    write_paper_report_manifest(path, manifest)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert PaperReportManifest.model_validate_json(lines[0]) == manifest


def test_report_manifest_blocks_tampered_report(p6d_report):
    report = p6d_report["report"].model_construct(
        **{
            **p6d_report["report"].__dict__,
            "output_fingerprint": "0" * 64,
        }
    )
    with pytest.raises(PaperReportManifestError, match="NOT_PASS"):
        build_paper_report_manifest(
            report=report,
            now=p6d_report["generated_at"],
        )


def test_report_manifest_rejects_naive_time(p6d_report):
    with pytest.raises(Exception, match="timezone-aware"):
        build_paper_report_manifest(
            report=p6d_report["report"],
            now=p6d_report["generated_at"].replace(tzinfo=None),
        )
