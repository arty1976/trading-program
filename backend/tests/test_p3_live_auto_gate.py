import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from backend.ai.validation_result import AIDecisionValidationResult
from backend.ai.validator import AIDecisionPayload
from backend.config import Settings
from backend.risk.risk_result import RiskGuardResult
from backend.trading.approval_gate import OperatorApprovalResult
from backend.trading.live_auto_gate import LiveAutoReleaseGate
from backend.trading.live_auto_release_manifest import (
    LiveAutoManifestError,
    LiveAutoReleaseManifest,
    load_live_auto_release_manifest,
)
from backend.trading.pipeline import run_trading_pipeline
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode


KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 6, 19, 12, 0, tzinfo=KST)


def make_settings(**overrides):
    values = {
        "TRADING_MODE": "live_auto",
        "KIS_ENV": "real",
        "KIS_APP_KEY": "configured",
        "KIS_APP_SECRET": "configured",
        "KIS_ACCOUNT_NO": "configured",
        "KIS_ACCOUNT_PASSWORD": "configured",
        "LIVE_AUTO_ENABLED": True,
        "LIVE_AUTO_RELEASE_MANIFEST_PATH": "state/live_auto_release_manifest.json",
        "LIVE_AUTO_REQUIRE_RELEASE_MANIFEST": True,
        "LIVE_AUTO_REQUIRE_RECONCILER_CLEAN": True,
        "LIVE_AUTO_REQUIRE_NO_PENDING_APPROVALS": True,
        "LIVE_AUTO_MAX_ORDER_VALUE_KRW": 1_000_000,
        "LIVE_AUTO_MAX_DAILY_NOTIONAL_KRW": 5_000_000,
        "LIVE_AUTO_MAX_DAILY_ORDER_COUNT": 5,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def make_context(mode: str = TradingMode.LIVE_AUTO) -> TradingPipelineContext:
    return TradingPipelineContext(
        symbol="005930",
        trade_date=date(2026, 6, 19),
        trading_mode=mode,
        market_data={
            "symbol": "005930",
            "trade_date": "2026-06-19",
            "open_price": 70000.0,
            "high_price": 71000.0,
            "low_price": 69000.0,
            "close_price": 70000.0,
            "volume": 100000,
        },
        portfolio_snapshot={"cash": 10_000_000},
        account_snapshot={
            "kill_switch_triggered": False,
            "emergency_stop_triggered": False,
        },
        market_snapshot={"data_quality_status": "PASS"},
        source="test",
        run_id="run-p3-09",
        strategy_id="MOMENTUM",
    )


def make_manifest(**overrides) -> LiveAutoReleaseManifest:
    values = {
        "release_id": "REL_P3_09",
        "status": "APPROVED",
        "approved_by": "release-operator",
        "approved_at": NOW - timedelta(minutes=5),
        "valid_until": NOW + timedelta(hours=1),
        "strategy_id": "MOMENTUM",
        "allowed_symbols": ["005930"],
        "max_order_value_krw": 1_000_000,
        "max_daily_order_count": 5,
        "max_daily_notional_krw": 5_000_000,
        "requires_reconciler_clean": True,
        "requires_no_pending_approvals": True,
    }
    values.update(overrides)
    return LiveAutoReleaseManifest(**values)


def pass_ai() -> AIDecisionValidationResult:
    decision = AIDecisionPayload(
        symbol="005930",
        decision="BUY",
        confidence=0.90,
        target_weight=0.05,
        max_order_value=1_000_000,
        valid_until=(NOW + timedelta(minutes=10)).isoformat(),
        reason_codes=["POSITIVE_20D_MOMENTUM"],
        risk_notes=["CASH_RATIO_SUFFICIENT"],
        invalidate_if=["DATA_QUALITY_FAILURE"],
    )
    return AIDecisionValidationResult.pass_result(
        validated_decision=decision,
        confidence_threshold=0.75,
    )


def pass_risk(order=None) -> RiskGuardResult:
    order = order or {"symbol": "005930", "quantity": 10, "price": 70000}
    return RiskGuardResult.pass_result(
        original_order=order,
        adjusted_order=order,
        audit_event=None,
    )


def make_gate(manifest=None, **overrides) -> LiveAutoReleaseGate:
    async def manifest_loader(path):
        return manifest

    async def reconciler_clean(context):
        return False

    async def no_pending(context):
        return False

    async def stops_clear(context):
        return False, False

    async def no_daily_usage(context):
        return 0, Decimal("0")

    values = {
        "settings": make_settings(),
        "manifest_loader": manifest_loader,
        "reconciler_mismatch_checker": reconciler_clean,
        "pending_approval_checker": no_pending,
        "runtime_state_checker": stops_clear,
        "daily_usage_provider": no_daily_usage,
        "data_quality_status": "PASS",
        "now_provider": lambda: NOW,
    }
    values.update(overrides)
    return LiveAutoReleaseGate(**values)


async def evaluate(gate, *, context=None, order=None, risk=None, ai=None, approval=None):
    context = context or make_context()
    order = order or {"symbol": "005930", "quantity": 10, "price": 70000}
    return await gate.evaluate(
        context,
        order,
        risk or pass_risk(order),
        ai or pass_ai(),
        approval,
    )


def test_live_auto_settings_remain_disabled_and_fail_closed_by_default():
    settings = Settings(_env_file=None)
    assert settings.LIVE_AUTO_ENABLED is False
    assert settings.LIVE_AUTO_REQUIRE_RELEASE_MANIFEST is True
    assert settings.LIVE_AUTO_REQUIRE_RECONCILER_CLEAN is True
    assert settings.LIVE_AUTO_REQUIRE_NO_PENDING_APPROVALS is True
    assert settings.LIVE_AUTO_RELEASE_MANIFEST_PATH == "state/live_auto_release_manifest.json"
    assert settings.LIVE_AUTO_RECONCILIATION_MAX_AGE_SECONDS == 300


@pytest.mark.asyncio
async def test_live_auto_blocked_when_disabled():
    gate = make_gate(
        make_manifest(), settings=make_settings(LIVE_AUTO_ENABLED=False)
    )
    result = await evaluate(gate)
    assert result.status == "BLOCKED"
    assert "LIVE_AUTO_DISABLED" in result.violation_codes


@pytest.mark.asyncio
async def test_live_auto_blocked_when_manifest_missing():
    result = await evaluate(make_gate(None))
    assert "LIVE_AUTO_RELEASE_MANIFEST_MISSING" in result.violation_codes


@pytest.mark.asyncio
async def test_live_auto_blocked_when_manifest_expired():
    manifest = make_manifest(valid_until=NOW - timedelta(seconds=1))
    result = await evaluate(make_gate(manifest))
    assert "LIVE_AUTO_RELEASE_MANIFEST_EXPIRED" in result.violation_codes
    assert result.audit_event.event_type == "LIVE_AUTO_RELEASE_MANIFEST_EXPIRED"


@pytest.mark.asyncio
async def test_live_auto_blocked_when_manifest_revoked():
    result = await evaluate(make_gate(make_manifest(status="REVOKED")))
    assert "LIVE_AUTO_RELEASE_MANIFEST_REVOKED" in result.violation_codes


@pytest.mark.asyncio
async def test_live_auto_blocked_on_strategy_mismatch():
    result = await evaluate(make_gate(make_manifest(strategy_id="OTHER")))
    assert "RELEASE_STRATEGY_MISMATCH" in result.violation_codes


@pytest.mark.asyncio
async def test_live_auto_blocked_when_symbol_not_allowed():
    result = await evaluate(make_gate(make_manifest(allowed_symbols=["000660"])))
    assert "RELEASE_SYMBOL_NOT_ALLOWED" in result.violation_codes


@pytest.mark.asyncio
async def test_live_auto_blocked_when_order_value_exceeds_limit():
    result = await evaluate(
        make_gate(make_manifest(max_order_value_krw=500_000)),
        order={"symbol": "005930", "quantity": 10, "price": 70000},
    )
    assert "RELEASE_ORDER_VALUE_LIMIT" in result.violation_codes


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["WARN", "FAIL"])
async def test_live_auto_blocked_on_ai_warn_or_fail(status):
    if status == "WARN":
        ai = AIDecisionValidationResult.warn_result(
            reason="warning",
            warnings=["AI_WARNING"],
            validated_decision={"symbol": "005930", "decision": "BUY"},
            confidence_threshold=0.75,
        )
    else:
        ai = AIDecisionValidationResult.fail_result(
            reason="failed", violation_codes=["AI_FAILED"]
        )
    result = await evaluate(make_gate(make_manifest()), ai=ai)
    assert f"AI_VALIDATOR_{status}_BLOCKED" in result.violation_codes


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["WARN", "FAIL"])
async def test_live_auto_blocked_on_risk_warn_or_fail(status):
    order = {"symbol": "005930", "quantity": 10, "price": 70000}
    if status == "WARN":
        risk = RiskGuardResult.warn_result(
            warnings=["RISK_WARNING"],
            original_order=order,
            adjusted_order=order,
            risk_score=1.0,
            audit_event=None,
        )
    else:
        risk = RiskGuardResult.fail_result(
            reason="failed",
            violation_codes=["RISK_FAILED"],
            warnings=[],
            original_order=order,
            adjusted_order=None,
            risk_score=10.0,
            audit_event=None,
        )
    result = await evaluate(make_gate(make_manifest()), risk=risk, order=order)
    assert f"RISK_GUARD_{status}_BLOCKED" in result.violation_codes


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["WARN", "FAIL", None])
async def test_live_auto_blocked_on_data_quality_warn_fail_or_unknown(status):
    gate = make_gate(make_manifest(), data_quality_status=status)
    context = make_context()
    context.market_snapshot = {}
    result = await evaluate(gate, context=context)
    expected = (
        "DATA_QUALITY_STATUS_UNKNOWN"
        if status is None
        else f"DATA_QUALITY_{status}_BLOCKED"
    )
    assert expected in result.violation_codes


