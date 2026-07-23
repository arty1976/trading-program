from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest

from backend.portfolio.factor_candidate_dual_write_capture_closeout_journal import (
    read_dual_write_capture_closeout_journal,
)
from backend.portfolio.factor_candidate_dual_write_capture_closeout_manifest import (
    DualWriteCaptureCloseoutManifestError,
    read_dual_write_capture_closeout_manifest,
)
from backend.portfolio.factor_candidate_dual_write_capture_closeout_models import (
    DualWriteCaptureCloseoutBinding,
    DualWriteCaptureCloseoutEventType,
    DualWriteCaptureCloseoutJournalEvent,
    DualWriteCaptureCloseoutStatus,
    dual_write_capture_closeout_binding_fingerprint,
    dual_write_capture_closeout_event_fingerprint,
)
from backend.portfolio.factor_candidate_dual_write_capture_closeout_runner import (
    DualWriteCaptureCloseoutError,
    build_dual_write_capture_closeout_binding,
    close_dual_write_capture,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_models import (
    DualWriteCaptureVerificationStatus,
    dual_write_capture_verification_fingerprint,
)
from backend.tests.p9y_fixtures import (
    P9Y_NOW,
    close_p9y,
    closeable_context_p9y,
    p9y_kwargs,
)


pytestmark = pytest.mark.asyncio


async def test_p9y_closes_verified_lineage_and_exports(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await closeable_context_p9y(session, tmp_path)
        evidence = close_p9y(ctx)

    assert evidence.status is DualWriteCaptureCloseoutStatus.CLOSED
    assert evidence.closeout_id.startswith("DCYC-")
    assert evidence.p9x_verification_id == ctx.verification_evidence.verification_id
    assert evidence.p9w_apply_id == ctx.verification_evidence.p9w_apply_id
    assert evidence.p9v_authorization_id == ctx.verification_evidence.authorization_id
    assert evidence.p8w_capture_id == ctx.verification_evidence.p8w_capture_id
    assert evidence.p5c_capture_identity.endswith(evidence.p8w_capture_id)
    assert evidence.authorization_valid_at_applied_at is True
    assert evidence.p9x_verified_replayed is True
    assert evidence.p9w_applied_replayed is True
    assert evidence.p9v_authorization_replayed is True
    assert evidence.p9u_readiness_replayed is True
    assert evidence.p8u_live_state_replayed is True
    assert evidence.p8v_artifacts_replayed is True
    assert evidence.p8w_capture_manifest_replayed is True
    assert evidence.p5c_capture_identity_replayed is True
    assert evidence.authorization_reuse_checked is True
    assert evidence.authorization_reuse_conflict_detected is False
    assert evidence.network_calls == 0
    assert evidence.capture_p5c_dualwrite_called is False
    assert evidence.p8w_runner_called is False
    assert evidence.p9w_apply_called is False
    assert evidence.p9x_export_runner_called is False
    assert evidence.live_approval_enabled is False
    assert evidence.live_auto_enabled is False
    assert ctx.export_json_path.exists()
    assert ctx.export_markdown_path.exists()

    events = read_dual_write_capture_closeout_journal(ctx.closeout_journal_path)
    assert [event.event_type for event in events] == [
        DualWriteCaptureCloseoutEventType.PREPARED,
        DualWriteCaptureCloseoutEventType.CLOSED,
    ]
    manifest = read_dual_write_capture_closeout_manifest(ctx.closeout_manifest_path)
    assert [item.closeout_id for item in manifest] == [evidence.closeout_id]


async def test_same_input_reclose_is_idempotent_after_current_auth_expiry(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await closeable_context_p9y(session, tmp_path)
        first = close_p9y(ctx, now=P9Y_NOW)
        second = close_p9y(ctx, now=P9Y_NOW + timedelta(days=7))

    assert second.closeout_id == first.closeout_id
    assert second.output_fingerprint == first.output_fingerprint
    assert len(read_dual_write_capture_closeout_journal(ctx.closeout_journal_path)) == 2
    assert len(read_dual_write_capture_closeout_manifest(ctx.closeout_manifest_path)) == 1


async def test_p9x_manifest_status_or_fingerprint_tamper_fails_closed(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await closeable_context_p9y(session, tmp_path)
    records = _read_jsonl(ctx.verification_ctx.verification_manifest_path)
    records[0]["dual_write_capture_verification"]["status"] = (
        DualWriteCaptureVerificationStatus.NOT_VERIFIED.value
    )
    _rewrite_jsonl(ctx.verification_ctx.verification_manifest_path, records)

    with pytest.raises(
        DualWriteCaptureCloseoutError, match="P9Y_P9X_MANIFEST_REPLAY_FAILED"
    ):
        close_p9y(ctx)
    assert not ctx.closeout_manifest_path.exists()
    assert not ctx.export_json_path.exists()


async def test_p9x_manifest_for_different_p9w_apply_is_rejected(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await closeable_context_p9y(session, tmp_path)
    records = _read_jsonl(ctx.verification_ctx.verification_manifest_path)
    record = records[0]["dual_write_capture_verification"]
    record["p9w_apply_id"] = "DCAP-" + "0" * 24
    fingerprint = dual_write_capture_verification_fingerprint(record)
    record["verification_id"] = "DCVG-" + fingerprint[:24]
    record["output_fingerprint"] = fingerprint
    _rewrite_jsonl(ctx.verification_ctx.verification_manifest_path, records)

    with pytest.raises(
        DualWriteCaptureCloseoutError, match="P9Y_P9X_VERIFICATION_CARDINALITY"
    ):
        close_p9y(ctx)


async def test_p9w_prepared_only_and_hash_chain_tamper_fail_closed(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await closeable_context_p9y(session, tmp_path)
    records = _read_jsonl(ctx.verification_ctx.apply_ctx.apply_journal_path)
    _rewrite_jsonl(ctx.verification_ctx.apply_ctx.apply_journal_path, records[:1])

    with pytest.raises(DualWriteCaptureCloseoutError, match="P9Y_P9X_FRESH_REPLAY"):
        close_p9y(ctx)

    _rewrite_jsonl(ctx.verification_ctx.apply_ctx.apply_journal_path, records)
    records[1]["dual_write_capture_apply_event"]["previous_event_id"] = (
        "DCAJ-" + "0" * 24
    )
    _rewrite_jsonl(ctx.verification_ctx.apply_ctx.apply_journal_path, records)
    with pytest.raises(DualWriteCaptureCloseoutError, match="P9Y_P9X_FRESH_REPLAY"):
        close_p9y(ctx)


async def test_authorization_expired_at_applied_at_fails_closed(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await closeable_context_p9y(session, tmp_path)
    records = _read_jsonl(ctx.verification_ctx.apply_ctx.apply_journal_path)
    applied = records[1]["dual_write_capture_apply_event"]
    applied["recorded_at"] = "2099-01-01T00:00:00+09:00"
    _rewrite_jsonl(ctx.verification_ctx.apply_ctx.apply_journal_path, records)

    with pytest.raises(DualWriteCaptureCloseoutError, match="P9Y_P9X_FRESH_REPLAY"):
        close_p9y(ctx)


async def test_authorization_reuse_in_supplied_p9x_manifest_fails_closed(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await closeable_context_p9y(session, tmp_path)
    records = _read_jsonl(ctx.verification_ctx.verification_manifest_path)
    duplicate = records[0]["dual_write_capture_verification"].copy()
    duplicate["p9w_apply_id"] = "DCAP-" + "0" * 24
    duplicate["p8w_capture_id"] = "CDWC-" + "0" * 24
    fingerprint = dual_write_capture_verification_fingerprint(duplicate)
    duplicate["verification_id"] = "DCVG-" + fingerprint[:24]
    duplicate["output_fingerprint"] = fingerprint
    records.append({"dual_write_capture_verification": duplicate, "safety": {}})
    _rewrite_jsonl(ctx.verification_ctx.verification_manifest_path, records)

    with pytest.raises(
        DualWriteCaptureCloseoutError, match="P9Y_AUTHORIZATION_REUSE_CONFLICT"
    ):
        close_p9y(ctx)


async def test_lineage_artifact_tamper_fails_before_closeout_write(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await closeable_context_p9y(session, tmp_path)
    records = _read_jsonl(ctx.verification_ctx.apply_ctx.capture_manifest_path)
    records[0]["p5c_dualwrite_capture"]["row_count"] = 999
    _rewrite_jsonl(ctx.verification_ctx.apply_ctx.capture_manifest_path, records)

    with pytest.raises(DualWriteCaptureCloseoutError, match="P9Y_P9X_FRESH_REPLAY"):
        close_p9y(ctx)
    assert not ctx.closeout_journal_path.exists()
    assert not ctx.export_json_path.exists()


async def test_prepared_only_recovery_closes_without_rerunning_upstream(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await closeable_context_p9y(session, tmp_path)
    binding = build_dual_write_capture_closeout_binding(
        p9x_manifest_path=ctx.verification_ctx.verification_manifest_path,
        p9x_verified_at=P9Y_NOW,
        **_p9x_only_kwargs(p9y_kwargs(ctx)),
    )

    prepared = _make_p9y_event(
        event_type=DualWriteCaptureCloseoutEventType.PREPARED,
        binding=binding,
        previous=None,
    )
    _rewrite_jsonl(
        ctx.closeout_journal_path,
        [{"dual_write_capture_closeout_event": prepared.model_dump(mode="json")}],
    )
    evidence = close_p9y(ctx)

    assert evidence.status is DualWriteCaptureCloseoutStatus.CLOSED
    assert len(read_dual_write_capture_closeout_journal(ctx.closeout_journal_path)) == 2


async def test_conflicting_prepared_recovery_is_rejected(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        first = await closeable_context_p9y(session, tmp_path / "first")
    binding = build_dual_write_capture_closeout_binding(
        p9x_manifest_path=first.verification_ctx.verification_manifest_path,
        p9x_verified_at=P9Y_NOW,
        **_p9x_only_kwargs(p9y_kwargs(first)),
    )
    binding = _binding_variant(binding)
    prepared = _make_p9y_event(
        event_type=DualWriteCaptureCloseoutEventType.PREPARED,
        binding=binding,
        previous=None,
    )
    _rewrite_jsonl(
        first.closeout_journal_path,
        [{"dual_write_capture_closeout_event": prepared.model_dump(mode="json")}],
    )

    with pytest.raises(DualWriteCaptureCloseoutError, match="P9Y_CLOSEOUT_BINDING"):
        close_p9y(first)


async def test_closeout_orphan_duplicate_schema_and_chain_tamper_fail_closed(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await closeable_context_p9y(session, tmp_path)
    binding = build_dual_write_capture_closeout_binding(
        p9x_manifest_path=ctx.verification_ctx.verification_manifest_path,
        p9x_verified_at=P9Y_NOW,
        **_p9x_only_kwargs(p9y_kwargs(ctx)),
    )
    orphan = _make_p9y_event(
        event_type=DualWriteCaptureCloseoutEventType.CLOSED,
        binding=binding,
        previous=_make_p9y_event(
            event_type=DualWriteCaptureCloseoutEventType.PREPARED,
            binding=binding,
            previous=None,
        ),
    )
    _rewrite_jsonl(
        ctx.closeout_journal_path,
        [{"dual_write_capture_closeout_event": orphan.model_dump(mode="json")}],
    )
    with pytest.raises(DualWriteCaptureCloseoutError, match="P9Y_JOURNAL"):
        close_p9y(ctx)

    ctx.closeout_journal_path.unlink()
    close_p9y(ctx)
    records = _read_jsonl(ctx.closeout_journal_path)
    records.append(records[1])
    _rewrite_jsonl(ctx.closeout_journal_path, records)
    with pytest.raises(DualWriteCaptureCloseoutError, match="P9Y_JOURNAL"):
        close_p9y(ctx)

    _rewrite_jsonl(ctx.closeout_journal_path, records[:2])
    records = _read_jsonl(ctx.closeout_journal_path)
    records[1]["dual_write_capture_closeout_event"]["previous_event_id"] = (
        "DCYJ-" + "0" * 24
    )
    _rewrite_jsonl(ctx.closeout_journal_path, records)
    with pytest.raises(DualWriteCaptureCloseoutError, match="P9Y_JOURNAL"):
        close_p9y(ctx)

    records[1]["dual_write_capture_closeout_event"]["schema_version"] = "p9y.bad"
    _rewrite_jsonl(ctx.closeout_journal_path, records)
    with pytest.raises(DualWriteCaptureCloseoutError, match="P9Y_JOURNAL"):
        close_p9y(ctx)


async def test_manifest_conflict_and_lock_do_not_write_duplicate_terminal(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await closeable_context_p9y(session, tmp_path)
    evidence = close_p9y(ctx)
    manifest_records = _read_jsonl(ctx.closeout_manifest_path)
    manifest_records[0]["dual_write_capture_closeout"]["new_db_row_written"] = True
    _rewrite_jsonl(ctx.closeout_manifest_path, manifest_records)

    with pytest.raises(DualWriteCaptureCloseoutManifestError):
        read_dual_write_capture_closeout_manifest(ctx.closeout_manifest_path)

    lock_ctx = await _closeable_context_without_session(p9q_database, tmp_path / "lock")
    Path(str(lock_ctx.closeout_journal_path) + ".lock").write_text(
        "held", encoding="utf-8"
    )
    with pytest.raises(DualWriteCaptureCloseoutError, match="P9Y_LOCK_HELD"):
        close_p9y(lock_ctx)
    assert not lock_ctx.closeout_journal_path.exists()
    assert not lock_ctx.export_json_path.exists()
    assert evidence.closeout_id


async def _closeable_context_without_session(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        return await closeable_context_p9y(session, tmp_path)


def _p9x_only_kwargs(kwargs: dict):
    excluded = {
        "p9x_manifest_path",
        "closeout_journal_path",
        "closeout_manifest_path",
        "now",
        "p9x_verified_at",
        "export_json_path",
        "export_markdown_path",
    }
    return {key: value for key, value in kwargs.items() if key not in excluded}


def _make_p9y_event(
    *,
    event_type: DualWriteCaptureCloseoutEventType,
    binding,
    previous: DualWriteCaptureCloseoutJournalEvent | None,
) -> DualWriteCaptureCloseoutJournalEvent:
    payload = {
        "event_type": event_type,
        "sequence_index": 0 if previous is None else previous.sequence_index + 1,
        "previous_event_id": None if previous is None else previous.event_id,
        "closeout_id": "DCYC-" + binding.output_fingerprint[:24],
        "binding": binding,
        "reason_codes": [
            "P9Y_CLOSEOUT_PREPARED"
            if event_type is DualWriteCaptureCloseoutEventType.PREPARED
            else "P9Y_CLOSED"
        ],
        "missing_inputs": [],
        "recorded_at": P9Y_NOW,
        "network_calls": 0,
    }
    fingerprint = dual_write_capture_closeout_event_fingerprint(payload)
    return DualWriteCaptureCloseoutJournalEvent(
        event_id="DCYJ-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        **payload,
    )


def _binding_variant(binding) -> DualWriteCaptureCloseoutBinding:
    payload = binding.model_dump(mode="python")
    payload["authorization_reuse_check_scope"] = "p9x_manifest:conflict"
    payload.pop("output_fingerprint", None)
    fingerprint = dual_write_capture_closeout_binding_fingerprint(payload)
    return DualWriteCaptureCloseoutBinding(
        output_fingerprint=fingerprint,
        **payload,
    )


def _read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _rewrite_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "\n".join(
        json.dumps(record, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
        for record in records
    )
    path.write_text(payload + "\n", encoding="utf-8")
