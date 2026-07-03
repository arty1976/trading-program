"""P8M deterministic validation runner: legacy proxy vs adopted policy."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from backend.backtest.factor_adoption_repository import FactorAdoptionRepositoryError
from backend.backtest.metrics import _rank, pearson
from backend.portfolio.factor_engine_adoption_hook import (
    FactorEngineHookError,
    adopted_composite_scores,
    legacy_composite_scores,
    resolve_adopted_policy,
)
from backend.portfolio.factor_engine_validation_models import (
    P8M_FACTOR_FIELDS,
    FactorEngineHookConfig,
    FactorEngineInputMode,
    FactorEngineValidationEvidence,
    FactorEngineValidationStatus,
    FactorInputRow,
    factor_input_rows_fingerprint,
    factor_scores_fingerprint,
    factor_validation_evidence_fingerprint,
)


class FactorEngineValidationError(RuntimeError):
    """Raised for invalid P8M runner input (CLI exit 3)."""


async def run_factor_engine_validation(
    config: FactorEngineHookConfig,
    rows: list[FactorInputRow],
    *,
    session: AsyncSession | None = None,
    now: datetime,
) -> FactorEngineValidationEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise FactorEngineValidationError("P8M_TIME_NOT_AWARE")
    if config.input_mode is not FactorEngineInputMode.FIXTURE:
        raise FactorEngineValidationError("P8M_INPUT_MODE_NOT_SUPPORTED")
    if not rows:
        raise FactorEngineValidationError("P8M_INPUT_ROWS_REQUIRED")
    if config.apply_active_adoption and session is None:
        raise FactorEngineValidationError("P8M_DB_SESSION_REQUIRED")

    input_fingerprint = factor_input_rows_fingerprint(rows)
    builder = _EvidenceBuilder(config, input_fingerprint, len(rows), now)

    input_failures = _input_failures(config, rows)
    if input_failures:
        return builder.fail(input_failures)

    legacy_scores = legacy_composite_scores(rows)
    builder.legacy(legacy_scores)

    if not config.apply_active_adoption:
        return builder.finish(
            FactorEngineValidationStatus.LEGACY_USED,
            ["P8M_LEGACY_FACTOR_ENGINE_USED", "P8M_ADOPTION_FLAG_OFF"],
            effective_scores=legacy_scores,
        )

    try:
        resolution, adoption = await resolve_adopted_policy(session, config, now=now)
    except FactorAdoptionRepositoryError as exc:
        if "MULTIPLE_ACTIVE" in str(exc):
            return builder.fail(["P8M_MULTIPLE_ACTIVE_ADOPTIONS"])
        return builder.fail(["P8M_ADOPTION_RESOLUTION_FAILED"])
    except FactorEngineHookError as exc:
        return builder.fail([str(exc)])
    if adoption is None:
        return builder.finish(
            FactorEngineValidationStatus.NOT_READY,
            ["P8M_NO_ACTIVE_ADOPTION"],
            effective_scores=legacy_scores,
        )

    builder.adoption(resolution.adoption_id, resolution.policy_fingerprint)
    try:
        adopted_scores = adopted_composite_scores(adoption.policy, rows)
    except FactorEngineHookError as exc:
        return builder.fail([str(exc)])
    builder.adopted(adopted_scores)

    range_failures = _score_range_failures(legacy_scores, adopted_scores)
    if range_failures:
        return builder.fail(range_failures)

    builder.compare(legacy_scores, adopted_scores)
    return builder.finish(
        FactorEngineValidationStatus.ADOPTION_VALIDATED,
        ["P8M_ADOPTION_VALIDATED", "P8M_SCHEMA_BACKWARD_COMPATIBLE"],
        effective_scores=adopted_scores,
    )


def _input_failures(
    config: FactorEngineHookConfig, rows: list[FactorInputRow]
) -> list[str]:
    failures: list[str] = []
    if any(row.as_of_date != config.as_of_date for row in rows):
        failures.append("P8M_AS_OF_DATE_MISMATCH")
    symbols = [row.symbol for row in rows]
    if len(symbols) != len(set(symbols)):
        failures.append("P8M_DUPLICATE_SYMBOL")
    if len(rows) < config.min_cross_section:
        failures.append("P8M_MIN_CROSS_SECTION")
    if any(
        row.factor_values()[name] is None
        for row in rows
        for name in P8M_FACTOR_FIELDS
    ):
        failures.append("P8M_FACTOR_FIELD_MISSING")
    return failures


def _score_range_failures(
    legacy: dict[str, Decimal], adopted: dict[str, Decimal]
) -> list[str]:
    for scores in (legacy, adopted):
        if any(not Decimal("0") <= score <= Decimal("1") for score in scores.values()):
            return ["P8M_SCORE_OUT_OF_RANGE"]
    return []


def _spearman_correlation(
    legacy: dict[str, Decimal], adopted: dict[str, Decimal]
) -> Decimal:
    symbols = sorted(legacy)
    legacy_ranks = _rank([legacy[symbol] for symbol in symbols])
    adopted_ranks = _rank([adopted[symbol] for symbol in symbols])
    return pearson(list(zip(legacy_ranks, adopted_ranks, strict=True)))


def _ordinal_ranks(scores: dict[str, Decimal]) -> dict[str, int]:
    """P5C-style deterministic ordinal rank: sort by (-score, symbol)."""
    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return {symbol: index + 1 for index, (symbol, _) in enumerate(ordered)}


class _EvidenceBuilder:
    def __init__(
        self,
        config: FactorEngineHookConfig,
        input_fingerprint: str,
        row_count: int,
        now: datetime,
    ) -> None:
        self.config = config
        self.now = now
        self.payload: dict = {
            "validation_id": config.validation_id,
            "adoption_id": None,
            "policy_fingerprint": None,
            "input_fingerprint": input_fingerprint,
            "legacy_output_fingerprint": None,
            "adopted_output_fingerprint": None,
            "row_count": row_count,
            "min_score": None,
            "max_score": None,
            "null_score_count": 0,
            "schema_compatible": False,
            "rank_correlation_legacy_vs_adopted": None,
            "changed_symbol_count": None,
            "next_step_recommendation": "P8N_PRODUCTION_ROLLOUT_REVIEW_ONLY",
            "network_calls": 0,
            "virtual_execution_allowed": False,
            "order_submission_allowed": False,
            "hashkey_allowed": False,
            "signing_allowed": False,
            "cash_order_allowed": False,
            "oms_submit_allowed": False,
            "submitted": False,
            "order_endpoint_called": False,
            "signing_endpoint_called": False,
            "cash_order_endpoint_called": False,
            "oms_submit_attempted": False,
            "live_auto_enabled": False,
            "kis_real_order_enabled": False,
        }

    def legacy(self, scores: dict[str, Decimal]) -> None:
        self.payload["legacy_output_fingerprint"] = factor_scores_fingerprint(scores)

    def adoption(self, adoption_id: str, policy_fingerprint: str) -> None:
        self.payload["adoption_id"] = adoption_id
        self.payload["policy_fingerprint"] = policy_fingerprint

    def adopted(self, scores: dict[str, Decimal]) -> None:
        self.payload["adopted_output_fingerprint"] = factor_scores_fingerprint(scores)

    def compare(
        self, legacy: dict[str, Decimal], adopted: dict[str, Decimal]
    ) -> None:
        self.payload["rank_correlation_legacy_vs_adopted"] = _spearman_correlation(
            legacy, adopted
        )
        legacy_ordinal = _ordinal_ranks(legacy)
        adopted_ordinal = _ordinal_ranks(adopted)
        self.payload["changed_symbol_count"] = sum(
            legacy_ordinal[symbol] != adopted_ordinal[symbol]
            for symbol in legacy_ordinal
        )

    def fail(self, reasons: list[str]) -> FactorEngineValidationEvidence:
        return self.finish(FactorEngineValidationStatus.FAIL, reasons)

    def finish(
        self,
        status: FactorEngineValidationStatus,
        reasons: list[str],
        *,
        effective_scores: dict[str, Decimal] | None = None,
    ) -> FactorEngineValidationEvidence:
        base = ["P8M_FACTOR_ENGINE_VALIDATION", "P8M_NO_SUBMIT"]
        if effective_scores:
            values = list(effective_scores.values())
            self.payload["min_score"] = min(values)
            self.payload["max_score"] = max(values)
            self.payload["null_score_count"] = self.payload["row_count"] - len(values)
            self.payload["schema_compatible"] = all(
                Decimal("0") <= value <= Decimal("1") for value in values
            )
        self.payload["status"] = status.value
        self.payload["reason_codes"] = sorted(
            {code.strip().upper() for code in base + reasons}
        )
        fingerprint = factor_validation_evidence_fingerprint(self.payload)
        return FactorEngineValidationEvidence(
            generated_at=self.now,
            output_fingerprint=fingerprint,
            **self.payload,
        )
