"""Append-only hash-chained JSONL journal for P8U activation transitions.

The journal is the single source of truth for the rollout activation state:
replaying it from the first row deterministically reproduces the current state.
Rows are validated, chain-checked (sequence index, previous-transition linkage,
from/to state continuity), and re-fingerprinted on every read, so any edit of a
persisted row is rejected fail-closed.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    assert_ranking_activation_transition_safe,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    ACTIVATION_OUTPUT_MODES,
    INITIAL_ACTIVATION_STATE,
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)


class CandidateRankingActivationManifestError(RuntimeError):
    """Raised when the P8U journal is unsafe, corrupt, or chain-broken."""


class RankingActivationJournalState(BaseModel):
    """Derived (non-persisted) current state of the activation journal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    current_state: RankingRolloutActivationState
    output_mode: RankingRolloutOutputMode
    transition_count: int
    last_transition_id: str | None
    source_gate_id: str | None
    adoption_id: str | None
    candidate_selection_replacement_blocked: bool = True
    ranking_application_blocked: bool = True


def read_ranking_activation_journal(
    path: str | Path,
) -> list[RankingRolloutActivationTransitionEvidence]:
    target = Path(path)
    if not target.exists():
        return []
    transitions: list[RankingRolloutActivationTransitionEvidence] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document["ranking_rollout_activation_transition"]
            evidence = RankingRolloutActivationTransitionEvidence.model_validate(record)
        except Exception as exc:
            raise CandidateRankingActivationManifestError("P8U_JOURNAL_CORRUPT") from exc
        try:
            assert_ranking_activation_transition_safe(evidence)
        except Exception as exc:
            raise CandidateRankingActivationManifestError("P8U_JOURNAL_UNSAFE") from exc
        _assert_chain_link(transitions, evidence)
        transitions.append(evidence)
    return transitions


def replay_ranking_activation_journal(path: str | Path) -> RankingActivationJournalState:
    transitions = read_ranking_activation_journal(path)
    if not transitions:
        return RankingActivationJournalState(
            current_state=INITIAL_ACTIVATION_STATE,
            output_mode=ACTIVATION_OUTPUT_MODES[INITIAL_ACTIVATION_STATE],
            transition_count=0,
            last_transition_id=None,
            source_gate_id=None,
            adoption_id=None,
        )
    last = transitions[-1]
    return RankingActivationJournalState(
        current_state=last.to_state,
        output_mode=last.output_mode,
        transition_count=len(transitions),
        last_transition_id=last.transition_id,
        source_gate_id=last.source_gate_id,
        adoption_id=last.adoption_id,
    )


def append_ranking_activation_transition(
    path: str | Path,
    evidence: RankingRolloutActivationTransitionEvidence,
) -> Path:
    try:
        assert_ranking_activation_transition_safe(evidence)
    except Exception as exc:
        raise CandidateRankingActivationManifestError("P8U_JOURNAL_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    transitions = read_ranking_activation_journal(target)
    for existing in transitions:
        if existing.transition_id != evidence.transition_id:
            continue
        if existing.output_fingerprint != evidence.output_fingerprint:
            raise CandidateRankingActivationManifestError(
                "P8U_JOURNAL_IDEMPOTENCY_CONFLICT"
            )
        return target
    _assert_chain_link(transitions, evidence)
    from backend.portfolio.factor_candidate_ranking_activation_export import (
        export_ranking_activation_transition_json,
    )

    entry = export_ranking_activation_transition_json(evidence)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target


def _assert_chain_link(
    transitions: list[RankingRolloutActivationTransitionEvidence],
    evidence: RankingRolloutActivationTransitionEvidence,
) -> None:
    if not transitions:
        if evidence.sequence_index != 0 or evidence.previous_transition_id is not None:
            raise CandidateRankingActivationManifestError("P8U_JOURNAL_CHAIN_BROKEN")
        if evidence.from_state is not INITIAL_ACTIVATION_STATE:
            raise CandidateRankingActivationManifestError("P8U_JOURNAL_CHAIN_BROKEN")
        return
    last = transitions[-1]
    if (
        evidence.sequence_index != last.sequence_index + 1
        or evidence.previous_transition_id != last.transition_id
        or evidence.from_state is not last.to_state
    ):
        raise CandidateRankingActivationManifestError("P8U_JOURNAL_CHAIN_BROKEN")
