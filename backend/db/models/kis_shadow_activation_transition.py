"""P9T append-only persistence rows for P9S ACTIVATE_SHADOW apply evidence.

Five tables: the SATE apply row, the P8U CRAT transition lineage (mixed p8u.v1 and
p8u.v2), the P9R SHAA authorization lineage, one immutable single-operator governance
proof per apply, and append-only ACK/DISPUTE reviews.

The narrow apply facts (transition_applied / activate_shadow_applied /
shadow_activated / shadow_active) are facts *at P9S apply time*. Whether shadow is
currently active is derived at read time from the live P8U journal, never from these
immutable columns.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


_FALSE_CHECKS = (
    CheckConstraint("arm_dry_run_applied = false", name="sate_arm_dry_run_applied_false"),
    CheckConstraint("rollout_started = false", name="sate_rollout_started_false"),
    CheckConstraint(
        "dual_write_capture_started = false", name="sate_dual_write_capture_false"
    ),
    CheckConstraint(
        "capture_execution_started = false", name="sate_capture_execution_false"
    ),
    CheckConstraint(
        "ranking_application_allowed = false", name="sate_ranking_application_false"
    ),
    CheckConstraint(
        "ranking_replacement_allowed = false", name="sate_ranking_replacement_false"
    ),
    CheckConstraint(
        "candidate_selection_replacement_allowed = false",
        name="sate_candidate_selection_false",
    ),
    CheckConstraint(
        "adopted_ranking_authoritative = false",
        name="sate_adopted_ranking_authoritative_false",
    ),
    CheckConstraint(
        "target_weight_replacement_allowed = false",
        name="sate_target_weight_replacement_false",
    ),
    CheckConstraint("order_intent_allowed = false", name="sate_order_intent_false"),
    CheckConstraint(
        "target_order_path_allowed = false", name="sate_target_order_path_false"
    ),
    CheckConstraint("oms_submit_allowed = false", name="sate_oms_submit_allowed_false"),
    CheckConstraint("broker_order_allowed = false", name="sate_broker_order_false"),
    CheckConstraint("kis_path_allowed = false", name="sate_kis_path_false"),
    CheckConstraint("rollback_executed = false", name="sate_rollback_executed_false"),
    CheckConstraint(
        "rollback_execution_allowed = false", name="sate_rollback_execution_false"
    ),
    CheckConstraint(
        "virtual_execution_allowed = false", name="sate_virtual_execution_false"
    ),
    CheckConstraint(
        "order_submission_allowed = false", name="sate_order_submission_false"
    ),
    CheckConstraint("signing_allowed = false", name="sate_signing_allowed_false"),
    CheckConstraint("cash_order_allowed = false", name="sate_cash_order_allowed_false"),
    CheckConstraint("submitted = false", name="sate_submitted_false"),
    CheckConstraint("order_endpoint_called = false", name="sate_order_endpoint_false"),
    CheckConstraint(
        "signing_endpoint_called = false", name="sate_signing_endpoint_false"
    ),
    CheckConstraint(
        "cash_order_endpoint_called = false", name="sate_cash_order_endpoint_false"
    ),
    CheckConstraint(
        "oms_submit_attempted = false", name="sate_oms_submit_attempted_false"
    ),
    CheckConstraint("live_auto_enabled = false", name="sate_live_auto_enabled_false"),
    CheckConstraint(
        "kis_real_order_enabled = false", name="sate_kis_real_order_enabled_false"
    ),
    CheckConstraint("paper_order_allowed = false", name="sate_paper_order_false"),
    CheckConstraint("oms_draft_allowed = false", name="sate_oms_draft_false"),
)


class KisShadowActivationTransitionApplyRecord(Base):
    __tablename__ = "kis_shadow_activation_transition_applies"
    __table_args__ = (
        CheckConstraint(
            "status IN ('SHADOW_ACTIVATION_APPLIED', 'SHADOW_ACTIVATION_APPLY_BLOCKED')",
            name="sate_status_valid",
        ),
        CheckConstraint("apply_id LIKE 'SATE-%'", name="sate_apply_id_prefix"),
        CheckConstraint(
            "authorization_id LIKE 'SHAE-%'", name="sate_authorization_id_prefix"
        ),
        CheckConstraint("readiness_id LIKE 'SARE-%'", name="sate_readiness_id_prefix"),
        CheckConstraint(
            "governance_mode = 'SINGLE_OPERATOR_TWO_STEP'", name="sate_governance_mode"
        ),
        CheckConstraint(
            "required_real_operator_count = 1", name="sate_one_real_operator"
        ),
        CheckConstraint(
            "required_authorization_action_count = 2", name="sate_two_confirmations"
        ),
        CheckConstraint("co_operator_required = false", name="sate_no_co_operator"),
        # Only a successful apply may claim the four narrow facts and must have been
        # performed by the designated principal; a blocked row may name a foreign
        # principal, since attempting the apply as one is a reason P9S refuses.
        CheckConstraint(
            "(status = 'SHADOW_ACTIVATION_APPLIED' "
            "AND apply_operator_principal_id = designated_operator_principal_id "
            "AND transition_applied = true "
            "AND activate_shadow_applied = true "
            "AND shadow_activated = true "
            "AND shadow_active = true "
            "AND applied_transition_id IS NOT NULL "
            "AND applied_at IS NOT NULL "
            "AND initiate_action_id IS NOT NULL "
            "AND confirm_action_id IS NOT NULL "
            "AND governance_proof_fingerprint IS NOT NULL "
            "AND observed_pre_apply_state = 'DRY_RUN_ARMED' "
            "AND observed_pre_apply_output_mode = 'DRY_RUN' "
            "AND resulting_activation_state = 'SHADOW_ACTIVE' "
            "AND resulting_output_mode = 'DUAL_WRITE_SHADOW') OR "
            "(status = 'SHADOW_ACTIVATION_APPLY_BLOCKED' "
            "AND transition_applied = false "
            "AND activate_shadow_applied = false "
            "AND shadow_activated = false "
            "AND shadow_active = false "
            "AND applied_transition_id IS NULL "
            "AND applied_at IS NULL "
            "AND resulting_activation_state IS NULL "
            "AND resulting_output_mode IS NULL)",
            name="sate_status_consistent",
        ),
        CheckConstraint("network_calls = 0", name="sate_network_calls_zero"),
        *_FALSE_CHECKS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    apply_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    governance_mode: Mapped[str] = mapped_column(String(40), nullable=False)
    required_real_operator_count: Mapped[int] = mapped_column(Integer, nullable=False)
    required_authorization_action_count: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    co_operator_required: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    authorization_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    initiate_action_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    initiate_action_fingerprint: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    confirm_action_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confirm_action_fingerprint: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    designated_operator_principal_id: Mapped[str] = mapped_column(
        String(120), nullable=False, index=True
    )
    apply_operator_principal_id: Mapped[str] = mapped_column(String(120), nullable=False)
    apply_operator_display_name: Mapped[str | None] = mapped_column(
        String(120), nullable=True
    )
    readiness_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    readiness_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    source_arm_dry_run_transition_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    source_reset_transition_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    applied_transition_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    adoption_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_gate_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    policy_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    governance_proof_fingerprint: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    initiated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    earliest_confirm_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cooldown_satisfied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_within_ttl: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_journal_replay_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    same_principal_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_still_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False)
    readiness_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    activation_binding_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    source_state_ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    head_is_arm_dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False)
    previous_is_reset: Mapped[bool] = mapped_column(Boolean, nullable=False)
    source_gate_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    observed_pre_apply_state: Mapped[str] = mapped_column(String(30), nullable=False)
    observed_pre_apply_output_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    observed_pre_apply_head: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resulting_activation_state: Mapped[str | None] = mapped_column(
        String(30), nullable=True
    )
    resulting_output_mode: Mapped[str | None] = mapped_column(String(30), nullable=True)
    proposed_action: Mapped[str] = mapped_column(String(30), nullable=False)
    proposed_from_state: Mapped[str] = mapped_column(String(30), nullable=False)
    proposed_to_state: Mapped[str] = mapped_column(String(30), nullable=False)
    transition_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    activate_shadow_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    shadow_activated: Mapped[bool] = mapped_column(Boolean, nullable=False)
    shadow_active: Mapped[bool] = mapped_column(Boolean, nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    source_gate_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    network_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    arm_dry_run_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollout_started: Mapped[bool] = mapped_column(Boolean, nullable=False)
    dual_write_capture_started: Mapped[bool] = mapped_column(Boolean, nullable=False)
    capture_execution_started: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ranking_application_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ranking_replacement_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    candidate_selection_replacement_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    adopted_ranking_authoritative: Mapped[bool] = mapped_column(Boolean, nullable=False)
    target_weight_replacement_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    order_intent_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    target_order_path_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_submit_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    broker_order_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    kis_path_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollback_executed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollback_execution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    virtual_execution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_submission_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    signing_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cash_order_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    submitted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    signing_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cash_order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_submit_attempted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    live_auto_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    kis_real_order_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    paper_order_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_draft_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    applied_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisShadowActivationTransitionLineageRecord(Base):
    """Normalized P8U CRAT rows. Mixed p8u.v1 (no governance) and p8u.v2."""

    __tablename__ = "kis_shadow_activation_transition_lineage"
    __table_args__ = (
        UniqueConstraint("apply_id", "sequence_index", name="sate_lineage_seq_unique"),
        UniqueConstraint("apply_id", "transition_id", name="sate_lineage_id_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    apply_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_shadow_activation_transition_applies.apply_id", ondelete="RESTRICT"
        ),
        nullable=False,
        index=True,
    )
    sequence_index: Mapped[int] = mapped_column(Integer, nullable=False)
    transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    previous_transition_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    from_state: Mapped[str] = mapped_column(String(30), nullable=False)
    to_state: Mapped[str] = mapped_column(String(30), nullable=False)
    output_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_gate_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    adoption_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    policy_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    governance_mode: Mapped[str | None] = mapped_column(String(40), nullable=True)
    governance_authorization_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    governance_authorization_fingerprint: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    acting_operator_principal_id: Mapped[str | None] = mapped_column(
        String(120), nullable=True
    )
    initiate_action_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confirm_action_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    governance_proof_fingerprint: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    has_co_operator: Mapped[bool] = mapped_column(Boolean, nullable=False)
    transition_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    transition_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisShadowActivationAuthorizationLineageRecord(Base):
    """Normalized P9R SHAA rows (INITIATE / CONFIRM / REJECT / WITHDRAW)."""

    __tablename__ = "kis_shadow_activation_authorization_lineage"
    __table_args__ = (
        CheckConstraint(
            "action IN ('INITIATE', 'CONFIRM', 'REJECT', 'WITHDRAW')",
            name="sate_authorization_action_valid",
        ),
        UniqueConstraint("apply_id", "sequence_index", name="sate_auth_seq_unique"),
        UniqueConstraint("apply_id", "action_id", name="sate_auth_id_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    apply_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_shadow_activation_transition_applies.apply_id", ondelete="RESTRICT"
        ),
        nullable=False,
        index=True,
    )
    sequence_index: Mapped[int] = mapped_column(Integer, nullable=False)
    action_id: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_action_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    operator_principal_id: Mapped[str] = mapped_column(String(120), nullable=False)
    operator_display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    readiness_id: Mapped[str] = mapped_column(String(64), nullable=False)
    readiness_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    observed_activation_head: Mapped[str] = mapped_column(String(64), nullable=False)
    adoption_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_gate_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    policy_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    designated_operator_principal_id: Mapped[str] = mapped_column(
        String(120), nullable=False
    )
    minimum_confirmation_delay_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    authorization_ttl_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    action_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    action_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisShadowActivationGovernanceProofRecord(Base):
    """One immutable single-operator two-step proof per SATE apply.

    Deliberately has no co-operator column: the schema itself cannot record a
    second person. Raw SHAE/SHAA documents are never stored here.
    """

    __tablename__ = "kis_shadow_activation_governance_proofs"
    __table_args__ = (
        CheckConstraint(
            "governance_mode = 'SINGLE_OPERATOR_TWO_STEP'", name="satp_governance_mode"
        ),
        CheckConstraint(
            "initiate_action_id <> confirm_action_id", name="satp_actions_distinct"
        ),
        CheckConstraint(
            "initiate_action_fingerprint <> confirm_action_fingerprint",
            name="satp_action_fingerprints_distinct",
        ),
        CheckConstraint("initiated_at < confirmed_at", name="satp_initiate_precedes"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    apply_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_shadow_activation_transition_applies.apply_id", ondelete="RESTRICT"
        ),
        unique=True,
        nullable=False,
        index=True,
    )
    governance_mode: Mapped[str] = mapped_column(String(40), nullable=False)
    authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    authorization_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    designated_operator_principal_id: Mapped[str] = mapped_column(
        String(120), nullable=False
    )
    initiate_action_id: Mapped[str] = mapped_column(String(64), nullable=False)
    initiate_action_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    confirm_action_id: Mapped[str] = mapped_column(String(64), nullable=False)
    confirm_action_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    initiated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    earliest_confirm_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    readiness_id: Mapped[str] = mapped_column(String(64), nullable=False)
    readiness_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    observed_activation_head: Mapped[str] = mapped_column(String(64), nullable=False)
    adoption_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_gate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_gate_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    proof_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisShadowActivationTransitionReviewRecord(Base):
    __tablename__ = "kis_shadow_activation_transition_reviews"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('ACK', 'DISPUTE')", name="satr_review_decision_valid"
        ),
        CheckConstraint("review_id LIKE 'SATR-%'", name="satr_review_id_prefix"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    apply_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_shadow_activation_transition_applies.apply_id", ondelete="RESTRICT"
        ),
        nullable=False,
        index=True,
    )
    reviewer_principal_id: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