@pytest.mark.asyncio
async def test_live_auto_blocked_on_reconciler_mismatch():
    async def mismatch(context):
        return True

    result = await evaluate(
        make_gate(make_manifest(), reconciler_mismatch_checker=mismatch)
    )
    assert "RECONCILIATION_MISMATCH" in result.violation_codes


@pytest.mark.asyncio
async def test_live_auto_blocked_on_pending_or_expired_approval():
    async def unresolved(context):
        return True

    result = await evaluate(
        make_gate(make_manifest(), pending_approval_checker=unresolved)
    )
    assert "UNRESOLVED_OPERATOR_APPROVALS" in result.violation_codes


@pytest.mark.asyncio
async def test_live_auto_passes_only_when_every_condition_is_satisfied():
    result = await evaluate(make_gate(make_manifest()))
    assert result.status == "PASS"
    assert result.is_allowed is True
    assert result.release_id == "REL_P3_09"
    assert result.audit_event.event_type == "LIVE_AUTO_RELEASE_GATE_PASS"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    [TradingMode.DRY_RUN, TradingMode.PAPER_TRADING, TradingMode.KIS_VIRTUAL],
)
async def test_simulated_modes_pass_without_release_manifest(mode):
    result = await evaluate(make_gate(None), context=make_context(mode))
    assert result.status == "PASS"
    assert "SIMULATED_LIVE_AUTO_RELEASE_CHECK" in result.warnings


