"""P9T must replay a mixed p8u.v1 / p8u.v2 journal and never move a historical byte.

The golden values are the same ones P9S pinned. If this file fails, every persisted
P8U journal and every downstream P9x lineage binding in the project has broken.
"""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationGovernanceMode,
    RankingRolloutActivationTransitionEvidence,
    governance_mode_of,
    ranking_activation_operator_fingerprint,
    ranking_activation_transition_fingerprint,
)
from backend.tests.p8u_fixtures import FULL_LIFECYCLE, transition_chain
from backend.tests.p9t_fixtures import applied_context_p9t, get_p9t, record_p9t


pytestmark = pytest.mark.asyncio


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


async def test_golden_v1_fingerprints_and_crat_ids_are_unchanged():
    for transition in transition_chain(FULL_LIFECYCLE):
        expected_id, expected_fingerprint = GOLDEN_V1[transition.action.value]
        assert transition.transition_id == expected_id
        assert transition.output_fingerprint == expected_fingerprint
        assert transition.schema_version == "p8u.v1"
        assert (
            ranking_activation_transition_fingerprint(transition)
            == expected_fingerprint
        )


async def test_golden_v1_operator_fingerprints_are_unchanged():
    shadow = transition_chain(FULL_LIFECYCLE)[1]
    assert shadow.operator_action.action_fingerprint == GOLDEN_OPERATOR_FINGERPRINT
    assert (
        shadow.co_operator_action.action_fingerprint == GOLDEN_CO_OPERATOR_FINGERPRINT
    )
    assert (
        ranking_activation_operator_fingerprint(shadow.operator_action)
        == GOLDEN_OPERATOR_FINGERPRINT
    )
    assert shadow.operator_action.operator_principal_id is None


async def test_old_json_without_governance_fields_still_validates():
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
    assert (
        governance_mode_of(revived)
        is RankingActivationGovernanceMode.DUAL_OPERATOR_LEGACY
    )


async def test_null_governance_fields_do_not_alter_v1_hashes():
    shadow = transition_chain(FULL_LIFECYCLE)[1]
    payload = shadow.model_dump(mode="python")
    assert payload["governance_mode"] is None
    assert payload["governance_proof"] is None
    # Present-but-null keys hash identically to keys that never existed.
    assert (
        ranking_activation_transition_fingerprint(payload)
        == GOLDEN_V1["ACTIVATE_SHADOW"][1]
    )


async def test_persisted_lineage_is_mixed_version_and_replays(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    versions = {item.schema_version for item in stored.transition_lineage}
    assert versions == {"p8u.v1", "p8u.v2"}

    for item in stored.transition_lineage:
        # Each row recreates its own fingerprint under its own schema version.
        assert (
            ranking_activation_transition_fingerprint(item) == item.output_fingerprint
        )
        assert item.transition_id == "CRAT-" + item.output_fingerprint[:24]
        if item.schema_version == "p8u.v1":
            assert item.governance_mode is None
            assert item.governance_proof is None
        else:
            assert (
                item.governance_mode
                is RankingActivationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
            )
            assert item.governance_proof is not None
            assert item.co_operator_action is None


async def test_historical_two_operator_row_replays_inside_the_stored_lineage(
    p9t_database, tmp_path
):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    legacy_shadow = next(
        item
        for item in stored.transition_lineage
        if item.action.value == "ACTIVATE_SHADOW" and item.schema_version == "p8u.v1"
    )
    assert legacy_shadow.co_operator_action is not None
    assert (
        legacy_shadow.co_operator_action.operator_name
        != legacy_shadow.operator_action.operator_name
    )
    assert (
        governance_mode_of(legacy_shadow)
        is RankingActivationGovernanceMode.DUAL_OPERATOR_LEGACY
    )


async def test_governance_field_tampering_invalidates_the_v2_hash(
    p9t_database, tmp_path
):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)

    applied = ctx.transition
    forged_proof = applied.governance_proof.model_copy(
        update={"designated_operator_principal_id": "op-someone-else"}
    )
    payload = applied.model_dump(mode="python")
    payload["governance_proof"] = forged_proof.model_dump(mode="python")

    # The v2 hash covers the governance fields, so the row no longer recreates.
    assert (
        ranking_activation_transition_fingerprint(payload)
        != applied.output_fingerprint
    )
    with pytest.raises(ValidationError):
        RankingRolloutActivationTransitionEvidence.model_validate(payload)
