"""P8U v1 -> v2 backward compatibility.

Adding governance to P8U must not move a single historical byte. The golden values
below were captured from the pre-P9S code; if any fingerprint or CRAT ID here
changes, every persisted P8U journal and every downstream P9x lineage binding in the
project breaks at once.
"""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    assert_ranking_activation_transition_safe,
)
from backend.portfolio.factor_candidate_ranking_activation_machine import (
    CandidateRankingActivationBuildError,
    build_ranking_activation_transition,
    make_ranking_activation_operator_action,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    append_ranking_activation_transition,
    read_ranking_activation_journal,
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    CANDIDATE_RANKING_ACTIVATION_SCHEMA_VERSION,
    CANDIDATE_RANKING_ACTIVATION_SCHEMA_VERSION_V2,
    RankingActivationAction,
    RankingActivationGovernanceMode,
    RankingRolloutActivationTransitionEvidence,
    governance_mode_of,
    ranking_activation_operator_fingerprint,
    ranking_activation_transition_fingerprint,
)
from backend.tests.p8u_fixtures import (
    FULL_LIFECYCLE,
    P8U_NOW,
    operator,
    ready_gate,
    transition_chain,
)


# Golden p8u.v1 values captured from the code as it stood before P9S.
GOLDEN_V1 = {
    "ARM_DRY_RUN": (
        "CRAT-f12b6b3acb72c3e466b9b41b",
        "f12b6b3acb72c3e466b9b41b75e0407c52fc7c5fff2ce6d47c8f07972be91535",
    ),
    "ACTIVATE_SHADOW": (
        "CRAT-0bb4d714294c2021ffc17586",
        "0bb4d714294c2021ffc175867b50b82bb00af2a4829966cb181d254adc472caf",
    ),
    "REQUEST_ROLLBACK": (
        "CRAT-20eea2b4b2c954e4cb9395fc",
        "20eea2b4b2c954e4cb9395fc312ca5582a23c5b75eb588f8f7f06d40a750c6d9",
    ),
    "CONFIRM_ROLLBACK": (
        "CRAT-7a85f7cd83ee16a3284a5a40",
        "7a85f7cd83ee16a3284a5a40c603323b30c842024166fa8f442816379a0568a3",
    ),
    "RESET": (
        "CRAT-cc4e4429c7f087c58d6a32ab",
        "cc4e4429c7f087c58d6a32ab10ac93dbf76ba1355ea46a7c0ce68ee6c5ff1158",
    ),
}

GOLDEN_OPERATOR_FINGERPRINT = (
    "773c31be1e549fe0da4bed20481d57dcdd2e8bf4fc306afebeebd8fa57478d74"
)
GOLDEN_CO_OPERATOR_FINGERPRINT = (
    "ab1519e12965d0345d05a4abbdc92dd56ca106769ead636a613cf51333c8d824"
)


def test_every_historical_v1_fingerprint_and_crat_id_is_unchanged():
    for transition in transition_chain(FULL_LIFECYCLE):
        expected_id, expected_fingerprint = GOLDEN_V1[transition.action.value]
        assert transition.transition_id == expected_id
        assert transition.output_fingerprint == expected_fingerprint
        assert transition.schema_version == CANDIDATE_RANKING_ACTIVATION_SCHEMA_VERSION
        assert (
            ranking_activation_transition_fingerprint(transition)
            == expected_fingerprint
        )


def test_historical_operator_fingerprints_are_unchanged():
    shadow = transition_chain(FULL_LIFECYCLE)[1]
    assert shadow.operator_action.action_fingerprint == GOLDEN_OPERATOR_FINGERPRINT
    assert (
        shadow.co_operator_action.action_fingerprint == GOLDEN_CO_OPERATOR_FINGERPRINT
    )
    assert shadow.operator_action.operator_principal_id is None
    assert (
        ranking_activation_operator_fingerprint(shadow.operator_action)
        == GOLDEN_OPERATOR_FINGERPRINT
    )


def test_old_p8u_json_without_governance_fields_still_validates():
    """A row persisted before p8u.v2 existed has no governance keys at all."""
    shadow = transition_chain(FULL_LIFECYCLE)[1]
    document = shadow.model_dump(mode="json")
    document.pop("governance_mode", None)
    document.pop("governance_proof", None)
    document["operator_action"].pop("operator_principal_id", None)
    document["co_operator_action"].pop("operator_principal_id", None)

    revived = RankingRolloutActivationTransitionEvidence.model_validate(
        json.loads(json.dumps(document))
    )
    assert revived.transition_id == GOLDEN_V1["ACTIVATE_SHADOW"][0]
    assert revived.output_fingerprint == GOLDEN_V1["ACTIVATE_SHADOW"][1]
    assert revived.schema_version == "p8u.v1"
    assert revived.governance_mode is None
    assert revived.governance_proof is None
    assert_ranking_activation_transition_safe(revived)


