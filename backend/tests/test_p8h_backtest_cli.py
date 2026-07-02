from __future__ import annotations

import json
import subprocess
import sys

from backend.tests.p8h_fixtures import P8H_FIXTURES


def _run(tmp_path, config="config_basic.json"):
    return subprocess.run(
        [
            sys.executable,
            "backend/run_backtest.py",
            "--config-json",
            str(P8H_FIXTURES / config),
            "--data-dir",
            str(P8H_FIXTURES),
            "--manifest-path",
            str(tmp_path / "manifest.jsonl"),
            "--output-json",
            str(tmp_path / "output.json"),
            "--output-md",
            str(tmp_path / "output.md"),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def test_cli_completed_exit_zero_and_writes_outputs(tmp_path):
    completed = _run(tmp_path)
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "COMPLETED"
    assert payload["network_calls"] == 0
    assert (tmp_path / "output.json").is_file()
    assert (tmp_path / "output.md").is_file()


def test_cli_invalid_input_exit_three(tmp_path):
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{}", encoding="utf-8")
    completed = subprocess.run(
        [
            sys.executable,
            "backend/run_backtest.py",
            "--config-json",
            str(invalid),
            "--data-dir",
            str(P8H_FIXTURES),
            "--manifest-path",
            str(tmp_path / "manifest.jsonl"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 3


def test_cli_unsafe_input_exit_four(tmp_path):
    unsafe = tmp_path / "unsafe.json"
    unsafe.write_text(json.dumps({"token": "do-not-store"}), encoding="utf-8")
    completed = subprocess.run(
        [
            sys.executable,
            "backend/run_backtest.py",
            "--config-json",
            str(unsafe),
            "--data-dir",
            str(P8H_FIXTURES),
            "--manifest-path",
            str(tmp_path / "manifest.jsonl"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 4


def test_cli_manifest_is_idempotent(tmp_path):
    assert _run(tmp_path).returncode == 0
    assert _run(tmp_path).returncode == 0
    assert len((tmp_path / "manifest.jsonl").read_text(encoding="utf-8").splitlines()) == 1
