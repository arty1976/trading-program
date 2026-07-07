"""P8V deterministic dual-write record and daily comparison report builders.

Both builders refuse to run unless the P8U activation journal state is
``SHADOW_ACTIVE`` with output mode ``DUAL_WRITE_SHADOW``, and both reject any
request to replace the candidate selection, make the adopted ranking
authoritative, or execute a rollback before any evidence is produced.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    RankingActivationJournalState,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    RankingOutputEntry,
    RankingOutputSide,
    ShadowComparisonPolicy,
    ShadowDailyComparisonReport,
    ShadowDailyComparisonStatus,
    ShadowRankingOutputRecord,
    shadow_daily_comparison_fingerprint,
    shadow_ranking_entries_fingerprint,
    shadow_ranking_output_fingerprint,
)


class CandidateShadowDualwriteBuildError(RuntimeError):
    """Raised when P8V dual-write evidence cannot be built safely."""


_RATIO_STEP = Decimal("0.0001")
_DELTA_STEP = Decimal("0.01")


def build_shadow_ranking_output_record(
    *,
    side: RankingOutputSide,
    as_of_date,
    entries: list[RankingOutputEntry],
    journal_state: RankingActivationJournalState,
    now: datetime,
    candidate_selection_replacement_requested: bool = False,
    adopted_ranking_authoritative_requested: bool = False,
    rollback_execution_requested: bool = False,
) -> ShadowRankingOutputRecord:
    _guard_common(
        now=now,
        journal_state=journal_state,
        candidate_selection_replacement_requested=candidate_selection_replacement_requested,
        adopted_ranking_authoritative_requested=adopted_ranking_authoritative_requested,
        rollback_execution_requested=rollback_execution_requested,
    )
    if not entries:
        raise CandidateShadowDualwriteBuildError("P8V_EMPTY_RANKING_OUTPUT")
    ordered = sorted(entries, key=lambda item: item.rank)
    payload = {
        "side": side.value,
        "as_of_date": as_of_date,
        "activation_transition_id": journal_state.last_transition_id,
        "source_gate_id": journal_state.source_gate_id,
        "adoption_id": journal_state.adoption_id,
        "entries": ordered,
        "entry_count": len(ordered),
        "ranking_fingerprint": shadow_ranking_entries_fingerprint(ordered),
        "reason_codes": sorted(
            [
                "P8V_SHADOW_DUALWRITE_RECORDED",
                "P8V_LEGACY_RANKING_AUTHORITATIVE",
            ]
        ),
        **_FALSE_FLAGS,
    }
    fingerprint = shadow_ranking_output_fingerprint(payload)
    return ShadowRankingOutputRecord(
        record_id="CSRO-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def build_shadow_daily_comparison_report(
    *,
    legacy_record: ShadowRankingOutputRecord,
    adopted_record: ShadowRankingOutputRecord,
    journal_state: RankingActivationJournalState,
    now: datetime,
    policy: ShadowComparisonPolicy | None = None,
    previous_adopted_record: ShadowRankingOutputRecord | None = None,
    candidate_selection_replacement_requested: bool = False,
    adopted_ranking_authoritative_requested: bool = False,
    rollback_execution_requested: bool = False,
) -> ShadowDailyComparisonReport:
    _guard_common(
        now=now,
        journal_state=journal_state,
        candidate_selection_replacement_requested=candidate_selection_replacement_requested,
        adopted_ranking_authoritative_requested=adopted_ranking_authoritative_requested,
        rollback_execution_requested=rollback_execution_requested,
    )
    policy = policy if policy is not None else ShadowComparisonPolicy()
    if (
        legacy_record.side is not RankingOutputSide.LEGACY
        or adopted_record.side is not RankingOutputSide.ADOPTED_SHADOW
    ):
        raise CandidateShadowDualwriteBuildError("P8V_SIDE_MISMATCH")
    if legacy_record.as_of_date != adopted_record.as_of_date:
        raise CandidateShadowDualwriteBuildError("P8V_DATE_MISMATCH")
    if (
        legacy_record.activation_transition_id != adopted_record.activation_transition_id
        or legacy_record.activation_transition_id != journal_state.last_transition_id
    ):
        raise CandidateShadowDualwriteBuildError("P8V_ACTIVATION_BINDING_MISMATCH")
    if previous_adopted_record is not None and (
        previous_adopted_record.side is not RankingOutputSide.ADOPTED_SHADOW
        or previous_adopted_record.as_of_date >= adopted_record.as_of_date
        or previous_adopted_record.activation_transition_id
        != adopted_record.activation_transition_id
    ):
        raise CandidateShadowDualwriteBuildError("P8V_PREVIOUS_RECORD_INVALID")

    legacy_symbols = [entry.symbol for entry in legacy_record.entries]
    adopted_symbols = [entry.symbol for entry in adopted_record.entries]
    effective_n = min(policy.top_n, len(legacy_symbols), len(adopted_symbols))
    legacy_top = set(legacy_symbols[:effective_n])
    adopted_top = set(adopted_symbols[:effective_n])
    overlap = _ratio(len(legacy_top & adopted_top), effective_n)
    drift = Decimal("1") - overlap

    legacy_ranks = {entry.symbol: entry.rank for entry in legacy_record.entries}
    adopted_ranks = {entry.symbol: entry.rank for entry in adopted_record.entries}
    common = sorted(set(legacy_ranks) & set(adopted_ranks))
    deltas = [abs(legacy_ranks[symbol] - adopted_ranks[symbol]) for symbol in common]
    mean_delta = (
        (Decimal(sum(deltas)) / Decimal(len(deltas))).quantize(_DELTA_STEP)
        if deltas
        else Decimal("0")
    )
    max_delta = Decimal(max(deltas)) if deltas else Decimal("0")

    churn: Decimal | None = None
    missing_inputs: list[str] = []
    reason_codes = [
        "P8V_SHADOW_DUALWRITE_COMPARED",
        "P8V_LEGACY_RANKING_AUTHORITATIVE",
    ]
    if previous_adopted_record is not None:
        previous_top = {
            entry.symbol
            for entry in previous_adopted_record.entries[
                : min(policy.top_n, len(previous_adopted_record.entries))
            ]
        }
        current_top = set(
            adopted_symbols[: min(policy.top_n, len(adopted_symbols))]
        )
        denominator = min(len(previous_top), len(current_top))
        churn = Decimal("1") - _ratio(len(previous_top & current_top), denominator)
    else:
        missing_inputs.append("previous_adopted_record")
        reason_codes.append("P8V_NO_PREVIOUS_ADOPTED_RECORD")

    legacy_sectors = _sector_counts(legacy_record.entries, effective_n)
    adopted_sectors = _sector_counts(adopted_record.entries, effective_n)
    sector_shift = (
        sum(
            abs(legacy_sectors.get(sector, 0) - adopted_sectors.get(sector, 0))
            for sector in set(legacy_sectors) | set(adopted_sectors)
        )
        // 2
    )

    breach_codes: list[str] = []
    if overlap < policy.min_top_n_overlap_ratio:
        breach_codes.append("P8V_TOP_N_OVERLAP_BREACH_CANDIDATE")
    if max_delta > policy.max_rank_delta:
        breach_codes.append("P8V_RANK_DELTA_BREACH_CANDIDATE")
    if churn is not None and churn > policy.max_churn_ratio:
        breach_codes.append("P8V_CHURN_BREACH_CANDIDATE")
    if sector_shift > policy.max_sector_shift_count:
        breach_codes.append("P8V_SECTOR_SHIFT_BREACH_CANDIDATE")
    status = (
        ShadowDailyComparisonStatus.SHADOW_BREACH_CANDIDATE
        if breach_codes
        else ShadowDailyComparisonStatus.SHADOW_COMPARED
    )
    if breach_codes:
        reason_codes.append("P8V_OPERATOR_REVIEW_RECOMMENDED")

    payload = {
        "status": status.value,
        "as_of_date": adopted_record.as_of_date,
        "activation_transition_id": adopted_record.activation_transition_id,
        "source_gate_id": journal_state.source_gate_id,
        "adoption_id": journal_state.adoption_id,
        "legacy_record_id": legacy_record.record_id,
        "adopted_record_id": adopted_record.record_id,
        "previous_adopted_record_id": (
            previous_adopted_record.record_id
            if previous_adopted_record is not None
            else None
        ),
        "legacy_ranking_fingerprint": legacy_record.ranking_fingerprint,
        "adopted_ranking_fingerprint": adopted_record.ranking_fingerprint,
        "policy": policy,
        "top_n_overlap_ratio": overlap,
        "top_n_drift_ratio": drift,
        "mean_rank_delta": mean_delta,
        "max_rank_delta": max_delta,
        "churn_ratio": churn,
        "sector_shift_count": sector_shift,
        "common_symbol_count": len(common),
        "legacy_only_count": len(set(legacy_ranks) - set(adopted_ranks)),
        "adopted_only_count": len(set(adopted_ranks) - set(legacy_ranks)),
        "breach_reason_codes": sorted(breach_codes),
        "reason_codes": sorted(set(reason_codes + breach_codes)),
        "missing_inputs": missing_inputs,
        **_FALSE_FLAGS,
    }
    fingerprint = shadow_daily_comparison_fingerprint(payload)
    return ShadowDailyComparisonReport(
        report_id="CSDR-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def _guard_common(
    *,
    now: datetime,
    journal_state: RankingActivationJournalState,
    candidate_selection_replacement_requested: bool,
    adopted_ranking_authoritative_requested: bool,
    rollback_execution_requested: bool,
) -> None:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateShadowDualwriteBuildError("P8V_TIME_NOT_AWARE")
    if candidate_selection_replacement_requested or adopted_ranking_authoritative_requested:
        raise CandidateShadowDualwriteBuildError("P8V_SELECTION_REPLACEMENT_FORBIDDEN")
    if rollback_execution_requested:
        raise CandidateShadowDualwriteBuildError("P8V_ROLLBACK_EXECUTION_FORBIDDEN")
    if (
        journal_state.current_state is not RankingRolloutActivationState.SHADOW_ACTIVE
        or journal_state.output_mode is not RankingRolloutOutputMode.DUAL_WRITE_SHADOW
        or journal_state.last_transition_id is None
    ):
        raise CandidateShadowDualwriteBuildError("P8V_SHADOW_NOT_ACTIVE")


def _ratio(numerator: int, denominator: int) -> Decimal:
    if denominator <= 0:
        return Decimal("0")
    return (Decimal(numerator) / Decimal(denominator)).quantize(_RATIO_STEP)


def _sector_counts(entries, top_n: int) -> dict[str, int]:
    counts: dict[str, int] = {}
    for entry in entries[:top_n]:
        counts[entry.sector] = counts.get(entry.sector, 0) + 1
    return counts


_FALSE_FLAGS = {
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
    "ranking_application_allowed": False,
    "ranking_replacement_allowed": False,
    "candidate_selection_replacement_allowed": False,
    "adopted_ranking_authoritative": False,
    "target_weight_replacement_allowed": False,
    "order_intent_allowed": False,
    "paper_order_allowed": False,
    "oms_draft_allowed": False,
    "rollback_execution_allowed": False,
}
