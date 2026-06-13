import pytest
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from backend.execution.reconciler import (
    ExecutionReconciler,
    ReconciliationResult,
)
from backend.db.models import Position, Order


@pytest.fixture
def mock_broker_adapter():
    adapter = AsyncMock()
    adapter.get_positions.return_value = []
    adapter.get_open_orders.return_value = []
    return adapter


@pytest.fixture
def mock_db_session():
    session = AsyncMock()
    return session


@pytest.fixture
def mock_get_session(mock_db_session):
    class AsyncContextManagerMock:
        async def __aenter__(self):
            return mock_db_session
        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass
            
    with patch("backend.execution.reconciler.get_session") as mock:
        mock.return_value = AsyncContextManagerMock()
        yield mock


@pytest.mark.asyncio
async def test_reconcile_success_match(mock_broker_adapter, mock_db_session, mock_get_session):
    pos = Position(symbol="005930", quantity=10, avg_price=70000)
    order = Order(
        client_order_id="ORD001", status="OPEN", symbol="005930", 
        quantity=5, price=70000, decision="BUY", order_intent_id="INT001"
    )
    
    mock_result1 = MagicMock()
    mock_result1.scalars.return_value.all.return_value = [pos]
    
    mock_result2 = MagicMock()
    mock_result2.scalars.return_value.all.return_value = [order]
    
    mock_db_session.execute.side_effect = [mock_result1, mock_result2]
    
    mock_broker_adapter.get_positions.return_value = [{"symbol": "005930", "quantity": 10, "avg_price": 70000}]
    mock_broker_adapter.get_open_orders.return_value = [{"client_order_id": "ORD001", "status": "OPEN", "executed_quantity": 0}]
    
    reconciler = ExecutionReconciler(broker_adapter=mock_broker_adapter)
    result = await reconciler.reconcile()
    
    assert result.is_matched is True
    assert reconciler.is_halted is False
    assert result.mismatched_symbols == []
    assert result.mismatched_orders == []


@pytest.mark.asyncio
async def test_reconcile_position_quantity_mismatch(mock_broker_adapter, mock_db_session, mock_get_session):
    pos = Position(symbol="005930", quantity=10, avg_price=70000)
    
    mock_result1 = MagicMock()
    mock_result1.scalars.return_value.all.return_value = [pos]
    
    mock_result2 = MagicMock()
    mock_result2.scalars.return_value.all.return_value = []
    
    mock_db_session.execute.side_effect = [mock_result1, mock_result2]
    
    mock_broker_adapter.get_positions.return_value = [{"symbol": "005930", "quantity": 5, "avg_price": 70000}]
    mock_broker_adapter.get_open_orders.return_value = []
    
    reconciler = ExecutionReconciler(broker_adapter=mock_broker_adapter)
    result = await reconciler.reconcile()
    
    assert result.is_matched is False
    assert "005930" in result.mismatched_symbols
    assert reconciler.is_halted is True


@pytest.mark.asyncio
async def test_reconcile_position_missing_at_broker(mock_broker_adapter, mock_db_session, mock_get_session):
    pos = Position(symbol="005930", quantity=10, avg_price=70000)
    
    mock_result1 = MagicMock()
    mock_result1.scalars.return_value.all.return_value = [pos]
    
    mock_result2 = MagicMock()
    mock_result2.scalars.return_value.all.return_value = []
    
    mock_db_session.execute.side_effect = [mock_result1, mock_result2]
    
    mock_broker_adapter.get_positions.return_value = []
    mock_broker_adapter.get_open_orders.return_value = []
    
    reconciler = ExecutionReconciler(broker_adapter=mock_broker_adapter)
    result = await reconciler.reconcile()
    
    assert result.is_matched is False
    assert "005930" in result.mismatched_symbols
    assert reconciler.is_halted is True


@pytest.mark.asyncio
async def test_reconcile_position_zero_qty_ignored(mock_broker_adapter, mock_db_session, mock_get_session):
    pos = Position(symbol="005930", quantity=0, avg_price=70000)
    
    mock_result1 = MagicMock()
    mock_result1.scalars.return_value.all.return_value = [pos]
    
    mock_result2 = MagicMock()
    mock_result2.scalars.return_value.all.return_value = []
    
    mock_db_session.execute.side_effect = [mock_result1, mock_result2]
    
    mock_broker_adapter.get_positions.return_value = []
    mock_broker_adapter.get_open_orders.return_value = []
    
    reconciler = ExecutionReconciler(broker_adapter=mock_broker_adapter)
    result = await reconciler.reconcile()
    
    assert result.is_matched is True
    assert reconciler.is_halted is False


