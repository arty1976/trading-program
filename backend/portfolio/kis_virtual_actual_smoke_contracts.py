"""P6J fail-closed contracts and operator-safe export for actual smoke evidence."""

from __future__ import annotations

from typing import Any

from backend.portfolio.models import assert_portfolio_state_safe
from backend.portfolio.kis_virtual_actual_smoke_models import (
    REAL_MAX_NETWORK_CALLS,
    ActualSmokeStatus,
    KisVirtualActualSmokeResult,
)


class KisVirtualActualSmokeContractError(RuntimeError):
    """Raised when P6J actual smoke evidence is unsafe or self-inconsistent."""


def assert_actual_smoke_safe(result: KisVirtualActualSmokeResult) -> None:
    try:
        validated = KisVirtualActualSmokeResult.model_validate(
            result.model_dump(mode="python")
        )
        assert_portfolio_state_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise KisVirtualActualSmokeContractError("ACTUAL_SMOKE_INVALID") from exc
    if result.environment != "virtual":
        raise KisVirtualActualSmokeContractError("ACTUAL_SMOKE_ENVIRONMENT_UNSAFE")
    if result.order_endpoint_called:
        raise KisVirtualActualSmokeContractError("ACTUAL_SMOKE_ORDER_ENDPOINT_CALLED")
    if result.signing_endpoint_called:
        raise KisVirtualActualSmokeContractError("ACTUAL_SMOKE_SIGNING_ENDPOINT_CALLED")
    if result.cash_order_endpoint_called:
        raise KisVirtualActualSmokeContractError("ACTUAL_SMOKE_CASH_ORDER_ENDPOINT_CALLED")
    if result.oms_submit_attempted:
        raise KisVirtualActualSmokeContractError("ACTUAL_SMOKE_OMS_SUBMIT_ATTEMPTED")
    if result.live_auto_enabled or result.kis_real_order_enabled:
        raise KisVirtualActualSmokeContractError("ACTUAL_SMOKE_LIVE_FLAG_ENABLED")
    if not result.contacted_kis and result.network_calls != 0:
        raise KisVirtualActualSmokeContractError("ACTUAL_SMOKE_GATE_NETWORK_CALLS")
    if result.network_calls > REAL_MAX_NETWORK_CALLS:
        raise KisVirtualActualSmokeContractError("ACTUAL_SMOKE_NETWORK_CALLS_OUT_OF_RANGE")
    if result.contacted_kis and not result.confirmed:
        raise KisVirtualActualSmokeContractError("ACTUAL_SMOKE_UNCONFIRMED_CONTACT")


def assert_actual_smoke_recordable(result: KisVirtualActualSmokeResult) -> None:
    """Only a safe PASS attempt may be promoted into durable P6I evidence."""
    assert_actual_smoke_safe(result)
    if result.status is not ActualSmokeStatus.PASS:
        raise KisVirtualActualSmokeContractError("ACTUAL_SMOKE_NOT_PASS")
    if not result.contacted_kis or result.network_calls < 1:
        raise KisVirtualActualSmokeContractError("ACTUAL_SMOKE_NO_READ")


def export_actual_smoke_json(result: KisVirtualActualSmokeResult) -> dict[str, Any]:
    assert_actual_smoke_safe(result)
    bundle = {
        "schema_version": result.schema_version,
        "kis_virtual_actual_smoke": result.model_dump(mode="json"),
    }
    assert_portfolio_state_safe(bundle)
    return bundle


def render_actual_smoke_markdown(result: KisVirtualActualSmokeResult) -> str:
    assert_actual_smoke_safe(result)
    lines: list[str] = []
    lines.append("# KIS Virtual Actual Read-Only Smoke")
    lines.append("")
    lines.append(f"- Attempt ID: `{result.attempt_id}`")
    lines.append(f"- Approved smoke: `{result.approved_smoke_result_id}`")
    lines.append(f"- Operator: {result.operator_name}")
    lines.append(f"- Confirmed: {str(result.confirmed).lower()}")
    lines.append(f"- Contacted KIS: {str(result.contacted_kis).lower()}")
    lines.append(f"- Status: **{result.status.value}**")
    failure = result.failure_reason.value if result.failure_reason else "n/a"
    lines.append(f"- Failure reason: {failure}")
    lines.append(f"- Checked at: {result.checked_at.isoformat()}")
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
    lines.append("")
    return "\n".join(lines)
