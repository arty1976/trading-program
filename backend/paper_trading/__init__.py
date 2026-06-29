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

__all__ = [
    "PaperCostModel",
    "PaperCostPolicy",
    "PaperLedgerEngine",
    "PaperLedgerError",
    "PaperLedgerManifest",
    "PaperLedgerManifestError",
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
    "PaperReconciliationError",
    "PaperReconciliationManifest",
    "PaperReconciliationManifestError",
    "PaperReconciliationResult",
    "PaperLedgerReplayAuditor",
    "PaperReplayError",
    "PaperTradeCost",
    "SimulatedFill",
    "SimulatedFillEngine",
    "SimulatedFillError",
    "InvariantAudit",
    "InvariantCode",
    "InvariantFinding",
    "ReconciliationStatus",
    "ReplayAudit",
    "assert_paper_reconciliation_pass",
    "build_reconciliation_manifest",
    "build_paper_ledger_manifest",
    "write_paper_ledger_manifest",
    "write_reconciliation_manifest",
]
