import json

import pytest

from backend.trading.candidate_order_preflight_manifest import (
    write_candidate_order_preflight_manifest,
)


def test_manifest_is_append_only_secret_safe_and_execution_field_safe(
    build_candidate_order_preflight_context,
    tmp_path,
):
    *_, snapshot = build_candidate_order_preflight_context()
    path = write_candidate_order_preflight_manifest(snapshot, artifact_root=tmp_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    serialized = json.dumps(payload).lower()
    assert payload["manifest"]["network_calls"] == 0
    assert payload["manifest"]["oms_submit_attempted"] is False
    assert payload["evidence"][0]["builder_output_redacted"] is True
    assert "raw_kis" not in serialized
    assert "api_key" not in serialized
    assert "account_no" not in serialized
    assert "quantity" not in serialized
    assert "order_price" not in serialized
    assert "broker_order_id" not in serialized
    assert "client_order_id" not in serialized
    with pytest.raises(FileExistsError):
        write_candidate_order_preflight_manifest(snapshot, artifact_root=tmp_path)
