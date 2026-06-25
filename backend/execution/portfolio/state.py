"""Portfolio state management with fail-closed validation.

Provides a manager class that loads, validates, and exposes portfolio
state. No network calls are made; all state comes from fixtures.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from backend.execution.portfolio.loader import (
    PortfolioStateLoadError,
    load_portfolio_state_from_fixture,
)
from backend.execution.portfolio.models import (
    PortfolioPosition,
    PortfolioState,
    PortfolioStateLineage,
    PortfolioStateStatus,
)


class PortfolioStateError(RuntimeError):
    """Raised when portfolio state validation fails in fail-closed mode."""


class PortfolioStateManager:
    """Manages portfolio state with fail-closed validation.

    No network calls. All state is loaded from fixtures.

    Fail-closed conditions:
    - Any position has negative quantity → PortfolioStateError
    - Lineage is broken (missing required fields) → PortfolioStateError
    - State status is FAIL → PortfolioStateError
    """

    def __init__(self, fixture_path: str | Path | None = None) -> None:
        self.fixture_path = Path(fixture_path) if fixture_path else None
        self._state: PortfolioState | None = None

    def load_state(self, *, as_of_date: date | None = None) -> PortfolioState:
        """Load portfolio state from fixture.

        Raises PortfolioStateError on any failure (fail-closed).
        """
        if self.fixture_path is None:
            raise PortfolioStateError("No fixture path configured")

        try:
            self._state = load_portfolio_state_from_fixture(
                self.fixture_path,
                as_of_date=as_of_date,
            )
        except PortfolioStateLoadError as exc:
            raise PortfolioStateError(str(exc)) from exc

        self.validate_state(self._state)
        return self._state

    def get_state(self) -> PortfolioState:
        """Return the currently loaded state.

        Raises PortfolioStateError if state has not been loaded.
        """
        if self._state is None:
            raise PortfolioStateError("Portfolio state has not been loaded")
        return self._state

    @staticmethod
    def validate_state(state: PortfolioState) -> None:
        """Validate portfolio state with fail-closed checks.

        Raises PortfolioStateError if:
        - State status is FAIL
        - Any position has negative quantity
        - Lineage is broken (missing required fields)
        """
        if state.status is PortfolioStateStatus.FAIL:
            raise PortfolioStateError(
                f"Portfolio state is FAIL: {state.errors}"
            )

        for position in state.positions:
            if position.quantity < 0:
                raise PortfolioStateError(
                    f"Negative position detected for {position.symbol}: "
                    f"quantity={position.quantity}"
                )

        lineage = state.lineage
        if not lineage.ai_decision_id:
            raise PortfolioStateError(
                "Broken lineage: ai_decision_id is missing"
            )
        if not lineage.ai_decision_symbol:
            raise PortfolioStateError(
                "Broken lineage: ai_decision_symbol is missing"
            )
        if not lineage.ai_decision_timestamp:
            raise PortfolioStateError(
                "Broken lineage: ai_decision_timestamp is missing"
            )

    def get_position(self, symbol: str) -> PortfolioPosition | None:
        """Get position for a specific symbol.

        Returns None if the symbol is not held.
        Raises PortfolioStateError if state has not been loaded.
        """
        if self._state is None:
            raise PortfolioStateError("Portfolio state has not been loaded")
        return self._state.position_by_symbol.get(symbol)

    def get_current_weight(self, symbol: str) -> float:
        """Get current weight for a symbol.

        Returns 0.0 if the symbol is not held.
        Raises PortfolioStateError if state has not been loaded.
        """
        position = self.get_position(symbol)
        if position is None:
            return 0.0
        return float(position.current_weight)
