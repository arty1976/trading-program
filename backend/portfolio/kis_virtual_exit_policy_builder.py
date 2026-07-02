"""P8G deterministic versioned exit-policy builder."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from backend.portfolio.kis_virtual_pretrade_risk_contracts import (
    assert_active_risk_policy_source_safe,
)
from backend.portfolio.kis_virtual_pretrade_risk_models import ActiveRiskPolicySource
from backend.portfolio.kis_virtual_exit_policy_models import (
    EXIT_POLICY_REQUIRED_FIELDS,
    ExitPolicyBuildResult,
    ExitPolicyBuildStatus,
    VersionedExitPolicyContract,
    exit_policy_build_fingerprint,
    versioned_exit_policy_fingerprint,
)


class VirtualExitPolicyBuildError(RuntimeError):
    """Raised when P8G cannot build trustworthy exit-policy evidence."""


def build_versioned_exit_policy(
    source: ActiveRiskPolicySource,
    policy: VersionedExitPolicyContract | dict,
    *,
    now: datetime,
) -> ExitPolicyBuildResult:
    if now.tzinfo is None or now.utcoffset() is None:
        raise VirtualExitPolicyBuildError("P8G_TIME_NOT_AWARE")
    try:
        assert_active_risk_policy_source_safe(source)
        effective_policy = VersionedExitPolicyContract.model_validate(policy)
    except Exception as exc:
        raise VirtualExitPolicyBuildError("P8G_INPUT_UNSAFE") from exc
    if now < source.effective_from:
        raise VirtualExitPolicyBuildError("P8G_PARENT_POLICY_NOT_YET_EFFECTIVE")
    if source.effective_until is not None and now >= source.effective_until:
        raise VirtualExitPolicyBuildError("P8G_PARENT_POLICY_EXPIRED")

    missing, invalid = evaluate_exit_policy_fields(effective_policy)
    if invalid:
        status = ExitPolicyBuildStatus.FAIL
    elif missing:
        status = ExitPolicyBuildStatus.NOT_READY
    else:
        status = ExitPolicyBuildStatus.READY
    reasons = ["P8G_EXIT_POLICY_ONLY_NO_SUBMIT"]
    reasons.extend(f"P8G_{item}_MISSING" for item in missing)
    reasons.extend(f"P8G_{item}_INVALID" for item in invalid)
    if status is ExitPolicyBuildStatus.READY:
        reasons.append("P8G_EXIT_POLICY_COMPLETE")

    payload = {
        "status": status.value,
        "parent_policy_id": source.policy_id,
        "parent_policy_version": source.policy_version,
        "parent_policy_output_fingerprint": source.output_fingerprint,
        "parent_source_fingerprint": source.source_fingerprint,
        "policy": effective_policy,
        "policy_fingerprint": versioned_exit_policy_fingerprint(effective_policy),
        "missing_fields": missing,
        "invalid_fields": invalid,
        "reason_codes": sorted(set(reasons)),
    }
    fingerprint = exit_policy_build_fingerprint(payload)
    return ExitPolicyBuildResult(
        exit_policy_id="XPL-" + fingerprint[:24],
        built_at=now,
        output_fingerprint=fingerprint,
        **payload,
    )


def evaluate_exit_policy_fields(
    policy: VersionedExitPolicyContract,
) -> tuple[list[str], list[str]]:
    missing: set[str] = set()
    invalid: set[str] = set()
    for field in EXIT_POLICY_REQUIRED_FIELDS:
        if getattr(policy, field) is None:
            missing.add(field)
    if policy.regime_exit_on_crisis is not True:
        missing.add("regime_exit_on_crisis")
    if policy.kill_switch_exit_required is not True:
        missing.add("kill_switch_exit_required")

    if policy.stop_loss_pct is not None and not (
        Decimal("-1") <= policy.stop_loss_pct < 0
    ):
        invalid.add("stop_loss_pct")
    if policy.trailing_stop_pct is not None and not (
        Decimal("-1") <= policy.trailing_stop_pct < 0
    ):
        invalid.add("trailing_stop_pct")
    if policy.take_profit_pct is not None and policy.take_profit_pct <= 0:
        invalid.add("take_profit_pct")
    if policy.max_holding_days is not None and policy.max_holding_days <= 0:
        invalid.add("max_holding_days")
    if policy.score_decay_exit_threshold is not None and not (
        Decimal("0") <= policy.score_decay_exit_threshold <= Decimal("1")
    ):
        invalid.add("score_decay_exit_threshold")
    if policy.stale_quote_max_seconds is not None and policy.stale_quote_max_seconds <= 0:
        invalid.add("stale_quote_max_seconds")

    if policy.effective_from is not None and (
        policy.effective_from.tzinfo is None or policy.effective_from.utcoffset() is None
    ):
        invalid.add("effective_from")
    if policy.effective_until is not None:
        if (
            policy.effective_until.tzinfo is None
            or policy.effective_until.utcoffset() is None
        ):
            invalid.add("effective_until")
        elif (
            policy.effective_from is not None
            and policy.effective_from.tzinfo is not None
            and policy.effective_until <= policy.effective_from
        ):
            invalid.add("effective_until")
    return (
        sorted(item.upper() for item in missing),
        sorted(item.upper() for item in invalid),
    )


build_kis_virtual_exit_policy = build_versioned_exit_policy
