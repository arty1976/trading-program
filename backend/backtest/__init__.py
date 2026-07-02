"""Deterministic, fixture-only P8H backtesting and P8J robustness framework."""

from backend.backtest.engine import BacktestEngine, load_backtest_inputs
from backend.backtest.models import (
    BacktestConfig,
    BacktestResult,
    BacktestStatus,
    DailyBar,
    DailyLedgerSnapshot,
    TradeRecord,
)
from backend.backtest.synthetic_data import (
    RegimeSegment,
    SyntheticDataConfig,
    SyntheticDataset,
    SyntheticRegime,
    generate_synthetic_dataset,
    synthetic_data_config_fingerprint,
)
from backend.backtest.walkforward_models import (
    RobustnessThresholds,
    SensitivityAxis,
    SensitivityPoint,
    SplitMetrics,
    SplitMode,
    WalkForwardConfig,
    WalkForwardEvidence,
    WalkForwardSplit,
    WalkForwardStatus,
    assert_walkforward_safe,
    walkforward_config_fingerprint,
    walkforward_evidence_fingerprint,
)
from backend.backtest.walkforward_engine import (
    WalkForwardBuildError,
    compute_split_ranges,
    run_walk_forward,
)
from backend.backtest.sensitivity import (
    judge_axis_fragile,
    run_sensitivity_axis,
)
from backend.backtest.walkforward_report import (
    export_walkforward_json,
    render_walkforward_markdown,
)
from backend.backtest.walkforward_manifest import (
    WalkForwardManifestError,
    write_walkforward_manifest,
)

__all__ = [
    "BacktestConfig",
    "BacktestEngine",
    "BacktestResult",
    "BacktestStatus",
    "DailyBar",
    "DailyLedgerSnapshot",
    "TradeRecord",
    "load_backtest_inputs",
    # P8J synthetic data + walk-forward robustness
    "RegimeSegment",
    "SyntheticDataConfig",
    "SyntheticDataset",
    "SyntheticRegime",
    "generate_synthetic_dataset",
    "synthetic_data_config_fingerprint",
    "RobustnessThresholds",
    "SensitivityAxis",
    "SensitivityPoint",
    "SplitMetrics",
    "SplitMode",
    "WalkForwardConfig",
    "WalkForwardEvidence",
    "WalkForwardSplit",
    "WalkForwardStatus",
    "assert_walkforward_safe",
    "walkforward_config_fingerprint",
    "walkforward_evidence_fingerprint",
    "WalkForwardBuildError",
    "compute_split_ranges",
    "run_walk_forward",
    "judge_axis_fragile",
    "run_sensitivity_axis",
    "export_walkforward_json",
    "render_walkforward_markdown",
    "WalkForwardManifestError",
    "write_walkforward_manifest",
]
