"""P6K fail-closed safety check and operator-safe execution evidence export."""

from __future__ import annotations

from typing import Any

from backend.portfolio.models import assert_portfolio_state_safe
from backend.portfolio.kis_virtual_execution_models import (
    REAL_MAX_NETWORK_CALLS,
    KisVirtualExecutionResult,
)


class KisVirtualExecutionExportError(RuntimeError):
    """Raised when P6K execution evidence is unsafe or self-inconsistent."""


def assert_execution_safe(result: KisVirtualExecutionResult) -> None:
    try:
        validated = KisVirtualExecutionResult.model_validate(
            result.model_dump(mode="python")
        )
        assert_portfolio_state_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise KisVirtualExecutionExportError("EXECUTION_INVALID") from exc
    if result.environment != "virtual":
        raise KisVirtualExecutionExportError("EXECUTION_ENVIRONMENT_UNSAFE")
    if result.order_endpoint_called:
        raise KisVirtualExecutionExportError("EXECUTION_ORDER_ENDPOINT_CALLED")
    if result.signing_endpoint_called:
        raise KisVirtualExecutionExportError("EXECUTION_SIGNING_ENDPOINT_CALLED")
    if result.cash_order_endpoint_called:
        raise KisVirtualExecutionExportError("EXECUTION_CASH_ORDER_ENDPOINT_CALLED")
    if result.oms_submit_attempted:
        raise KisVirtualExecutionExportError("EXECUTION_OMS_SUBMIT_ATTEMPTED")
    if result.live_auto_enabled or result.kis_real_order_enabled:
        raise KisVirtualExecutionExportError("EXECUTION_LIVE_FLAG_ENABLED")
    if not result.contacted_kis and result.network_calls != 0:
        raise KisVirtualExecutionExportError("EXECUTION_GATE_NETWORK_CALLS")
    if result.network_calls > REAL_MAX_NETWORK_CALLS:
        raise KisVirtualExecutionExportError("EXECUTION_NETWORK_CALLS_OUT_OF_RANGE")


def export_execution_json(result: KisVirtualExecutionResult) -> dict[str, Any]:
    assert_execution_safe(result)
    bundle = {
        "schema_version": result.schema_version,
        "kis_virtual_execution": result.model_dump(mode="json"),
    }
    assert_portfolio_state_safe(bundle)
    return bundle


def render_execution_markdown(result: KisVirtualExecutionResult) -> str:
    assert_execution_safe(result)
    lines: list[str] = []
    lines.append("# KIS Virtual One-Time Read-Only Execution")
    lines.append("")
    lines.append(f"- Execution ID: `{result.execution_id}`")
    lines.append(f"- Smoke result: `{result.smoke_result_id}`")
    lines.append(f"- Operator: {result.operator_name}")
    lines.append(f"- Reason: {result.reason or 'n/a'}")
    lines.append(f"- Confirmed: {str(result.confirmed).lower()}")
    lines.append(f"- Allow repeat: {str(result.allow_repeat).lower()}")
    lines.append(f"- Status: **{result.status.value}** ({result.outcome_reason.value})")
    lines.append(f"- Contacted KIS: {str(result.contacted_kis).lower()}")
    lines.append(f"- Credentials present: {str(result.credentials_present).lower()} ({result.credential_count})")
    lines.append(f"- P6J attempt: `{result.p6j_attempt_id or 'n/a'}`")
    lines.append(f"- P6I record: `{result.p6i_record_id or 'n/a'}`")
    lines.append(f"- Executed at: {result.executed_at.isoformat()}")
    lines.append("")
    lines.append("## Safe counts")
    lines.append("")
    lines.append("| Field | Value |")
    lines.append("| --- | --- |")
    lines.append(f"| Position count | {result.position_count} |")
    lines.append(f"| Open order count | {result.open_order_count} |")
    lines.append(f"| Network calls | {result.network_calls} |")
    lines.append("")
    lines.append("## Safety flags")
    lines.append("")
    lines.append(f"- Order endpoint called: {str(result.order_endpoint_called).lower()}")
    lines.append(f"- Signing endpoint called: {str(result.signing_endpoint_called).lower()}")
    lines.append(f"- Cash order endpoint called: {str(result.cash_order_endpoint_called).lower()}")
    lines.append(f"- OMS submit attempted: {str(result.oms_submit_attempted).lower()}")
    lines.append(f"- LIVE_AUTO_ENABLED: {str(result.live_auto_enabled).lower()}")
    lines.append(f"- KIS_REAL_ORDER_ENABLED: {str(result.kis_real_order_enabled).lower()}")
    lines.append(f"- Reason codes: {', '.join(result.reason_codes)}")
    lines.append("")
    return "\n".join(lines)
