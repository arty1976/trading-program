"""P6A paper trading ledger and deterministic simulated fill boundary."""

from backend.paper_trading.cost_model import (
    PaperCostModel,
    PaperCostPolicy,
    PaperTradeCost,
)
from backend.paper_trading.fill_engine import SimulatedFillEngine, SimulatedFillError
from backend.paper_trading.ledger_engine import PaperLedgerEngine, PaperLedgerError
from backend.paper_trading.ledger_manifest import (
    PaperLedgerManifest,
    PaperLedgerManifestError,
    build_paper_ledger_manifest,
    write_paper_ledger_manifest,
)
from backend.paper_trading.ledger_models import (
    PaperLedgerSnapshot,
    PaperMarketSnapshot,
    PaperOrder,
    PaperOrderLineage,
    PaperOrderSide,
    PaperOrderStatus,
    PaperPnLSnapshot,
    PaperPosition,
    SimulatedFill,
)
from backend.paper_trading.pnl_engine import PaperPnLEngine, PaperPnLError
from backend.paper_trading.persistence_contracts import (
    PaperPersistenceContractError,
    assert_persistence_receipt_pass,
    assert_session_replay_pass,
    validate_persistence_inputs,
)
from backend.paper_trading.persistence_models import (
    PaperPersistenceCounts,
    PaperSessionPersistenceReceipt,
    PaperSessionReplayResult,
    PaperSessionReplayStatus,
    StoredPaperSession,
    calculate_paper_session_id,
)
from backend.paper_trading.persistence_repository import (
    PaperLedgerPersistenceRepository,
    PaperPersistenceRepositoryError,
)
from backend.paper_trading.reconciliation_engine import (
    PaperLedgerReconciliationEngine,
    PaperReconciliationError,
    assert_paper_reconciliation_pass,
)
from backend.paper_trading.reconciliation_manifest import (
    PaperReconciliationManifest,
    PaperReconciliationManifestError,
    build_reconciliation_manifest,
    write_reconciliation_manifest,
)
from backend.paper_trading.reconciliation_models import (
    InvariantAudit,
    InvariantCode,
    InvariantFinding,
    PaperReconciliationResult,
    ReconciliationStatus,
    ReplayAudit,
)
from backend.paper_trading.replay_audit import (
    PaperLedgerReplayAuditor,
    PaperReplayError,
)
from backend.paper_trading.performance_metrics import (
    PaperPerformanceMetricError,
    calculate_paper_performance_metrics,
)
from backend.paper_trading.report_contracts import (
    PaperReportContractError,
    assert_paper_daily_report_pass,
    validate_report_inputs,
)
from backend.paper_trading.report_engine import (
    PaperDailyReportEngine,
    PaperReportEngineError,
)
from backend.paper_trading.report_manifest import (
    PaperReportManifest,
    PaperReportManifestError,
    build_paper_report_manifest,
    write_paper_report_manifest,
)
from backend.paper_trading.report_models import (
    PaperDailyReport,
    PaperPerformanceMetrics,
)
from backend.paper_trading.session_manifest import (
    PaperSessionManifest,
    PaperSessionManifestError,
    build_paper_session_manifest,
    write_paper_session_manifest,
)
from backend.paper_trading.session_replay import (
    PaperSessionReplayError,
    PaperSessionReplayService,
)
from backend.paper_trading.session_orchestrator_models import (
    OrchestratorStageResult,
    OrchestratorStageStatus,
    PaperDaySessionInput,
    PaperDaySessionManifest,
    PaperDaySessionPolicy,
    build_day_session_manifest,
)
from backend.paper_trading.session_orchestrator import (
    PaperSessionOrchestratorError,
    PaperTradingDayOrchestrator,
)
from backend.paper_trading.session_orchestrator_contracts import (
    PaperSessionOrchestratorContractError,
    assert_day_session_manifest_pass,
    validate_orchestrator_inputs,
)
from backend.paper_trading.session_orchestrator_manifest import (
    PaperOrchestratorManifestError,
    build_orchestrator_manifest_entry,
    write_orchestrator_manifest,
)
from backend.paper_trading.promotion_gate import (
    PaperPromotionGateError,
    calculate_replay_batch_metrics,
    evaluate_promotion,
)
from backend.paper_trading.replay_batch_contracts import (
    PaperReplayBatchContractError,
    assert_replay_batch_safe,
    build_pass_day_result,
)
from backend.paper_trading.replay_batch_manifest import (
    PaperReplayBatchManifestError,
    build_replay_batch_manifest_entry,
    write_replay_batch_manifest,
)
from backend.paper_trading.replay_batch_models import (
    PaperReplayBatch,
    PaperReplayBatchMetrics,
    PaperReplayBatchRequest,
    PaperReplayDayMetrics,
    PaperReplayDayResult,
    PaperReplayDaySpec,
    PromotionDecision,
    PromotionPolicy,
    PromotionStatus,
    ReplayDayScenario,
    ReplayDayStatus,
)
from backend.paper_trading.promotion_evidence_builder import (
    PromotionEvidenceError,
    build_promotion_evidence_pack,
)
from backend.paper_trading.promotion_evidence_contracts import (
    PromotionEvidenceContractError,
    assert_evidence_bundle_safe,
    assert_promotion_evidence_safe,
    assert_virtual_readiness_safe,
    export_evidence_json,
    render_evidence_markdown,
)
from backend.paper_trading.promotion_evidence_manifest import (
    PromotionEvidenceManifestError,
    build_promotion_evidence_manifest_entry,
    write_promotion_evidence_manifest,
)
from backend.paper_trading.promotion_evidence_models import (
    DayEvidenceRef,
    EvidenceCriterion,
    EvidenceMetricsSummary,
    EvidenceWarning,
    PromotionEvidencePack,
    ReadinessStatus,
    VirtualReadinessDecision,
    WarningSeverity,
)
from backend.paper_trading.virtual_readiness_gate import (
    VirtualReadinessGateError,
    evaluate_virtual_readiness,
)

