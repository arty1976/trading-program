"""Fail-closed factor-engine and Qwen candidate boundaries for P5B universes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from backend.data.universe_models import (
    UNIVERSE_SCHEMA_VERSION,
    UniverseQualityStatus,
    UniverseSnapshot,
)


class UniverseUnusableError(RuntimeError):
    """Raised when a downstream consumer receives an unsafe universe."""


def assert_universe_usable_for_factor_engine(
    snapshot: UniverseSnapshot,
    *,
    trading_mode: str = "dry_run",
) -> None:
    _assert_usable(snapshot, trading_mode=trading_mode, consumer="factor_engine")


def assert_universe_usable_for_qwen_candidates(
    snapshot: UniverseSnapshot,
    *,
    trading_mode: str = "dry_run",
) -> None:
    _assert_usable(snapshot, trading_mode=trading_mode, consumer="qwen_candidates")


def assert_symbol_in_investable_universe(
    snapshot: UniverseSnapshot,
    symbol: str,
    *,
    consumer: str,
    trading_mode: str = "dry_run",
) -> None:
    _assert_usable(snapshot, trading_mode=trading_mode, consumer=consumer)
    if symbol not in snapshot.included_symbols:
        raise UniverseUnusableError(
            f"Symbol {symbol} is excluded from the PASS universe for {consumer}"
        )


def filter_factor_rows_to_universe(
    snapshot: UniverseSnapshot,
    rows: Sequence[Mapping[str, Any]],
    *,
    trading_mode: str = "dry_run",
) -> list[Mapping[str, Any]]:
    assert_universe_usable_for_factor_engine(snapshot, trading_mode=trading_mode)
    included = set(snapshot.included_symbols)
    return [row for row in rows if str(row.get("symbol")) in included]


def _assert_usable(
    snapshot: UniverseSnapshot,
    *,
    trading_mode: str,
    consumer: str,
) -> None:
    if snapshot.schema_version != UNIVERSE_SCHEMA_VERSION:
        raise UniverseUnusableError(f"Unsupported universe schema for {consumer}")
    if snapshot.quality_status is not UniverseQualityStatus.PASS:
        raise UniverseUnusableError(
            f"Universe status {snapshot.quality_status.value} is blocked for {consumer}"
        )
    if snapshot.warnings and trading_mode in {"live_approval", "live_auto"}:
        raise UniverseUnusableError(
            f"WARN universe is blocked in {trading_mode} for {consumer}"
        )
    if snapshot.errors:
        raise UniverseUnusableError(f"Universe errors are blocked for {consumer}")
    if not snapshot.included_symbols:
        raise UniverseUnusableError(f"Universe has no investable symbols for {consumer}")
