"""Fail-closed Qwen candidate boundary for P5C factor snapshots."""

from __future__ import annotations

from backend.data.factor_models import (
    FACTOR_SCHEMA_VERSION,
    FactorQualityStatus,
    FactorSnapshot,
    MarketRegime,
)
from backend.data.universe_contracts import assert_universe_usable_for_qwen_candidates
from backend.data.universe_models import UniverseSnapshot


class FactorUnusableError(RuntimeError):
    """Raised when a downstream consumer receives an unsafe factor snapshot."""


def assert_factor_snapshot_usable_for_qwen_candidates(
    snapshot: FactorSnapshot,
    *,
    universe: UniverseSnapshot | None = None,
    trading_mode: str = "dry_run",
    allow_crisis_regime: bool = False,
) -> None:
    if snapshot.schema_version != FACTOR_SCHEMA_VERSION:
        raise FactorUnusableError("Unsupported factor snapshot schema")
    if snapshot.quality_status is not FactorQualityStatus.PASS:
        raise FactorUnusableError(
            f"Factor status {snapshot.quality_status.value} blocks Qwen candidates"
        )
    if snapshot.errors:
        raise FactorUnusableError("Factor snapshot errors block Qwen candidates")
    if snapshot.warnings and trading_mode in {"live_approval", "live_auto"}:
        raise FactorUnusableError(
            f"Factor warnings block Qwen candidates in {trading_mode}"
        )
    if not snapshot.candidates:
        raise FactorUnusableError("No factor candidates are available")
    if (
        snapshot.market_regime.regime is MarketRegime.CRISIS
        and trading_mode in {"live_approval", "live_auto"}
        and not allow_crisis_regime
    ):
        raise FactorUnusableError("CRISIS market regime blocks live Qwen candidates")
    if universe is not None:
        assert_universe_usable_for_qwen_candidates(
            universe,
            trading_mode=trading_mode,
        )
        if universe.snapshot_id != snapshot.universe_snapshot_id:
            raise FactorUnusableError("Factor snapshot universe id mismatch")
        if universe.output_fingerprint != snapshot.universe_output_fingerprint:
            raise FactorUnusableError("Factor snapshot universe fingerprint mismatch")


def assert_symbol_has_factor_evidence(
    snapshot: FactorSnapshot,
    symbol: str,
    *,
    universe: UniverseSnapshot | None = None,
    trading_mode: str = "dry_run",
) -> None:
    assert_factor_snapshot_usable_for_qwen_candidates(
        snapshot,
        universe=universe,
        trading_mode=trading_mode,
    )
    if symbol not in {candidate.symbol for candidate in snapshot.candidates}:
        raise FactorUnusableError(f"Symbol {symbol} has no factor evidence")


def qwen_candidate_evidence_payload(
    snapshot: FactorSnapshot,
    *,
    universe: UniverseSnapshot | None = None,
    trading_mode: str = "dry_run",
) -> list[dict[str, object]]:
    assert_factor_snapshot_usable_for_qwen_candidates(
        snapshot,
        universe=universe,
        trading_mode=trading_mode,
    )
    return [candidate.model_dump(mode="json") for candidate in snapshot.candidates]