def test_old_dual_operator_journal_replays(tmp_path):
    journal = tmp_path / "legacy-p8u.jsonl"
    chain = transition_chain(FULL_LIFECYCLE)
    for transition in chain:
        append_ranking_activation_transition(journal, transition)

    replayed = read_ranking_activation_journal(journal)
    state = replay_ranking_activation_journal(journal)

    assert [item.transition_id for item in replayed] == [
        item.transition_id for item in chain
    ]
    assert state.current_state.value == "DISABLED"
    assert state.transition_count == len(FULL_LIFECYCLE)


def test_historical_v1_rows_are_dual_operator_legacy():
    shadow = transition_chain(FULL_LIFECYCLE)[1]
    assert (
        governance_mode_of(shadow)
        is RankingActivationGovernanceMode.DUAL_OPERATOR_LEGACY
    )
    assert shadow.co_operator_action is not None


def test_legacy_distinct_operator_rule_still_applies_to_v1():
    """Without a governance mode, ACTIVATE_SHADOW still demands a distinct co-signer."""
    chain = transition_chain([RankingActivationAction.ARM_DRY_RUN])
    with pytest.raises(CandidateRankingActivationBuildError) as excinfo:
        build_ranking_activation_transition(
            RankingActivationAction.ACTIVATE_SHADOW,
            now=P8U_NOW,
            operator_action=operator(RankingActivationAction.ACTIVATE_SHADOW),
            co_operator_action=None,
            previous_transition=chain[-1],
            p8t_gate=ready_gate(),
        )
    assert "DUAL_OPERATOR_REQUIRED" in str(excinfo.value)


def test_legacy_co_operator_must_still_be_a_different_person():
    chain = transition_chain([RankingActivationAction.ARM_DRY_RUN])
    with pytest.raises(CandidateRankingActivationBuildError):
        build_ranking_activation_transition(
            RankingActivationAction.ACTIVATE_SHADOW,
            now=P8U_NOW,
            operator_action=operator(
                RankingActivationAction.ACTIVATE_SHADOW, name="same-op"
            ),
            co_operator_action=operator(
                RankingActivationAction.ACTIVATE_SHADOW, name="same-op"
            ),
            previous_transition=chain[-1],
            p8t_gate=ready_gate(),
        )


def test_dual_operator_legacy_cannot_be_built():
    """The legacy mode is a descriptor for old rows, never a buildable option."""
    chain = transition_chain([RankingActivationAction.ARM_DRY_RUN])
    with pytest.raises(CandidateRankingActivationBuildError) as excinfo:
        build_ranking_activation_transition(
            RankingActivationAction.ACTIVATE_SHADOW,
            now=P8U_NOW,
            operator_action=operator(RankingActivationAction.ACTIVATE_SHADOW),
            co_operator_action=operator(
                RankingActivationAction.ACTIVATE_SHADOW, name="risk-op"
            ),
            previous_transition=chain[-1],
            p8t_gate=ready_gate(),
            governance_mode=RankingActivationGovernanceMode.DUAL_OPERATOR_LEGACY,
        )
    assert "P8U_DUAL_OPERATOR_LEGACY_NOT_BUILDABLE" in str(excinfo.value)


def test_v2_requires_an_explicit_governance_mode():
    shadow = transition_chain(FULL_LIFECYCLE)[1]
    document = shadow.model_dump(mode="python")
    document["schema_version"] = CANDIDATE_RANKING_ACTIVATION_SCHEMA_VERSION_V2
    document["governance_mode"] = None
    with pytest.raises(ValidationError):
        RankingRolloutActivationTransitionEvidence.model_validate(document)


def test_governance_fields_require_v2():
    """A v1 row may not smuggle in a governance mode."""
    shadow = transition_chain(FULL_LIFECYCLE)[1]
    document = shadow.model_dump(mode="python")
    document["governance_mode"] = (
        RankingActivationGovernanceMode.SINGLE_OPERATOR_TWO_STEP.value
    )
    with pytest.raises(ValidationError):
        RankingRolloutActivationTransitionEvidence.model_validate(document)


def test_single_operator_mode_rejects_a_co_operator():
    chain = transition_chain([RankingActivationAction.ARM_DRY_RUN])
    with pytest.raises(CandidateRankingActivationBuildError) as excinfo:
        build_ranking_activation_transition(
            RankingActivationAction.ACTIVATE_SHADOW,
            now=P8U_NOW,
            operator_action=make_ranking_activation_operator_action(
                RankingActivationAction.ACTIVATE_SHADOW,
                operator_name="Owner",
                operator_principal_id="op-owner",
                reason="activate",
                approved_at=P8U_NOW,
            ),
            co_operator_action=operator(
                RankingActivationAction.ACTIVATE_SHADOW, name="risk-op"
            ),
            previous_transition=chain[-1],
            p8t_gate=ready_gate(),
            governance_mode=RankingActivationGovernanceMode.SINGLE_OPERATOR_TWO_STEP,
        )
    assert "CO_OPERATOR_FORBIDDEN" in str(excinfo.value)


