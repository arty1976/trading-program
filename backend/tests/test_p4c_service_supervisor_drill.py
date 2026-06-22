from types import SimpleNamespace
from pathlib import Path
from xml.etree import ElementTree

import pytest

from backend.operations.service_supervisor_drill import (
    ServiceSupervisorDrill,
    SupervisorDrillStatus,
)


@pytest.mark.asyncio
async def test_supervisor_drill_proves_restart_guards_without_external_io(tmp_path):
    report = await ServiceSupervisorDrill(
        settings=SimpleNamespace(
            LIVE_AUTO_ENABLED=False,
            KIS_REAL_ORDER_ENABLED=False,
        ),
        temporary_root=tmp_path,
    ).run()

    assert report.status == SupervisorDrillStatus.PASS
    assert report.release_authorized is False
    assert report.network_calls == 0
    assert report.order_api_calls == 0
    assert report.service_manager_actions == 0
    assert report.alert_worker_policy.execution_model == "one-shot"
    assert report.alert_worker_policy.interval_seconds == 60
    assert report.alert_worker_policy.overlap_policy == "FORBID"
    assert {item.scenario_id for item in report.scenarios} == {
        "production_flags_locked",
        "alert_worker_one_shot_policy",
        "durable_latch_survives_restart",
        "restore_guard_survives_restart",
    }
    assert all(item.status == SupervisorDrillStatus.PASS for item in report.scenarios)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_supervisor_drill_fails_when_release_flag_is_enabled(tmp_path):
    report = await ServiceSupervisorDrill(
        settings=SimpleNamespace(
            LIVE_AUTO_ENABLED=True,
            KIS_REAL_ORDER_ENABLED=False,
        ),
        temporary_root=tmp_path,
    ).run()

    assert report.status == SupervisorDrillStatus.FAIL
    flag_result = next(
        item for item in report.scenarios if item.scenario_id == "production_flags_locked"
    )
    assert flag_result.observed_outcome == "UNSAFE_FLAG_ENABLED"
    assert report.release_authorized is False


def test_service_manager_templates_encode_one_shot_and_no_overlap_policy():
    root = Path(__file__).resolve().parents[2]
    service = (root / "deploy/systemd/quant-alert-worker.service").read_text(
        encoding="utf-8"
    )
    timer = (root / "deploy/systemd/quant-alert-worker.timer").read_text(
        encoding="utf-8"
    )
    windows_task = (
        root / "deploy/windows/quant-alert-worker-task.xml.example"
    ).read_text(encoding="utf-8")
    runbook = (root / "docs/backup_restore_supervisor_runbook_v1.md").read_text(
        encoding="utf-8"
    )

    assert "Type=oneshot" in service
    assert "--process-once --confirm-real-telegram --limit 100" in service
    assert "OnUnitActiveSec=60s" in timer
    assert "Persistent=true" in timer
    assert "<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>" in windows_task
    assert "<Interval>PT1M</Interval>" in windows_task
    assert ElementTree.fromstring(windows_task).tag.endswith("Task")
    assert "LIVE_AUTO_ENABLED=false" in runbook
    assert "KIS_REAL_ORDER_ENABLED=false" in runbook
    assert "older but still-fresh checkpoint is rejected" in runbook
