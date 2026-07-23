from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest

from backend.portfolio.factor_candidate_dual_write_capture_apply_models import (
    DualWriteCaptureApplyJournalEvent,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_manifest import (
    DualWriteCaptureVerificationManifestError,
    read_dual_write_capture_verification_manifest,
    write_dual_write_capture_verification_manifest,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_models import (
    DualWriteCaptureVerificationStatus,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_runner import (
    DualWriteCaptureVerificationError,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.tests.p9v_fixtures import P9V_AFTER_TTL
from backend.tests.p9x_fixtures import (
    P9X_NOW,
    verified_context_p9x,
    verify_and_record_p9x,
    verify_p9x,
)


pytestmark = pytest.mark.asyncio


async def test_verified_p9w_apply_replays_full_lineage_and_exports(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await verified_context_p9x(session, tmp_path)
        evidence = verify_and_record_p9x(ctx)

    assert evidence.status is DualWriteCaptureVerificationStatus.VERIFIED
    assert evidence.verification_id.startswith("DCVG-")
    assert evidence.p9w_apply_id == ctx.apply_evidence.apply_id
    assert evidence.p9w_apply_id == "DCAP-" + evidence.p9w_apply_fingerprint[:24]
    assert evidence.authorization_id == ctx.apply_ctx.authorization.authorization_id
    assert evidence.authorization_valid_at_applied_at is True
    assert evidence.p9w_terminal_applied_verified is True
    assert evidence.p9v_authorization_replayed is True
    assert evidence.p9u_readiness_verified is True
    assert evidence.p8u_live_state_verified is True
    assert evidence.p8v_artifacts_verified is True
    assert evidence.p8w_capture_verified is True
    assert evidence.network_calls == 0
    assert evidence.capture_p5c_dualwrite_called is False
    assert evidence.p9w_apply_called is False
    assert evidence.live_approval_enabled is False
    assert evidence.live_auto_enabled is False
    assert ctx.export_json_path.exists()
    assert ctx.export_markdown_path.exists()

    manifest = read_dual_write_capture_verification_manifest(
        ctx.verification_manifest_path
    )
    assert [item.verification_id for item in manifest] == [evidence.verification_id]


async def test_reverification_after_current_ttl_expiry_is_idempotent(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await verified_context_p9x(session, tmp_path)
        first = verify_and_record_p9x(ctx, verified_at=P9X_NOW)
        second = verify_and_record_p9x(ctx, verified_at=P9X_NOW + timedelta(days=7))

    assert second.verification_id == first.verification_id
    assert second.output_fingerprint == first.output_fingerprint
    manifest = read_dual_write_capture_verification_manifest(
        ctx.verification_manifest_path
    )
    assert len(manifest) == 1


async def test_prepared_only_p9w_journal_fails_closed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await verified_context_p9x(session, tmp_path)
    _rewrite_jsonl(
        ctx.apply_ctx.apply_journal_path,
        _read_jsonl(ctx.apply_ctx.apply_journal_path)[:1],
    )

    with pytest.raises(DualWriteCaptureVerificationError, match="P9X_SINGLE_APPLIED"):
        verify_p9x(ctx)


async def test_p9w_journal_chain_tamper_fails_closed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await verified_context_p9x(session, tmp_path)
    records = _read_jsonl(ctx.apply_ctx.apply_journal_path)
    records[1]["dual_write_capture_apply_event"]["previous_event_id"] = (
        "DCAJ-" + "0" * 24
    )
    _rewrite_jsonl(ctx.apply_ctx.apply_journal_path, records)

    with pytest.raises(
        DualWriteCaptureVerificationError, match="P9X_P9W_JOURNAL_REPLAY_FAILED"
    ):
        verify_p9x(ctx)


async def test_authorization_journal_tamper_fails_closed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await verified_context_p9x(session, tmp_path)
    records = _read_jsonl(ctx.apply_ctx.auth_ctx.journal_path)
    records[0]["dual_write_capture_authorization_action"]["schema_version"] = "p9v.bad"
    _rewrite_jsonl(ctx.apply_ctx.auth_ctx.journal_path, records)

    with pytest.raises(
        DualWriteCaptureVerificationError, match="P9X_AUTHORIZATION_REPLAY_FAILED"
    ):
        verify_p9x(ctx)


async def test_applied_after_authorization_expiry_fails_closed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await verified_context_p9x(session, tmp_path)
    records = _read_jsonl(ctx.apply_ctx.apply_journal_path)
    applied_payload = records[1]["dual_write_capture_apply_event"]
    applied = DualWriteCaptureApplyJournalEvent.model_validate(applied_payload)
    expired_applied = applied.model_copy(
        update={"recorded_at": P9V_AFTER_TTL + timedelta(seconds=1)}
    )
    records[1]["dual_write_capture_apply_event"] = expired_applied.model_dump(
        mode="json"
    )
    _rewrite_jsonl(ctx.apply_ctx.apply_journal_path, records)

    with pytest.raises(
        DualWriteCaptureVerificationError,
        match="P9X_AUTHORIZATION_EXPIRED_AT_APPLY",
    ):
        verify_p9x(ctx)


async def test_p9u_readiness_fingerprint_substitution_fails_closed(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await verified_context_p9x(session, tmp_path)
    bad_evidence = ctx.apply_ctx.stored.evidence.model_copy(
        update={"output_fingerprint": "0" * 64}
    )
    bad_stored = ctx.apply_ctx.stored.model_copy(update={"evidence": bad_evidence})

    with pytest.raises(
        DualWriteCaptureVerificationError, match="P9X_AUTHORIZATION_NOT_AUTHORIZED"
    ):
        verify_p9x(ctx, stored_readiness=bad_stored)


async def test_p8u_live_state_mismatch_fails_closed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await verified_context_p9x(session, tmp_path)
    bad_live_state = ctx.apply_ctx.live_state.model_copy(
        update={
            "current_state": RankingRolloutActivationState.DISABLED,
            "output_mode": RankingRolloutOutputMode.NONE,
        }
    )

    with pytest.raises(
        DualWriteCaptureVerificationError, match="P9X_P8U_LIVE_STATE_MISMATCH"
    ):
        verify_p9x(ctx, live_activation_state=bad_live_state)


async def test_p8v_artifact_tamper_fails_closed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await verified_context_p9x(session, tmp_path)
    records = _read_jsonl(ctx.apply_ctx.store_path)
    records[0]["shadow_ranking_output"]["schema_version"] = "p8v.bad"
    _rewrite_jsonl(ctx.apply_ctx.store_path, records)

    with pytest.raises(
        DualWriteCaptureVerificationError, match="P9X_P8V_ARTIFACT_REPLAY_FAILED"
    ):
        verify_p9x(ctx)


async def test_p8w_capture_manifest_tamper_fails_closed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await verified_context_p9x(session, tmp_path)
    records = _read_jsonl(ctx.apply_ctx.capture_manifest_path)
    records[0]["p5c_dualwrite_capture"]["capture_id"] = "CDWC-" + "0" * 24
    _rewrite_jsonl(ctx.apply_ctx.capture_manifest_path, records)

    with pytest.raises(
        DualWriteCaptureVerificationError, match="P9X_CAPTURE_MANIFEST_CORRUPT"
    ):
        verify_p9x(ctx)


async def test_verification_manifest_rejects_unsafe_tamper(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await verified_context_p9x(session, tmp_path)
        evidence = verify_p9x(ctx)
    write_dual_write_capture_verification_manifest(
        ctx.verification_manifest_path, evidence
    )
    records = _read_jsonl(ctx.verification_manifest_path)
    records[0]["dual_write_capture_verification"]["new_db_row_written"] = True
    _rewrite_jsonl(ctx.verification_manifest_path, records)

    with pytest.raises(DualWriteCaptureVerificationManifestError):
        read_dual_write_capture_verification_manifest(ctx.verification_manifest_path)


async def test_verification_manifest_lock_blocks_concurrent_writer(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await verified_context_p9x(session, tmp_path)
    Path(str(ctx.verification_manifest_path) + ".lock").write_text(
        "held", encoding="utf-8"
    )

    with pytest.raises(DualWriteCaptureVerificationError, match="P9X_LOCK_HELD"):
        verify_and_record_p9x(ctx)

    assert not ctx.export_json_path.exists()
    assert not ctx.export_markdown_path.exists()


def _read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _rewrite_jsonl(path: Path, records: list[dict]) -> None:
    payload = "\n".join(
        json.dumps(record, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
        for record in records
    )
    path.write_text(payload + "\n", encoding="utf-8")
