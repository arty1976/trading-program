from __future__ import annotations

from datetime import date

import pytest

from backend.paper_trading.promotion_evidence_builder import (
    build_promotion_evidence_pack,
)
from backend.paper_trading.promotion_evidence_manifest import (
    PromotionEvidenceManifestError,
    write_promotion_evidence_manifest,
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


def test_manifest_appends_once_and_is_idempotent(tmp_path):
    pack, decision = _pack_and_decision()
    path = tmp_path / "promotion_evidence_manifest.jsonl"
    write_promotion_evidence_manifest(path, pack, decision)
    write_promotion_evidence_manifest(path, pack, decision)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 1


def test_manifest_detects_idempotency_conflict(tmp_path):
    pack, decision = _pack_and_decision()
    path = tmp_path / "promotion_evidence_manifest.jsonl"
    write_promotion_evidence_manifest(path, pack, decision)
    # Forge a record with the same pack_id but a different fingerprint.
    forged = path.read_text(encoding="utf-8").replace(
        pack.output_fingerprint, "f" * 64, 1
    )
    path.write_text(forged, encoding="utf-8", newline="\n")
    with pytest.raises(PromotionEvidenceManifestError) as exc:
        write_promotion_evidence_manifest(path, pack, decision)
    assert "IDEMPOTENCY_CONFLICT" in str(exc.value)


def test_manifest_detects_corruption(tmp_path):
    pack, decision = _pack_and_decision()
    path = tmp_path / "promotion_evidence_manifest.jsonl"
    path.write_text("not-json\n", encoding="utf-8", newline="\n")
    with pytest.raises(PromotionEvidenceManifestError) as exc:
        write_promotion_evidence_manifest(path, pack, decision)
    assert "CORRUPT" in str(exc.value)


def test_manifest_separates_distinct_packs(tmp_path):
    pack_a, decision_a = _pack_and_decision()
    other_batch = build_batch(
        [pass_day(date(2026, 7, 1)), pass_day(date(2026, 7, 2))]
    )
    pack_b = build_promotion_evidence_pack(other_batch, now=NOW)
    decision_b = evaluate_virtual_readiness(pack_b, now=NOW)

    path = tmp_path / "promotion_evidence_manifest.jsonl"
    write_promotion_evidence_manifest(path, pack_a, decision_a)
    write_promotion_evidence_manifest(path, pack_b, decision_b)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 2
