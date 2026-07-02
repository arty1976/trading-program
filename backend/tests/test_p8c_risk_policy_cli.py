from __future__ import annotations

import json

import backend.run_kis_virtual_risk_policy as cli
from backend.tests.p8c_fixtures import complete_policy, ready_design_document


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


def _write(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_cli_ready_outputs_manifest_and_exports(tmp_path, capsys):
    design = tmp_path / "design.json"
    policy = tmp_path / "policy.json"
    manifest = tmp_path / "manifest.jsonl"
    output_json = tmp_path / "risk-policy.json"
    output_md = tmp_path / "risk-policy.md"
    _write(design, ready_design_document())
    _write(policy, complete_policy().model_dump(mode="json"))
    code = cli.run_cli(
        _args(
            "--design-json",
            str(design),
            "--risk-policy-json",
            str(policy),
            "--manifest-path",
            str(manifest),
            "--output-json",
            str(output_json),
            "--output-md",
            str(output_md),
            "--json",
        )
    )
    result = json.loads(capsys.readouterr().out)
    assert code == 0
    assert result["status"] == "RISK_POLICY_READY"
    assert result["order_submission_allowed"] is False
    assert manifest.exists() and output_json.exists() and output_md.exists()


def test_cli_not_ready_returns_one(tmp_path, capsys):
    design = tmp_path / "design.json"
    policy = tmp_path / "policy.json"
    _write(design, ready_design_document())
    _write(policy, complete_policy(max_order_notional_krw=None).model_dump(mode="json"))
    code = cli.run_cli(
        _args(
            "--design-json",
            str(design),
            "--risk-policy-json",
            str(policy),
            "--manifest-path",
            str(tmp_path / "manifest.jsonl"),
        )
    )
    assert code == 1
    assert json.loads(capsys.readouterr().out)["status"] == "NOT_READY"


def test_cli_unsafe_input_returns_four(tmp_path, capsys):
    design = tmp_path / "unsafe.json"
    policy = tmp_path / "policy.json"
    document = ready_design_document()
    document["raw_payload"] = {"api_token": "unsafe"}
    _write(design, document)
    _write(policy, complete_policy().model_dump(mode="json"))
    code = cli.run_cli(
        _args(
            "--design-json",
            str(design),
            "--risk-policy-json",
            str(policy),
            "--manifest-path",
            str(tmp_path / "manifest.jsonl"),
        )
    )
    assert code == 4
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"


def test_cli_invalid_json_returns_three(tmp_path, capsys):
    design = tmp_path / "invalid.json"
    policy = tmp_path / "policy.json"
    design.write_text("not-json", encoding="utf-8")
    _write(policy, complete_policy().model_dump(mode="json"))
    code = cli.run_cli(
        _args(
            "--design-json",
            str(design),
            "--risk-policy-json",
            str(policy),
            "--manifest-path",
            str(tmp_path / "manifest.jsonl"),
        )
    )
    assert code == 3
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
