from __future__ import annotations

import asyncio
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

from backend.paper_trading.promotion_evidence_builder import (
    build_promotion_evidence_pack,
)
from backend.paper_trading.promotion_evidence_manifest import (
    write_promotion_evidence_manifest,
)
from backend.paper_trading.promotion_evidence_models import EvidenceWarning
from backend.paper_trading.virtual_readiness_gate import evaluate_virtual_readiness
from backend.run_kis_virtual_readonly_smoke import build_parser, run_cli
from backend.tests.p6f_fixtures import build_batch, no_trade_day, pass_day


KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 6, 30, 17, 0, tzinfo=KST)


def _batch():
    return build_batch(
        [
            pass_day(date(2026, 6, 22)),
            no_trade_day(date(2026, 6, 23)),
            pass_day(date(2026, 6, 24)),
        ]
    )


def _readiness_manifest(tmp_path, warnings=None):
    pack = build_promotion_evidence_pack(_batch(), now=NOW, warnings=warnings)
    decision = evaluate_virtual_readiness(pack, now=NOW)
    path = tmp_path / "promotion_evidence_manifest.jsonl"
    write_promotion_evidence_manifest(path, pack, decision)
    return path


def _fixture_file(tmp_path):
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
    path = tmp_path / "readout.json"
    path.write_text(json.dumps(readout), encoding="utf-8")
    return path, today


def _run(argv):
    return asyncio.run(run_cli(build_parser().parse_args(argv)))


def test_cli_fixture_pass_exit_zero(tmp_path, capsys):
    manifest = _readiness_manifest(tmp_path)
    fixture, today = _fixture_file(tmp_path)
    code = _run(
        [
            "--readiness-manifest",
            str(manifest),
            "--fixture",
            str(fixture),
            "--as-of-date",
            today.isoformat(),
            "--manifest-dir",
            str(tmp_path / "out"),
            "--markdown-out",
            str(tmp_path / "out" / "smoke.md"),
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["status"] == "PASS"
    assert payload["mode"] == "FIXTURE"
    assert payload["network_calls"] == 0
    assert payload["oms_submit_attempted"] is False
    assert payload["order_endpoint_called"] is False
    assert payload["signing_endpoint_called"] is False
    assert payload["live_auto_enabled"] is False
    assert payload["kis_real_order_enabled"] is False
    assert (tmp_path / "out" / "kis_virtual_readonly_manifest.jsonl").exists()
    assert (tmp_path / "out" / "smoke.md").read_text(encoding="utf-8").startswith(
        "# KIS Virtual Read-Only Smoke"
    )


def test_cli_missing_readiness_manifest_is_fail_closed(tmp_path, capsys):
    code = _run(
        ["--readiness-manifest", str(tmp_path / "missing.jsonl"), "--manifest-dir", str(tmp_path / "out")]
    )
    assert code == 3
    assert json.loads(capsys.readouterr().out.strip())["status"] == "ERROR"


def test_cli_requires_ready_decision(tmp_path, capsys):
    manifest = _readiness_manifest(tmp_path, warnings=[EvidenceWarning(code="manual_review")])
    fixture, today = _fixture_file(tmp_path)
    code = _run(
        [
            "--readiness-manifest",
            str(manifest),
            "--fixture",
            str(fixture),
            "--as-of-date",
            today.isoformat(),
            "--manifest-dir",
            str(tmp_path / "out"),
        ]
    )
    assert code == 3
    assert "NO_READY_READINESS_DECISION_FOUND" in json.loads(capsys.readouterr().out.strip())["reason"]


def test_cli_real_smoke_without_credentials_is_fail_closed(tmp_path, capsys):
    manifest = _readiness_manifest(tmp_path)
    code = _run(
        [
            "--readiness-manifest",
            str(manifest),
            "--manifest-dir",
            str(tmp_path / "out"),
            "--confirm-kis-virtual-readonly-smoke",
        ]
    )
    # Building the real KIS adapter must fail closed in non-virtual settings,
    # never falling back to an unconfirmed contact.
    assert code == 3
    assert json.loads(capsys.readouterr().out.strip())["status"] == "ERROR"
