"""P6H fail-closed contracts and operator-safe smoke evidence export."""

from __future__ import annotations

from typing import Any

from backend.portfolio.models import assert_portfolio_state_safe
from backend.portfolio.kis_virtual_state_models import (
    KisVirtualReadonlySmokeResult,
    KisVirtualSmokeMode,
)


class KisVirtualReadonlyContractError(RuntimeError):
    """Raised when P6H smoke evidence is unsafe or self-inconsistent."""


def assert_kis_virtual_readonly_safe(result: KisVirtualReadonlySmokeResult) -> None:
    try:
        validated = KisVirtualReadonlySmokeResult.model_validate(
            result.model_dump(mode="python")
        )
        assert_portfolio_state_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise KisVirtualReadonlyContractError("KIS_VIRTUAL_READONLY_INVALID") from exc
    if result.environment != "virtual":
        raise KisVirtualReadonlyContractError("KIS_VIRTUAL_READONLY_ENVIRONMENT_UNSAFE")
    if result.oms_submit_attempted:
        raise KisVirtualReadonlyContractError("KIS_VIRTUAL_READONLY_OMS_SUBMIT_ATTEMPTED")
    if result.order_endpoint_called:
        raise KisVirtualReadonlyContractError("KIS_VIRTUAL_READONLY_ORDER_ENDPOINT_CALLED")
    if result.signing_endpoint_called:
        raise KisVirtualReadonlyContractError("KIS_VIRTUAL_READONLY_SIGNING_ENDPOINT_CALLED")
    if result.live_auto_enabled or result.kis_real_order_enabled:
        raise KisVirtualReadonlyContractError("KIS_VIRTUAL_READONLY_LIVE_FLAG_ENABLED")
    if result.mode is KisVirtualSmokeMode.FIXTURE and result.network_calls != 0:
        raise KisVirtualReadonlyContractError("KIS_VIRTUAL_READONLY_FIXTURE_NETWORK_CALLS")


def export_smoke_evidence_json(result: KisVirtualReadonlySmokeResult) -> dict[str, Any]:
    """Return a ledger/secret-safe evidence document for operator review."""
    assert_kis_virtual_readonly_safe(result)
    bundle = {
        "schema_version": result.schema_version,
        "kis_virtual_readonly_smoke": result.model_dump(mode="json"),
    }
    assert_portfolio_state_safe(bundle)
    return bundle


def render_smoke_markdown(result: KisVirtualReadonlySmokeResult) -> str:
    assert_kis_virtual_readonly_safe(result)
    lines: list[str] = []
    lines.append("# KIS Virtual Read-Only Smoke")
    lines.append("")
    lines.append(f"- Result ID: `{result.result_id}`")
    lines.append(f"- Mode: {result.mode.value}")
    lines.append(f"- Status: **{result.status.value}**")
    lines.append(f"- Environment: {result.environment}")
    lines.append(f"- Readiness pack: `{result.readiness_pack_id}`")
    lines.append(f"- Readiness decision: `{result.readiness_decision_id}`")
    lines.append(f"- As-of date: {result.as_of_date.isoformat()}")
    lines.append(f"- Checked at: {result.checked_at.isoformat()}")
    lines.append("")
    lines.append("## Safe counts")
    lines.append("")
    lines.append("| Field | Value |")
    lines.append("| --- | --- |")
    lines.append(f"| Cash present | {str(result.cash_present).lower()} |")
    lines.append(f"| Position count | {result.position_count} |")
    lines.append(f"| Pending order count | {result.pending_order_count} |")
    portfolio_status = (
        result.portfolio_state_status.value
        if result.portfolio_state_status is not None
        else "n/a"
    )
    lines.append(f"| Portfolio state status | {portfolio_status} |")
    lines.append(f"| Network calls | {result.network_calls} |")
    lines.append("")
    lines.append("## Safety flags")
    lines.append("")
    lines.append(f"- OMS submit attempted: {str(result.oms_submit_attempted).lower()}")
    lines.append(f"- Order endpoint called: {str(result.order_endpoint_called).lower()}")
    lines.append(f"- Signing endpoint called: {str(result.signing_endpoint_called).lower()}")
    lines.append(f"- LIVE_AUTO_ENABLED: {str(result.live_auto_enabled).lower()}")
    lines.append(f"- KIS_REAL_ORDER_ENABLED: {str(result.kis_real_order_enabled).lower()}")
    lines.append(f"- Reason codes: {', '.join(result.reason_codes)}")
    lines.append("")
    return "\n".join(lines)
