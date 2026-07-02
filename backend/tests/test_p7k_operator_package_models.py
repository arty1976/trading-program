from __future__ import annotations

from backend.portfolio.kis_virtual_operator_package_builder import (
    build_virtual_operator_package,
)
from backend.portfolio.kis_virtual_operator_package_models import (
    OperatorPackageStatus,
    kis_virtual_operator_package_fingerprint,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p7k_fixtures import approved_source


def test_ready_package_is_content_addressed_and_never_authorizes_orders():
    package = build_virtual_operator_package(approved_source(), now=P7I_NOW)
    assert package.status is OperatorPackageStatus.OPERATOR_PACKAGE_READY
    assert package.output_fingerprint == kis_virtual_operator_package_fingerprint(package)
    assert package.package_id == "VOP-" + package.output_fingerprint[:24]
    assert package.authorization_envelope.review_use_limit == 1
    assert package.authorization_envelope.grants_execution_permission is False
    assert package.virtual_execution_allowed is False
    assert package.order_submission_allowed is False
    assert package.hashkey_allowed is False
    assert package.oms_submit_allowed is False


def test_same_source_builds_same_package_fingerprint():
    first = build_virtual_operator_package(approved_source(), now=P7I_NOW)
    second = build_virtual_operator_package(approved_source(), now=P7I_NOW)
    assert second.package_id == first.package_id
    assert second.output_fingerprint == first.output_fingerprint
