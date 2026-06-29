from backend.paper_trading.reconciliation_models import (
    InvariantCode,
    ReconciliationStatus,
)
from backend.paper_trading.replay_audit import PaperLedgerReplayAuditor


def test_replay_reconstructs_identical_ledger_and_pnl_fingerprints(p6b_bundle):
    audit = PaperLedgerReplayAuditor().audit(
        ledger=p6b_bundle["ledger"],
        pnl=p6b_bundle["pnl"],
        now=p6b_bundle["now"],
    )

    assert audit.status is ReconciliationStatus.PASS
    assert audit.source_ledger_fingerprint == audit.replay_ledger_fingerprint
    assert audit.source_pnl_fingerprint == audit.replay_pnl_fingerprint
    assert audit.reason_codes == []
    assert audit.replay_event_count == 2


def test_replay_is_deterministic_across_repeated_runs(p6b_bundle):
    auditor = PaperLedgerReplayAuditor()
    first = auditor.audit(
        ledger=p6b_bundle["ledger"],
        pnl=p6b_bundle["pnl"],
        now=p6b_bundle["now"],
    )
    second = auditor.audit(
        ledger=p6b_bundle["ledger"],
        pnl=p6b_bundle["pnl"],
        now=p6b_bundle["now"],
    )
    assert first.output_fingerprint == second.output_fingerprint
    assert first.replay_id == second.replay_id


def test_tampered_ledger_fingerprint_fails_replay(p6b_bundle):
    ledger = p6b_bundle["ledger"].model_copy(
        update={"output_fingerprint": "0" * 64}
    )
    audit = PaperLedgerReplayAuditor().audit(
        ledger=ledger,
        pnl=p6b_bundle["pnl"],
        now=p6b_bundle["now"],
    )
    assert audit.status is ReconciliationStatus.FAIL
    assert InvariantCode.REPLAY_FINGERPRINT_MISMATCH in audit.reason_codes


def test_orphan_fill_fails_replay_build(p6b_bundle):
    fill = p6b_bundle["ledger"].fills[0].model_copy(
        update={"paper_order_id": "PO-" + "e" * 24}
    )
    ledger = p6b_bundle["ledger"].model_copy(update={"fills": [fill]})
    audit = PaperLedgerReplayAuditor().audit(
        ledger=ledger,
        pnl=p6b_bundle["pnl"],
        now=p6b_bundle["now"],
    )
    assert audit.status is ReconciliationStatus.FAIL
    assert InvariantCode.REPLAY_BUILD_FAILED in audit.reason_codes
