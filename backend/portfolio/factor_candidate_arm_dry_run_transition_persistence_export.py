"""P9O export helpers for persisted ARM_DRY_RUN transition review."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_contracts import (
    assert_arm_dry_run_transition_persistable,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_models import (
    StoredArmDryRunTransitionApply,
)


class ArmDryRunTransitionExportError(RuntimeError):
    """Raised when a P9O export would be unsafe."""


def export_stored_arm_dry_run_transition_json(
    stored: StoredArmDryRunTransitionApply,
) -> dict[str, Any]:
    try:
        assert_arm_dry_run_transition_persistable(stored.evidence)
    except Exception as exc:
        raise ArmDryRunTransitionExportError("P9O_EXPORT_UNSAFE") from exc
    evidence = stored.evidence
    return {
        "schema_version": "p9o.v1",
        "evidence_status": stored.evidence_status.value,
        "readiness_current_status": (
            stored.readiness_current_status.value
            if stored.readiness_current_status is not None
            else None
        ),
        "authorization_action_count": stored.authorization_action_count,
        "authorization_revoked_after_apply": stored.authorization_revoked_after_apply,
        "revoking_action_id": stored.revoking_action_id,
        "revoking_action_type": stored.revoking_action_type,
        "arm_dry_run_transition_apply": evidence.model_dump(mode="json"),
        "transition_lineage": [
            {
                "sequence_index": t.sequence_index,
                "transition_id": t.transition_id,
                "previous_transition_id": t.previous_transition_id,
                "action": t.action.value,
                "from_state": t.from_state.value,
                "to_state": t.to_state.value,
                "output_mode": t.output_mode.value,
                "source_gate_id": t.source_gate_id,
                "adoption_id": t.adoption_id,
                "output_fingerprint": t.output_fingerprint,
            }
            for t in stored.transition_lineage
        ],
        "authorization_lineage": [
            {
                "sequence_index": a.sequence_index,
                "action_id": a.action_id,
                "previous_action_id": a.previous_action_id,
                "action": a.operator_action.action.value,
                "operator_name": a.operator_action.operator_name,
                "recorded_at": a.operator_action.recorded_at.isoformat(),
                "output_fingerprint": a.output_fingerprint,
            }
            for a in stored.authorization_lineage
        ],
        "source_gate": (
            {
                "gate_id": stored.source_gate.gate_id,
                "output_fingerprint": stored.source_gate.output_fingerprint,
                "adoption_id": stored.source_gate.adoption_id,
                "policy_fingerprint": stored.source_gate.policy_fingerprint,
            }
            if stored.source_gate is not None
            else None
        ),
        "reviews": [r.model_dump(mode="json") for r in stored.reviews],
        "rollout_started": False,
        "shadow_activated": False,
        "ranking_replacement_allowed": False,
        "order_oms_kis_broker_calls": 0,
    }


def render_stored_arm_dry_run_transition_markdown(
    stored: StoredArmDryRunTransitionApply,
) -> str:
    evidence = stored.evidence
    readiness_status = (
        stored.readiness_current_status.value
        if stored.readiness_current_status is not None
        else "UNKNOWN"
    )
    lines = [
        "# P9O ARM_DRY_RUN Transition Persistence Review",
        "",
        f"- Apply ID: `{evidence.apply_id}`",
        f"- Source status: **{evidence.status.value}**",
        f"- Evidence status: **{stored.evidence_status.value}**",
        f"- Authorization: `{evidence.authorization_id}`",
        f"- Readiness: `{evidence.readiness_id}` ({readiness_status})",
        f"- Applied transition: `{evidence.applied_transition_id}`",
        f"- Observed pre-apply head: `{evidence.observed_pre_apply_head}`",
        f"- Result: `{evidence.observed_pre_apply_state.value}` -> "
        f"`{evidence.resulting_activation_state.value if evidence.resulting_activation_state else None}`",
        f"- Authorization actions: {stored.authorization_action_count}",
        f"- Authorization revoked after apply: {stored.authorization_revoked_after_apply}",
        f"- Transition lineage rows: {len(stored.transition_lineage)}",
        f"- Authorization lineage rows: {len(stored.authorization_lineage)}",
        f"- Reviews: {len(stored.reviews)}",
        "- Rollout/shadow/ranking/order/OMS/KIS/broker calls: **0**",
        "",
        "## P8U Transition Lineage",
        "",
    ]
    lines.extend(
        f"- {t.sequence_index}: `{t.transition_id}` "
        f"{t.action.value} {t.from_state.value}->{t.to_state.value} "
        f"({t.output_mode.value})"
        for t in stored.transition_lineage
    )
    lines.extend(["", "## P9M Authorization Lineage", ""])
    lines.extend(
        f"- {a.sequence_index}: `{a.action_id}` "
        f"{a.operator_action.action.value} by {a.operator_action.operator_name}"
        for a in stored.authorization_lineage
    )
    if stored.reviews:
        lines.extend(["", "## Reviews", ""])
        lines.extend(
            f"- `{r.review_id}` {r.decision.value} by {r.operator_name}: {r.reason}"
            for r in stored.reviews
        )
    lines.extend(
        [
            "",
            "P9O persists and audits the P9N ADTE, P8U CRAT lineage, and P9M NSAA "
            "lineage only. It does not call P8U, append journals, start rollout, "
            "activate shadow, replace ranking, or touch order / OMS / KIS / broker "
            "paths.",
        ]
    )
    return "\n".join(lines) + "\n"
