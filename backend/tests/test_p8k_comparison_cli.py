from __future__ import annotations

import json

import backend.run_factor_comparison as cli
from backend.tests.p8k_fixtures import baseline_policy, comparison_config


def _write_config(tmp_path, config, name="config.json"):
    path = tmp_path / name
    path.write_text(json.dumps(config.model_dump(mode="json")), encoding="utf-8")
    return path


def _args(tmp_path, config, **extra):
    items = [
        "--config-json",
        str(_write_config(tmp_path, config)),
        "--manifest-path",
        str(tmp_path / "manifest.jsonl"),
    ]
    for key, value in extra.items():
        items.extend([f"--{key}", str(value)])
    return cli.build_parser().parse_args(items)


def test_cli_improved_exit_zero(tmp_path, capsys):
    output = tmp_path / "report.md"
    assert cli.run_cli(_args(tmp_path, comparison_config(), **{"output-md": output})) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "IMPROVED"
    assert payload["submitted"] is False
    assert "grants no order permission" in output.read_text(encoding="utf-8").lower()


def test_cli_not_improved_exit_one(tmp_path, capsys):
    config = comparison_config(improved=baseline_policy())
    assert cli.run_cli(_args(tmp_path, config)) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "NOT_IMPROVED"


def test_cli_fail_exit_three(tmp_path, capsys):
    assert cli.run_cli(_args(tmp_path, comparison_config(seeds=[7]))) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "FAIL"


def test_cli_unsafe_config_exit_four(tmp_path, capsys):
    path = tmp_path / "unsafe.json"
    document = comparison_config().model_dump(mode="json")
    document["raw_payload"] = {"token": "leak"}
    path.write_text(json.dumps(document), encoding="utf-8")
    args = cli.build_parser().parse_args(
        ["--config-json", str(path), "--manifest-path", str(tmp_path / "m.jsonl")]
    )
    assert cli.run_cli(args) == 4
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
