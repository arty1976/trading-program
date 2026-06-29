from __future__ import annotations

import pytest

from backend.paper_trading.ledger_models import assert_paper_ledger_safe
from backend.paper_trading.persistence_contracts import (
    PaperPersistenceContractError,
    assert_persistence_receipt_pass,
    assert_session_replay_pass,
    validate_persistence_inputs,
)
from backend.paper_trading.persistence_models import PaperSessionReplayStatus
from backend.paper_trading.reconciliation_models import ReconciliationStatus


def test_persistence_contract_accepts_valid_p6a_p6b_lineage(p6c_bundle):
    paper_session_id = validate_persistence_inputs(
        ledger=p6c_bundle["ledger"],
        pnl=p6c_bundle["pnl"],
        reconciliation=p6c_bundle["reconciliation"],
    )
    assert paper_session_id.startswith("PS-")


def test_persistence_contract_blocks_pnl_lineage_mismatch(p6c_bundle):
    forged = p6c_bundle["pnl"].model_construct(
        **{
            **p6c_bundle["pnl"].__dict__,
            "ledger_output_fingerprint": "0" * 64,
        }
    )
    with pytest.raises(PaperPersistenceContractError):
        validate_persistence_inputs(
            ledger=p6c_bundle["ledger"],
            pnl=forged,
            reconciliation=p6c_bundle["reconciliation"],
        )


def test_persistence_contract_blocks_failed_reconciliation(p6c_bundle):
    forged = p6c_bundle["reconciliation"].model_construct(
        **{
            **p6c_bundle["reconciliation"].__dict__,
            "status": ReconciliationStatus.FAIL,
        }
    )
    with pytest.raises(PaperPersistenceContractError):
        validate_persistence_inputs(
            ledger=p6c_bundle["ledger"],
            pnl=p6c_bundle["pnl"],
            reconciliation=forged,
        )


def test_secret_and_raw_fields_are_blocked():
    with pytest.raises(ValueError, match="Forbidden paper-ledger field"):
        assert_paper_ledger_safe(
            {
                "paper_session_id": "PS-" + "a" * 24,
                "raw_openrouter_response": {"message": "not allowed"},
            }
        )


def test_persistence_and_replay_receipts_pass(p6c_persisted):
    assert_persistence_receipt_pass(p6c_persisted["receipt"])
    assert_session_replay_pass(p6c_persisted["replay"])


def test_failed_replay_is_rejected(p6c_persisted):
    failed = p6c_persisted["replay"].model_construct(
        **{
            **p6c_persisted["replay"].__dict__,
            "status": PaperSessionReplayStatus.FAIL,
            "reason_codes": ["FINGERPRINT_MISMATCH"],
        }
    )
    with pytest.raises(PaperPersistenceContractError, match="REPLAY_FAILED"):
        assert_session_replay_pass(failed)
