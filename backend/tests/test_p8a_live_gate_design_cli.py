from __future__ import annotations

import json

import backend.run_kis_virtual_live_gate_design as cli
from backend.portfolio.kis_virtual_live_gate_design_models import (
    REQUIRED_RISK_CHECKS,
)
from backend.tests.p8a_fixtures import (
    not_eligible_operator_package,
    operator_package_document,
)


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


def _write(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_cli_design_ready_outputs_manifest_and_exports(tmp_path, capsys):
    package_path = tmp_path / "operator-package.json"
    manifest = tmp_path / "manifest.jsonl"
    output_json = tmp_path / "design.json"
    output_md = tmp_path / "design.md"
    _write(package_path, operator_package_document())
    code = cli.run_cli(
        _args(
            "--operator-package-json", str(package_path),
            "--manifest-path", str(manifest),
            "--output-json", str(output_json),
            "--output-md", str(output_md),
            "--json",
        )
    )
    result = json.loads(capsys.readouterr().out)
    assert code == 0
    assert result["status"] == "DESIGN_READY"
    assert result["order_submission_allowed"] is False
    assert manifest.exists() and output_json.exists() and output_md.exists()


def test_cli_not_ready_returns_one(tmp_path, capsys):
    package_path = tmp_path / "operator-package.json"
    _write(package_path, operator_package_document(not_eligible_operator_package()))
    code = cli.run_cli(
        _args(
            "--operator-package-json", str(package_path),
            "--manifest-path", str(tmp_path / "manifest.jsonl"),
        )
    )
    assert code == 1
    assert json.loads(capsys.readouterr().out)["status"] == "NOT_READY"


def test_cli_missing_risk_check_returns_one(tmp_path, capsys):
    package_path = tmp_path / "operator-package.json"
    policy_path = tmp_path / "policy.json"
    _write(package_path, operator_package_document())
    _write(policy_path, {"defined_risk_checks": list(REQUIRED_RISK_CHECKS[:-1])})
    code = cli.run_cli(
        _args(
            "--operator-package-json", str(package_path),
            "--risk-policy-json", str(policy_path),
            "--manifest-path", str(tmp_path / "manifest.jsonl"),
        )
    )
    assert code == 1
    assert json.loads(capsys.readouterr().out)["status"] == "NOT_READY"


def test_cli_unsafe_input_returns_four(tmp_path, capsys):
    package_path = tmp_path / "unsafe.json"
    document = operator_package_document()
    document["raw_payload"] = {"api_token": "unsafe"}
    _write(package_path, document)
    code = cli.run_cli(
        _args(
            "--operator-package-json", str(package_path),
            "--manifest-path", str(tmp_path / "manifest.jsonl"),
        )
    )
    assert code == 4
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"


def test_cli_invalid_json_returns_three(tmp_path, capsys):
    package_path = tmp_path / "invalid.json"
    package_path.write_text("not-json", encoding="utf-8")
    code = cli.run_cli(
        _args(
            "--operator-package-json", str(package_path),
            "--manifest-path", str(tmp_path / "manifest.jsonl"),
        )
    )
    assert code == 3
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