@pytest.mark.asyncio
async def test_live_approval_requires_existing_manual_approval():
    context = make_context(TradingMode.LIVE_APPROVAL)
    blocked = await evaluate(make_gate(None), context=context)
    assert blocked.status == "BLOCKED"

    approved = await evaluate(
        make_gate(None),
        context=context,
        approval=OperatorApprovalResult(
            status="APPROVED", operator_name="operator"
        ),
    )
    assert approved.status == "PASS"


@pytest.mark.asyncio
async def test_invalid_manifest_file_is_rejected_without_raw_content(tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text('{"app_secret":"do-not-log"}', encoding="utf-8")
    with pytest.raises(LiveAutoManifestError, match="release manifest is invalid") as exc:
        await load_live_auto_release_manifest(str(path))
    assert "do-not-log" not in str(exc.value)


@pytest.mark.asyncio
async def test_manifest_loader_accepts_valid_file(tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text(
        json.dumps(make_manifest().model_dump(mode="json")), encoding="utf-8"
    )
    loaded = await load_live_auto_release_manifest(str(path))
    assert loaded is not None and loaded.release_id == "REL_P3_09"


@pytest.mark.asyncio
async def test_gate_exception_blocks_pipeline_and_never_calls_oms():
    calls = []
    context = make_context(TradingMode.LIVE_AUTO)

    async def signal(ctx):
        return "BUY"

    async def qwen(ctx, signal_value):
        return {"ignored": True}

    async def validator(ctx, raw):
        return pass_ai()

    async def candidate(ctx, decision):
        return {"symbol": "005930", "quantity": 10, "price": 70000}

    async def risk(ctx, order):
        return pass_risk(order)

    async def broken_gate(ctx, order, risk_result, ai_result, approval_result):
        raise RuntimeError("secret=must-not-escape")

    async def oms(ctx, order):
        calls.append("oms")
        return {"submitted": True}

    result = await run_trading_pipeline(
        context,
        signal,
        qwen,
        candidate,
        oms,
        risk_guard_fn=risk,
        ai_validator_fn=validator,
        live_auto_gate_fn=broken_gate,
    )

    assert result.status == "BLOCKED"
    assert result.blocked_stage == "LIVE_AUTO_RELEASE_GATE_ERROR"
    assert calls == []
    assert "must-not-escape" not in result.reason


@pytest.mark.asyncio
async def test_audit_output_contains_only_safe_release_fields(caplog):
    result = await evaluate(make_gate(make_manifest(notes="token=hidden")))
    serialized = result.audit_event.model_dump_json()
    assert "token=hidden" not in serialized
    assert "configured" not in serialized
