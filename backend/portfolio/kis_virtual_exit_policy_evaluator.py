"""P8G fail-closed exit policy evaluator over held positions."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from backend.portfolio.kis_virtual_exit_policy_builder import (
    build_versioned_exit_policy,
)
from backend.portfolio.kis_virtual_exit_policy_models import (
    EXIT_POSITION_REQUIRED_FIELDS,
    ExitEvaluationContext,
    ExitEvaluationStatus,
    ExitPolicyBuildResult,
    ExitPolicyBuildStatus,
    ExitPositionSnapshot,
    ExitSellIntentCandidate,
    ExitTrigger,
    KisVirtualExitEvaluationEvidence,
    NoSubmitExitStatus,
    PositionExitEvaluation,
    PositionExitStatus,
    VersionedExitPolicyContract,
    exit_evaluation_context_fingerprint,
    exit_position_snapshot_fingerprint,
    kis_virtual_exit_evaluation_fingerprint,
)
from backend.portfolio.kis_virtual_pretrade_risk_contracts import (
    assert_active_risk_policy_source_safe,
)
from backend.portfolio.kis_virtual_pretrade_risk_models import ActiveRiskPolicySource


class VirtualExitPolicyEvaluationError(RuntimeError):
    """Raised when source lineage or evaluation inputs are untrustworthy."""


def evaluate_exit_policy(
    source: ActiveRiskPolicySource,
    exit_policy: ExitPolicyBuildResult | VersionedExitPolicyContract | dict,
    positions: list[ExitPositionSnapshot | dict],
    context: ExitEvaluationContext | dict,
    *,
    now: datetime,
) -> KisVirtualExitEvaluationEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise VirtualExitPolicyEvaluationError("P8G_TIME_NOT_AWARE")
    try:
        assert_active_risk_policy_source_safe(source)
        evaluation_context = ExitEvaluationContext.model_validate(context)
        snapshots = [ExitPositionSnapshot.model_validate(item) for item in positions]
        policy_result = (
            exit_policy
            if isinstance(exit_policy, ExitPolicyBuildResult)
            else build_versioned_exit_policy(source, exit_policy, now=now)
        )
    except Exception as exc:
        raise VirtualExitPolicyEvaluationError("P8G_INPUT_UNSAFE") from exc
    _assert_policy_lineage(source, policy_result)

    evaluation_now = evaluation_context.now or now
    _assert_parent_policy_effective(source, evaluation_now)
    context_fingerprint = exit_evaluation_context_fingerprint(evaluation_context)
    position_fingerprints = [
        exit_position_snapshot_fingerprint(item) for item in snapshots
    ]
    evaluations: list[PositionExitEvaluation] = []
    candidates: list[ExitSellIntentCandidate] = []
    reasons = ["P8G_EXIT_EVALUATION_ONLY_NO_SUBMIT"]

    if policy_result.status is ExitPolicyBuildStatus.NOT_READY:
        status = ExitEvaluationStatus.NOT_READY
        reasons.extend(policy_result.reason_codes)
    elif policy_result.status is ExitPolicyBuildStatus.FAIL:
        status = ExitEvaluationStatus.FAIL
        reasons.extend(policy_result.reason_codes)
    else:
        global_errors: list[str] = []
        if evaluation_context.now is None:
            global_errors.append("NOW")
        if evaluation_context.kill_switch_active is None:
            global_errors.append("KILL_SWITCH_ACTIVE")
        if not snapshots:
            global_errors.append("POSITIONS")
        if (
            evaluation_context.expected_policy_fingerprint is not None
            and evaluation_context.expected_policy_fingerprint
            != policy_result.policy_fingerprint
        ):
            global_errors.append("EXPECTED_POLICY_FINGERPRINT")
        if (
            evaluation_context.expected_parent_policy_fingerprint is not None
            and evaluation_context.expected_parent_policy_fingerprint
            != source.output_fingerprint
        ):
            global_errors.append("EXPECTED_PARENT_POLICY_FINGERPRINT")

        policy = policy_result.policy
        if policy.effective_from is not None and evaluation_now < policy.effective_from:
            reasons.append("P8G_EXIT_POLICY_NOT_YET_EFFECTIVE")
            status = ExitEvaluationStatus.NOT_READY
        elif policy.effective_until is not None and evaluation_now >= policy.effective_until:
            reasons.append("P8G_EXIT_POLICY_EXPIRED")
            status = ExitEvaluationStatus.NOT_READY
        elif global_errors:
            reasons.extend(f"P8G_{item}_MISSING_OR_MISMATCH" for item in global_errors)
            status = ExitEvaluationStatus.FAIL
        else:
            evaluations = [
                _evaluate_position(item, policy_result, evaluation_context)
                for item in snapshots
            ]
            for item in evaluations:
                reasons.extend(item.reason_codes)
            if any(item.status is PositionExitStatus.FAIL for item in evaluations):
                status = ExitEvaluationStatus.FAIL
                reasons.append("P8G_POSITION_OR_CONTEXT_INVALID")
            else:
                for snapshot, result in zip(snapshots, evaluations, strict=True):
                    if result.status is PositionExitStatus.EXIT_TRIGGERED:
                        candidates.append(
                            ExitSellIntentCandidate(
                                symbol=snapshot.symbol,
                                quantity_hint=snapshot.quantity,
                                primary_trigger=result.primary_trigger,
                                position_fingerprint=result.position_fingerprint,
                            )
                        )
                status = (
                    ExitEvaluationStatus.EXIT_TRIGGERED
                    if candidates
                    else ExitEvaluationStatus.HOLD
                )
                reasons.append(
                    "P8G_EXIT_TRIGGERED"
                    if candidates
                    else "P8G_NO_EXIT_TRIGGER_HOLD"
                )

    payload = {
        "status": status.value,
        "parent_policy_id": source.policy_id,
        "parent_policy_version": source.policy_version,
        "parent_policy_output_fingerprint": source.output_fingerprint,
        "parent_source_fingerprint": source.source_fingerprint,
        "exit_policy": policy_result,
        "position_snapshots": snapshots,
        "position_fingerprints": position_fingerprints,
        "context_fingerprint": context_fingerprint,
        "evaluations": evaluations,
        "sell_intent_candidates": candidates,
        "reason_codes": sorted(set(reasons)),
        "no_submit_status": NoSubmitExitStatus(),
        "next_step_recommendation": "P8H_DETERMINISTIC_EXIT_BACKTEST_ONLY",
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
    fingerprint = kis_virtual_exit_evaluation_fingerprint(payload)
    return KisVirtualExitEvaluationEvidence(
        exit_evaluation_id="XEV-" + fingerprint[:24],
        generated_at=now,
        output_fingerprint=fingerprint,
        **payload,
    )


def _evaluate_position(
    position: ExitPositionSnapshot,
    policy_result: ExitPolicyBuildResult,
    context: ExitEvaluationContext,
) -> PositionExitEvaluation:
    missing = {
        field.upper()
        for field in EXIT_POSITION_REQUIRED_FIELDS
        if getattr(position, field) is None
    }
    invalid: set[str] = set()
    for field in (
        "quantity",
        "avg_price_krw",
        "current_price_krw",
        "peak_price_since_entry_krw",
    ):
        value = getattr(position, field)
        if value is not None and value <= 0:
            invalid.add(field.upper())
    if position.holding_days is not None and position.holding_days < 0:
        invalid.add("HOLDING_DAYS")
    for field in ("entry_composite_score", "current_composite_score"):
        value = getattr(position, field)
        if value is not None and not (Decimal("0") <= value <= Decimal("1")):
            invalid.add(field.upper())
    if (
        position.current_price_krw is not None
        and position.peak_price_since_entry_krw is not None
        and position.peak_price_since_entry_krw < position.current_price_krw
    ):
        invalid.add("PEAK_PRICE_SINCE_ENTRY_KRW")
    if position.entry_date is not None and context.now is not None and (
        position.entry_date > context.now.date()
    ):
        invalid.add("ENTRY_DATE")
    if position.quote_timestamp is not None and context.now is not None:
        age = (context.now - position.quote_timestamp).total_seconds()
        if age < 0:
            invalid.add("QUOTE_TIMESTAMP")
        elif age > policy_result.policy.stale_quote_max_seconds:
            invalid.add("STALE_QUOTE")

    fingerprint = exit_position_snapshot_fingerprint(position)
    if missing or invalid:
        reasons = [f"P8G_{item}_MISSING" for item in sorted(missing)]
        reasons.extend(f"P8G_{item}_INVALID" for item in sorted(invalid))
        return PositionExitEvaluation(
            symbol=position.symbol,
            status=PositionExitStatus.FAIL,
            position_fingerprint=fingerprint,
            missing_fields=sorted(missing),
            invalid_fields=sorted(invalid),
            reason_codes=reasons,
        )

    policy = policy_result.policy
    loss_return = position.current_price_krw / position.avg_price_krw - Decimal("1")
    peak_drawdown = (
        position.current_price_krw / position.peak_price_since_entry_krw
        - Decimal("1")
    )
    score_exit_level = position.entry_composite_score * (
        Decimal("1") - policy.score_decay_exit_threshold
    )
    triggers: list[ExitTrigger] = []
    if context.kill_switch_active and policy.kill_switch_exit_required:
        triggers.append(ExitTrigger.EXIT_KILL_SWITCH)
    if position.market_regime == "CRISIS" and policy.regime_exit_on_crisis:
        triggers.append(ExitTrigger.EXIT_REGIME_CRISIS)
    if loss_return <= policy.stop_loss_pct:
        triggers.append(ExitTrigger.EXIT_STOP_LOSS)
    if peak_drawdown <= policy.trailing_stop_pct:
        triggers.append(ExitTrigger.EXIT_TRAILING_STOP)
    if loss_return >= policy.take_profit_pct:
        triggers.append(ExitTrigger.EXIT_TAKE_PROFIT)
    if position.holding_days > policy.max_holding_days:
        triggers.append(ExitTrigger.EXIT_MAX_HOLDING)
    if position.current_composite_score < score_exit_level:
        triggers.append(ExitTrigger.EXIT_SCORE_DECAY)
    primary = triggers[0] if triggers else None
    return PositionExitEvaluation(
        symbol=position.symbol,
        status=(
            PositionExitStatus.EXIT_TRIGGERED if triggers else PositionExitStatus.HOLD
        ),
        position_fingerprint=fingerprint,
        loss_return_pct=loss_return,
        peak_drawdown_pct=peak_drawdown,
        score_exit_level=score_exit_level,
        triggers=triggers,
        primary_trigger=primary,
        reason_codes=(
            [item.value for item in triggers]
            if triggers
            else ["P8G_POSITION_HOLD"]
        ),
    )


def _assert_policy_lineage(
    source: ActiveRiskPolicySource,
    policy: ExitPolicyBuildResult,
) -> None:
    if (
        policy.parent_policy_id != source.policy_id
        or policy.parent_policy_version != source.policy_version
        or policy.parent_policy_output_fingerprint != source.output_fingerprint
        or policy.parent_source_fingerprint != source.source_fingerprint
    ):
        raise VirtualExitPolicyEvaluationError("P8G_PARENT_POLICY_LINEAGE_MISMATCH")


def _assert_parent_policy_effective(
    source: ActiveRiskPolicySource,
    now: datetime,
) -> None:
    if now < source.effective_from:
        raise VirtualExitPolicyEvaluationError("P8G_PARENT_POLICY_NOT_YET_EFFECTIVE")
    if source.effective_until is not None and now >= source.effective_until:
        raise VirtualExitPolicyEvaluationError("P8G_PARENT_POLICY_EXPIRED")


evaluate_exit_positions = evaluate_exit_policy
