from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    CandidateRankingActivationManifestError,
    append_ranking_activation_transition,
    read_ranking_activation_journal,
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction as A,
    RankingRolloutActivationState as S,
    RankingRolloutOutputMode as M,
)
from backend.tests.p8u_fixtures import FULL_LIFECYCLE, transition_chain


def test_empty_journal_replays_to_disabled(tmp_path):
    state = replay_ranking_activation_journal(tmp_path / "missing.jsonl")
    assert state.current_state is S.DISABLED
    assert state.output_mode is M.NONE
    assert state.transition_count == 0
    assert state.last_transition_id is None
    assert state.candidate_selection_replacement_blocked is True


def test_append_and_replay_full_lifecycle(tmp_path):
    journal = tmp_path / "journal.jsonl"
    chain = transition_chain(FULL_LIFECYCLE)
    for evidence in chain:
        append_ranking_activation_transition(journal, evidence)
    state = replay_ranking_activation_journal(journal)
    assert state.current_state is S.DISABLED  # full cycle ends back at DISABLED
    assert state.transition_count == 5
    assert state.last_transition_id == chain[-1].transition_id
    partial = read_ranking_activation_journal(journal)
    assert [item.action for item in partial] == FULL_LIFECYCLE


def test_intermediate_state_replay(tmp_path):
    journal = tmp_path / "journal.jsonl"
    chain = transition_chain([A.ARM_DRY_RUN, A.ACTIVATE_SHADOW])
    for evidence in chain:
        append_ranking_activation_transition(journal, evidence)
    state = replay_ranking_activation_journal(journal)
    assert state.current_state is S.SHADOW_ACTIVE
    assert state.output_mode is M.DUAL_WRITE_SHADOW
    assert state.source_gate_id == chain[0].source_gate_id


def test_idempotent_reappend(tmp_path):
    journal = tmp_path / "journal.jsonl"
    chain = transition_chain([A.ARM_DRY_RUN])
    append_ranking_activation_transition(journal, chain[0])
    append_ranking_activation_transition(journal, chain[0])
    assert replay_ranking_activation_journal(journal).transition_count == 1


def test_skipping_a_transition_breaks_the_chain(tmp_path):
    journal = tmp_path / "journal.jsonl"
    chain = transition_chain(FULL_LIFECYCLE)
    append_ranking_activation_transition(journal, chain[0])
    with pytest.raises(
        CandidateRankingActivationManifestError, match="P8U_JOURNAL_CHAIN_BROKEN"
    ):
        append_ranking_activation_transition(journal, chain[2])


def test_first_row_must_start_from_disabled(tmp_path):
    journal = tmp_path / "journal.jsonl"
    chain = transition_chain([A.ARM_DRY_RUN, A.ACTIVATE_SHADOW])
    with pytest.raises(
        CandidateRankingActivationManifestError, match="P8U_JOURNAL_CHAIN_BROKEN"
    ):
        append_ranking_activation_transition(journal, chain[1])


def test_corrupt_line_rejected(tmp_path):
    journal = tmp_path / "journal.jsonl"
    journal.write_text("{broken json\n", encoding="utf-8")
    with pytest.raises(
        CandidateRankingActivationManifestError, match="P8U_JOURNAL_CORRUPT"
    ):
        read_ranking_activation_journal(journal)


def test_tampered_row_rejected_on_read(tmp_path):
    journal = tmp_path / "journal.jsonl"
    chain = transition_chain([A.ARM_DRY_RUN])
    append_ranking_activation_transition(journal, chain[0])
    document = json.loads(journal.read_text(encoding="utf-8"))
    document["ranking_rollout_activation_transition"]["reason_codes"] = ["P8U_FORGED"]
    journal.write_text(json.dumps(document) + "\n", encoding="utf-8")
    with pytest.raises(
        CandidateRankingActivationManifestError, match="P8U_JOURNAL_CORRUPT"
    ):
        read_ranking_activation_journal(journal)
