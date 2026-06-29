import json
from datetime import timedelta

import pytest

from backend.paper_trading.ledger_manifest import (
    PaperLedgerManifestError,
    build_paper_ledger_manifest,
    write_paper_ledger_manifest,
)
from backend.paper_trading.pnl_engine import PaperPnLEngine


def _evidence_bundle(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    engine = p6a_engine_factory()
    market = p6a_market_factory()
    order = engine.create_order(
        preflight=p6a_result.redacted_preflight,
        market=market,
        now=p6a_now,
    )
    engine.activate_order(order.paper_order_id, now=p6a_now)
    engine.fill_order(
        order.paper_order_id,
        market=market,
        now=p6a_now + timedelta(seconds=1),
        max_fill_quantity=10,
    )
    ledger = engine.snapshot()
    pnl = PaperPnLEngine().calculate(
        ledger=ledger,
        now=p6a_now + timedelta(seconds=2),
    )
    return ledger, pnl


def test_manifest_binds_p5j_p5i_ledger_and_pnl_lineage(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    ledger, pnl = _evidence_bundle(
        p6a_result,
        p6a_engine_factory,
        p6a_market_factory,
        p6a_now,
    )
    manifest = build_paper_ledger_manifest(
        p5j_manifest=p6a_result.manifest,
        preflight=p6a_result.redacted_preflight,
        ledger=ledger,
        pnl=pnl,
        created_at=p6a_now + timedelta(seconds=2),
    )

    assert manifest.status == "PASS"
    assert manifest.order_count == 1
    assert manifest.fill_count == 1
    assert manifest.network_calls == 0
    assert manifest.oms_submit_attempted is False
    assert manifest.broker_identifiers_present is False
    assert all(value == 0 for value in manifest.external_network_calls.values())


def test_manifest_rejects_tampered_ledger_fingerprint(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    ledger, pnl = _evidence_bundle(
        p6a_result,
        p6a_engine_factory,
        p6a_market_factory,
        p6a_now,
    )
    tampered = ledger.model_copy(update={"output_fingerprint": "0" * 64})
    with pytest.raises(PaperLedgerManifestError, match="LEDGER_FINGERPRINT_MISMATCH"):
        build_paper_ledger_manifest(
            p5j_manifest=p6a_result.manifest,
            preflight=p6a_result.redacted_preflight,
            ledger=tampered,
            pnl=pnl,
            created_at=p6a_now,
        )


def test_manifest_rejects_p5i_lineage_mismatch(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    ledger, pnl = _evidence_bundle(
        p6a_result,
        p6a_engine_factory,
        p6a_market_factory,
        p6a_now,
    )
    tampered = p6a_result.redacted_preflight.model_copy(
        update={"preflight_output_fingerprint": "f" * 64}
    )
    with pytest.raises(PaperLedgerManifestError, match="PREFLIGHT_LINEAGE_MISMATCH"):
        build_paper_ledger_manifest(
            p5j_manifest=p6a_result.manifest,
            preflight=tampered,
            ledger=ledger,
            pnl=pnl,
            created_at=p6a_now,
        )


def test_manifest_writer_is_append_only_and_contains_no_real_identifiers(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
    tmp_path,
):
    ledger, pnl = _evidence_bundle(
        p6a_result,
        p6a_engine_factory,
        p6a_market_factory,
        p6a_now,
    )
    manifest = build_paper_ledger_manifest(
        p5j_manifest=p6a_result.manifest,
        preflight=p6a_result.redacted_preflight,
        ledger=ledger,
        pnl=pnl,
        created_at=p6a_now,
    )
    path = tmp_path / "paper-ledger-manifest.json"
    write_paper_ledger_manifest(manifest, path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    serialized = json.dumps(payload).lower()

    assert "broker_order_id" not in serialized
    assert "account_no" not in serialized
    assert "raw_kis" not in serialized
    with pytest.raises(FileExistsError):
        write_paper_ledger_manifest(manifest, path)
