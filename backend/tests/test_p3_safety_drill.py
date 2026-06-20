import json
import logging
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

from backend.config import Settings
from backend.execution.kis_adapter import KISReadOnlySmokeResult
from backend.operations.safety_drill import DrillStatus, ProductionSafetyDrill
from backend.run_kis_readonly_smoke import async_main as smoke_async_main
from backend.run_safety_drill import async_main as drill_async_main


KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 6, 20, 11, 30, tzinfo=KST)


def settings(**updates):
    base = Settings(_env_file=None)
    return base.model_copy(update=updates)


@pytest.mark.asyncio
async def test_offline_drill_passes_but_never_authorizes_release():
    report = await ProductionSafetyDrill(
        settings=settings(), now_provider=lambda: NOW
    ).run()
    assert report.status == DrillStatus.PASS
    assert report.release_authorized is False
    assert report.network_calls == 0
    assert report.order_api_calls == 0
    assert report.started_at.tzinfo is not None
    assert "KILL_SWITCH_STATE_IS_PROCESS_LOCAL" in report.warnings


@pytest.mark.asyncio
async def test_offline_drill_covers_all_required_stop_scenarios():
    report = await ProductionSafetyDrill(
        settings=settings(), now_provider=lambda: NOW
    ).run()
    scenario_ids = {item.scenario_id for item in report.scenarios}
    assert scenario_ids == {
        "production_flags_locked",
        "kill_switch_blocks",
        "emergency_stop_blocks",
        "live_approval_decisions",
        "reconciler_mismatch_blocks",
        "missing_release_manifest_blocks",
        "real_order_boundary_blocks",
    }
    assert all(item.status == DrillStatus.PASS for item in report.scenarios)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "updates",
    [
        {"LIVE_AUTO_ENABLED": True},
        {"KIS_REAL_ORDER_ENABLED": True},
        {"KILL_SWITCH_ENABLED": False},
    ],
)
async def test_offline_drill_fails_when_a_safety_lock_is_removed(updates):
    report = await ProductionSafetyDrill(
        settings=settings(**updates), now_provider=lambda: NOW
    ).run()
    assert report.status == DrillStatus.FAIL
    assert report.release_authorized is False


@pytest.mark.asyncio
async def test_unexpected_scenario_error_does_not_leak_message():
    drill = ProductionSafetyDrill(settings=settings(), now_provider=lambda: NOW)

    async def broken_scenario():
        raise RuntimeError("app_secret=must-not-escape")

    drill._missing_manifest_blocks = broken_scenario
    report = await drill.run()
    serialized = report.model_dump_json()
    assert report.status == DrillStatus.FAIL
    assert "must-not-escape" not in serialized
    assert "RuntimeError" in serialized


@pytest.mark.asyncio
async def test_drill_cli_json_is_parseable_and_release_is_false(capsys):
    with patch(
        "backend.run_safety_drill.get_settings",
        return_value=settings(),
    ):
        exit_code = await drill_async_main(json_output=True)
    payload = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert payload["status"] == "PASS"
    assert payload["release_authorized"] is False


@pytest.mark.asyncio
async def test_read_only_smoke_requires_explicit_confirmation(capsys):
    with patch("backend.run_kis_readonly_smoke.create_kis_adapter") as create:
        exit_code = await smoke_async_main(confirmed=False, json_output=True)
    payload = json.loads(capsys.readouterr().out)
    assert exit_code == 2
    assert payload["status"] == "ERROR"
    create.assert_not_called()


@pytest.mark.asyncio
async def test_read_only_smoke_refuses_unsafe_release_flags(capsys):
    unsafe = settings(LIVE_AUTO_ENABLED=True)
    with patch(
        "backend.run_kis_readonly_smoke.get_settings",
        return_value=unsafe,
    ), patch("backend.run_kis_readonly_smoke.create_kis_adapter") as create:
        exit_code = await smoke_async_main(confirmed=True, json_output=True)
    assert exit_code == 3
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
    create.assert_not_called()


@pytest.mark.asyncio
async def test_read_only_smoke_outputs_counts_only(capsys):
    safe_settings = settings()
    adapter = SimpleNamespace()
    result = KISReadOnlySmokeResult(
        status="PASS",
        checked_at=NOW,
        environment="real",
        position_count=2,
        open_order_count=1,
    )

    async def noisy_smoke(adapter):
        logging.critical("this log must not corrupt JSON")
        return result

    with patch(
        "backend.run_kis_readonly_smoke.get_settings",
        return_value=safe_settings,
    ), patch(
        "backend.run_kis_readonly_smoke.create_kis_adapter",
        return_value=adapter,
    ), patch(
        "backend.run_kis_readonly_smoke.run_kis_read_only_smoke",
        new=noisy_smoke,
    ):
        exit_code = await smoke_async_main(confirmed=True, json_output=True)

    payload = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert payload["position_count"] == 2
    assert payload["open_order_count"] == 1
    assert payload["order_submission_enabled"] is False
    assert "symbol" not in payload
    assert "account" not in payload
