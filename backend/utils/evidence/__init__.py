"""P3-T04 Candidate Evidence Assembly module.

Combines factor scores, regime classification, and universe metadata
into structured CandidateEvidence objects with lineage fingerprints
from all upstream stages. No network calls. Fail-closed on missing
upstream lineage or incomplete evidence.
"""

from backend.utils.evidence.builder import (
    EvidenceAssembler,
    EvidenceAssemblyError,
)
from backend.utils.evidence.contracts import (
    EvidenceUnusableError,
    assert_candidate_evidence_has_lineage,
    assert_evidence_usable_for_ai_decision_bridge,
    assert_evidence_usable_for_target_weight,
)
from backend.utils.evidence.models import (
    EVIDENCE_SCHEMA_VERSION,
    CandidateEvidence,
    EvidenceAssemblyResult,
    EvidenceLineage,
    EvidenceReasonCode,
    EvidenceSignal,
    EvidenceStatus,
    FactorScoreEvidence,
    RegimeEvidence,
    UniverseMemberEvidence,
)

__all__ = [
    "EVIDENCE_SCHEMA_VERSION",
    "EvidenceAssembler",
    "EvidenceAssemblyError",
    "EvidenceAssemblyResult",
    "EvidenceLineage",
    "EvidenceReasonCode",
    "EvidenceSignal",
    "EvidenceStatus",
    "EvidenceUnusableError",
    "CandidateEvidence",
    "FactorScoreEvidence",
    "RegimeEvidence",
    "UniverseMemberEvidence",
    "assert_candidate_evidence_has_lineage",
    "assert_evidence_usable_for_ai_decision_bridge",
    "assert_evidence_usable_for_target_weight",
]
