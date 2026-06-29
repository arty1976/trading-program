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

__all__ = [
    "PaperCostModel",
    "PaperCostPolicy",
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
    "PaperReconciliationError",
    "PaperReconciliationManifest",
    "PaperReconciliationManifestError",
    "PaperReconciliationResult",
    "PaperLedgerReplayAuditor",
    "PaperReplayError",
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
    "assert_session_replay_pass",
    "build_paper_session_manifest",
    "build_reconciliation_manifest",
    "build_paper_ledger_manifest",
    "calculate_paper_session_id",
    "validate_persistence_inputs",
    "write_paper_ledger_manifest",
    "write_reconciliation_manifest",
    "write_paper_session_manifest",
]
