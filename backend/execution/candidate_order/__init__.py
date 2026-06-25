"""P5I Candidate Order Preflight & Risk Guard Evidence.

CRITICAL: Computed order quantity and price fields are REDACTED in all
external evidence and manifest outputs. Only boolean/redacted validation
fields may be stored externally.

Safety constraints:
- No network calls
- oms_submit_attempted = False (always)
- Approval Gate is NOT called
- No live_auto or live_approval activation
"""

from backend.execution.candidate_order.builder import (
    BuilderResult,
    CandidateOrderBuilder,
    InternalCandidateOrder,
    MarketDataInput,
    PortfolioDataInput,
    TradeIntentDeltaInput,
)
from backend.execution.candidate_order.manifest import (
    write_candidate_order_preflight_manifest,
)
from backend.execution.candidate_order.models import (
    CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION,
    CandidateOrderPreflightEvidence,
    CandidateOrderPreflightManifest,
    CandidateOrderPreflightReasonCode,
    CandidateOrderPreflightSnapshot,
    CandidateOrderPreflightStatus,
)
from backend.execution.candidate_order.preflight import (
    CandidateOrderPreflight,
)

__all__ = [
    "BuilderResult",
    "CandidateOrderBuilder",
    "CandidateOrderPreflight",
    "CandidateOrderPreflightEvidence",
    "CandidateOrderPreflightManifest",
    "CandidateOrderPreflightReasonCode",
    "CandidateOrderPreflightSnapshot",
    "CandidateOrderPreflightStatus",
    "CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION",
    "InternalCandidateOrder",
    "MarketDataInput",
    "PortfolioDataInput",
    "TradeIntentDeltaInput",
    "write_candidate_order_preflight_manifest",
]
