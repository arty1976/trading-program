from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_shadow_contracts import (
    export_candidate_shadow_json,
    render_candidate_shadow_markdown,
)
from backend.portfolio.factor_candidate_shadow_manifest import (
    FactorCandidateShadowManifestError,
    write_candidate_shadow_manifest,
)
from backend.portfolio.factor_candidate_shadow_runner import (
    run_p5c_candidate_shadow_validation,
)
from backend.tests.p8n_fixtures import P8M_NOW, hook_config, p5c_candidates


@pytest.mark.asyncio
async def test_shadow_export_is_secret_safe_and_manifest_is_idempotent(tmp_path):
    result = await run_p5c_candidate_shadow_validation(
        hook_config(), p5c_candidates(), now=P8M_NOW
    )
    payload = export_candidate_shadow_json(result.evidence)
    rendered = json.dumps(payload).lower()
    assert "raw_payload" not in rendered
    assert '"token"' not in rendered
    assert payload["factor_candidate_shadow_validation"][
        "legacy_candidates_preserved"
    ] is True
    assert "shadow-only" in render_candidate_shadow_markdown(result.evidence).lower()

    path = tmp_path / "p8n.jsonl"
    write_candidate_shadow_manifest(path, result.evidence)
    write_candidate_shadow_manifest(path, result.evidence)
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1


@pytest.mark.asyncio
async def test_shadow_manifest_conflict_fails_closed(tmp_path):
    first = await run_p5c_candidate_shadow_validation(
        hook_config(), p5c_candidates(), now=P8M_NOW
    )
    second = await run_p5c_candidate_shadow_validation(
        hook_config(), p5c_candidates(7), now=P8M_NOW
    )
    path = tmp_path / "p8n.jsonl"
    write_candidate_shadow_manifest(path, first.evidence)
    with pytest.raises(FactorCandidateShadowManifestError, match="CONFLICT"):
        write_candidate_shadow_manifest(path, second.evidence)
