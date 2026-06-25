"""P3-T03 Deterministic factor calculator with lineage chain support.

Consumes collector fixture data and universe output to compute factor scores
(value, momentum, quality, low_volatility, liquidity, trading_value_flow).
No network calls. All computations are deterministic given identical fixture
inputs. Output includes lineage chain: collector_hash -> universe_hash ->
factor_hash. Fail-closed on insufficient data for any ticker.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from backend.data.collectors.base import (
    CollectorStatus,
    NormalizedCollectorResult,
)
from backend.data.factor_engine import FactorEngine, FactorInputError
from backend.data.factor_models import (
    FactorPolicy,
    FactorSnapshot,
)
from backend.data.universe_models import UniverseSnapshot

KST = ZoneInfo("Asia/Seoul")


class FactorCalculationError(RuntimeError):
    """Raised when factor calculation must fail closed."""


@dataclass(frozen=True)
class FactorLineage:
    """Lineage chain: collector_hash -> universe_hash -> factor_hash."""

    collector_hash: str
    universe_hash: str
    factor_hash: str
    universe_snapshot_id: str
    factor_snapshot_id: str


class FactorCalculator:
    """Deterministic factor calculator consuming collector fixtures and universe output.

    This module wraps the P5C FactorEngine and adds:
    - Explicit lineage chain (collector_hash -> universe_hash -> factor_hash)
    - Network call verification on all inputs
    - Fail-closed input validation for collector status and errors
    - Convenience methods for lineage extraction

    No network calls are made. All computations are deterministic given
    identical fixture inputs (the output_fingerprint is stable across runs
    because it is derived from scores and evidence, not from random IDs).
    """

    def __init__(self, policy: FactorPolicy | None = None) -> None:
        self.policy = policy or FactorPolicy()
        self._engine = FactorEngine(policy=self.policy)

    def calculate(
        self,
        *,
        universe: UniverseSnapshot,
        daily_prices: NormalizedCollectorResult,
        financials: NormalizedCollectorResult,
        price_history: list[dict[str, Any]],
        factor_inputs: list[dict[str, Any]],
        market_regime_inputs: dict[str, Any],
        as_of_date: date,
        now: datetime | None = None,
        trading_mode: str = "dry_run",
    ) -> FactorSnapshot:
        """Calculate factor scores and produce a FactorSnapshot.

        Args:
            universe: PASS universe snapshot from P5B.
            daily_prices: Normalized collector result for daily prices.
            financials: Normalized collector result for financial statements.
            price_history: Historical price data for momentum/volatility.
            factor_inputs: Per-symbol inputs (market_cap, foreign_net_buy, etc.).
            market_regime_inputs: Market-wide regime inputs.
            as_of_date: Target calculation date.
            now: Optional timestamp override for deterministic testing.
            trading_mode: Current trading mode.

        Returns:
            FactorSnapshot with complete lineage metadata.

        Raises:
            FactorCalculationError: If any input is insufficient or invalid.
        """
        self._assert_no_network_calls(daily_prices, financials)
        self._assert_collector_pass(daily_prices, "daily_prices")
        self._assert_collector_pass(financials, "financials")

        try:
            snapshot = self._engine.build(
                universe=universe,
                daily_prices=daily_prices,
                financials=financials,
                price_history=price_history,
                factor_inputs=factor_inputs,
                market_regime_inputs=market_regime_inputs,
                as_of_date=as_of_date,
                now=now,
                trading_mode=trading_mode,
            )
        except FactorInputError as exc:
            raise FactorCalculationError(
                f"Factor calculation failed closed: {exc}"
            ) from exc
        except Exception as exc:
            raise FactorCalculationError(
                f"Unexpected error during factor calculation: "
                f"{type(exc).__name__}: {exc}"
            ) from exc

        return snapshot

    def get_lineage(
        self,
        snapshot: FactorSnapshot,
        universe: UniverseSnapshot,
        daily_prices: NormalizedCollectorResult,
        financials: NormalizedCollectorResult,
    ) -> FactorLineage:
        """Extract the lineage chain from a factor snapshot and its inputs.

        Returns a FactorLineage containing:
        - collector_hash: SHA-256 hash of collector output fingerprints
        - universe_hash: Universe snapshot output fingerprint
        - factor_hash: Factor snapshot output fingerprint
        """
        return FactorLineage(
            collector_hash=self._compute_collector_hash(daily_prices, financials),
            universe_hash=universe.output_fingerprint,
            factor_hash=snapshot.output_fingerprint,
            universe_snapshot_id=universe.snapshot_id,
            factor_snapshot_id=snapshot.snapshot_id,
        )

    def calculate_with_lineage(
        self,
        *,
        universe: UniverseSnapshot,
        daily_prices: NormalizedCollectorResult,
        financials: NormalizedCollectorResult,
        price_history: list[dict[str, Any]],
        factor_inputs: list[dict[str, Any]],
        market_regime_inputs: dict[str, Any],
        as_of_date: date,
        now: datetime | None = None,
        trading_mode: str = "dry_run",
    ) -> tuple[FactorSnapshot, FactorLineage]:
        """Calculate factor scores and return both snapshot and lineage chain."""
        snapshot = self.calculate(
            universe=universe,
            daily_prices=daily_prices,
            financials=financials,
            price_history=price_history,
            factor_inputs=factor_inputs,
            market_regime_inputs=market_regime_inputs,
            as_of_date=as_of_date,
            now=now,
            trading_mode=trading_mode,
        )
        lineage = self.get_lineage(
            snapshot=snapshot,
            universe=universe,
            daily_prices=daily_prices,
            financials=financials,
        )
        return snapshot, lineage

    @staticmethod
    def _assert_no_network_calls(
        daily_prices: NormalizedCollectorResult,
        financials: NormalizedCollectorResult,
    ) -> None:
        if daily_prices.network_calls > 0:
            raise FactorCalculationError(
                f"Network calls detected in daily_prices collector: "
                f"{daily_prices.network_calls}"
            )
        if financials.network_calls > 0:
            raise FactorCalculationError(
                f"Network calls detected in financials collector: "
                f"{financials.network_calls}"
            )

    @staticmethod
    def _assert_collector_pass(
        result: NormalizedCollectorResult,
        label: str,
    ) -> None:
        if result.status is not CollectorStatus.PASS:
            raise FactorCalculationError(
                f"Collector {label} status is not PASS: {result.status}"
            )
        if result.errors:
            raise FactorCalculationError(
                f"Collector {label} contains errors: {result.errors}"
            )

    @staticmethod
    def _compute_collector_hash(
        daily_prices: NormalizedCollectorResult,
        financials: NormalizedCollectorResult,
    ) -> str:
        """Compute a deterministic hash from collector output fingerprints."""
        payload = {
            "daily_prices_fingerprint": daily_prices.output_fingerprint,
            "financials_fingerprint": financials.output_fingerprint,
            "daily_prices_collector": daily_prices.collector_name.value,
            "financials_collector": financials.collector_name.value,
        }
        canonical = json.dumps(
            payload,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
