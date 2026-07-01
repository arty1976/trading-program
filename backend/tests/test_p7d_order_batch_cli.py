from __future__ import annotations

import asyncio
import json

import backend.run_kis_virtual_order_batch_gate as cli
from backend.tests.p7a_fixtures import intent, snapshot
from backend.tests.p7d_fixtures import policy, valid_intents


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


def _write_inputs(tmp_path, intents=None):
    intents_path = tmp_path / "intents.json"
    state_path = tmp_path / "state.json"
    policy_path = tmp_path / "policy.json"
    intents_path.write_text(
        json.dumps(
            [item.model_dump(mode="json") for item in (intents or valid_intents())]
        ),
        encoding="utf-8",
    )
    state_path.write_text(
        json.dumps(snapshot().model_dump(mode="json")), encoding="utf-8"
    )
    policy_path.write_text(
        json.dumps(policy().model_dump(mode="json")), encoding="utf-8"
    )
    return intents_path, state_path, policy_path


def test_cli_accepted_exit_zero_and_outputs(tmp_path, capsys):
    intents_path, state_path, policy_path = _write_inputs(tmp_path)
    manifest = tmp_path / "out" / "batch.jsonl"
    output_json = tmp_path / "out" / "batch.json"
    output_md = tmp_path / "out" / "batch.md"
    code = asyncio.run(
        cli.run_cli(
            _args(
                "--intents-json", str(intents_path),
                "--portfolio-state-json", str(state_path),
                "--policy-json", str(policy_path),
                "--manifest-path", str(manifest),
                "--output-json", str(output_json),
                "--output-md", str(output_md),
                "--json",
            )
        )
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "BLOCKED"
    assert payload["readiness"] == "READY_FOR_SIMULATION"
    assert payload["submitted"] is False
    assert payload["oms_submit_attempted"] is False
    assert manifest.exists() and output_json.exists() and output_md.exists()


def test_cli_rejected_exit_one(tmp_path, capsys):
    duplicate = [intent(ref="same"), intent(ref="same", symbol="000660", price="500000")]
    intents_path, state_path, policy_path = _write_inputs(tmp_path, duplicate)
    code = asyncio.run(
        cli.run_cli(
            _args(
                "--intents-json", str(intents_path),
                "--portfolio-state-json", str(state_path),
                "--policy-json", str(policy_path),
                "--manifest-path", str(tmp_path / "batch.jsonl"),
            )
        )
    )
    assert code == 1
    assert "DUPLICATE_CLIENT_INTENT_REF" in json.loads(capsys.readouterr().out)["reason_codes"]


def test_cli_invalid_input_exit_three(tmp_path, capsys):
    _, state_path, _ = _write_inputs(tmp_path)
    code = asyncio.run(
        cli.run_cli(
            _args(
                "--intents-json", str(tmp_path / "missing.json"),
                "--portfolio-state-json", str(state_path),
                "--manifest-path", str(tmp_path / "batch.jsonl"),
            )
        )
    )
    assert code == 3
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"


def test_cli_unsafe_secret_field_exit_four(tmp_path, capsys):
    intents_path, state_path, _ = _write_inputs(tmp_path)
    payload = json.loads(intents_path.read_text(encoding="utf-8"))
    payload[0]["token"] = "unsafe"
    intents_path.write_text(json.dumps(payload), encoding="utf-8")
    code = asyncio.run(
        cli.run_cli(
            _args(
                "--intents-json", str(intents_path),
                "--portfolio-state-json", str(state_path),
                "--manifest-path", str(tmp_path / "batch.jsonl"),
            )
        )
    )
    assert code == 4
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
