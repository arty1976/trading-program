from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_operator_package_builder import (
    build_virtual_operator_package,
)
from backend.portfolio.kis_virtual_operator_package_manifest import (
    VirtualOperatorPackageManifestError,
    write_operator_package_manifest,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p7k_fixtures import approved_source


def test_manifest_append_is_idempotent(tmp_path):
    package = build_virtual_operator_package(approved_source(), now=P7I_NOW)
    target = tmp_path / "operator-packages.jsonl"
    write_operator_package_manifest(target, package)
    write_operator_package_manifest(target, package)
    lines = target.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])["kis_virtual_operator_package"]
    assert record["package_id"] == package.package_id
    assert record["order_submission_allowed"] is False


def test_manifest_corruption_fails_closed(tmp_path):
    target = tmp_path / "operator-packages.jsonl"
    target.write_text("not-json\n", encoding="utf-8")
    package = build_virtual_operator_package(approved_source(), now=P7I_NOW)
    with pytest.raises(VirtualOperatorPackageManifestError, match="CORRUPT"):
        write_operator_package_manifest(target, package)


def test_manifest_idempotency_conflict_fails(tmp_path):
    package = build_virtual_operator_package(approved_source(), now=P7I_NOW)
    target = tmp_path / "operator-packages.jsonl"
    target.write_text(
        json.dumps(
            {
                "kis_virtual_operator_package": {
                    "package_id": package.package_id,
                    "output_fingerprint": "f" * 64,
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(VirtualOperatorPackageManifestError, match="CONFLICT"):
        write_operator_package_manifest(target, package)
