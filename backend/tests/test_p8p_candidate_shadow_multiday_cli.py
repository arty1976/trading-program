from __future__ import annotations

import json

import pytest

import backend.run_factor_candidate_shadow_multiday as cli
from backend.portfolio.factor_candidate_shadow_multiday_aggregator import (
    build_candidate_shadow_multiday_evidence,
)
from backend.portfolio.factor_candidate_shadow_multiday_models import (
    CandidateShadowMultidayStatus,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowRolloutStatus,
)
from backend.tests.p8o_fixtures import P8O_NOW, shadow_evidence
from backend.tests.p8p_fixtures import permissive_multiday_config, stored_window


class _SessionContext:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, *_args):
        return False


@pytest.mark.asyncio
async def test_cli_status_exit_codes_and_json_output(p8o_database, tmp_path, monkeypatch, capsys):
    async with p8o_database["factory"]() as session:
        base = await shadow_evidence(session)
    config = permissive_multiday_config(base, count=2)
    rows = stored_window(base, 2)
    evidence_by_status = {
        CandidateShadowMultidayStatus.STAGED_ROLLOUT_CANDIDATE: build_candidate_shadow_multiday_evidence(rows, config, now=P8O_NOW),
        CandidateShadowMultidayStatus.STAGED_ROLLOUT_BLOCKED: build_candidate_shadow_multiday_evidence(
            [rows[0].model_copy(update={"rollout_status": CandidateShadowRolloutStatus.ROLLOUT_BLOCKED}), rows[1]],
            permissive_multiday_config(base, count=2, min_rollout_candidate_ratio="1"),
            now=P8O_NOW,
        ),
        CandidateShadowMultidayStatus.REVIEW_ONLY: build_candidate_shadow_multiday_evidence(
            stored_window(base, 2, rollout_status=CandidateShadowRolloutStatus.REVIEW_ONLY), config, now=P8O_NOW
        ),
        CandidateShadowMultidayStatus.NOT_READY: build_candidate_shadow_multiday_evidence([], config, now=P8O_NOW),
        CandidateShadowMultidayStatus.FAIL: build_candidate_shadow_multiday_evidence(
            rows, permissive_multiday_config(base, count=2, min_validation_days=3), now=P8O_NOW
        ),
    }
    config_path = tmp_path / "config.json"
    config_path.write_text(config.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr(cli, "get_db_session", lambda: _SessionContext())
    selected = evidence_by_status[CandidateShadowMultidayStatus.STAGED_ROLLOUT_CANDIDATE]

    async def fake_aggregate(*_args, **_kwargs):
        return selected

    monkeypatch.setattr(cli, "aggregate_candidate_shadow_multiday", fake_aggregate)
    args = cli.build_parser().parse_args(["--config-json", str(config_path), "--json"])
    assert await cli.run_cli(args) == 0
    assert "candidate_shadow_multiday_aggregation" in capsys.readouterr().out
    assert {status: cli._EXIT[status] for status in evidence_by_status} == {
        CandidateShadowMultidayStatus.STAGED_ROLLOUT_CANDIDATE: 0,
        CandidateShadowMultidayStatus.STAGED_ROLLOUT_BLOCKED: 1,
        CandidateShadowMultidayStatus.REVIEW_ONLY: 0,
        CandidateShadowMultidayStatus.NOT_READY: 2,
        CandidateShadowMultidayStatus.FAIL: 1,
    }


@pytest.mark.asyncio
async def test_cli_invalid_and_unsafe_inputs_exit_3_and_4(tmp_path):
    invalid = tmp_path / "invalid.json"
    invalid.write_text("[]", encoding="utf-8")
    unsafe = tmp_path / "unsafe.json"
    unsafe.write_text(json.dumps({"raw": "forbidden"}), encoding="utf-8")
    invalid_args = cli.build_parser().parse_args(["--config-json", str(invalid)])
    unsafe_args = cli.build_parser().parse_args(["--config-json", str(unsafe)])
    assert await cli.run_cli(invalid_args) == 3
    assert await cli.run_cli(unsafe_args) == 4