__all__ = [
    "PaperCostModel",
    "PaperCostPolicy",
    "PaperDailyReport",
    "PaperDailyReportEngine",
    "PaperLedgerEngine",
    "PaperLedgerError",
    "PaperLedgerManifest",
    "PaperLedgerManifestError",
    "PaperLedgerPersistenceRepository",
    "PaperLedgerSnapshot",
    "PaperLedgerReconciliationEngine",
    "PaperMarketSnapshot",
    "PaperOrder",
    "PaperOrderLineage",
    "PaperOrderSide",
    "PaperOrderStatus",
    "PaperPnLEngine",
    "PaperPnLError",
    "PaperPnLSnapshot",
    "PaperPosition",
    "PaperPersistenceContractError",
    "PaperPersistenceCounts",
    "PaperPersistenceRepositoryError",
    "PaperPerformanceMetricError",
    "PaperPerformanceMetrics",
    "PaperReconciliationError",
    "PaperReconciliationManifest",
    "PaperReconciliationManifestError",
    "PaperReconciliationResult",
    "PaperLedgerReplayAuditor",
    "PaperReplayError",
    "PaperReportContractError",
    "PaperReportEngineError",
    "PaperReportManifest",
    "PaperReportManifestError",
    "PaperSessionManifest",
    "PaperSessionManifestError",
    "PaperSessionPersistenceReceipt",
    "PaperSessionReplayError",
    "PaperSessionReplayResult",
    "PaperSessionReplayService",
    "PaperSessionReplayStatus",
    "PaperTradeCost",
    "SimulatedFill",
    "SimulatedFillEngine",
    "SimulatedFillError",
    "StoredPaperSession",
    "InvariantAudit",
    "InvariantCode",
    "InvariantFinding",
    "ReconciliationStatus",
    "ReplayAudit",
    "assert_paper_reconciliation_pass",
    "assert_persistence_receipt_pass",
    "assert_paper_daily_report_pass",
    "assert_session_replay_pass",
    "build_paper_session_manifest",
    "build_paper_report_manifest",
    "build_reconciliation_manifest",
    "build_paper_ledger_manifest",
    "calculate_paper_session_id",
    "calculate_paper_performance_metrics",
    "validate_persistence_inputs",
    "validate_report_inputs",
    "write_paper_ledger_manifest",
    "write_reconciliation_manifest",
    "write_paper_session_manifest",
    "write_paper_report_manifest",
    # P6E orchestrator
    "OrchestratorStageResult",
    "OrchestratorStageStatus",
    "PaperDaySessionInput",
    "PaperDaySessionManifest",
    "PaperDaySessionPolicy",
    "PaperOrchestratorManifestError",
    "PaperSessionOrchestratorContractError",
    "PaperSessionOrchestratorError",
    "PaperTradingDayOrchestrator",
    "assert_day_session_manifest_pass",
    "build_day_session_manifest",
    "build_orchestrator_manifest_entry",
    "validate_orchestrator_inputs",
    "write_orchestrator_manifest",
    # P6F multi-day replay and promotion gate
    "PaperPromotionGateError",
    "PaperReplayBatch",
    "PaperReplayBatchContractError",
    "PaperReplayBatchManifestError",
    "PaperReplayBatchMetrics",
    "PaperReplayBatchRequest",
    "PaperReplayDayMetrics",
    "PaperReplayDayResult",
    "PaperReplayDaySpec",
    "PromotionDecision",
    "PromotionPolicy",
    "PromotionStatus",
    "ReplayDayScenario",
    "ReplayDayStatus",
    "assert_replay_batch_safe",
    "build_pass_day_result",
    "build_replay_batch_manifest_entry",
    "calculate_replay_batch_metrics",
    "evaluate_promotion",
    "write_replay_batch_manifest",
    # P6G promotion evidence and KIS virtual readiness gate
    "DayEvidenceRef",
    "EvidenceCriterion",
    "EvidenceMetricsSummary",
    "EvidenceWarning",
    "PromotionEvidenceContractError",
    "PromotionEvidenceError",
    "PromotionEvidenceManifestError",
    "PromotionEvidencePack",
    "ReadinessStatus",
    "VirtualReadinessDecision",
    "VirtualReadinessGateError",
    "WarningSeverity",
    "assert_evidence_bundle_safe",
    "assert_promotion_evidence_safe",
    "assert_virtual_readiness_safe",
    "build_promotion_evidence_manifest_entry",
    "build_promotion_evidence_pack",
    "evaluate_virtual_readiness",
    "export_evidence_json",
    "render_evidence_markdown",
    "write_promotion_evidence_manifest",
]
