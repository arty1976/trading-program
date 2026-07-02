from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_operator_package_builder import (
    VirtualOperatorPackageBuildError,
    build_virtual_operator_package,
)
from backend.portfolio.kis_virtual_operator_package_models import (
    OperatorPackageStatus,
    VirtualOperatorPackagePolicy,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p7k_fixtures import (
    approved_source,
    fail_source,
    missing_review_source,
    not_ready_source,
    revoked_source,
    superseded_source,
)


def test_active_p7j_ready_source_builds_ready_package():
    package = build_virtual_operator_package(approved_source(), now=P7I_NOW)
    assert package.status is OperatorPackageStatus.OPERATOR_PACKAGE_READY
    assert package.review_id is not None
    assert package.active_head is True
    assert all(item.status.value == "PASS" for item in package.risk_checklist)


@pytest.mark.parametrize(
    "source_factory",
    [not_ready_source, missing_review_source, revoked_source, superseded_source],
)
def test_ineligible_lifecycle_is_blocked(source_factory):
    package = build_virtual_operator_package(source_factory(), now=P7I_NOW)
    assert package.status is OperatorPackageStatus.NOT_ELIGIBLE
    assert package.order_submission_allowed is False


def test_fail_lifecycle_produces_fail_evidence():
    package = build_virtual_operator_package(fail_source(), now=P7I_NOW)
    assert package.status is OperatorPackageStatus.FAIL


def test_expected_fingerprint_mismatch_produces_fail_evidence():
    package = build_virtual_operator_package(
        approved_source(),
        policy=VirtualOperatorPackagePolicy(expected_policy_fingerprint="f" * 64),
        now=P7I_NOW,
    )
    assert package.status is OperatorPackageStatus.FAIL


def test_naive_time_is_rejected():
    with pytest.raises(VirtualOperatorPackageBuildError, match="TIME_NOT_AWARE"):
        build_virtual_operator_package(approved_source(), now=P7I_NOW.replace(tzinfo=None))