@pytest.mark.asyncio
async def test_reconcile_order_missing_at_broker(mock_broker_adapter, mock_db_session, mock_get_session):
    order = Order(
        client_order_id="ORD001", status="OPEN", symbol="005930", 
        quantity=5, price=70000, decision="BUY", order_intent_id="INT001"
    )
    
    mock_result1 = MagicMock()
    mock_result1.scalars.return_value.all.return_value = []
    
    mock_result2 = MagicMock()
    mock_result2.scalars.return_value.all.return_value = [order]
    
    mock_db_session.execute.side_effect = [mock_result1, mock_result2]
    
    mock_broker_adapter.get_positions.return_value = []
    mock_broker_adapter.get_open_orders.return_value = []
    
    reconciler = ExecutionReconciler(broker_adapter=mock_broker_adapter)
    result = await reconciler.reconcile()
    
    assert result.is_matched is False
    assert "ORD001" in result.mismatched_orders
    assert reconciler.is_halted is True


@pytest.mark.asyncio
async def test_reconcile_order_status_mismatch(mock_broker_adapter, mock_db_session, mock_get_session):
    order = Order(
        client_order_id="ORD001", status="OPEN", symbol="005930", 
        quantity=5, price=70000, decision="BUY", order_intent_id="INT001"
    )
    
    mock_result1 = MagicMock()
    mock_result1.scalars.return_value.all.return_value = []
    
    mock_result2 = MagicMock()
    mock_result2.scalars.return_value.all.return_value = [order]
    
    mock_db_session.execute.side_effect = [mock_result1, mock_result2]
    
    mock_broker_adapter.get_positions.return_value = []
    mock_broker_adapter.get_open_orders.return_value = [{"client_order_id": "ORD001", "status": "FILLED", "executed_quantity": 5}]
    
    reconciler = ExecutionReconciler(broker_adapter=mock_broker_adapter)
    result = await reconciler.reconcile()
    
    assert result.is_matched is False
    assert "ORD001" in result.mismatched_orders
    assert reconciler.is_halted is True


@pytest.mark.asyncio
async def test_reconcile_api_error_fail_closed(mock_broker_adapter, mock_get_session):
    mock_broker_adapter.get_positions.side_effect = Exception("Network timeout")
    
    reconciler = ExecutionReconciler(broker_adapter=mock_broker_adapter)
    result = await reconciler.reconcile()
    
    assert result.is_matched is False
    assert reconciler.is_halted is True
    assert "API error" in result.message or "unexpected error" in result.message


@pytest.mark.asyncio
async def test_reconcile_db_error_fail_closed(mock_broker_adapter, mock_db_session, mock_get_session):
    mock_broker_adapter.get_positions.return_value = []
    mock_broker_adapter.get_open_orders.return_value = []
    
    mock_db_session.execute.side_effect = Exception("DB connection lost")
    
    reconciler = ExecutionReconciler(broker_adapter=mock_broker_adapter)
    result = await reconciler.reconcile()
    
    assert result.is_matched is False
    assert reconciler.is_halted is True
    assert "DB error" in result.message


@pytest.mark.asyncio
async def test_reconcile_no_broker_adapter(mock_db_session, mock_get_session):
    mock_result1 = MagicMock()
    mock_result1.scalars.return_value.all.return_value = []
    mock_result2 = MagicMock()
    mock_result2.scalars.return_value.all.return_value = []
    mock_db_session.execute.side_effect = [mock_result1, mock_result2]
    
    reconciler = ExecutionReconciler(broker_adapter=None)
    result = await reconciler.reconcile()
    
    assert result.is_matched is True
    assert reconciler.is_halted is False


@pytest.mark.asyncio
async def test_run_periodic_reconciliation():
    reconciler = ExecutionReconciler(broker_adapter=None)
    
    call_count = 0
    async def mock_reconcile():
        nonlocal call_count
        call_count += 1
        return ReconciliationResult(is_matched=True)
        
    reconciler.reconcile = mock_reconcile
    
    async def mock_sleep(seconds):
        if call_count >= 2:
            raise asyncio.CancelledError()
            
    with patch("backend.execution.reconciler.asyncio.sleep", side_effect=mock_sleep):
        with pytest.raises(asyncio.CancelledError):
            await reconciler.run_periodic_reconciliation(interval_seconds=1)
            
    assert call_count == 2
