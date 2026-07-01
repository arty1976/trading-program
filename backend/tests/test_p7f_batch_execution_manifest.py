from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_batch_execution_manifest import (
    VirtualOrderBatchExecutionManifestError,
    write_execution_plan_manifest,
)
from backend.portfolio.kis_virtual_batch_execution_models import (
    ExecutionRollbackPolicy,
)
from backend.tests.p7f_fixtures import plan


def test_manifest_appends_once_and_is_idempotent(tmp_path):
    item = plan()
    path = tmp_path / "kis_virtual_batch_execution_manifest.jsonl"
    write_execution_plan_manifest(path, item)
    write_execution_plan_manifest(path, item)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 1


def test_manifest_detects_idempotency_conflict(tmp_path):
    item = plan()
    path = tmp_path / "kis_virtual_batch_execution_manifest.jsonl"
    write_execution_plan_manifest(path, item)
    forged = path.read_text(encoding="utf-8").replace(item.output_fingerprint, "f" * 64, 1)
    path.write_text(forged, encoding="utf-8", newline="\n")
    with pytest.raises(VirtualOrderBatchExecutionManifestError) as exc:
        write_execution_plan_manifest(path, item)
    assert "IDEMPOTENCY_CONFLICT" in str(exc.value)


def test_manifest_detects_corruption(tmp_path):
    path = tmp_path / "kis_virtual_batch_execution_manifest.jsonl"
    path.write_text("not-json\n", encoding="utf-8", newline="\n")
    with pytest.raises(VirtualOrderBatchExecutionManifestError):
        write_execution_plan_manifest(path, plan())


def test_manifest_separates_distinct_plans(tmp_path):
    all_or_none = plan(rollback_policy=ExecutionRollbackPolicy.ALL_OR_NONE)
    best_effort = plan(rollback_policy=ExecutionRollbackPolicy.BEST_EFFORT)
    assert all_or_none.execution_plan_id != best_effort.execution_plan_id
    path = tmp_path / "kis_virtual_batch_execution_manifest.jsonl"
    write_execution_plan_manifest(path, all_or_none)
    write_execution_plan_manifest(path, best_effort)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 2
