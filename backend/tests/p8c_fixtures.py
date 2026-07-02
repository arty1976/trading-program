from __future__ import annotations

from datetime import timedelta

from backend.portfolio.kis_virtual_live_gate_design_export import (
    export_live_gate_design_review_json,
)
from backend.portfolio.kis_virtual_live_gate_design_builder import (
    build_virtual_live_gate_design,
)
from backend.portfolio.kis_virtual_live_gate_design_models import (
    LiveGateDesignPolicy,
)
from backend.portfolio.kis_virtual_live_gate_design_persistence_models import (
    LiveGateDesignPersistenceStatus,
    LiveGateDesignReview,
    LiveGateDesignRevocation,
    LiveGateDesignSupersession,
    StoredLiveGateDesign,
    live_gate_design_contract_fingerprints,
    live_gate_design_review_fingerprint,
    live_gate_design_revocation_fingerprint,
    live_gate_design_supersession_fingerprint,
)
from backend.portfolio.kis_virtual_risk_policy_contracts import (
    risk_policy_design_source_from_export,
)
from backend.portfolio.kis_virtual_risk_policy_models import (
    VersionedRiskPolicyContract,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8a_fixtures import ready_operator_package
from backend.tests.p8b_fixtures import not_ready_design, ready_design


def complete_policy(**updates):
    payload = {
        "policy_version": "2026.07-v1",
        "effective_from": P7I_NOW,
        "effective_until": P7I_NOW + timedelta(days=365),
        "max_order_notional_krw": 10_000_000,
        "max_batch_notional_krw": 50_000_000,
        "max_daily_notional_krw": 200_000_000,
        "max_symbol_exposure_pct": 15,
        "max_sector_exposure_pct": 30,
        "max_loss_limit_krw": 5_000_000,
        "max_open_orders": 10,
        "min_cash_buffer_krw": 10_000_000,
        "max_price_deviation_bps": 500,
        "max_stale_quote_seconds": 5,
        "allowed_market_sessions": ["KRX_REGULAR"],
        "price_band_check_required": True,
        "trading_halt_check_required": True,
        "duplicate_order_check_required": True,
        "pending_order_conflict_check_required": True,
        "holdings_available_check_required": True,
        "cash_available_check_required": True,
        "kill_switch_required": True,
    }
    payload.update(updates)
    return VersionedRiskPolicyContract.model_validate(payload)


def _approved_review(design_id: str):
    payload = {
        "design_id": design_id,
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "design approved for risk-policy implementation",
        "reviewed_at": P7I_NOW,
    }
    return LiveGateDesignReview(
        review_id="VGDR-" + live_gate_design_review_fingerprint(payload)[:24],
        **payload,
    )


def ready_stored_design():
    evidence = ready_design()
    return StoredLiveGateDesign(
        evidence=evidence,
        reviews=[_approved_review(evidence.design_id)],
        design_status=LiveGateDesignPersistenceStatus.READY_FOR_IMPLEMENTATION,
        contract_fingerprints=live_gate_design_contract_fingerprints(evidence),
        persisted_at=P7I_NOW,
    )


def ready_design_document():
    return export_live_gate_design_review_json(ready_stored_design())


def ready_design_source():
    return risk_policy_design_source_from_export(ready_design_document())


def not_ready_design_source():
    evidence = not_ready_design()
    stored = StoredLiveGateDesign(
        evidence=evidence,
        design_status=LiveGateDesignPersistenceStatus.NOT_READY,
        contract_fingerprints=live_gate_design_contract_fingerprints(evidence),
        persisted_at=P7I_NOW,
    )
    return risk_policy_design_source_from_export(
        export_live_gate_design_review_json(stored)
    )


def failed_design_source():
    evidence = build_virtual_live_gate_design(
        ready_operator_package(),
        policy=LiveGateDesignPolicy(expected_package_fingerprint="f" * 64),
        now=P7I_NOW,
    )
    stored = StoredLiveGateDesign(
        evidence=evidence,
        design_status=LiveGateDesignPersistenceStatus.FAIL,
        contract_fingerprints=live_gate_design_contract_fingerprints(evidence),
        persisted_at=P7I_NOW,
    )
    return risk_policy_design_source_from_export(
        export_live_gate_design_review_json(stored)
    )


def revoked_design_source():
    stored = ready_stored_design()
    payload = {
        "design_id": stored.evidence.design_id,
        "operator_name": "alice",
        "reason": "policy assumptions changed",
        "revoked_at": P7I_NOW + timedelta(minutes=1),
    }
    revocation = LiveGateDesignRevocation(
        revocation_id="VGDK-"
        + live_gate_design_revocation_fingerprint(payload)[:24],
        **payload,
    )
    revoked = stored.model_copy(
        update={
            "revocations": [revocation],
            "design_status": LiveGateDesignPersistenceStatus.REVOKED,
        }
    )
    return risk_policy_design_source_from_export(
        export_live_gate_design_review_json(revoked)
    )


def superseded_design_source():
    stored = ready_stored_design()
    successor = ready_design(10)
    payload = {
        "old_design_id": stored.evidence.design_id,
        "new_design_id": successor.design_id,
        "operator_name": "alice",
        "reason": "newer design revision",
        "superseded_at": P7I_NOW + timedelta(minutes=1),
    }
    supersession = LiveGateDesignSupersession(
        supersession_id="VGDS-"
        + live_gate_design_supersession_fingerprint(payload)[:24],
        **payload,
    )
    superseded = stored.model_copy(
        update={
            "superseded_by": supersession,
            "design_status": LiveGateDesignPersistenceStatus.SUPERSEDED,
        }
    )
    return risk_policy_design_source_from_export(
        export_live_gate_design_review_json(superseded)
    )
