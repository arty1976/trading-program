from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

import backend.run_kis_virtual_readonly_evidence as cli
from backend.portfolio.kis_virtual_readonly_smoke import run_kis_virtual_readonly_smoke
from backend.portfolio.kis_virtual_state_adapter import KisVirtualPortfolioStateAdapter
from backend.tests.p6i_fixtures import ready_decision


KST = ZoneInfo("Asia/Seoul")


def _args(**kwargs):
    argv = []
    for key, value in kwargs.items():
        flag = "--" + key.replace("_", "-")
        if value is True:
            argv.append(flag)
        elif value is not None:
            argv.extend([flag, str(value)])
    return cli.build_parser().parse_args(argv)


@pytest.fixture
def patched_db(p6i_database, monkeypatch):
    factory = p6i_database["factory"]

    def _factory():
        @asynccontextmanager
        async def _cm():
            async with factory() as session:
                yield session

        return _cm()

    monkeypatch.setattr(cli, "get_db_session", _factory)
    return p6i_database


@pytest.fixture
def fresh_evidence(tmp_path):
    """Build a smoke result + snapshot at the real clock so the CLI's
    wall-clock ``now`` does not flag the snapshot as stale.

    This is a *sync* fixture, so ``asyncio.run`` executes outside the async
    test's event loop.
    """
    now = datetime.now(KST)
    today = now.date()
    readout = {
        "environment": "virtual",
        "as_of_date": today.isoformat(),
        "observed_at": now.isoformat(),
        "cash": {
            "available_cash_krw": "40000000",
            "settled_cash_krw": "40000000",
            "total_cash_krw": "40000000",
            "total_equity_krw": "100000000",
        },
        "positions": [
            {
                "symbol": "005930",
                "name": "Samsung",
                "held_shares": 100,
                "market_value_krw": "12000000",
                "sector": "TECH",
                "theme": "AI",
            }
        ],
        "pending_orders": [],
        "source_query_fingerprint": "a" * 64,
        "network_calls": 0,
    }
    decision = ready_decision()
    smoke = asyncio.run(
        run_kis_virtual_readonly_smoke(
            readiness=decision, now=now, as_of_date=today, fixture_readout=readout
        )
    )
    snapshot = KisVirtualPortfolioStateAdapter().to_portfolio_state(
        readout, as_of_date=today, now=now
    )
    doc = {
        "kis_virtual_readonly_smoke": smoke.model_dump(mode="json"),
        "portfolio_state_snapshot": snapshot.model_dump(mode="json"),
    }
    path = tmp_path / "smoke.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return smoke, path


@pytest.mark.asyncio
async def test_cli_record_status_review_export_flow(patched_db, fresh_evidence, capsys):
    smoke, record_path = fresh_evidence

    code = await cli.run_cli(_args(record_smoke=True, smoke_result_json=str(record_path), json=True))
    assert code == 0
    assert json.loads(capsys.readouterr().out.strip())["stored"] is True

    code = await cli.run_cli(_args(status=True, smoke_result_id=smoke.result_id, json=True))
    assert code == 2
    assert json.loads(capsys.readouterr().out.strip())["readiness_outcome"] == "MISSING_REVIEW"

    code = await cli.run_cli(
        _args(
            review=True,
            smoke_result_id=smoke.result_id,
            operator="alice",
            decision="APPROVED",
            reason="verified",
            json=True,
        )
    )
    assert code == 0
    capsys.readouterr()

    code = await cli.run_cli(_args(status=True, smoke_result_id=smoke.result_id, json=True))
    assert code == 0
    assert json.loads(capsys.readouterr().out.strip())["readiness_outcome"] == "READY"

    code = await cli.run_cli(_args(export=True, smoke_result_id=smoke.result_id, format="json"))
    assert code == 0
    bundle = json.loads(capsys.readouterr().out.strip())
    assert bundle["readiness_outcome"] == "READY"
    for forbidden in ("account_no", "hashkey", "tr_id", "broker_order_id"):
        assert forbidden not in json.dumps(bundle).lower()


@pytest.mark.asyncio
async def test_cli_reject_review_exit_one(patched_db, fresh_evidence, capsys):
    smoke, record_path = fresh_evidence
    await cli.run_cli(_args(record_smoke=True, smoke_result_json=str(record_path), json=True))
    capsys.readouterr()
    code = await cli.run_cli(
        _args(
            review=True,
            smoke_result_id=smoke.result_id,
            operator="bob",
            decision="REJECTED",
            reason="needs rerun",
            json=True,
        )
    )
    assert code == 1
    assert json.loads(capsys.readouterr().out.strip())["decision"] == "REJECTED"


@pytest.mark.asyncio
async def test_cli_record_missing_input_exit_three(patched_db, capsys):
    code = await cli.run_cli(_args(record_smoke=True, json=True))
    assert code == 3
    assert json.loads(capsys.readouterr().out.strip())["status"] == "ERROR"


@pytest.mark.asyncio
async def test_cli_status_unknown_id_exit_three(patched_db, capsys):
    code = await cli.run_cli(_args(status=True, smoke_result_id="KVS-" + "a" * 24, json=True))
    assert code == 3
    assert json.loads(capsys.readouterr().out.strip())["status"] == "ERROR"
