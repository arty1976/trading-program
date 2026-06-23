import json

import pytest

from backend.ai.decision_bridge import (
    build_ai_decision_input_packet,
    validate_ai_decision_against_target,
)
from backend.ai.decision_bridge_manifest import write_ai_decision_bridge_manifest
from backend.tests.p5f_fixtures import FIXED_NOW, p5f_target_snapshot, valid_bridge_decision


def test_bridge_manifest_is_append_only_secret_safe_and_order_field_safe(tmp_path):
    snapshot = p5f_target_snapshot()
    packet = build_ai_decision_input_packet(snapshot, now=FIXED_NOW)
    result = validate_ai_decision_against_target(valid_bridge_decision(snapshot), snapshot)
    path = write_ai_decision_bridge_manifest(
        input_packet_id=packet.packet_id,
        snapshot=snapshot,
        results=[result],
        artifact_root=tmp_path,
        now=FIXED_NOW,
    )
    payload = json.loads(path.read_text(encoding="utf-8"))
    serialized = json.dumps(payload).lower()
    assert payload["network_calls"] == 0
    assert payload["decision_count"] == 1
    assert payload["accepted_count"] == 1
    assert payload["rejected_count"] == 0
    assert payload["status"] == "PASS"
    assert "raw_response" not in serialized
    assert "api_key" not in serialized
    assert "token" not in serialized
    assert "account_no" not in serialized
    assert "quantity" not in serialized
    assert "broker_order_id" not in serialized


def test_bridge_manifest_rejects_duplicate_path_if_forced(tmp_path, monkeypatch):
    snapshot = p5f_target_snapshot()
    packet = build_ai_decision_input_packet(snapshot, now=FIXED_NOW)
    result = validate_ai_decision_against_target(valid_bridge_decision(snapshot), snapshot)

    import backend.ai.decision_bridge_manifest as manifest_module

    class FixedUUID:
        hex = "fixed"

    monkeypatch.setattr(manifest_module, "uuid4", lambda: FixedUUID())
    write_ai_decision_bridge_manifest(
        input_packet_id=packet.packet_id,
        snapshot=snapshot,
        results=[result],
        artifact_root=tmp_path,
        now=FIXED_NOW,
    )
    with pytest.raises(FileExistsError):
        write_ai_decision_bridge_manifest(
            input_packet_id=packet.packet_id,
            snapshot=snapshot,
            results=[result],
            artifact_root=tmp_path,
            now=FIXED_NOW,
        )
