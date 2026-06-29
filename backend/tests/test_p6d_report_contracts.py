from __future__ import annotations

import pytest

from backend.paper_trading.persistence_models import PaperSessionReplayStatus
from backend.paper_trading.persistence_repository import (
    PaperLedgerPersistenceRepository,
)
from backend.paper_trading.report_contracts import (
    PaperReportContractError,
    assert_paper_daily_report_pass,
    validate_report_inputs,
)


@pytest.mark.asyncio
async def test_report_contract_accepts_p6c_pass_lineage(p6c_persisted):
    async with p6c_persisted["database"]["factory"]() as session:
        stored = await PaperLedgerPersistenceRepository(session).load_session(
            p6c_persisted["receipt"].paper_session_id
        )
    validate_report_inputs(stored=stored, replay=p6c_persisted["replay"])


@pytest.mark.asyncio
async def test_report_contract_blocks_session_lineage_mismatch(p6c_persisted):
    async with p6c_persisted["database"]["factory"]() as session:
        stored = await PaperLedgerPersistenceRepository(session).load_session(
            p6c_persisted["receipt"].paper_session_id
        )
    replay = p6c_persisted["replay"].model_construct(
        **{
            **p6c_persisted["replay"].__dict__,
            "paper_session_id": "PS-" + "f" * 24,
        }
    )
    with pytest.raises(PaperReportContractError):
        validate_report_inputs(stored=stored, replay=replay)


@pytest.mark.asyncio
async def test_report_contract_blocks_failed_replay(p6c_persisted):
    async with p6c_persisted["database"]["factory"]() as session:
        stored = await PaperLedgerPersistenceRepository(session).load_session(
            p6c_persisted["receipt"].paper_session_id
        )
    replay = p6c_persisted["replay"].model_construct(
        **{
            **p6c_persisted["replay"].__dict__,
            "status": PaperSessionReplayStatus.FAIL,
            "reason_codes": ["REPLAY_FAILED"],
        }
    )
    with pytest.raises(PaperReportContractError, match="INPUT_INVALID"):
        validate_report_inputs(stored=stored, replay=replay)


def test_report_output_contract_accepts_valid_report(p6d_report):
    assert_paper_daily_report_pass(p6d_report["report"])


def test_report_output_contract_blocks_tamper(p6d_report):
    report = p6d_report["report"].model_construct(
        **{
            **p6d_report["report"].__dict__,
            "output_fingerprint": "0" * 64,
        }
    )
    with pytest.raises(PaperReportContractError, match="INVALID"):
        assert_paper_daily_report_pass(report)
