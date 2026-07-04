from __future__ import annotations

import json

import pytest

import backend.run_factor_candidate_canary_plan as cli
from backend.portfolio.factor_candidate_canary_models import CandidateScoringCanaryStatus
from backend.portfolio.factor_candidate_canary_export import (
    export_candidate_scoring_canary_json,
)
from backend.portfolio.factor_candidate_shadow_multiday_export import (
    export_candidate_shadow_multiday_json,
)
from backend.tests.p8q_fixtures import canary_config, canary_source


@pytest.mark.asyncio
async def test_cli_exit_codes_0_2_3_and_json_output(p8o_database, tmp_path, capsys):
    source = await canary_source(p8o_database)
    source_path = tmp_path / "source.json"
    source_path.write_text(
        json.dumps(export_candidate_shadow_multiday_json(source)), encoding="utf-8"
    )
    config_path = tmp_path / "config.json"
    config_path.write_text(canary_config(source).model_dump_json(), encoding="utf-8")
    args = cli.build_parser().parse_args(
        [
            "--config-json",
            str(config_path),
            "--source-evidence-json",
            str(source_path),
            "--json",
        ]
    )
    assert cli.run_cli(args) == 0
    assert cli._EXIT[CandidateScoringCanaryStatus.DESIGN_ONLY] == 0
    assert "candidate_scoring_canary_plan" in capsys.readouterr().out

    missing_args = cli.build_parser().parse_args(
        ["--config-json", str(config_path), "--json"]
    )
    assert cli.run_cli(missing_args) == 2

    mismatch_path = tmp_path / "mismatch.json"
    mismatch_path.write_text(
        canary_config(source, expected_p8p_output_fingerprint="0" * 64).model_dump_json(),
        encoding="utf-8",
    )
    mismatch_args = cli.build_parser().parse_args(
        [
            "--config-json",
            str(mismatch_path),
            "--source-evidence-json",
            str(source_path),
        ]
    )
    assert cli.run_cli(mismatch_args) == 3


def test_cli_unsafe_input_exits_4(tmp_path):
    path = tmp_path / "unsafe.json"
    path.write_text(json.dumps({"raw": "forbidden"}), encoding="utf-8")
    args = cli.build_parser().parse_args(["--config-json", str(path)])
    assert cli.run_cli(args) == 4
