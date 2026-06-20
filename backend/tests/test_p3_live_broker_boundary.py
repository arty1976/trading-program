from dataclasses import asdict
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from backend.config import Settings
from backend.execution.broker_adapter import (
    BrokerAdapterPurpose,
    BrokerBoundaryError,
    BrokerEnvironment,
    validate_broker_adapter_binding,
)
from backend.execution.kis_adapter import (
    KIS_REAL_BASE_URL,
    KIS_VIRTUAL_BASE_URL,
    KISRealReadOnlyAdapter,
    KISVirtualAdapter,
    create_kis_adapter,
    run_kis_read_only_smoke,
)
from backend.main import _init_guards, guard_registry


def live_settings(**overrides):
    values = {
        "TRADING_MODE": "live_approval",
        "KIS_ENV": "real",
        "KIS_APP_KEY": "configured-app-key",
        "KIS_APP_SECRET": "configured-app-secret",
        "KIS_ACCOUNT_NO": "configured-account",
        "KIS_ACCOUNT_PASSWORD": "configured-password",
        "KIS_PRODUCT_CODE": "01",
        "KIS_HASHKEY_REQUIRED": True,
        "KIS_REAL_READ_ONLY_ENABLED": True,
        "KIS_REAL_ORDER_ENABLED": False,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def virtual_settings():
    return Settings(
        _env_file=None,
        TRADING_MODE="kis_virtual",
        KIS_ENV="virtual",
        KIS_APP_KEY="virtual-key",
        KIS_APP_SECRET="virtual-secret",
        KIS_ACCOUNT_NO="virtual-account",
        KIS_ACCOUNT_PASSWORD="virtual-password",
    )


def response(payload, *, tr_cont=""):
    result = MagicMock()
    result.status_code = 200
    result.headers = {"tr_cont": tr_cont}
    result.json.return_value = payload
    result.raise_for_status.return_value = None
    return result


def test_real_broker_features_remain_disabled_by_default():
    settings = Settings(_env_file=None)
    assert settings.KIS_REAL_READ_ONLY_ENABLED is False
    assert settings.KIS_REAL_ORDER_ENABLED is False


def test_settings_reject_real_order_enablement():
    with pytest.raises(ValidationError, match="real order submission is unavailable"):
        live_settings(KIS_REAL_ORDER_ENABLED=True)


def test_real_read_only_adapter_requires_explicit_enablement():
    settings = live_settings(KIS_REAL_READ_ONLY_ENABLED=False)
    with pytest.raises(Exception, match="read-only access is not enabled"):
        KISRealReadOnlyAdapter(settings=settings)


def test_real_adapter_declares_read_only_capabilities():
    adapter = KISRealReadOnlyAdapter(settings=live_settings())
    capabilities = adapter.capabilities
    assert capabilities.environment == BrokerEnvironment.REAL
    assert capabilities.can_read_positions is True
    assert capabilities.can_read_open_orders is True
    assert capabilities.can_submit_orders is False
    assert capabilities.is_read_only is True
    assert adapter.base_url == KIS_REAL_BASE_URL


@pytest.mark.asyncio
async def test_real_order_and_hashkey_are_blocked_before_network():
    adapter = KISRealReadOnlyAdapter(settings=live_settings())
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as post:
        with pytest.raises(BrokerBoundaryError, match="order submission remains disabled"):
            await adapter.submit_order("005930", "BUY", 1, 70000, "client-1")
        with pytest.raises(BrokerBoundaryError, match="Hashkey requests are disabled"):
            await adapter.get_hashkey({"PDNO": "005930"})
        post.assert_not_called()


def test_factory_rejects_real_order_submission_purpose():
    with pytest.raises(BrokerBoundaryError, match="order submission remains disabled"):
        create_kis_adapter(
            purpose=BrokerAdapterPurpose.ORDER_SUBMISSION,
            settings=live_settings(),
        )


def test_factory_returns_real_read_only_adapter_for_reconciliation():
    adapter = create_kis_adapter(
        purpose=BrokerAdapterPurpose.RECONCILIATION,
        settings=live_settings(),
    )
    assert isinstance(adapter, KISRealReadOnlyAdapter)


def test_binding_rejects_real_adapter_in_virtual_mode():
    adapter = KISRealReadOnlyAdapter(settings=live_settings())
    with pytest.raises(BrokerBoundaryError, match="environment does not match"):
        validate_broker_adapter_binding(
            adapter,
            trading_mode="kis_virtual",
            purpose=BrokerAdapterPurpose.RECONCILIATION,
        )


@pytest.mark.asyncio
async def test_real_positions_use_official_read_endpoint_and_tr_id():
    adapter = KISRealReadOnlyAdapter(settings=live_settings())
    payload = {
        "rt_cd": "0",
        "output1": [
            {"pdno": "005930", "hldg_qty": "2", "pchs_avg_pric": "70000"}
        ],
    }
    with patch.object(adapter, "get_token", return_value="masked-token"), patch(
        "httpx.AsyncClient.get",
        new_callable=AsyncMock,
        return_value=response(payload),
    ) as get:
        positions = await adapter.get_positions()

    assert len(positions) == 1
    url = get.call_args.args[0]
    assert url == f"{KIS_REAL_BASE_URL}/uapi/domestic-stock/v1/trading/inquire-balance"
    assert get.call_args.kwargs["headers"]["tr_id"] == "TTTC8434R"


@pytest.mark.asyncio
async def test_real_open_orders_use_official_daily_contract():
    adapter = KISRealReadOnlyAdapter(settings=live_settings())
    with patch.object(adapter, "get_token", return_value="masked-token"), patch(
        "httpx.AsyncClient.get",
        new_callable=AsyncMock,
        return_value=response({"rt_cd": "0", "output1": []}),
    ) as get:
        orders = await adapter.get_open_orders()

    assert orders == []
    assert get.call_args.args[0] == (
        f"{KIS_REAL_BASE_URL}/uapi/domestic-stock/v1/trading/inquire-daily-ccld"
    )
    assert get.call_args.kwargs["headers"]["tr_id"] == "TTTC0081R"
    assert get.call_args.kwargs["params"]["CCLD_DVSN"] == "02"


@pytest.mark.asyncio
async def test_virtual_cash_order_uses_current_official_tr_id():
    adapter = KISVirtualAdapter(settings=virtual_settings())
    order_response = response(
        {"rt_cd": "0", "msg_cd": "", "msg1": "accepted", "output": {"ODNO": "1"}}
    )
    with patch.object(adapter, "get_token", return_value="masked-token"), patch.object(
        adapter, "get_hashkey", return_value="masked-hash"
    ), patch(
        "httpx.AsyncClient.post",
        new_callable=AsyncMock,
        return_value=order_response,
    ) as post:
        await adapter.submit_order("005930", "BUY", 1, 70000, "client-1")

    assert adapter.base_url == KIS_VIRTUAL_BASE_URL
    assert post.call_args.kwargs["headers"]["tr_id"] == "VTTC0011U"


@pytest.mark.asyncio
async def test_read_only_smoke_returns_counts_without_account_data():
    adapter = KISRealReadOnlyAdapter(settings=live_settings())
    with patch.object(
        adapter,
        "get_positions",
        return_value=[{"symbol": "005930", "quantity": 2, "avg_price": 70000}],
    ), patch.object(
        adapter,
        "get_open_orders",
        return_value=[{"client_order_id": "client-1", "status": "SUBMITTED"}],
    ):
        result = await run_kis_read_only_smoke(adapter)

    payload = asdict(result)
    assert payload["status"] == "PASS"
    assert payload["position_count"] == 1
    assert payload["open_order_count"] == 1
    assert "005930" not in str(payload)
    assert "configured-account" not in str(payload)


@pytest.mark.asyncio
async def test_runtime_wires_real_read_only_adapter_only_to_reconciler():
    previous = vars(guard_registry).copy()
    try:
        await _init_guards(live_settings())
        adapter = guard_registry.reconciler.broker_adapter
        assert isinstance(adapter, KISRealReadOnlyAdapter)
        assert adapter.capabilities.can_submit_orders is False
    finally:
        for name, value in previous.items():
            setattr(guard_registry, name, value)


@pytest.mark.asyncio
async def test_runtime_logs_and_blocks_when_real_read_adapter_is_disabled():
    with patch("backend.main.log_safety_violation") as safety_log:
        with pytest.raises(
            RuntimeError,
            match="Required broker read adapter initialization failed",
        ):
            await _init_guards(live_settings(KIS_REAL_READ_ONLY_ENABLED=False))

    assert safety_log.call_args.kwargs["violation_type"] == (
        "BROKER_ADAPTER_INIT_FAILURE"
    )
