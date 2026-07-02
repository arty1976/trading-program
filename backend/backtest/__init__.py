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
from backend.backtest.synthetic_data import (
    FactorSignalSpec,
    MultiFactorDataConfig,
    MultiFactorDataset,
    default_factor_specs,
    generate_multifactor_dataset,
    multifactor_data_config_fingerprint,
)
from backend.backtest.factor_scoring import (
    FactorScoringPolicy,
    MissingAction,
    Normalization,
    SectorFallback,
    baseline_factor_scoring_policy,
    composite_rank_ic,
    factor_raw_rank_ic,
    factor_scoring_policy_fingerprint,
    score_dataset,
)
from backend.backtest.factor_comparison_models import (
    FACTOR_COMPARISON_SCHEMA_VERSION,
    ComparisonStatus,
    ComparisonThresholds,
    FactorComparisonConfig,
    FactorIcRow,
    FactorScoringComparisonEvidence,
    SeedComparisonResult,
    WalkForwardTemplate,
    assert_factor_comparison_safe,
    factor_comparison_config_fingerprint,
    factor_comparison_evidence_fingerprint,
)
from backend.backtest.factor_comparison_engine import (
    FactorComparisonBuildError,
    run_factor_comparison,
)
from backend.backtest.factor_comparison_report import (
    export_factor_comparison_json,
    render_factor_comparison_markdown,
)
from backend.backtest.factor_comparison_manifest import (
    FactorComparisonManifestError,
    write_factor_comparison_manifest,
)
from backend.backtest.persistence_models import (
    KIS_BACKTEST_PERSISTENCE_SCHEMA_VERSION,
    BacktestPersistenceReceipt,
    StoredBacktestResult,
    StoredWalkForwardEvidence,
    WalkForwardPersistenceReceipt,
    WalkForwardPersistenceStatus,
    WalkForwardReview,
    WalkForwardReviewDecision,
    walkforward_review_fingerprint,
)
from backend.backtest.persistence_contracts import (
    BacktestPersistenceContractError,
    assert_backtest_result_persistable,
    assert_walkforward_downstream_ready,
    assert_walkforward_evidence_persistable,
    assert_walkforward_promotion_ready,
    evaluate_walkforward_persistence_status,
)
from backend.backtest.persistence_repository import (
    BacktestPersistenceRepositoryError,
    BacktestResultRepository,
    WalkForwardRepository,
)
from backend.backtest.persistence_export import (
    export_walkforward_review_json,
    render_walkforward_review_markdown,
    submit_walkforward_review,
    summarize_walkforward_evidence,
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
    # P8K multi-factor data + factor scoring improvement comparison
    "FactorSignalSpec",
    "MultiFactorDataConfig",
    "MultiFactorDataset",
    "default_factor_specs",
    "generate_multifactor_dataset",
    "multifactor_data_config_fingerprint",
    "FactorScoringPolicy",
    "MissingAction",
    "Normalization",
    "SectorFallback",
    "baseline_factor_scoring_policy",
    "composite_rank_ic",
    "factor_raw_rank_ic",
    "factor_scoring_policy_fingerprint",
    "score_dataset",
    "FACTOR_COMPARISON_SCHEMA_VERSION",
    "ComparisonStatus",
    "ComparisonThresholds",
    "FactorComparisonConfig",
    "FactorIcRow",
    "FactorScoringComparisonEvidence",
    "SeedComparisonResult",
    "WalkForwardTemplate",
    "assert_factor_comparison_safe",
    "factor_comparison_config_fingerprint",
    "factor_comparison_evidence_fingerprint",
    "FactorComparisonBuildError",
    "run_factor_comparison",
    "export_factor_comparison_json",
    "render_factor_comparison_markdown",
    "FactorComparisonManifestError",
    "write_factor_comparison_manifest",
    # P8I backtest / walk-forward persistence and review
    "KIS_BACKTEST_PERSISTENCE_SCHEMA_VERSION",
    "BacktestPersistenceReceipt",
    "StoredBacktestResult",
    "StoredWalkForwardEvidence",
    "WalkForwardPersistenceReceipt",
    "WalkForwardPersistenceStatus",
    "WalkForwardReview",
    "WalkForwardReviewDecision",
    "walkforward_review_fingerprint",
    "BacktestPersistenceContractError",
    "assert_backtest_result_persistable",
    "assert_walkforward_downstream_ready",
    "assert_walkforward_evidence_persistable",
    "assert_walkforward_promotion_ready",
    "evaluate_walkforward_persistence_status",
    "BacktestPersistenceRepositoryError",
    "BacktestResultRepository",
    "WalkForwardRepository",
    "export_walkforward_review_json",
    "render_walkforward_review_markdown",
    "submit_walkforward_review",
    "summarize_walkforward_evidence",
]
