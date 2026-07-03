"""P8M safety contracts and secret-safe JSON/Markdown exports."""

from __future__ import annotations

from typing import Any

from backend.backtest.models import assert_backtest_safe
from backend.portfolio.factor_engine_validation_models import (
    FactorEngineValidationEvidence,
    factor_validation_evidence_fingerprint,
)


class FactorEngineValidationContractError(RuntimeError):
    """Raised when P8M evidence or payloads violate the no-submit boundary."""


def assert_factor_validation_safe(value: Any, *, path: str = "root") -> None:
    try:
        assert_backtest_safe(value, path=path)
    except Exception as exc:
        raise FactorEngineValidationContractError("P8M_UNSAFE_PAYLOAD") from exc


def assert_validation_evidence_safe(
    evidence: FactorEngineValidationEvidence,
) -> None:
    try:
        validated = FactorEngineValidationEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_factor_validation_safe(validated.model_dump(mode="json"))
    except FactorEngineValidationContractError:
        raise
    except Exception as exc:
        raise FactorEngineValidationContractError("P8M_EVIDENCE_UNSAFE") from exc
    if (
        factor_validation_evidence_fingerprint(evidence)
        != evidence.output_fingerprint
    ):
        raise FactorEngineValidationContractError("P8M_OUTPUT_FINGERPRINT_MISMATCH")


def export_factor_validation_json(
    evidence: FactorEngineValidationEvidence,
) -> dict[str, Any]:
    assert_validation_evidence_safe(evidence)
    payload = {"factor_engine_validation": evidence.model_dump(mode="json")}
    assert_factor_validation_safe(payload)
    return payload


def render_factor_validation_markdown(
    evidence: FactorEngineValidationEvidence,
) -> str:
    export_factor_validation_json(evidence)
    lines = [
        "# P8M Factor Engine Adoption Hook Validation",
        "",
        f"- Validation: `{evidence.validation_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Adoption: `{evidence.adoption_id or 'NONE'}`",
        f"- Policy fingerprint: `{evidence.policy_fingerprint or 'NONE'}`",
        f"- Input fingerprint: `{evidence.input_fingerprint}`",
        f"- Legacy / adopted output fingerprint: "
        f"`{evidence.legacy_output_fingerprint or 'NONE'}` / "
        f"`{evidence.adopted_output_fingerprint or 'NONE'}`",
        f"- Rows: `{evidence.row_count}` (null scores: `{evidence.null_score_count}`)",
        f"- Score range: `{evidence.min_score}` .. `{evidence.max_score}`",
        f"- Schema backward compatible: `{str(evidence.schema_compatible).lower()}`",
        f"- Rank correlation (legacy vs adopted): "
        f"`{evidence.rank_correlation_legacy_vs_adopted}`",
        f"- Changed symbol count (ordinal ranks): `{evidence.changed_symbol_count}`",
        f"- Network calls: `{evidence.network_calls}`",
        f"- Submitted: `{str(evidence.submitted).lower()}`",
        "",
        "## Judgment",
        "",
        f"- Reason codes: {', '.join(evidence.reason_codes)}",
        "",
        "The legacy path is a legacy-compatible proxy of the P5C composite stage "
        "(fixed clamp + arithmetic mean, no percentile remap); "
        "`backend/data/factor_engine.py` is not modified by this validation.",
        "",
        "This report is analysis-only evidence and grants no order permission.",
        "",
    ]
    return "\n".join(lines)
