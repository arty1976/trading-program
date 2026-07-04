from __future__ import annotations

import json

import pytest

import backend.run_factor_candidate_canary_execution as cli
from backend.portfolio.factor_candidate_canary_export import export_candidate_scoring_canary_json
from backend.tests.p8r_execution_fixtures import execution_context


@pytest.mark.asyncio
async def test_cli_exit_codes(p8o_database, tmp_path):
    plan, days, config = await execution_context(p8o_database)
    plan_path = tmp_path / "plan.json"
    config_path = tmp_path / "config.json"
    days_path = tmp_path / "days.json"
    plan_path.write_text(json.dumps(export_candidate_scoring_canary_json(plan)), encoding="utf-8")
    config_path.write_text(config.model_dump_json(), encoding="utf-8")
    days_path.write_text(json.dumps([item.model_dump(mode="json") for item in days]), encoding="utf-8")

    def args(extra=()):
        return cli.build_parser().parse_args([
            "--config-json", str(config_path),
            "--daily-inputs-json", str(days_path),
            *extra,
        ])

    assert cli.run_cli(args(("--source-plan-json", str(plan_path)))) == 0
    assert cli.run_cli(args()) == 2
    breach_days = [item.model_dump(mode="json") for item in days]
    breach_days[0]["expected_candidate_fingerprint"] = "0" * 64
    breach_path = tmp_path / "breach.json"
    breach_path.write_text(json.dumps(breach_days), encoding="utf-8")
    breach_args = cli.build_parser().parse_args([
        "--config-json", str(config_path),
        "--daily-inputs-json", str(breach_path),
        "--source-plan-json", str(plan_path),
    ])
    assert cli.run_cli(breach_args) == 1


def test_cli_unsafe_returns_four(tmp_path):
    unsafe = tmp_path / "unsafe.json"
    unsafe.write_text(json.dumps({"raw": "x"}), encoding="utf-8")
    args = cli.build_parser().parse_args([
        "--config-json", str(unsafe),
        "--daily-inputs-json", str(unsafe),
    ])
    assert cli.run_cli(args) == 4
