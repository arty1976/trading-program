from __future__ import annotations

import asyncio
import json

import backend.run_kis_virtual_order_boundary as cli
from backend.portfolio.kis_virtual_order_models import VirtualOrderSide
from backend.tests.p7a_fixtures import intent, snapshot


def _args(**kwargs):
    argv = []
    for key, value in kwargs.items():
        flag = "--" + key.replace("_", "-")
        if value is True:
            argv.append(flag)
        elif value is not None:
            argv.extend([flag, str(value)])
    return cli.build_parser().parse_args(argv)


def _write(tmp_path, order_intent):
    intent_path = tmp_path / "intent.json"
    snapshot_path = tmp_path / "snapshot.json"
    intent_path.write_text(json.dumps(order_intent.model_dump(mode="json")), encoding="utf-8")
    snapshot_path.write_text(json.dumps(snapshot().model_dump(mode="json")), encoding="utf-8")
    return intent_path, snapshot_path


def _run(argv):
    return asyncio.run(cli.run_cli(argv))


def test_cli_blocked_exit_zero(tmp_path, capsys):
    intent_path, snapshot_path = _write(tmp_path, intent(quantity=1, price="1000000"))
    code = _run(
        _args(
            intent_json=str(intent_path),
            portfolio_snapshot=str(snapshot_path),
            manifest_dir=str(tmp_path / "out"),
            export_json=str(tmp_path / "out" / "decision.json"),
            export_md=str(tmp_path / "out" / "decision.md"),
        )
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["status"] == "BLOCKED"
    assert payload["submitted"] is False
    assert payload["order_endpoint_called"] is False
    assert payload["cash_order_endpoint_called"] is False
    assert payload["oms_submit_attempted"] is False
    assert payload["kis_real_order_enabled"] is False
    assert (tmp_path / "out" / "kis_virtual_order_manifest.jsonl").exists()
    assert (tmp_path / "out" / "decision.json").exists()
    assert (tmp_path / "out" / "decision.md").read_text(encoding="utf-8").startswith(
        "# KIS Virtual Order Boundary Decision"
    )


def test_cli_rejected_exit_one(tmp_path, capsys):
    intent_path, snapshot_path = _write(
        tmp_path, intent(side=VirtualOrderSide.BUY, quantity=100, price="1000000")
    )
    code = _run(
        _args(
            intent_json=str(intent_path),
            portfolio_snapshot=str(snapshot_path),
            manifest_dir=str(tmp_path / "out"),
        )
    )
    assert code == 1
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["status"] == "REJECTED"
    assert payload["submitted"] is False


def test_cli_invalid_input_exit_three(tmp_path, capsys):
    code = _run(
        _args(
            intent_json=str(tmp_path / "missing.json"),
            portfolio_snapshot=str(tmp_path / "missing2.json"),
            manifest_dir=str(tmp_path / "out"),
        )
    )
    assert code == 3
    assert json.loads(capsys.readouterr().out.strip())["status"] == "ERROR"
