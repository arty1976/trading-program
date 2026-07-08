"""Create P8Y candidate daily monitoring persistence-review tables.

Revision ID: 024_candidate_daily_monitoring_persistence_review
Revises: 023_candidate_canary_execution_persistence_review
Create Date: 2026-07-08
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "024_candidate_daily_monitoring_persistence_review"
down_revision: Union[str, None] = "023_candidate_canary_execution_persistence_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_PREFIX = "ck_kis_candidate_daily_monitoring_summaries"

_FALSE_FLAG_COLUMNS = (
    "virtual_execution_allowed",
    "order_submission_allowed",
    "hashkey_allowed",
    "signing_allowed",
    "cash_order_allowed",
    "oms_submit_allowed",
    "submitted",
    "order_endpoint_called",
    "signing_endpoint_called",
    "cash_order_endpoint_called",
    "oms_submit_attempted",
    "live_auto_enabled",
    "kis_real_order_enabled",
    "kis_path_allowed",
    "ranking_application_allowed",
    "ranking_replacement_allowed",
    "candidate_selection_replacement_allowed",
    "adopted_ranking_authoritative",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "paper_order_allowed",
    "oms_draft_allowed",
    "rollback_execution_allowed",
)


def upgrade() -> None:
    op.create_table(
        "kis_candidate_daily_monitoring_summaries",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("summary_id", sa.String(120), unique=True, nullable=False, index=True),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("run_mode", sa.String(20), nullable=False),
        sa.Column("monitoring_status", sa.String(40), nullable=False),
        sa.Column("activation_transition_id", sa.String(64), nullable=True),
        sa.Column("source_gate_id", sa.String(64), nullable=True),
        sa.Column("adoption_id", sa.String(64), nullable=True),
        sa.Column("shadow_active", sa.Boolean(), nullable=False),
        sa.Column("plan_start_date", sa.Date(), nullable=False),
        sa.Column("plan_end_date", sa.Date(), nullable=False, index=True),
        sa.Column("expected_day_count", sa.Integer(), nullable=False),
        sa.Column("planned_count", sa.Integer(), nullable=False),
        sa.Column("captured_count", sa.Integer(), nullable=False),
        sa.Column("breach_count", sa.Integer(), nullable=False),
        sa.Column("skipped_duplicate_count", sa.Integer(), nullable=False),
        sa.Column("missing_count", sa.Integer(), nullable=False),
        sa.Column("shadow_inactive_count", sa.Integer(), nullable=False),
        sa.Column("failed_count", sa.Integer(), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("summary_json", sa.JSON(), nullable=False),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        *(sa.Column(name, sa.Boolean(), nullable=False) for name in _FALSE_FLAG_COLUMNS),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "run_mode IN ('PLAN', 'EXECUTE')",
            name=f"{_PREFIX}_monitoring_run_mode_valid",
        ),
        sa.CheckConstraint(
            "monitoring_status IN ('MONITORING_PLANNED', 'MONITORING_OK', "
            "'MONITORING_BREACH_FLAGGED', 'MONITORING_ATTENTION')",
            name=f"{_PREFIX}_monitoring_status_valid",
        ),
        sa.CheckConstraint(
            "network_calls = 0", name=f"{_PREFIX}_monitoring_network_calls_zero"
        ),
        *(
            sa.CheckConstraint(f"{name} = false", name=f"{_PREFIX}_{name}_false")
            for name in _FALSE_FLAG_COLUMNS
        ),
    )

    op.create_table(
        "kis_candidate_daily_monitoring_entries",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "summary_id",
            sa.String(120),
            sa.ForeignKey(
                "kis_candidate_daily_monitoring_summaries.summary_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("capture_id", sa.String(64), nullable=True),
        sa.Column("comparison_report_id", sa.String(64), nullable=True),
        sa.Column("comparison_status", sa.String(40), nullable=True),
        sa.Column("legacy_capture_source", sa.String(40), nullable=True),
        sa.Column("reason_code", sa.String(120), nullable=False),
        sa.Column("detail", sa.String(300), nullable=True),
        sa.Column("entry_fingerprint", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('PLANNED', 'CAPTURED', 'BREACH_FLAGGED', 'SKIPPED_DUPLICATE', "
            "'MISSING', 'SHADOW_INACTIVE', 'FAILED')",
            name="ck_kis_candidate_daily_monitoring_entries_monitoring_entry_status_valid",
        ),
        sa.UniqueConstraint("summary_id", "as_of_date", name="monitoring_entry_unique"),
    )

    op.create_table(
        "kis_candidate_daily_monitoring_incidents",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "summary_id",
            sa.String(120),
            sa.ForeignKey(
                "kis_candidate_daily_monitoring_summaries.summary_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("incident_type", sa.String(30), nullable=False),
        sa.Column("reason_code", sa.String(120), nullable=False),
        sa.Column("detail", sa.String(300), nullable=True),
        sa.Column("capture_id", sa.String(64), nullable=True),
        sa.Column("comparison_report_id", sa.String(64), nullable=True),
        sa.Column("entry_fingerprint", sa.String(64), nullable=False),
        sa.Column("incident_fingerprint", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "incident_type IN ('BREACH_FLAGGED', 'MISSING', 'FAILED', 'SHADOW_INACTIVE')",
            name="ck_kis_candidate_daily_monitoring_incidents_monitoring_incident_type_valid",
        ),
        sa.UniqueConstraint(
            "summary_id", "as_of_date", name="monitoring_incident_unique"
        ),
    )

    op.create_table(
        "kis_candidate_daily_monitoring_reviews",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("review_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column(
            "summary_id",
            sa.String(120),
            sa.ForeignKey(
                "kis_candidate_daily_monitoring_summaries.summary_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('ACK', 'ESCALATE', 'DISMISS')",
            name="ck_kis_candidate_daily_monitoring_reviews_monitoring_review_decision_valid",
        ),
    )

    op.create_table(
        "kis_candidate_daily_monitoring_rollback_candidates",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("candidate_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column(
            "summary_id",
            sa.String(120),
            sa.ForeignKey(
                "kis_candidate_daily_monitoring_summaries.summary_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("activation_transition_id", sa.String(64), nullable=False),
        sa.Column("adoption_id", sa.String(64), nullable=False),
        sa.Column("source_gate_id", sa.String(64), nullable=True),
        sa.Column("escalation_review_id", sa.String(64), nullable=False, index=True),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("trigger_monitoring_status", sa.String(40), nullable=False),
        sa.Column("breach_count", sa.Integer(), nullable=False),
        sa.Column("missing_count", sa.Integer(), nullable=False),
        sa.Column("failed_count", sa.Integer(), nullable=False),
        sa.Column("shadow_inactive_count", sa.Integer(), nullable=False),
        sa.Column("proposed_action", sa.String(30), nullable=False),
        sa.Column("from_state", sa.String(30), nullable=False),
        sa.Column("to_state", sa.String(30), nullable=False),
        sa.Column("reason_codes", sa.JSON(), nullable=False),
        sa.Column("rollback_execution_allowed", sa.Boolean(), nullable=False),
        sa.Column("ranking_replacement_allowed", sa.Boolean(), nullable=False),
        sa.Column("candidate_selection_replacement_allowed", sa.Boolean(), nullable=False),
        sa.Column("executed", sa.Boolean(), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "proposed_action = 'REQUEST_ROLLBACK'",
            name="ck_kis_candidate_daily_monitoring_rollback_candidates_action_valid",
        ),
        sa.CheckConstraint(
            "trigger_monitoring_status IN ('MONITORING_BREACH_FLAGGED', "
            "'MONITORING_ATTENTION')",
            name="ck_kis_candidate_daily_monitoring_rollback_candidates_trigger_valid",
        ),
        sa.CheckConstraint(
            "rollback_execution_allowed = false",
            name="ck_kis_candidate_daily_monitoring_rollback_candidates_execution_false",
        ),
        sa.CheckConstraint(
            "ranking_replacement_allowed = false",
            name="ck_kis_candidate_daily_monitoring_rollback_candidates_ranking_false",
        ),
        sa.CheckConstraint(
            "candidate_selection_replacement_allowed = false",
            name="ck_kis_candidate_daily_monitoring_rollback_candidates_selection_false",
        ),
        sa.CheckConstraint(
            "executed = false",
            name="ck_kis_candidate_daily_monitoring_rollback_candidates_executed_false",
        ),
    )


def downgrade() -> None:
    op.drop_table("kis_candidate_daily_monitoring_rollback_candidates")
    op.drop_table("kis_candidate_daily_monitoring_reviews")
    op.drop_table("kis_candidate_daily_monitoring_incidents")
    op.drop_table("kis_candidate_daily_monitoring_entries")
    op.drop_table("kis_candidate_daily_monitoring_summaries")
