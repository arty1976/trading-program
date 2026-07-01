from __future__ import annotations

import json

import backend.run_kis_virtual_multirun_readiness as cli
from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionStatus,
)
from backend.tests.p7i_fixtures import readiness_input, ready_inputs


def _write_inputs(tmp_path, values):
    paths = []
    for index, value in enumerate(values):
        path = tmp_path / f"promotion-{index}.json"
        path.write_text(
            json.dumps({"promotion_input": value.model_dump(mode="json")}),
            encoding="utf-8",
        )
        paths.append(path)
    return paths


def _args(paths, tmp_path, *extra):
    items = []
    for path in paths:
        items.extend(["--promotion-json", str(path)])
    items.extend(
        [
            "--manifest-path", str(tmp_path / "manifest.jsonl"),
            "--output-json", str(tmp_path / "output.json"),
            "--output-md", str(tmp_path / "output.md"),
            *extra,
        ]
    )
    return cli.build_parser().parse_args(items)


def test_cli_three_ready_runs_exit_zero(tmp_path, capsys):
    paths = _write_inputs(tmp_path, ready_inputs())
    code = cli.run_cli(_args(paths, tmp_path, "--json"))
    output = json.loads(capsys.readouterr().out)
    assert code == 0
    assert output["status"] == "VIRTUAL_EXECUTION_REVIEW_READY"
    assert output["virtual_execution_allowed"] is False
    assert output["network_calls"] == 0
    assert (tmp_path / "output.json").exists()
    assert (tmp_path / "output.md").exists()


def test_cli_single_run_exit_one(tmp_path, capsys):
    paths = _write_inputs(tmp_path, [readiness_input(0)])
    assert cli.run_cli(_args(paths, tmp_path)) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "NOT_READY"


def test_cli_min_ready_runs_override_is_enforced(tmp_path, capsys):
    paths = _write_inputs(tmp_path, ready_inputs())
    assert cli.run_cli(_args(paths, tmp_path, "--min-ready-runs", "4")) == 1
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "NOT_READY"
    assert "P7I_MIN_READY_RUNS_NOT_MET" in output["reason_codes"]


def test_cli_fail_promotion_exit_one(tmp_path, capsys):
    values = ready_inputs(2) + [
        readiness_input(3, status=PaperRunPromotionStatus.FAIL)
    ]
    paths = _write_inputs(tmp_path, values)
    assert cli.run_cli(_args(paths, tmp_path)) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "FAIL"


def test_cli_missing_companion_metrics_exit_three(tmp_path, capsys):
    path = tmp_path / "p7h-only.json"
    path.write_text(
        json.dumps(
            {"promotion_evidence": readiness_input(0).promotion.model_dump(mode="json")}
        ),
        encoding="utf-8",
    )
    assert cli.run_cli(_args([path], tmp_path)) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"


def test_cli_unsafe_secret_field_exit_four(tmp_path, capsys):
    path = tmp_path / "unsafe.json"
    path.write_text(json.dumps({"token": "do-not-store"}), encoding="utf-8")
    assert cli.run_cli(_args([path], tmp_path)) == 4
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
