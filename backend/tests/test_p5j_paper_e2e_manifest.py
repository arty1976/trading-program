import json

import pytest

from backend.trading.paper_e2e_contracts import assert_paper_e2e_external_safe
from backend.trading.paper_e2e_manifest import (
    canonical_fingerprint,
    write_paper_e2e_manifest,
)
from backend.trading.paper_e2e_runner import run_paper_e2e_dry_run


def test_manifest_fingerprints_are_sha256_and_lineage_is_bound():
    manifest = run_paper_e2e_dry_run().manifest
    expected_lineage = canonical_fingerprint(
        [link.model_dump(mode="json") for link in manifest.lineage.links]
    )

    assert len(manifest.output_fingerprint) == 64
    assert manifest.lineage.lineage_fingerprint == expected_lineage
    assert manifest.lineage.links[-1].output_fingerprint == (
        manifest.steps[8].output_fingerprint
    )


def test_manifest_writer_is_append_only_and_secret_safe(tmp_path):
    manifest = run_paper_e2e_dry_run().manifest
    path = tmp_path / "p5j-manifest.json"

    written = write_paper_e2e_manifest(manifest, path)
    payload = json.loads(written.read_text(encoding="utf-8"))

    assert payload["output_fingerprint"] == manifest.output_fingerprint
    assert payload["safety"]["oms_submit_attempted"] is False
    assert payload["safety"]["approval_gate_called"] is False
    assert_paper_e2e_external_safe(payload)
    with pytest.raises(FileExistsError):
        write_paper_e2e_manifest(manifest, path)


def test_serialized_manifest_contains_no_executable_order_fields():
    payload = json.dumps(
        run_paper_e2e_dry_run().manifest.model_dump(mode="json")
    ).lower()
    forbidden = (
        '"quantity"',
        '"order_qty"',
        '"order_price"',
        '"limit_price"',
        '"broker_order_id"',
        '"account_no"',
        '"hashkey"',
        '"tr_id"',
    )
    assert all(key not in payload for key in forbidden)
