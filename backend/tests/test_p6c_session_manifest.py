from __future__ import annotations

import json

import pytest

from backend.paper_trading.persistence_models import PaperSessionReplayStatus
from backend.paper_trading.session_manifest import (
    PaperSessionManifest,
    PaperSessionManifestError,
    build_paper_session_manifest,
    write_paper_session_manifest,
)


def test_p6c_manifest_is_pass_and_secret_safe(p6c_persisted):
    manifest = build_paper_session_manifest(
        receipt=p6c_persisted["receipt"],
        replay=p6c_persisted["replay"],
        now=p6c_persisted["replayed_at"],
    )
    payload = manifest.model_dump(mode="json")
    serialized = json.dumps(payload).lower()
    assert manifest.status == "PASS"
    assert manifest.network_calls == 0
    assert manifest.oms_submit_attempted is False
    assert manifest.contains_broker_identifiers is False
    assert "broker_order_id" not in serialized
    assert "account_no" not in serialized
    assert "raw_openrouter" not in serialized


def test_p6c_manifest_append_only_jsonl(tmp_path, p6c_persisted):
    manifest = build_paper_session_manifest(
        receipt=p6c_persisted["receipt"],
        replay=p6c_persisted["replay"],
        now=p6c_persisted["replayed_at"],
    )
    path = tmp_path / "paper-session-manifest.jsonl"
    write_paper_session_manifest(path, manifest)
    write_paper_session_manifest(path, manifest)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert PaperSessionManifest.model_validate_json(lines[0]) == manifest


def test_p6c_manifest_rejects_failed_replay(p6c_persisted):
    failed = p6c_persisted["replay"].model_construct(
        **{
            **p6c_persisted["replay"].__dict__,
            "status": PaperSessionReplayStatus.FAIL,
            "reason_codes": ["REPLAY_FAILED"],
        }
    )
    with pytest.raises(PaperSessionManifestError, match="NOT_PASS"):
        build_paper_session_manifest(
            receipt=p6c_persisted["receipt"],
            replay=failed,
            now=p6c_persisted["replayed_at"],
        )


def test_p6c_manifest_rejects_session_lineage_mismatch(p6c_persisted):
    replay = p6c_persisted["replay"].model_construct(
        **{
            **p6c_persisted["replay"].__dict__,
            "paper_session_id": "PS-" + "f" * 24,
        }
    )
    with pytest.raises(PaperSessionManifestError, match="LINEAGE_MISMATCH"):
        build_paper_session_manifest(
            receipt=p6c_persisted["receipt"],
            replay=replay,
            now=p6c_persisted["replayed_at"],
        )
