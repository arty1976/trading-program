from __future__ import annotations

from datetime import date

import pytest

from backend.paper_trading.ledger_models import assert_paper_ledger_safe
from backend.paper_trading.promotion_evidence_builder import (
    build_promotion_evidence_pack,
)
from backend.paper_trading.promotion_evidence_contracts import (
    PromotionEvidenceContractError,
    assert_evidence_bundle_safe,
    assert_promotion_evidence_safe,
    assert_virtual_readiness_safe,
    export_evidence_json,
    render_evidence_markdown,
)
from backend.paper_trading.virtual_readiness_gate import evaluate_virtual_readiness
from backend.tests.p6f_fixtures import NOW, build_batch, no_trade_day, pass_day


def _pack_and_decision():
    batch = build_batch(
        [
            pass_day(date(2026, 6, 22)),
            no_trade_day(date(2026, 6, 23)),
            pass_day(date(2026, 6, 24)),
        ]
    )
    pack = build_promotion_evidence_pack(batch, now=NOW)
    decision = evaluate_virtual_readiness(pack, now=NOW)
    return pack, decision


def test_safe_pack_and_decision_pass_contracts():
    pack, decision = _pack_and_decision()
    assert_promotion_evidence_safe(pack)
    assert_virtual_readiness_safe(decision)
    assert_evidence_bundle_safe(pack, decision)


def test_export_json_is_ledger_safe_and_linked():
    pack, decision = _pack_and_decision()
    bundle = export_evidence_json(pack, decision)
    assert bundle["schema_version"] == "p6g.v1"
    assert bundle["promotion_evidence_pack"]["pack_id"] == pack.pack_id
    assert bundle["virtual_readiness_decision"]["decision_id"] == decision.decision_id
    # Must not raise: no secrets/broker/raw fields anywhere in the export.
    assert_paper_ledger_safe(bundle)


def test_bundle_rejects_mismatched_decision():
    pack, _ = _pack_and_decision()
    other_batch = build_batch(
        [pass_day(date(2026, 7, 1)), pass_day(date(2026, 7, 2))]
    )
    other_pack = build_promotion_evidence_pack(other_batch, now=NOW)
    other_decision = evaluate_virtual_readiness(other_pack, now=NOW)
    with pytest.raises(PromotionEvidenceContractError):
        assert_evidence_bundle_safe(pack, other_decision)


def test_markdown_is_operator_safe():
    pack, decision = _pack_and_decision()
    markdown = render_evidence_markdown(pack, decision)
    assert "# Paper Promotion Evidence Pack" in markdown
    assert pack.pack_id in markdown
    assert decision.status.value in markdown
    assert "KIS_VIRTUAL_PROVISIONING_REVIEW" in markdown
    lowered = markdown.lower()
    for forbidden in (
        "broker_order_id",
        "account_no",
        "access_token",
        "api_key",
        "raw_payload",
        "hashkey",
    ):
        assert forbidden not in lowered
