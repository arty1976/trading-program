from __future__ import annotations

from backend.portfolio.kis_virtual_multirun_persistence_models import (
    MultirunPersistenceStatus,
    MultirunReadinessReview,
    MultirunReadinessRevocation,
    MultirunReadinessSupersession,
    multirun_metrics_fingerprint,
    multirun_policy_fingerprint,
    multirun_review_fingerprint,
    multirun_revocation_fingerprint,
    multirun_supersession_fingerprint,
)
from backend.portfolio.kis_virtual_multirun_readiness_builder import (
    build_multirun_readiness,
)
from backend.portfolio.kis_virtual_operator_package_models import (
    OperatorPackageReadinessSource,
)
from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionStatus,
)
from backend.tests.p7i_fixtures import P7I_NOW, readiness_input
from backend.tests.p7j_fixtures import readiness_bundle


def approved_source(offset: int = 0) -> OperatorPackageReadinessSource:
    evidence, _ = readiness_bundle(offset)
    review_payload = {
        "readiness_id": evidence.readiness_id,
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "multi-run readiness reviewed",
        "reviewed_at": P7I_NOW,
    }
    review = MultirunReadinessReview(
        review_id="MVRV-" + multirun_review_fingerprint(review_payload)[:24],
        **review_payload,
    )
    return _source(
        evidence,
        readiness_status=(
            MultirunPersistenceStatus.READY_FOR_OPERATOR_VIRTUAL_EXECUTION_REVIEW
        ),
        reviews=[review],
    )


def not_ready_source() -> OperatorPackageReadinessSource:
    evidence = build_multirun_readiness([readiness_input(0)], now=P7I_NOW)
    return _source(
        evidence,
        readiness_status=MultirunPersistenceStatus.NOT_READY,
    )


def missing_review_source() -> OperatorPackageReadinessSource:
    source = approved_source()
    return source.model_copy(
        update={
            "readiness_status": MultirunPersistenceStatus.NOT_READY,
            "reviews": [],
        }
    )


def fail_source() -> OperatorPackageReadinessSource:
    inputs = [
        readiness_input(0, status=PaperRunPromotionStatus.FAIL),
        readiness_input(1),
        readiness_input(2),
    ]
    evidence = build_multirun_readiness(inputs, now=P7I_NOW)
    return _source(evidence, readiness_status=MultirunPersistenceStatus.FAIL)


def revoked_source() -> OperatorPackageReadinessSource:
    source = approved_source()
    payload = {
        "readiness_id": source.evidence.readiness_id,
        "operator_name": "alice",
        "reason": "readiness withdrawn",
        "revoked_at": P7I_NOW,
    }
    revocation = MultirunReadinessRevocation(
        revocation_id="MVRK-" + multirun_revocation_fingerprint(payload)[:24],
        **payload,
    )
    return source.model_copy(
        update={
            "readiness_status": MultirunPersistenceStatus.REVOKED,
            "revocations": [revocation],
            "active_head": False,
        }
    )


def superseded_source() -> OperatorPackageReadinessSource:
    source = approved_source()
    successor = approved_source(10)
    payload = {
        "old_readiness_id": source.evidence.readiness_id,
        "new_readiness_id": successor.evidence.readiness_id,
        "operator_name": "alice",
        "reason": "newer readiness sample",
        "superseded_at": P7I_NOW,
    }
    supersession = MultirunReadinessSupersession(
        supersession_id="MVRS-" + multirun_supersession_fingerprint(payload)[:24],
        **payload,
    )
    return source.model_copy(
        update={
            "readiness_status": MultirunPersistenceStatus.SUPERSEDED,
            "superseded_by": supersession,
            "active_head": False,
        }
    )


def p7j_export_document(source: OperatorPackageReadinessSource) -> dict:
    return {
        "schema_version": "p7j.v1",
        "summary": {
            "readiness_id": source.evidence.readiness_id,
            "readiness_status": source.readiness_status.value,
            "virtual_execution_allowed": False,
            "submitted": False,
            "oms_submit_attempted": False,
        },
        "readiness_evidence": source.evidence.model_dump(mode="json"),
        "reviews": [item.model_dump(mode="json") for item in source.reviews],
        "revocations": [item.model_dump(mode="json") for item in source.revocations],
        "superseded_by": (
            source.superseded_by.model_dump(mode="json")
            if source.superseded_by
            else None
        ),
        "policy_fingerprint": source.policy_fingerprint,
        "metrics_fingerprint": source.metrics_fingerprint,
        "order_submission_allowed": False,
    }


def _source(
    evidence,
    *,
    readiness_status: MultirunPersistenceStatus,
    reviews: list[MultirunReadinessReview] | None = None,
) -> OperatorPackageReadinessSource:
    return OperatorPackageReadinessSource(
        evidence=evidence,
        readiness_status=readiness_status,
        reviews=reviews or [],
        revocations=[],
        superseded_by=None,
        policy_fingerprint=multirun_policy_fingerprint(evidence),
        metrics_fingerprint=multirun_metrics_fingerprint(evidence),
        active_head=True,
    )
