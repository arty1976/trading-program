from __future__ import annotations

import argparse
import json
from contextlib import asynccontextmanager
from decimal import Decimal
from unittest.mock import patch

import pytest

from backend.run_paper_replay_batch import (
    build_parser,
    parse_request,
    run_cli,
)


def _args(tmp_path, **overrides):
    values = {
        "dates": "2026-06-22,2026-06-23,2026-06-24",
        "no_trade_dates": "2026-06-23",
        "failure_date": None,
        "strategy_id": "paper-e2e-v1",
        "starting_cash": Decimal("100000000"),
        "manifest_dir": str(tmp_path / "manifests"),
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def test_cli_help_exits_zero():
    with pytest.raises(SystemExit) as exc:
        with patch("sys.argv", ["run_paper_replay_batch.py", "--help"]):
            build_parser().parse_args()
    assert exc.value.code == 0


def test_parse_request_maps_no_trade_and_failure_dates(tmp_path):
    request = parse_request(
        _args(
            tmp_path,
            no_trade_dates="2026-06-23",
            failure_date="2026-06-24",
        )
    )
    assert [item.scenario.value for item in request.days] == [
        "TRADE",
        "NO_TRADE",
        "FAILURE",
    ]


def test_parse_request_rejects_scenario_date_outside_batch(tmp_path):
    with pytest.raises(ValueError, match="NOT_IN_BATCH"):
        parse_request(_args(tmp_path, no_trade_dates="2026-06-30"))


def test_parse_request_rejects_failure_no_trade_conflict(tmp_path):
    with pytest.raises(ValueError, match="CONFLICTS"):
        parse_request(
            _args(
                tmp_path,
                no_trade_dates="2026-06-23",
                failure_date="2026-06-23",
            )
        )


@pytest.mark.asyncio
async def test_run_cli_passes_fixture_batch(
    p6c_database,
    tmp_path,
    monkeypatch,
    capsys,
):
    @asynccontextmanager
    async def _session_context():
        async with p6c_database["factory"]() as session:
            yield session
            await session.commit()

    import backend.run_paper_replay_batch as cli

    monkeypatch.setattr(cli, "get_db_session", _session_context)
    exit_code = await run_cli(_args(tmp_path))
    output = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert exit_code == 0
    assert output["status"] == "PASS"
    assert output["trade_session_count"] == 2
    assert output["no_trade_day_count"] == 1
    assert output["network_calls"] == 0
    assert output["oms_submit_attempted"] is False


@pytest.mark.asyncio
async def test_run_cli_returns_two_for_invalid_input(tmp_path, capsys):
    exit_code = await run_cli(_args(tmp_path, dates="2026-06-22"))
    output = json.loads(capsys.readouterr().out.strip())
    assert exit_code == 2
    assert output["status"] == "ERROR"
