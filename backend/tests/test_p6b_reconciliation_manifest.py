import json
from decimal import Decimal

import pytest

from backend.paper_trading.reconciliation_engine import (
    PaperLedgerReconciliationEngine,
)
from backend.paper_trading.reconciliation_manifest import (
    PaperReconciliationManifestError,
    build_reconciliation_manifest,
    write_reconciliation_manifest,
)
from backend.paper_trading.reconciliation_models import ReconciliationStatus


def _result(bundle, *, ledger=None, pnl=None):
    return PaperLedgerReconciliationEngine().reconcile(
        ledger=ledger or bundle["ledger"],
        pnl=pnl or bundle["pnl"],
        now=bundle["now"],
    )


def test_pass_manifest_is_secret_safe_and_network_free(p6b_bundle):
    result = _result(p6b_bundle)
    manifest = build_reconciliation_manifest(
        ledger=p6b_bundle["ledger"],
        pnl=p6b_bundle["pnl"],
        result=result,
        created_at=p6b_bundle["now"],
    )

    assert manifest.status is ReconciliationStatus.PASS
    assert manifest.finding_count == 0
    assert manifest.network_calls == 0
    assert manifest.oms_submit_attempted is False
    assert manifest.broker_identifiers_present is False
    assert all(value == 0 for value in manifest.external_network_calls.values())


def test_fail_manifest_preserves_finding_counts(p6b_bundle):
    ledger = p6b_bundle["ledger"].model_copy(update={"cash_balance_krw": -1})
    result = _result(p6b_bundle, ledger=ledger)
    manifest = build_reconciliation_manifest(
        ledger=ledger,
        pnl=p6b_bundle["pnl"],
        result=result,
        created_at=p6b_bundle["now"],
    )

    assert manifest.status is ReconciliationStatus.FAIL
    assert manifest.finding_count > 0
    assert "NEGATIVE_CASH" in manifest.finding_counts


def test_manifest_rejects_result_for_other_ledger(p6b_bundle):
    result = _result(p6b_bundle)
    ledger = p6b_bundle["ledger"].model_copy(update={"ledger_id": "PL-" + "f" * 24})
    with pytest.raises(PaperReconciliationManifestError, match="LEDGER_LINEAGE_MISMATCH"):
        build_reconciliation_manifest(
            ledger=ledger,
            pnl=p6b_bundle["pnl"],
            result=result,
            created_at=p6b_bundle["now"],
        )


def test_manifest_writer_is_append_only_and_has_no_real_ids(p6b_bundle, tmp_path):
    result = _result(p6b_bundle)
    manifest = build_reconciliation_manifest(
        ledger=p6b_bundle["ledger"],
        pnl=p6b_bundle["pnl"],
        result=result,
        created_at=p6b_bundle["now"],
    )
    path = tmp_path / "reconciliation-manifest.json"
    write_reconciliation_manifest(manifest, path)
    serialized = json.dumps(json.loads(path.read_text(encoding="utf-8"))).lower()

    assert "broker_order_id" not in serialized
    assert "account_no" not in serialized
    assert "raw_kis" not in serialized
    with pytest.raises(FileExistsError):
        write_reconciliation_manifest(manifest, path)


def test_manifest_rejects_tampered_result_fingerprint(p6b_bundle):
    result = _result(p6b_bundle).model_copy(update={"output_fingerprint": "0" * 64})
    with pytest.raises(PaperReconciliationManifestError, match="RESULT_FINGERPRINT_MISMATCH"):
        build_reconciliation_manifest(
            ledger=p6b_bundle["ledger"],
            pnl=p6b_bundle["pnl"],
            result=result,
            created_at=p6b_bundle["now"],
        )
