from __future__ import annotations

from datetime import date

import pytest

from backend.paper_trading.replay_batch_contracts import (
    PaperReplayBatchContractError,
    assert_replay_batch_safe,
    build_pass_day_result,
)
from backend.paper_trading.session_orchestrator_models import (
    OrchestratorStageResult,
    OrchestratorStageStatus,
    build_day_session_manifest,
)
from backend.tests.p6f_fixtures import build_batch, fp, no_trade_day, pass_day


def _p6e_manifest(p6d_report, *, paper_session_id: str | None = None):
    report = p6d_report["report"]
    replay = p6d_report["replay"]
    stages = [
        OrchestratorStageResult(
            stage=name,
            status=OrchestratorStageStatus.PASS,
            reason_codes=["PASS"],
        )
        for name in (
            "P5J_DRY_RUN",
            "P6A_LEDGER_FILL",
            "P6B_RECONCILIATION",
            "P6C_PERSISTENCE",
            "P6D_REPORT",
        )
    ]
    return build_day_session_manifest(
        paper_session_id=paper_session_id or report.paper_session_id,
        session_date=report.as_of_date,
        strategy_id=p6d_report["p5j"].redacted_preflight.strategy_id,
        p5j_run_id=p6d_report["p5j"].manifest.run_id,
        stages=stages,
        report_id=report.report_id,
        report_fingerprint=report.output_fingerprint,
        persistence_receipt_fingerprint=p6d_report["receipt"].output_fingerprint,
        session_replay_fingerprint=replay.output_fingerprint,
        ledger_output_fingerprint=report.ledger_output_fingerprint,
        now=p6d_report["generated_at"],
    )


def test_build_pass_day_result_accepts_linked_p6e_p6d_replay(p6d_report):
    result = build_pass_day_result(
        manifest=_p6e_manifest(p6d_report),
        report=p6d_report["report"],
        replay=p6d_report["replay"],
    )
    assert result.reconciliation_pass is True
    assert result.replay_fingerprints_match is True
    assert result.network_calls == 0


def test_build_pass_day_result_rejects_session_lineage_mismatch(p6d_report):
    with pytest.raises(PaperReplayBatchContractError, match="SESSION_LINEAGE"):
        build_pass_day_result(
            manifest=_p6e_manifest(
                p6d_report,
                paper_session_id="PS-" + fp("other-session")[:24],
            ),
            report=p6d_report["report"],
            replay=p6d_report["replay"],
        )


def test_assert_replay_batch_safe_accepts_paper_only_batch():
    batch = build_batch(
        [
            pass_day(date(2026, 6, 22)),
            no_trade_day(date(2026, 6, 23)),
            pass_day(date(2026, 6, 24)),
        ]
    )
    assert_replay_batch_safe(batch)


def test_assert_replay_batch_safe_revalidates_forged_output():
    batch = build_batch(
        [pass_day(date(2026, 6, 22)), pass_day(date(2026, 6, 23))]
    )
    forged = batch.model_construct(
        **{**batch.__dict__, "network_calls": 1}
    )
    with pytest.raises(PaperReplayBatchContractError, match="INVALID"):
        assert_replay_batch_safe(forged)
