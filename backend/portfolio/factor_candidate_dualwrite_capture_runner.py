"""P8W capture runner: P5C legacy + adopted shadow ranking into the P8V store.

For one cross-section date the runner:

1. verifies the P8U activation journal state is ``SHADOW_ACTIVE`` with output
   mode ``DUAL_WRITE_SHADOW`` and that the active adoption / policy fingerprint
   bind to the journal lineage,
2. captures the legacy candidate ranking — either actual P5C engine composite
   scores supplied by the caller (``legacy_scores``) or the P5C-compatible
   composite proxy from the P8M adoption hook,
3. computes the adopted-policy shadow ranking in parallel over the same rows
   via the P8M hook (winsorize → normalise → sector-neutralise → remap),
4. writes both rankings to the P8V dual-write store and, unless skipped, builds
   and stores the P8V daily comparison report,
5. returns tamper-evident capture evidence.

The actual P5C candidate selection result is never touched: the legacy ranking
stays authoritative, and any request to replace the selection, make the adopted
ranking authoritative, execute a rollback, or reach a target/order/OMS/KIS path
is rejected fail-closed before any evidence is produced.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from backend.backtest.factor_scoring import (
    FactorScoringPolicy,
    factor_scoring_policy_fingerprint,
)
from backend.portfolio.factor_candidate_dualwrite_capture_models import (
    CandidateDualwriteCaptureEvidence,
    LegacyCaptureSource,
    candidate_dualwrite_capture_fingerprint,
    dualwrite_capture_input_fingerprint,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    RankingActivationJournalState,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_builder import (
    build_shadow_daily_comparison_report,
    build_shadow_ranking_output_record,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_manifest import (
    find_previous_adopted_output,
    write_shadow_daily_comparison,
    write_shadow_ranking_output,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    RankingOutputEntry,
    RankingOutputSide,
    ShadowComparisonPolicy,
    ShadowDailyComparisonReport,
    ShadowDailyComparisonStatus,
)
from backend.portfolio.factor_engine_adoption_hook import (
    adopted_composite_scores,
    legacy_composite_scores,
)
from backend.portfolio.factor_engine_validation_models import FactorInputRow


class CandidateDualwriteCaptureError(RuntimeError):
    """Raised when the P8W capture must fail closed."""


def capture_p5c_dualwrite(
    *,
    as_of_date: date,
    rows: list[FactorInputRow],
    policy: FactorScoringPolicy,
    journal_state: RankingActivationJournalState,
    store_path,
    now: datetime,
    legacy_scores: dict[str, Decimal] | None = None,
    expected_policy_fingerprint: str | None = None,
    report_path=None,
    comparison_policy: ShadowComparisonPolicy | None = None,
    run_compare: bool = True,
    candidate_selection_replacement_requested: bool = False,
    adopted_ranking_authoritative_requested: bool = False,
    rollback_execution_requested: bool = False,
    target_order_path_requested: bool = False,
) -> tuple[CandidateDualwriteCaptureEvidence, ShadowDailyComparisonReport | None]:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateDualwriteCaptureError("P8W_TIME_NOT_AWARE")
    if candidate_selection_replacement_requested or adopted_ranking_authoritative_requested:
        raise CandidateDualwriteCaptureError("P8W_SELECTION_REPLACEMENT_FORBIDDEN")
    if rollback_execution_requested:
        raise CandidateDualwriteCaptureError("P8W_ROLLBACK_EXECUTION_FORBIDDEN")
    if target_order_path_requested:
        raise CandidateDualwriteCaptureError("P8W_TARGET_ORDER_PATH_FORBIDDEN")
    if (
        journal_state.current_state is not RankingRolloutActivationState.SHADOW_ACTIVE
        or journal_state.output_mode is not RankingRolloutOutputMode.DUAL_WRITE_SHADOW
        or journal_state.last_transition_id is None
    ):
        raise CandidateDualwriteCaptureError("P8W_SHADOW_NOT_ACTIVE")
    if journal_state.adoption_id is None:
        raise CandidateDualwriteCaptureError("P8W_ADOPTION_BINDING_MISMATCH")
    if len(rows) < 2:
        raise CandidateDualwriteCaptureError("P8W_CROSS_SECTION_TOO_SMALL")
    if any(row.as_of_date != as_of_date for row in rows):
        raise CandidateDualwriteCaptureError("P8W_ROW_DATE_MISMATCH")
    policy_fingerprint = factor_scoring_policy_fingerprint(policy)
    if (
        expected_policy_fingerprint is not None
        and expected_policy_fingerprint != policy_fingerprint
    ):
        raise CandidateDualwriteCaptureError("P8W_POLICY_FINGERPRINT_MISMATCH")

    symbols = {row.symbol for row in rows}
    if legacy_scores is not None:
        if set(legacy_scores) != symbols:
            raise CandidateDualwriteCaptureError("P8W_LEGACY_CAPTURE_INCOMPLETE")
        legacy_source = LegacyCaptureSource.P5C_ENGINE_OUTPUT
        legacy_by_symbol = dict(legacy_scores)
    else:
        legacy_source = LegacyCaptureSource.P5C_COMPOSITE_PROXY
        legacy_by_symbol = legacy_composite_scores(rows)
    adopted_by_symbol = adopted_composite_scores(policy, rows)

    sectors = {row.symbol: row.sector or "UNCLASSIFIED" for row in rows}
    legacy_entries = _ranking_entries(legacy_by_symbol, sectors)
    adopted_entries = _ranking_entries(adopted_by_symbol, sectors)

    legacy_record = build_shadow_ranking_output_record(
        side=RankingOutputSide.LEGACY,
        as_of_date=as_of_date,
        entries=legacy_entries,
        journal_state=journal_state,
        now=now,
    )
    adopted_record = build_shadow_ranking_output_record(
        side=RankingOutputSide.ADOPTED_SHADOW,
        as_of_date=as_of_date,
        entries=adopted_entries,
        journal_state=journal_state,
        now=now,
    )
    write_shadow_ranking_output(store_path, legacy_record)
    write_shadow_ranking_output(store_path, adopted_record)

    report: ShadowDailyComparisonReport | None = None
    missing_inputs: list[str] = []
    reason_codes = [
        "P8W_DUALWRITE_CAPTURED",
        "P8W_LEGACY_SELECTION_UNCHANGED",
        (
            "P8W_LEGACY_ENGINE_OUTPUT_CAPTURED"
            if legacy_source is LegacyCaptureSource.P5C_ENGINE_OUTPUT
            else "P8W_LEGACY_PROXY_USED"
        ),
    ]
    if run_compare:
        report = build_shadow_daily_comparison_report(
            legacy_record=legacy_record,
            adopted_record=adopted_record,
            journal_state=journal_state,
            now=now,
            policy=comparison_policy,
            previous_adopted_record=find_previous_adopted_output(
                store_path, before_date=as_of_date
            ),
        )
        if report_path is not None:
            write_shadow_daily_comparison(report_path, report)
        if report.status is ShadowDailyComparisonStatus.SHADOW_BREACH_CANDIDATE:
            reason_codes.append("P8W_SHADOW_BREACH_CANDIDATE_DETECTED")
    else:
        missing_inputs.append("comparison_report")
        reason_codes.append("P8W_COMPARISON_SKIPPED")

    payload = {
        "as_of_date": as_of_date,
        "activation_transition_id": journal_state.last_transition_id,
        "source_gate_id": journal_state.source_gate_id,
        "adoption_id": journal_state.adoption_id,
        "policy_fingerprint": policy_fingerprint,
        "legacy_capture_source": legacy_source.value,
        "row_count": len(rows),
        "input_fingerprint": dualwrite_capture_input_fingerprint(rows),
        "legacy_record_id": legacy_record.record_id,
        "adopted_record_id": adopted_record.record_id,
        "legacy_ranking_fingerprint": legacy_record.ranking_fingerprint,
        "adopted_ranking_fingerprint": adopted_record.ranking_fingerprint,
        "comparison_report_id": report.report_id if report is not None else None,
        "comparison_status": report.status.value if report is not None else None,
        "legacy_selection_unchanged": True,
        "reason_codes": sorted(set(reason_codes)),
        "missing_inputs": sorted(missing_inputs),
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
        "kis_path_allowed": False,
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
    fingerprint = candidate_dualwrite_capture_fingerprint(payload)
    evidence = CandidateDualwriteCaptureEvidence(
        capture_id="CDWC-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )
    return evidence, report


def _ranking_entries(
    scores: dict[str, Decimal], sectors: dict[str, str]
) -> list[RankingOutputEntry]:
    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return [
        RankingOutputEntry(
            symbol=symbol,
            rank=index + 1,
            score=score,
            sector=sectors.get(symbol, "UNCLASSIFIED"),
        )
        for index, (symbol, score) in enumerate(ordered)
    ]
