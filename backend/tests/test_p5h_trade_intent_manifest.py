import json

import pytest

from backend.trading.trade_intent_manifest import write_trade_intent_manifest


def test_manifest_is_append_only_secret_safe_and_order_field_safe(
    build_trade_intent_snapshot,
    tmp_path,
):
    snapshot = build_trade_intent_snapshot()
    path = write_trade_intent_manifest(snapshot, artifact_root=tmp_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    serialized = json.dumps(payload).lower()
    assert payload["manifest"]["network_calls"] == 0
    assert payload["manifest"]["delta_count"] == 1
    assert payload["deltas"][0]["weight_delta"] == payload["deltas"][0]["target_weight"]
    assert "raw_kis" not in serialized
    assert "api_key" not in serialized
    assert "account_no" not in serialized
    assert "quantity" not in serialized
    assert "order_price" not in serialized
    assert "broker_order_id" not in serialized
    with pytest.raises(FileExistsError):
        write_trade_intent_manifest(snapshot, artifact_root=tmp_path)
