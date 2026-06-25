"""Fail-closed NO_TRADE collector wrapper for P5A collector contract.

Wraps the fixture-based collector to emit NO_TRADE signals when fixture
data is missing or malformed, rather than substituting random/default values.

Safety principles:
- network_calls is always 0 (no network access)
- Missing or malformed fixtures produce NO_TRADE, never random data
- Lineage metadata is preserved for downstream chain validation
- All errors are logged and propagated via the result signal
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from backend.data.collectors.base import (
    CollectorMode,
    CollectorName,
    CollectorSchemaError,
    NormalizedCollectorResult,
)
from backend.data.collectors.fixture_loader import replay_collector_fixture
from backend.logging_utils import get_logger

logger = get_logger(__name__)

KST = ZoneInfo("Asia/Seoul")


class NoTradeCollectorResult(BaseModel):
    """Result wrapper that includes NO_TRADE signal for fail-closed scenarios.

    When fixture data is missing or malformed, signal is set to 'NO_TRADE'
    and result is None. This ensures downstream stages receive a clear
    fail-closed indicator rather than random or default substituted values.
    """

    model_config = ConfigDict(extra="forbid")

    result: NormalizedCollectorResult | None = None
    signal: str = Field(pattern=r"^(VALID|NO_TRADE)$")
    reason: str | None = None
    collector_name: CollectorName
    fixture_path: str | None = None
    network_calls: int = Field(default=0, ge=0)


def safe_collect_from_fixture(
    collector_name: CollectorName | str,
    fixture_path: str | Path,
    *,
    target_date: date | None = None,
    symbol: str | None = None,
    now: datetime | None = None,
) -> NoTradeCollectorResult:
    """Safely collect from fixture with NO_TRADE on failure.

    If fixture data is missing or malformed, returns a NO_TRADE signal
    rather than raising an exception or substituting random/default values.

    Args:
        collector_name: The collector name (e.g., CollectorName.KRX_DAILY).
        fixture_path: Path to the fixture JSON file.
        target_date: Optional target date for filtering daily price records.
        symbol: Optional symbol for filtering records.
        now: Optional timestamp override for deterministic testing.

    Returns:
        NoTradeCollectorResult with signal='VALID' on success,
        or signal='NO_TRADE' on failure (missing/malformed fixture).
    """
    name = CollectorName(collector_name)
    path_str = str(fixture_path)
    created_at = (now or datetime.now(KST)).astimezone(KST)

    try:
        result = replay_collector_fixture(
            name,
            fixture_path,
            mode=CollectorMode.FIXTURE,
            target_date=target_date,
            symbol=symbol,
            now=now,
        )
        return NoTradeCollectorResult(
            result=result,
            signal="VALID",
            collector_name=name,
            fixture_path=path_str,
            network_calls=0,
        )
    except CollectorSchemaError as exc:
        logger.warning(
            "Collector fixture schema error for %s: %s",
            name.value,
            exc,
        )
        return _no_trade_result(
            collector_name=name,
            fixture_path=path_str,
            reason=f"Fixture data missing or malformed: {exc}",
        )
    except FileNotFoundError as exc:
        logger.warning(
            "Collector fixture file not found for %s at %s: %s",
            name.value,
            path_str,
            exc,
        )
        return _no_trade_result(
            collector_name=name,
            fixture_path=path_str,
            reason=f"Fixture file not found: {exc}",
        )
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning(
            "Collector fixture parse error for %s: %s",
            name.value,
            exc,
        )
        return _no_trade_result(
            collector_name=name,
            fixture_path=path_str,
            reason=f"Fixture data invalid: {type(exc).__name__}: {exc}",
        )
    except Exception as exc:
        logger.error(
            "Unexpected collector failure for %s: %s: %s",
            name.value,
            type(exc).__name__,
            exc,
        )
        return _no_trade_result(
            collector_name=name,
            fixture_path=path_str,
            reason=f"Unexpected collector failure: {type(exc).__name__}",
        )


def _no_trade_result(
    *,
    collector_name: CollectorName,
    fixture_path: str,
    reason: str,
) -> NoTradeCollectorResult:
    """Create a NO_TRADE result for fail-closed scenarios.

    Never substitutes random or default values. The result field is None
    to ensure downstream stages cannot accidentally use invalid data.
    """
    return NoTradeCollectorResult(
        result=None,
        signal="NO_TRADE",
        reason=reason,
        collector_name=collector_name,
        fixture_path=fixture_path,
        network_calls=0,
    )
