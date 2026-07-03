"""P8N shadow-only adopted scoring over existing P5C candidate evidence."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from backend.backtest.factor_adoption_repository import FactorAdoptionRepositoryError
from backend.data.factor_models import CandidateFactorEvidence
from backend.portfolio.factor_candidate_adoption_adapter import (
    FactorCandidateAdapterError,
    adapt_p5c_candidates_to_hook_rows,
)
from backend.portfolio.factor_candidate_shadow_models import (
    CandidateAdapterResult,
    CandidateShadowMetric,
    FactorCandidateShadowEvidence,
    FactorCandidateShadowResult,
    MinCrossSectionStatus,
    factor_candidate_shadow_fingerprint,
)
from backend.portfolio.factor_engine_adoption_hook import (
    FactorEngineHookError,
    adopted_composite_scores,
    resolve_adopted_policy,
)
from backend.portfolio.factor_engine_validation_models import (
    FactorEngineHookConfig,
    FactorEngineValidationStatus,
    factor_scores_fingerprint,
)
from backend.portfolio.factor_engine_validation_runner import _ordinal_ranks


class FactorCandidateShadowError(RuntimeError):
    """Raised for invalid P8N runner invocation rather than validation failure."""


async def run_p5c_candidate_shadow_validation(
    config: FactorEngineHookConfig,
    candidates: list[CandidateFactorEvidence],
    *,
    session: AsyncSession | None = None,
    now: datetime,
    sector_by_symbol: dict[str, str] | None = None,
    top_n: int = 5,
) -> FactorCandidateShadowResult:
    if now.tzinfo is None or now.utcoffset() is None:
        raise FactorCandidateShadowError("P8N_TIME_NOT_AWARE")
    if top_n < 1:
        raise FactorCandidateShadowError("P8N_TOP_N_INVALID")
    if config.apply_active_adoption and session is None:
        raise FactorCandidateShadowError("P8N_DB_SESSION_REQUIRED")
    try:
        adapted = adapt_p5c_candidates_to_hook_rows(
            candidates,
            as_of_date=config.as_of_date,
            sector_by_symbol=sector_by_symbol,
        )
    except FactorCandidateAdapterError as exc:
        raise FactorCandidateShadowError(str(exc)) from exc

    builder = _ShadowEvidenceBuilder(
        config,
        adapted,
        candidates,
        now=now,
        top_n=min(top_n, len(candidates)),
    )
    if len(candidates) < config.min_cross_section:
        builder.min_cross_section_status = MinCrossSectionStatus.FAIL
        return builder.result(
            FactorEngineValidationStatus.FAIL,
            ["P8N_MIN_CROSS_SECTION"],
        )
    if _score_out_of_range(adapted.legacy_scores):
        return builder.result(
            FactorEngineValidationStatus.FAIL,
            ["P8N_SCORE_OUT_OF_RANGE"],
        )

    if not config.apply_active_adoption:
        return builder.result(
            FactorEngineValidationStatus.LEGACY_USED,
            ["P8N_LEGACY_CANDIDATES_PRESERVED", "P8N_ADOPTION_FLAG_OFF"],
        )

    try:
        resolution, adoption = await resolve_adopted_policy(session, config, now=now)
    except FactorAdoptionRepositoryError as exc:
        reason = (
            "P8N_MULTIPLE_ACTIVE_ADOPTIONS"
            if "MULTIPLE_ACTIVE" in str(exc)
            else "P8N_ADOPTION_REPLAY_OR_RESOLUTION_FAILED"
        )
        return builder.result(FactorEngineValidationStatus.FAIL, [reason])
    except FactorEngineHookError as exc:
        return builder.result(
            FactorEngineValidationStatus.FAIL,
            [str(exc).replace("P8M_", "P8N_", 1)],
        )

    if adoption is None:
        return builder.result(
            FactorEngineValidationStatus.NOT_READY,
            ["P8N_NO_ACTIVE_ADOPTION"],
        )
    builder.adoption_id = resolution.adoption_id
    builder.policy_fingerprint = resolution.policy_fingerprint

    if adapted.missing_factor_count_by_symbol and any(
        adapted.missing_factor_count_by_symbol.values()
    ):
        return builder.result(
            FactorEngineValidationStatus.FAIL,
            ["P8N_FACTOR_FIELD_MISSING"],
        )
    if len(candidates) < adoption.policy.min_cross_section:
        builder.min_cross_section_status = MinCrossSectionStatus.FAIL
        return builder.result(
            FactorEngineValidationStatus.FAIL,
            ["P8N_MIN_CROSS_SECTION"],
        )
    try:
        adopted_scores = adopted_composite_scores(adoption.policy, adapted.rows)
    except FactorEngineHookError as exc:
        if "MIN_CROSS_SECTION" in str(exc):
            builder.min_cross_section_status = MinCrossSectionStatus.FAIL
        return builder.result(
            FactorEngineValidationStatus.FAIL,
            [str(exc).replace("P8M_", "P8N_", 1)],
        )
    if _score_out_of_range(adopted_scores):
        return builder.result(
            FactorEngineValidationStatus.FAIL,
            ["P8N_SCORE_OUT_OF_RANGE"],
        )
    builder.adopted_scores = adopted_scores
    return builder.result(
        FactorEngineValidationStatus.SHADOW_VALIDATED,
        ["P8N_SHADOW_VALIDATED", "P8N_LEGACY_CANDIDATES_PRESERVED"],
    )


def _score_out_of_range(scores: dict[str, Decimal]) -> bool:
    return any(
        score.is_nan() or score < Decimal("0") or score > Decimal("1")
        for score in scores.values()
    )


class _ShadowEvidenceBuilder:
    def __init__(
        self,
        config: FactorEngineHookConfig,
        adapted: CandidateAdapterResult,
        candidates: list[CandidateFactorEvidence],
        *,
        now: datetime,
        top_n: int,
    ) -> None:
        self.config = config
        self.adapted = adapted
        self.candidates = candidates
        self.now = now
        self.top_n = top_n
        self.adoption_id: str | None = None
        self.policy_fingerprint: str | None = None
        self.adopted_scores: dict[str, Decimal] | None = None
        self.min_cross_section_status = MinCrossSectionStatus.PASS

    def result(
        self,
        status: FactorEngineValidationStatus,
        reasons: list[str],
    ) -> FactorCandidateShadowResult:
        legacy_scores = self.adapted.legacy_scores
        legacy_ranks = _ordinal_ranks(legacy_scores)
        adopted_ranks = (
            _ordinal_ranks(self.adopted_scores) if self.adopted_scores else None
        )
        metrics = [
            CandidateShadowMetric(
                symbol=symbol,
                sector=self.adapted.sectors[symbol],
                legacy_score=legacy_scores[symbol],
                adopted_score=(
                    self.adopted_scores[symbol] if self.adopted_scores else None
                ),
                score_delta=(
                    self.adopted_scores[symbol] - legacy_scores[symbol]
                    if self.adopted_scores
                    else None
                ),
                legacy_rank=legacy_ranks[symbol],
                adopted_rank=(adopted_ranks[symbol] if adopted_ranks else None),
                rank_delta=(
                    adopted_ranks[symbol] - legacy_ranks[symbol]
                    if adopted_ranks
                    else None
                ),
                missing_factor_count=self.adapted.missing_factor_count_by_symbol[
                    symbol
                ],
            )
            for symbol in sorted(legacy_scores)
        ]
        changed_count: int | None = None
        top_overlap: int | None = None
        sector_shift: dict[str, int] | None = None
        if adopted_ranks:
            changed_count = sum(
                legacy_ranks[symbol] != adopted_ranks[symbol]
                for symbol in legacy_ranks
            )
            legacy_top = {
                symbol for symbol, rank in legacy_ranks.items() if rank <= self.top_n
            }
            adopted_top = {
                symbol for symbol, rank in adopted_ranks.items() if rank <= self.top_n
            }
            top_overlap = len(legacy_top & adopted_top)
            sector_shift = _sector_distribution_shift(
                self.adapted.sectors, legacy_top, adopted_top
            )

        payload = {
            "validation_id": self.config.validation_id,
            "status": status.value,
            "adoption_id": self.adoption_id,
            "policy_fingerprint": self.policy_fingerprint,
            "as_of_date": self.config.as_of_date,
            "input_fingerprint": self.adapted.input_fingerprint,
            "legacy_output_fingerprint": factor_scores_fingerprint(legacy_scores),
            "adopted_output_fingerprint": (
                factor_scores_fingerprint(self.adopted_scores)
                if self.adopted_scores
                else None
            ),
            "candidate_count": len(self.candidates),
            "top_n": self.top_n,
            "changed_symbol_count": changed_count,
            "top_n_overlap": top_overlap,
            "missing_factor_count": sum(
                self.adapted.missing_factor_count_by_symbol.values()
            ),
            "min_cross_section_status": self.min_cross_section_status.value,
            "sector_distribution_shift": sector_shift,
            "symbol_metrics": metrics,
            "legacy_candidates_preserved": True,
            "reason_codes": sorted(
                {"P8N_CANDIDATE_SHADOW_VALIDATION", "P8N_NO_SUBMIT", *reasons}
            ),
            "next_step_recommendation": "P8N_SHADOW_REVIEW_ONLY",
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
        fingerprint = factor_candidate_shadow_fingerprint(payload)
        evidence = FactorCandidateShadowEvidence(
            generated_at=self.now,
            output_fingerprint=fingerprint,
            **payload,
        )
        # Preserve the exact upstream P5C objects. Deliberately malformed
        # model_construct/model_copy fixtures are used to verify that the
        # legacy-off path does not begin enforcing adopted-policy coverage.
        return FactorCandidateShadowResult.model_construct(
            candidates=self.candidates,
            evidence=evidence,
        )


def _sector_distribution_shift(
    sectors: dict[str, str | None],
    legacy_top: set[str],
    adopted_top: set[str],
) -> dict[str, int] | None:
    known = {sector for sector in sectors.values() if sector is not None}
    if not known:
        return None
    return {
        sector: sum(
            sectors[symbol] == sector for symbol in adopted_top
        )
        - sum(sectors[symbol] == sector for symbol in legacy_top)
        for sector in sorted(known)
    }
