"""P8U secret-safe activation transition / journal-state exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    assert_ranking_activation_payload_safe,
    assert_ranking_activation_transition_safe,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationTransitionEvidence,
)


def export_ranking_activation_transition_json(
    evidence: RankingRolloutActivationTransitionEvidence,
) -> dict[str, Any]:
    assert_ranking_activation_transition_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "ranking_rollout_activation_transition": evidence.model_dump(mode="json"),
        "candidate_selection_replacement_blocked": True,
        "ranking_application_blocked": True,
        "rollback_execution_blocked": True,
    }
    assert_ranking_activation_payload_safe(payload)
    return payload


def export_ranking_activation_state_json(state: Any) -> dict[str, Any]:
    payload = {
        "schema_version": "p8u.v1",
        "ranking_rollout_activation_state": state.model_dump(mode="json"),
        "candidate_selection_replacement_blocked": True,
        "ranking_application_blocked": True,
        "rollback_execution_blocked": True,
    }
    assert_ranking_activation_payload_safe(payload)
    return payload


def render_ranking_activation_markdown(
    evidence: RankingRolloutActivationTransitionEvidence,
) -> str:
    export_ranking_activation_transition_json(evidence)
    operators = [evidence.operator_action]
    if evidence.co_operator_action is not None:
        operators.append(evidence.co_operator_action)
    lines = [
        "# P8U Candidate Ranking Rollout Activation Transition",
        "",
        f"- Transition: `{evidence.transition_id}`",
        f"- Sequence: `{evidence.sequence_index}`",
        f"- Previous: `{evidence.previous_transition_id or 'NONE'}`",
        f"- Action: **{evidence.action.value}**",
        f"- State: **{evidence.from_state.value} -> {evidence.to_state.value}**",
        f"- Output mode: **{evidence.output_mode.value}**",
        f"- Source promotion gate: `{evidence.source_gate_id or 'NONE'}`",
        f"- Adoption: `{evidence.adoption_id or 'NONE'}`",
        f"- Policy fingerprint: `{evidence.policy_fingerprint or 'NONE'}`",
        "- Candidate selection replacement allowed: false",
        "- Adopted ranking authoritative: false",
        "- Ranking application / replacement allowed: false / false",
        "- Order intent / paper order / OMS draft allowed: false",
        "- Rollback execution allowed: false",
        f"- Network calls: `{evidence.network_calls}`",
        "",
        "## Operator actions",
        "",
        "| Operator | Action | Approved at |",
        "|---|---|---|",
    ]
    lines.extend(
        f"| {item.operator_name} | {item.action.value} | {item.approved_at.isoformat()} |"
        for item in operators
    )
    lines.extend(["", "## Reason codes", ""])
    lines.extend(f"- `{item}`" for item in evidence.reason_codes)
    lines.extend(
        [
            "",
            "This transition is state-machine evidence only. SHADOW_ACTIVE emits "
            "legacy/adopted dual-write shadow output with the legacy ranking "
            "authoritative; no state grants candidate selection replacement, and "
            "rollback states record intent without executing anything.",
            "",
        ]
    )
    return "\n".join(lines)
