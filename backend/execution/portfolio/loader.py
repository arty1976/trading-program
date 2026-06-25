"""Fixture loader for portfolio state. No network calls.

Loads portfolio state from a JSON fixture file and validates it with
fail-closed semantics: negative positions or broken lineage raise
PortfolioStateLoadError before any downstream computation.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from backend.execution.portfolio.models import PortfolioState


KST = ZoneInfo("Asia/Seoul")


class PortfolioStateLoadError(RuntimeError):
    """Raised when portfolio state fixture cannot be loaded or validated."""


def load_portfolio_state_from_fixture(
    fixture_path: str | Path,
    *,
    as_of_date: date | None = None,
) -> PortfolioState:
    """Load portfolio state from a JSON fixture file.

    No network calls are made. The fixture is a local JSON file containing
    positions, cash, and lineage from the AI Decision stage.

    Fail-closed checks before Pydantic validation:
    - Negative position quantities raise PortfolioStateLoadError
    - Missing or invalid lineage raises PortfolioStateLoadError

    Args:
        fixture_path: Path to the JSON fixture file.
        as_of_date: Optional override for the as_of_date field.

    Returns:
        Validated PortfolioState instance.

    Raises:
        PortfolioStateLoadError: If the fixture cannot be loaded, parsed,
            or validated.
    """
    path = Path(fixture_path)
    if not path.is_file():
        raise PortfolioStateLoadError(f"Fixture file not found: {path}")

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PortfolioStateLoadError(
            f"Failed to read fixture file: {exc}"
        ) from exc

    if not isinstance(raw, dict):
        raise PortfolioStateLoadError("Fixture root must be a JSON object")

    if as_of_date is not None:
        raw["as_of_date"] = as_of_date.isoformat()

    _precheck_negative_positions(raw)
    _precheck_lineage(raw)

    try:
        state = PortfolioState.model_validate(raw)
    except ValidationError as exc:
        errors = exc.errors()
        first_msg = errors[0]["msg"] if errors else "unknown validation error"
        raise PortfolioStateLoadError(
            f"Portfolio state validation failed: {first_msg}"
        ) from exc

    return state


def _precheck_negative_positions(raw: dict[str, Any]) -> None:
    """Pre-check for negative positions before Pydantic validation (fail-closed)."""
    positions = raw.get("positions", [])
    if not isinstance(positions, list):
        return
    for pos in positions:
        if not isinstance(pos, dict):
            continue
        qty = pos.get("quantity")
        if isinstance(qty, (int, float)) and qty < 0:
            symbol = pos.get("symbol", "UNKNOWN")
            raise PortfolioStateLoadError(
                f"Negative position detected for {symbol}: quantity={qty}"
            )


def _precheck_lineage(raw: dict[str, Any]) -> None:
    """Pre-check for broken lineage before Pydantic validation (fail-closed)."""
    lineage = raw.get("lineage")
    if not isinstance(lineage, dict):
        raise PortfolioStateLoadError(
            "Portfolio state lineage is missing or not an object"
        )
    if not lineage.get("ai_decision_id"):
        raise PortfolioStateLoadError("Lineage ai_decision_id is missing")
    if not lineage.get("ai_decision_symbol"):
        raise PortfolioStateLoadError("Lineage ai_decision_symbol is missing")
    if not lineage.get("ai_decision_timestamp"):
        raise PortfolioStateLoadError("Lineage ai_decision_timestamp is missing")


class PortfolioStateFixtureLoader:
    """Fixture-based portfolio state loader.

    Never makes network calls. All state is loaded from a local JSON file.
    """

    def __init__(self, fixture_path: str | Path) -> None:
        self.fixture_path = Path(fixture_path)

    def load(self, *, as_of_date: date | None = None) -> PortfolioState:
        """Load portfolio state from the configured fixture path."""
        return load_portfolio_state_from_fixture(
            self.fixture_path,
            as_of_date=as_of_date,
        )
