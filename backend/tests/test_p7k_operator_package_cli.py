from __future__ import annotations

import json

import backend.run_kis_virtual_operator_package as cli
from backend.tests.p7k_fixtures import (
    approved_source,
    not_ready_source,
    p7j_export_document,
)


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


def _write_source(path, source):
    path.write_text(
        json.dumps(p7j_export_document(source), ensure_ascii=False),
        encoding="utf-8",
    )


def test_cli_ready_outputs_manifest_json_and_markdown(tmp_path, capsys):
    source_path = tmp_path / "readiness.json"
    manifest = tmp_path / "manifest.jsonl"
    output_json = tmp_path / "package.json"
    output_md = tmp_path / "package.md"
    _write_source(source_path, approved_source())
    code = cli.run_cli(
        _args(
            "--readiness-json", str(source_path),
            "--manifest-path", str(manifest),
            "--output-json", str(output_json),
            "--output-md", str(output_md),
            "--json",
        )
    )
    result = json.loads(capsys.readouterr().out)
    assert code == 0
    assert result["status"] == "OPERATOR_PACKAGE_READY"
    assert result["order_submission_allowed"] is False
    assert manifest.exists() and output_json.exists() and output_md.exists()


def test_cli_not_eligible_returns_one(tmp_path, capsys):
    source_path = tmp_path / "not-ready.json"
    _write_source(source_path, not_ready_source())
    code = cli.run_cli(
        _args(
            "--readiness-json", str(source_path),
            "--manifest-path", str(tmp_path / "manifest.jsonl"),
        )
    )
    assert code == 1
    assert json.loads(capsys.readouterr().out)["status"] == "NOT_ELIGIBLE"


def test_cli_unsafe_input_returns_four(tmp_path, capsys):
    source_path = tmp_path / "unsafe.json"
    document = p7j_export_document(approved_source())
    document["raw_payload"] = {"api_token": "not-safe"}
    source_path.write_text(json.dumps(document), encoding="utf-8")
    code = cli.run_cli(
        _args(
            "--readiness-json", str(source_path),
            "--manifest-path", str(tmp_path / "manifest.jsonl"),
        )
    )
    assert code == 4
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"


def test_cli_invalid_json_returns_three(tmp_path, capsys):
    source_path = tmp_path / "invalid.json"
    source_path.write_text("not-json", encoding="utf-8")
    code = cli.run_cli(
        _args(
            "--readiness-json", str(source_path),
            "--manifest-path", str(tmp_path / "manifest.jsonl"),
        )
    )
    assert code == 3
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
