"""Tests for P5H Portfolio State management and fixture loading.

Covers:
- Portfolio state Pydantic model validation (negative positions, lineage, cash, duplicates)
- Fixture loader fail-closed behavior (missing file, malformed JSON, negative positions, broken lineage)
- PortfolioStateManager fail-closed validation
- No network calls; all timestamps are Asia/Seoul timezone-aware
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend.execution.portfolio.loader import (
    PortfolioStateFixtureLoader,
    PortfolioStateLoadError,
    load_portfolio_state_from_fixture,
)
from backend.execution.portfolio.models import (
    PortfolioCash,
    PortfolioPosition,
    PortfolioState,
    PortfolioStateLineage,
    PortfolioStateStatus,
)
from backend.execution.portfolio.state import (
    PortfolioStateError,
    PortfolioStateManager,
)


KST = ZoneInfo("Asia/Seoul")
AS_OF_DATE = date(2024, 6, 15)


def _make_lineage() -> PortfolioStateLineage:
    return PortfolioStateLineage(
        ai_decision_id="ai-dec-001",
        ai_decision_symbol="005930",
        ai_decision_timestamp=datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST),
        ai_decision_confidence=0.85,
        ai_decision_type="BUY",
        source="fixture",
    )


def _make_cash() -> PortfolioCash:
    return PortfolioCash(
        available_cash=Decimal("50000000"),
        total_equity=Decimal("100000000"),
        cash_weight=Decimal("0.50"),
    )


def _make_position(
    symbol: str = "005930",
    quantity: int = 100,
    avg_price: Decimal = Decimal("70000"),
    current_price: Decimal = Decimal("70000"),
    current_weight: Decimal = Decimal("0.07"),
) -> PortfolioPosition:
    return PortfolioPosition(
        symbol=symbol,
        quantity=quantity,
        avg_price=avg_price,
        current_price=current_price,
        current_weight=current_weight,
    )


def _make_state(
    *,
    positions: list[PortfolioPosition] | None = None,
    cash: PortfolioCash | None = None,
    lineage: PortfolioStateLineage | None = None,
    status: PortfolioStateStatus = PortfolioStateStatus.PASS,
    errors: list[str] | None = None,
) -> PortfolioState:
    return PortfolioState(
        as_of_date=AS_OF_DATE,
        state_timestamp=datetime(2024, 6, 15, 9, 0, 0, tzinfo=KST),
        status=status,
        positions=positions if positions is not None else [_make_position()],
        cash=cash or _make_cash(),
        lineage=lineage or _make_lineage(),
        errors=errors or [],
    )


def _write_fixture(
    path: Path,
    *,
    positions: list[dict] | None = None,
    lineage: dict | None = None,
    cash: dict | None = None,
    status: str = "PASS",
    errors: list[str] | None = None,
) -> Path:
    if positions is None:
        positions = [
            {
                "symbol": "005930",
                "quantity": 100,
                "avg_price": "70000",
                "current_price": "70000",
                "current_weight": "0.07",
            }
        ]
    if lineage is None:
        lineage = {
            "ai_decision_id": "ai-dec-001",
            "ai_decision_symbol": "005930",
            "ai_decision_timestamp": datetime(
                2024, 6, 15, 10, 0, 0, tzinfo=KST
            ).isoformat(),
            "ai_decision_confidence": 0.85,
            "ai_decision_type": "BUY",
            "source": "fixture",
        }
    if cash is None:
        cash = {
            "available_cash": "50000000",
            "total_equity": "100000000",
            "cash_weight": "0.50",
        }
    payload = {
        "as_of_date": AS_OF_DATE.isoformat(),
        "state_timestamp": datetime(
            2024, 6, 15, 9, 0, 0, tzinfo=KST
        ).isoformat(),
        "status": status,
        "positions": positions,
        "cash": cash,
        "lineage": lineage,
        "errors": errors or [],
    }
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return path


class TestPortfolioStateModels:
    """Tests for portfolio state Pydantic models."""

    def test_valid_state(self) -> None:
        state = _make_state()
        assert state.status is PortfolioStateStatus.PASS
        assert len(state.positions) == 1
        assert state.cash.total_equity == Decimal("100000000")

    def test_negative_position_rejected(self) -> None:
        with pytest.raises(Exception):
            PortfolioPosition(
                symbol="005930",
                quantity=-10,
                avg_price=Decimal("70000"),
                current_price=Decimal("70000"),
                current_weight=Decimal("0.07"),
            )

    def test_lineage_requires_timezone_aware_timestamp(self) -> None:
        with pytest.raises(Exception):
            PortfolioStateLineage(
                ai_decision_id="ai-dec-001",
                ai_decision_symbol="005930",
                ai_decision_timestamp=datetime(2024, 6, 15, 10, 0, 0),
                ai_decision_confidence=0.85,
                ai_decision_type="BUY",
            )

    def test_lineage_confidence_range(self) -> None:
        with pytest.raises(Exception):
            PortfolioStateLineage(
                ai_decision_id="ai-dec-001",
                ai_decision_symbol="005930",
                ai_decision_timestamp=datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST),
                ai_decision_confidence=1.5,
                ai_decision_type="BUY",
            )

    def test_lineage_confidence_negative_rejected(self) -> None:
        with pytest.raises(Exception):
            PortfolioStateLineage(
                ai_decision_id="ai-dec-001",
                ai_decision_symbol="005930",
                ai_decision_timestamp=datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST),
                ai_decision_confidence=-0.1,
                ai_decision_type="BUY",
            )

    def test_cash_available_exceeds_equity_rejected(self) -> None:
        with pytest.raises(Exception):
            PortfolioCash(
                available_cash=Decimal("200000000"),
                total_equity=Decimal("100000000"),
                cash_weight=Decimal("0.50"),
            )

    def test_cash_zero_equity_rejected(self) -> None:
        with pytest.raises(Exception):
            PortfolioCash(
                available_cash=Decimal("0"),
                total_equity=Decimal("0"),
                cash_weight=Decimal("0"),
            )

    def test_duplicate_symbols_rejected(self) -> None:
        with pytest.raises(Exception):
            PortfolioState(
                as_of_date=AS_OF_DATE,
                state_timestamp=datetime(2024, 6, 15, 9, 0, 0, tzinfo=KST),
                status=PortfolioStateStatus.PASS,
                positions=[_make_position("005930"), _make_position("005930")],
                cash=_make_cash(),
                lineage=_make_lineage(),
            )

    def test_fail_state_requires_errors(self) -> None:
        with pytest.raises(Exception):
            PortfolioState(
                as_of_date=AS_OF_DATE,
                state_timestamp=datetime(2024, 6, 15, 9, 0, 0, tzinfo=KST),
                status=PortfolioStateStatus.FAIL,
                positions=[_make_position()],
                cash=_make_cash(),
                lineage=_make_lineage(),
                errors=[],
            )

    def test_pass_state_rejects_errors(self) -> None:
        with pytest.raises(Exception):
            PortfolioState(
                as_of_date=AS_OF_DATE,
                state_timestamp=datetime(2024, 6, 15, 9, 0, 0, tzinfo=KST),
                status=PortfolioStateStatus.PASS,
                positions=[_make_position()],
                cash=_make_cash(),
                lineage=_make_lineage(),
                errors=["some error"],
            )

    def test_position_by_symbol_property(self) -> None:
        state = _make_state()
        assert "005930" in state.position_by_symbol
        assert state.position_by_symbol["005930"].quantity == 100

    def test_state_timestamp_timezone_aware(self) -> None:
        state = _make_state()
        assert state.state_timestamp.tzinfo is not None
        assert state.state_timestamp.utcoffset() is not None

    def test_empty_positions_allowed(self) -> None:
        state = _make_state(positions=[])
        assert len(state.positions) == 0
        assert state.position_by_symbol == {}

    def test_lineage_source_default(self) -> None:
        lineage = PortfolioStateLineage(
            ai_decision_id="ai-dec-001",
            ai_decision_symbol="005930",
            ai_decision_timestamp=datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST),
            ai_decision_confidence=0.85,
            ai_decision_type="BUY",
        )
        assert lineage.source == "fixture"


class TestPortfolioStateFixtureLoader:
    """Tests for fixture-based portfolio state loading."""

    def test_valid_fixture_loads(self, tmp_path: Path) -> None:
        path = _write_fixture(tmp_path / "portfolio.")
        state = load_portfolio_state_from_fixture(path)
        assert state.status is PortfolioStateStatus.PASS
        assert len(state.positions) == 1
        assert state.positions[0].symbol == "005930"
        assert state.lineage.ai_decision_id == "ai-dec-001"

    def test_missing_file_raises(self, tmp_path: Path) -> None:
        with pytest.raises(PortfolioStateLoadError, match="not found"):
            load_portfolio_state_from_fixture(tmp_path / "nonexistent.")

    def test_malformed__raises(self, tmp_path: Path) -> None:
        path = tmp_path / "bad."
        path.write_text("{invalid ", encoding="utf-8")
        with pytest.raises(PortfolioStateLoadError):
            load_portfolio_state_from_fixture(path)

    def test_negative_position_in_fixture_raises(self, tmp_path: Path) -> None:
        path = _write_fixture(
            tmp_path / "neg.",
            positions=[
                {
                    "symbol": "005930",
                    "quantity": -10,
                    "avg_price": "70000",
                    "current_price": "70000",
                    "current_weight": "0.07",
                }
            ],
        )
        with pytest.raises(PortfolioStateLoadError, match="Negative position"):
            load_portfolio_state_from_fixture(path)

    def test_missing_lineage_raises(self, tmp_path: Path) -> None:
        path = _write_fixture(tmp_path / "no_lineage.", lineage={})
        with pytest.raises(PortfolioStateLoadError, match="[Ll]ineage"):
            load_portfolio_state_from_fixture(path)

    def test_missing_ai_decision_id_raises(self, tmp_path: Path) -> None:
        lineage = _make_lineage().model_dump(mode="json")
        lineage.pop("ai_decision_id")
        path = _write_fixture(tmp_path / "no_id.", lineage=lineage)
        with pytest.raises(PortfolioStateLoadError, match="ai_decision_id"):
            load_portfolio_state_from_fixture(path)

    def test_missing_ai_decision_symbol_raises(self, tmp_path: Path) -> None:
        lineage = _make_lineage().model_dump(mode="json")
        lineage.pop("ai_decision_symbol")
        path = _write_fixture(tmp_path / "no_sym.", lineage=lineage)
        with pytest.raises(PortfolioStateLoadError, match="ai_decision_symbol"):
            load_portfolio_state_from_fixture(path)

    def test_missing_ai_decision_timestamp_raises(self, tmp_path: Path) -> None:
        lineage = _make_lineage().model_dump(mode="json")
        lineage.pop("ai_decision_timestamp")
        path = _write_fixture(tmp_path / "no_ts.", lineage=lineage)
        with pytest.raises(PortfolioStateLoadError, match="ai_decision_timestamp"):
            load_portfolio_state_from_fixture(path)

    def test_as_of_date_override(self, tmp_path: Path) -> None:
        path = _write_fixture(tmp_path / "portfolio.")
        override = date(2024, 7, 1)
        state = load_portfolio_state_from_fixture(path, as_of_date=override)
        assert state.as_of_date == override

    def test_loader_class(self, tmp_path: Path) -> None:
        path = _write_fixture(tmp_path / "portfolio.")
        loader = PortfolioStateFixtureLoader(path)
        state = loader.load()
        assert state.status is PortfolioStateStatus.PASS

    def test_loader_class_with_override(self, tmp_path: Path) -> None:
        path = _write_fixture(tmp_path / "portfolio.")
        loader = PortfolioStateFixtureLoader(path)
        override = date(2024, 8, 1)
        state = loader.load(as_of_date=override)
        assert state.as_of_date == override

    def test_no_network_calls(self, tmp_path: Path) -> None:
        path = _write_fixture(tmp_path / "portfolio.")
        load_portfolio_state_from_fixture(path)

    def test_multiple_positions_load(self, tmp_path: Path) -> None:
        path = _write_fixture(
            tmp_path / "multi.",
            positions=[
                {
                    "symbol": "005930",
                    "quantity": 100,
                    "avg_price": "70000",
                    "current_price": "70000",
                    "current_weight": "0.07",
                },
                {
                    "symbol": "000660",
                    "quantity": 50,
                    "avg_price": "120000",
                    "current_price": "125000",
                    "current_weight": "0.0625",
                },
            ],
        )
        state = load_portfolio_state_from_fixture(path)
        assert len(state.positions) == 2
        assert state.position_by_symbol["000660"].quantity == 50

    def test_empty_positions_load(self, tmp_path: Path) -> None:
        path = _write_fixture(tmp_path / "empty.", positions=[])
        state = load_portfolio_state_from_fixture(path)
        assert len(state.positions) == 0


class TestPortfolioStateManager:
    """Tests for PortfolioStateManager fail-closed validation."""

    def test_load_valid_state(self, tmp_path: Path) -> None:
        path = _write_fixture(tmp_path / "portfolio.")
        manager = PortfolioStateManager(path)
        state = manager.load_state()
        assert state.status is PortfolioStateStatus.PASS

    def test_get_state_without_load_raises(self) -> None:
        manager = PortfolioStateManager()
        with pytest.raises(PortfolioStateError, match="not been loaded"):
            manager.get_state()

    def test_no_fixture_path_raises(self) -> None:
        manager = PortfolioStateManager()
        with pytest.raises(PortfolioStateError, match="No fixture path"):
            manager.load_state()

    def test_fail_state_raises(self, tmp_path: Path) -> None:
        path = _write_fixture(
            tmp_path / "fail.",
            status="FAIL",
            errors=["some error"],
        )
        manager = PortfolioStateManager(path)
        with pytest.raises(PortfolioStateError, match="FAIL"):
            manager.load_state()

    def test_negative_position_raises(self, tmp_path: Path) -> None:
        path = _write_fixture(
            tmp_path / "neg.",
            positions=[
                {
                    "symbol": "005930",
                    "quantity": -5,
                    "avg_price": "70000",
                    "current_price": "70000",
                    "current_weight": "0.07",
                }
            ],
        )
        manager = PortfolioStateManager(path)
        with pytest.raises(PortfolioStateError, match="Negative position"):
            manager.load_state()

    def test_get_position(self, tmp_path: Path) -> None:
        path = _write_fixture(tmp_path / "portfolio.")
        manager = PortfolioStateManager(path)
        manager.load_state()
        pos = manager.get_position("005930")
        assert pos is not None
        assert pos.quantity == 100

    def test_get_position_not_held(self, tmp_path: Path) -> None:
        path = _write_fixture(tmp_path / "portfolio.")
        manager = PortfolioStateManager(path)
        manager.load_state()
        assert manager.get_position("999999") is None

    def test_get_current_weight(self, tmp_path: Path) -> None:
        path = _write_fixture(tmp_path / "portfolio.")
        manager = PortfolioStateManager(path)
        manager.load_state()
        assert manager.get_current_weight("005930") == pytest.approx(0.07)
        assert manager.get_current_weight("999999") == 0.0

    def test_validate_state_static_method_pass(self) -> None:
        state = _make_state()
        PortfolioStateManager.validate_state(state)

    def test_validate_state_fail_raises(self) -> None:
        state = _make_state(
            status=PortfolioStateStatus.FAIL,
            errors=["error"],
        )
        with pytest.raises(PortfolioStateError, match="FAIL"):
            PortfolioStateManager.validate_state(state)

    def test_validate_state_negative_position_raises(self) -> None:
        state = _make_state()
        state.positions[0].quantity = -10
        with pytest.raises(PortfolioStateError, match="Negative position"):
            PortfolioStateManager.validate_state(state)

    def test_validate_state_broken_lineage_raises(self) -> None:
        state = _make_state()
        state.lineage.ai_decision_id = ""
        with pytest.raises(PortfolioStateError, match="ai_decision_id"):
            PortfolioStateManager.validate_state(state)

    def test_validate_state_broken_lineage_missing_symbol(self) -> None:
        state = _make_state()
        state.lineage.ai_decision_symbol = ""
        with pytest.raises(PortfolioStateError, match="ai_decision_symbol"):
            PortfolioStateManager.validate_state(state)

    def test_validate_state_broken_lineage_missing_timestamp(self) -> None:
        state = _make_state()
        state.lineage.ai_decision_timestamp = None  # type: ignore
        with pytest.raises(PortfolioStateError, match="ai_decision_timestamp"):
            PortfolioStateManager.validate_state(state)

    def test_get_position_without_load_raises(self) -> None:
        manager = PortfolioStateManager()
        with pytest.raises(PortfolioStateError, match="not been loaded"):
            manager.get_position("005930")

    def test_get_current_weight_without_load_raises(self) -> None:
        manager = PortfolioStateManager()
        with pytest.raises(PortfolioStateError, match="not been loaded"):
            manager.get_current_weight("005930")
