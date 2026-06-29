import pytest

from backend.trading.paper_e2e_contracts import (
    PaperE2EContractError,
    assert_paper_e2e_external_safe,
    assert_paper_e2e_ready,
)
from backend.trading.paper_e2e_models import PaperE2ERunRequest
from backend.trading.paper_e2e_runner import PaperE2ERunner, run_paper_e2e_dry_run


def test_complete_manifest_satisfies_ready_contract():
    result = run_paper_e2e_dry_run()
    assert_paper_e2e_ready(result.manifest)


def test_blocked_manifest_cannot_cross_p5j_contract():
    result = PaperE2ERunner().run(
        PaperE2ERunRequest(daily_target_date="2026-06-23")
    )
    with pytest.raises(PaperE2EContractError, match="MANIFEST_NOT_PASS"):
        assert_paper_e2e_ready(result.manifest)


def test_lineage_fingerprint_tampering_is_rejected():
    manifest = run_paper_e2e_dry_run().manifest
    bad_lineage = manifest.lineage.model_copy(
        update={"lineage_fingerprint": "0" * 64}
    )
    tampered = manifest.model_copy(update={"lineage": bad_lineage})
    with pytest.raises(PaperE2EContractError, match="LINEAGE_FINGERPRINT_MISMATCH"):
        assert_paper_e2e_ready(tampered)


def test_manifest_output_fingerprint_tampering_is_rejected():
    manifest = run_paper_e2e_dry_run().manifest
    tampered = manifest.model_copy(update={"output_fingerprint": "f" * 64})
    with pytest.raises(PaperE2EContractError, match="OUTPUT_FINGERPRINT_MISMATCH"):
        assert_paper_e2e_ready(tampered)


@pytest.mark.parametrize(
    "payload",
    [
        {"quantity": 1},
        {"order_price": 71000},
        {"broker_order_id": "broker-1"},
        {"account_no": "12345678"},
        {"api_key": "secret"},
        {"raw_qwen_response": {"decision": "BUY"}},
    ],
)
def test_external_evidence_rejects_order_secret_and_raw_fields(payload):
    with pytest.raises(PaperE2EContractError, match="Forbidden"):
        assert_paper_e2e_external_safe(payload)


def test_external_manifest_and_redacted_summary_are_safe():
    result = run_paper_e2e_dry_run()
    assert_paper_e2e_external_safe(result.model_dump(mode="json"))
