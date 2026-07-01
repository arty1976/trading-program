from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_order_simulation_manifest import (
    VirtualOrderSimulationManifestError,
    write_simulation_manifest,
)
from backend.portfolio.kis_virtual_order_simulation_models import SimulationFillMode
from backend.tests.p7b_fixtures import result, simulate


def test_manifest_appends_once_and_is_idempotent(tmp_path):
    item = result()
    path = tmp_path / "kis_virtual_order_simulation_manifest.jsonl"
    write_simulation_manifest(path, item)
    write_simulation_manifest(path, item)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 1


def test_manifest_detects_idempotency_conflict(tmp_path):
    item = result()
    path = tmp_path / "kis_virtual_order_simulation_manifest.jsonl"
    write_simulation_manifest(path, item)
    forged = path.read_text(encoding="utf-8").replace(item.output_fingerprint, "f" * 64, 1)
    path.write_text(forged, encoding="utf-8", newline="\n")
    with pytest.raises(VirtualOrderSimulationManifestError) as exc:
        write_simulation_manifest(path, item)
    assert "IDEMPOTENCY_CONFLICT" in str(exc.value)


def test_manifest_detects_corruption(tmp_path):
    path = tmp_path / "kis_virtual_order_simulation_manifest.jsonl"
    path.write_text("not-json\n", encoding="utf-8", newline="\n")
    with pytest.raises(VirtualOrderSimulationManifestError):
        write_simulation_manifest(path, result())


def test_manifest_separates_distinct_simulations(tmp_path):
    full = simulate(fill_mode=SimulationFillMode.FULL)
    cancelled = simulate(fill_mode=SimulationFillMode.CANCEL)
    assert full.simulation_id != cancelled.simulation_id
    path = tmp_path / "kis_virtual_order_simulation_manifest.jsonl"
    write_simulation_manifest(path, full)
    write_simulation_manifest(path, cancelled)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 2
