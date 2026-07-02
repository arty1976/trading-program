from __future__ import annotations

from backend.portfolio.kis_virtual_operator_package_builder import (
    build_virtual_operator_package,
)
from backend.portfolio.kis_virtual_operator_package_contracts import (
    export_operator_package_json,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p7k_fixtures import (
    approved_source,
    not_ready_source,
    revoked_source,
    superseded_source,
)


def ready_operator_package():
    return build_virtual_operator_package(approved_source(), now=P7I_NOW)


def not_eligible_operator_package():
    return build_virtual_operator_package(not_ready_source(), now=P7I_NOW)


def revoked_operator_package():
    return build_virtual_operator_package(revoked_source(), now=P7I_NOW)


def superseded_operator_package():
    return build_virtual_operator_package(superseded_source(), now=P7I_NOW)


def operator_package_document(package=None):
    return export_operator_package_json(package or ready_operator_package())
