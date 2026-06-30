"""P6K runner: orchestrate operational gates around one P6J read-only contact.

The injected ``build_source`` callable is invoked ONLY after env preflight,
operator approval, confirmation, and the one-time guard all pass — so a blocked
attempt never constructs or contacts a KIS source.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Awaitable, Callable

from backend.portfolio.kis_virtual_actual_smoke_models import ActualSmokeStatus
from backend.portfolio.kis_virtual_actual_smoke_runner import (
    run_actual_kis_virtual_readonly_smoke,
)
from backend.portfolio.kis_virtual_execution_guard import (
    EnvPreflight,
    check_repeat_guard,
    evaluate_env_preflight,
)
from backend.portfolio.kis_virtual_execution_models import (
    ExecutionReason,
    ExecutionStatus,
    KisVirtualExecutionResult,
    kis_virtual_execution_fingerprint,
)


class KisVirtualExecutionRunnerError(RuntimeError):
    """Raised only for unrecoverable misconfiguration before any KIS contact."""


RecordCallback = Callable[[Any], Awaitable[str | None]]


async def run_one_time_readonly_execution(
    *,
    settings: Any,
    build_source: Callable[[], Any],
    approved: bool,
    confirmed: bool,
    allow_repeat: bool,
    reason: str,
    existing_pass_exists: bool,
    smoke_result_id: str,
    readiness_pack_id: str,
    readiness_decision_id: str | None,
    operator_name: str,
    now: datetime,
    record_pass: RecordCallback | None = None,
) -> KisVirtualExecutionResult:
    if now.tzinfo is None or now.utcoffset() is None:
        raise KisVirtualExecutionRunnerError("EXECUTION_TIME_NOT_TIMEZONE_AWARE")
    if not operator_name or not operator_name.strip():
        raise KisVirtualExecutionRunnerError("EXECUTION_OPERATOR_REQUIRED")

    env = evaluate_env_preflight(settings)
    base = {
        "smoke_result_id": smoke_result_id,
        "operator_name": operator_name.strip(),
        "reason": (reason or "").strip(),
        "confirmed": confirmed,
        "allow_repeat": allow_repeat,
        "credentials_present": env.credentials_present,
        "credential_count": env.credential_count,
        "now": now,
    }

    if not env.ok:
        return _blocked(ExecutionReason.ENV_INVALID, extra=env.reason_codes, **base)
    if not confirmed:
        return _blocked(ExecutionReason.NOT_CONFIRMED, **base)
    if not approved:
        return _blocked(ExecutionReason.APPROVAL_NOT_GRANTED, **base)
    repeat_block = check_repeat_guard(
        existing_pass_exists=existing_pass_exists,
        allow_repeat=allow_repeat,
        reason=reason,
    )
    if repeat_block is not None:
        return _blocked(repeat_block, **base)

    source = build_source()
    if source is None:
        raise KisVirtualExecutionRunnerError("EXECUTION_SOURCE_MISSING")

    p6j = await run_actual_kis_virtual_readonly_smoke(
        query_source=source,
        approved=True,
        confirmed=True,
        approved_smoke_result_id=smoke_result_id,
        readiness_pack_id=readiness_pack_id,
        readiness_decision_id=readiness_decision_id,
        operator_name=operator_name,
        now=now,
    )

    if p6j.status is ActualSmokeStatus.PASS:
        p6i_record_id = await record_pass(p6j) if record_pass is not None else None
        return _execution(
            status=ExecutionStatus.PASS,
            outcome=ExecutionReason.EXECUTION_PASS,
            contacted_kis=True,
            p6j_attempt_id=p6j.attempt_id,
            p6i_record_id=p6i_record_id,
            position_count=p6j.position_count,
            open_order_count=p6j.open_order_count,
            network_calls=p6j.network_calls,
            **base,
        )

    return _execution(
        status=ExecutionStatus.FAILED,
        outcome=ExecutionReason(p6j.failure_reason.value),
        contacted_kis=True,
        p6j_attempt_id=p6j.attempt_id,
        p6i_record_id=None,
        position_count=0,
        open_order_count=0,
        network_calls=p6j.network_calls,
        **base,
    )


def _blocked(
    outcome: ExecutionReason,
    *,
    extra: list[str] | None = None,
    smoke_result_id: str,
    operator_name: str,
    reason: str,
    confirmed: bool,
    allow_repeat: bool,
    credentials_present: bool,
    credential_count: int,
    now: datetime,
) -> KisVirtualExecutionResult:
    return _execution(
        status=ExecutionStatus.BLOCKED,
        outcome=outcome,
        contacted_kis=False,
        p6j_attempt_id=None,
        p6i_record_id=None,
        position_count=0,
        open_order_count=0,
        network_calls=0,
        extra=extra,
        smoke_result_id=smoke_result_id,
        operator_name=operator_name,
        reason=reason,
        confirmed=confirmed,
        allow_repeat=allow_repeat,
        credentials_present=credentials_present,
        credential_count=credential_count,
        now=now,
    )


def _execution(
    *,
    status: ExecutionStatus,
    outcome: ExecutionReason,
    contacted_kis: bool,
    p6j_attempt_id: str | None,
    p6i_record_id: str | None,
    position_count: int,
    open_order_count: int,
    network_calls: int,
    smoke_result_id: str,
    operator_name: str,
    reason: str,
    confirmed: bool,
    allow_repeat: bool,
    credentials_present: bool,
    credential_count: int,
    now: datetime,
    extra: list[str] | None = None,
) -> KisVirtualExecutionResult:
    reason_codes = sorted({outcome.value, *(extra or [])})
    payload = {
        "environment": "virtual",
        "smoke_result_id": smoke_result_id,
        "operator_name": operator_name,
        "reason": reason,
        "confirmed": confirmed,
        "allow_repeat": allow_repeat,
        "status": status.value,
        "outcome_reason": outcome.value,
        "reason_codes": reason_codes,
        "contacted_kis": contacted_kis,
        "credentials_present": credentials_present,
        "credential_count": credential_count,
        "p6j_attempt_id": p6j_attempt_id,
        "p6i_record_id": p6i_record_id,
        "position_count": position_count,
        "open_order_count": open_order_count,
        "network_calls": network_calls,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "cash_order_endpoint_called": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
    output_fingerprint = kis_virtual_execution_fingerprint(payload)
    return KisVirtualExecutionResult(
        execution_id="KVX-" + output_fingerprint[:24],
        output_fingerprint=output_fingerprint,
        executed_at=now,
        status=status,
        outcome_reason=outcome,
        **{
            key: value
            for key, value in payload.items()
            if key not in {"status", "outcome_reason"}
        },
    )
