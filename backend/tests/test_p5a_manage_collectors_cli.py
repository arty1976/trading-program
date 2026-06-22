import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.manage_collectors import async_main, build_parser


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/collectors"


@pytest.mark.asyncio
async def test_cli_fixture_run_exits_zero_with_safe_counts(capsys):
    args = build_parser().parse_args(
        [
            "--collector",
            "krx-listed",
            "--fixture",
            str(FIXTURES / "krx_listed_stocks_sample.json"),
            "--json",
        ]
    )
    assert await async_main(args) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "PASS"
    assert payload["record_count"] == 2
    assert payload["network_calls"] == 0
    assert "records" not in payload


@pytest.mark.asyncio
async def test_cli_real_smoke_without_confirm_exits_two(capsys):
    args = build_parser().parse_args(
        ["--collector", "krx-listed", "--real-smoke", "--json"]
    )
    assert await async_main(args) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["exit_code"] == 2
    assert payload["network_calls"] == 0


@pytest.mark.asyncio
async def test_cli_real_smoke_missing_key_exits_three_without_secret(capsys):
    args = build_parser().parse_args(
        [
            "--collector",
            "dart-disclosures",
            "--real-smoke",
            "--confirm-real-data-smoke",
            "--json",
        ]
    )
    secret = "DART-SECRET-MUST-NOT-PRINT"
    settings = SimpleNamespace(DART_API_KEY=None, unrelated_value=secret)
    assert await async_main(args, settings=settings) == 3
    output = capsys.readouterr().out
    assert secret not in output
    assert json.loads(output)["exit_code"] == 3


@pytest.mark.asyncio
async def test_cli_fixture_schema_failure_exits_four(tmp_path, capsys):
    bad_fixture = tmp_path / "bad.json"
    bad_fixture.write_text(
        json.dumps(
            {
                "schema_version": "p5a.v1",
                "collector_name": "krx-daily",
                "source": "fixture",
                "collected_at": "2026-06-22T16:00:00+09:00",
                "records": [{"symbol": "005930"}],
            }
        ),
        encoding="utf-8",
    )
    args = build_parser().parse_args(
        [
            "--collector",
            "krx-daily",
            "--fixture",
            str(bad_fixture),
            "--json",
        ]
    )
    assert await async_main(args) == 4
    assert json.loads(capsys.readouterr().out)["exit_code"] == 4


@pytest.mark.asyncio
async def test_cli_writes_secret_free_manifest(tmp_path, capsys):
    args = build_parser().parse_args(
        [
            "--collector",
            "dart-financials",
            "--fixture",
            str(FIXTURES / "dart_financials_sample.json"),
            "--write-manifest",
            "--manifest-root",
            str(tmp_path),
            "--json",
        ]
    )
    assert await async_main(args) == 0
    payload = json.loads(capsys.readouterr().out)
    manifest_path = Path(payload["manifest_path"])
    manifest_text = manifest_path.read_text(encoding="utf-8").lower()
    assert manifest_path.is_file()
    assert "api_key" not in manifest_text
    assert "token" not in manifest_text
    assert "account_no" not in manifest_text