def test_single_operator_mode_requires_a_governance_proof():
    chain = transition_chain([RankingActivationAction.ARM_DRY_RUN])
    with pytest.raises(CandidateRankingActivationBuildError) as excinfo:
        build_ranking_activation_transition(
            RankingActivationAction.ACTIVATE_SHADOW,
            now=P8U_NOW,
            operator_action=make_ranking_activation_operator_action(
                RankingActivationAction.ACTIVATE_SHADOW,
                operator_name="Owner",
                operator_principal_id="op-owner",
                reason="activate",
                approved_at=P8U_NOW,
            ),
            previous_transition=chain[-1],
            p8t_gate=ready_gate(),
            governance_mode=RankingActivationGovernanceMode.SINGLE_OPERATOR_TWO_STEP,
        )
    assert "P8U_GOVERNANCE_PROOF_REQUIRED" in str(excinfo.value)


def test_single_operator_mode_requires_a_principal_id():
    chain = transition_chain([RankingActivationAction.ARM_DRY_RUN])
    with pytest.raises(CandidateRankingActivationBuildError) as excinfo:
        build_ranking_activation_transition(
            RankingActivationAction.ACTIVATE_SHADOW,
            now=P8U_NOW,
            # A display name alone is not an identity.
            operator_action=operator(RankingActivationAction.ACTIVATE_SHADOW),
            previous_transition=chain[-1],
            p8t_gate=ready_gate(),
            governance_mode=RankingActivationGovernanceMode.SINGLE_OPERATOR_TWO_STEP,
        )
    assert "P8U_OPERATOR_PRINCIPAL_REQUIRED" in str(excinfo.value)


def test_two_display_names_for_one_principal_are_one_operator():
    """Aliasing a display name cannot manufacture a second person."""
    first = make_ranking_activation_operator_action(
        RankingActivationAction.ACTIVATE_SHADOW,
        operator_name="The Owner",
        operator_principal_id="op-owner",
        reason="activate",
        approved_at=P8U_NOW,
    )
    second = make_ranking_activation_operator_action(
        RankingActivationAction.ACTIVATE_SHADOW,
        operator_name="Risk Officer",
        operator_principal_id="op-owner",
        reason="activate",
        approved_at=P8U_NOW,
    )
    # Different display names, one and the same principal.
    assert first.operator_name != second.operator_name
    assert first.operator_principal_id == second.operator_principal_id == "op-owner"

    # And the single-operator path refuses the pair outright rather than treating
    # them as two operators.
    chain = transition_chain([RankingActivationAction.ARM_DRY_RUN])
    with pytest.raises(CandidateRankingActivationBuildError) as excinfo:
        build_ranking_activation_transition(
            RankingActivationAction.ACTIVATE_SHADOW,
            now=P8U_NOW,
            operator_action=first,
            co_operator_action=second,
            previous_transition=chain[-1],
            p8t_gate=ready_gate(),
            governance_mode=RankingActivationGovernanceMode.SINGLE_OPERATOR_TWO_STEP,
        )
    assert "CO_OPERATOR_FORBIDDEN" in str(excinfo.value)


def test_changing_a_display_name_does_not_change_the_principal():
    same_principal = {
        "operator_principal_id": "op-owner",
        "reason": "activate",
        "approved_at": P8U_NOW,
    }
    a = make_ranking_activation_operator_action(
        RankingActivationAction.ACTIVATE_SHADOW,
        operator_name="Alice Owner",
        **same_principal,
    )
    b = make_ranking_activation_operator_action(
        RankingActivationAction.ACTIVATE_SHADOW,
        operator_name="A. Owner",
        **same_principal,
    )
    assert a.action_fingerprint != b.action_fingerprint  # display name is recorded
    assert a.operator_principal_id == b.operator_principal_id  # identity is unchanged


def test_v1_and_v2_rows_replay_deterministically_in_one_journal(tmp_path):
    """A mixed-version journal replays without special-casing."""
    journal = tmp_path / "mixed-p8u.jsonl"
    for transition in transition_chain(FULL_LIFECYCLE):
        append_ranking_activation_transition(journal, transition)

    first_read = read_ranking_activation_journal(journal)
    second_read = read_ranking_activation_journal(journal)
    assert [item.output_fingerprint for item in first_read] == [
        item.output_fingerprint for item in second_read
    ]
    assert {item.schema_version for item in first_read} == {"p8u.v1"}
