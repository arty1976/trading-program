from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_engine_validation_manifest import (
    FactorEngineValidationManifestError,
    write_factor_validation_manifest,
)
from backend.portfolio.factor_engine_validation_runner import (
    run_factor_engine_validation,
)
from backend.tests.p8m_fixtures import P8M_NOW, factor_rows, hook_config


async def _evidence():
    return await run_factor_engine_validation(
        hook_config(), factor_rows(8), now=P8M_NOW
    )


@pytest.mark.asyncio
async def test_manifest_append_is_idempotent(tmp_path):
    evidence = await _evidence()
    target = tmp_path / "validation.jsonl"
    write_factor_validation_manifest(target, evidence)
    write_factor_validation_manifest(target, evidence)
    lines = target.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])["factor_engine_validation"]
    assert record["validation_id"] == evidence.validation_id
    assert record["order_submission_allowed"] is False


@pytest.mark.asyncio
async def test_manifest_conflict_fails(tmp_path):
    evidence = await _evidence()
    target = tmp_path / "validation.jsonl"
    target.write_text(
        json.dumps(
            {
                "factor_engine_validation": {
                    "validation_id": evidence.validation_id,
                    "output_fingerprint": "f" * 64,
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(FactorEngineValidationManifestError, match="CONFLICT"):
        write_factor_validation_manifest(target, evidence)


@pytest.mark.asyncio
async def test_manifest_corruption_fails(tmp_path):
    target = tmp_path / "validation.jsonl"
    target.write_text("not-json\n", encoding="utf-8")
    with pytest.raises(FactorEngineValidationManifestError, match="CORRUPT"):
        write_factor_validation_manifest(target, await _evidence())
