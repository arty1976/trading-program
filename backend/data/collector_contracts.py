"""Fail-closed boundaries before normalized collector output reaches consumers."""

from __future__ import annotations

from backend.data.collectors.base import (
    SUPPORTED_SCHEMA_VERSION,
    CollectorStatus,
    NormalizedCollectorResult,
)


_SIMULATED_MODES = {"dry_run", "paper_trading"}


class CollectorResultUnusableError(RuntimeError):
    """Raised when normalized data is unsafe for a downstream consumer."""


def assert_collector_result_usable_for_universe(
    result: NormalizedCollectorResult,
    *,
    trading_mode: str = "dry_run",
) -> None:
    _assert_usable(result, trading_mode=trading_mode, consumer="universe")


def assert_collector_result_usable_for_factor_engine(
    result: NormalizedCollectorResult,
    *,
    trading_mode: str = "dry_run",
) -> None:
    _assert_usable(result, trading_mode=trading_mode, consumer="factor_engine")


def _assert_usable(
    result: NormalizedCollectorResult,
    *,
    trading_mode: str,
    consumer: str,
) -> None:
    if result.status is not CollectorStatus.PASS:
        raise CollectorResultUnusableError(
            f"Collector result status is not PASS for {consumer}"
        )
    if not result.records:
        raise CollectorResultUnusableError(
            f"Collector result has no records for {consumer}"
        )
    if result.is_stale:
        raise CollectorResultUnusableError(
            f"Stale collector result is blocked for {consumer}"
        )
    if result.schema_version != SUPPORTED_SCHEMA_VERSION:
        raise CollectorResultUnusableError(
            f"Collector schema version is unsupported for {consumer}"
        )
    if result.errors:
        raise CollectorResultUnusableError(
            f"Collector result contains errors for {consumer}"
        )
    if result.warnings and trading_mode not in _SIMULATED_MODES:
        raise CollectorResultUnusableError(
            f"Collector warnings are blocked in {trading_mode} for {consumer}"
        )
