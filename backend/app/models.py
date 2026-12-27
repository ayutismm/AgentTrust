"""SQLAlchemy 2.0 ORM models covering all AgentTrust storage invariants."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now_iso() -> str:
    """Return UTC timestamp string with consistent microsecond precision."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class Base(DeclarativeBase):
    pass


class SchemaMeta(Base):
    __tablename__ = "schema_meta"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(128), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)


class Owner(Base):
    __tablename__ = "owners"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)


class Agent(Base):
    __tablename__ = "agents"
    __table_args__ = (
        CheckConstraint("reputation >= 0 AND reputation <= 100", name="ck_agents_reputation_bounds"),
        CheckConstraint("successes >= 0", name="ck_agents_successes_nonneg"),
        CheckConstraint("failures >= 0", name="ck_agents_failures_nonneg"),
        CheckConstraint("version >= 1", name="ck_agents_version_pos"),
        Index("ix_agents_scope_owner", "scope_id", "owner_id"),
        Index("ix_agents_scope_status", "scope_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(64), ForeignKey("owners.id", ondelete="RESTRICT"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    role_template: Mapped[str] = mapped_column(String(32), nullable=False)
    public_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    key_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    verification_state: Mapped[str] = mapped_column(String(32), nullable=False, default="verified")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    availability: Mapped[str] = mapped_column(String(32), nullable=False, default="available")
    reputation: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    successes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    registered_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    disabled_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)


class AgentCapability(Base):
    __tablename__ = "agent_capabilities"
    __table_args__ = (UniqueConstraint("agent_id", "capability", name="uq_agent_capability"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agent_id: Mapped[str] = mapped_column(String(64), ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)
    capability: Mapped[str] = mapped_column(String(64), nullable=False)


class AgentPermission(Base):
    __tablename__ = "agent_permissions"
    __table_args__ = (
        UniqueConstraint("agent_id", "operation", name="uq_agent_permission"),
        CheckConstraint("effect IN ('allow', 'deny')", name="ck_permission_effect"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agent_id: Mapped[str] = mapped_column(String(64), ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)
    operation: Mapped[str] = mapped_column(String(64), nullable=False)
    effect: Mapped[str] = mapped_column(String(16), nullable=False)


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        UniqueConstraint("operator_id", "creation_key", name="uq_task_operator_creation_key"),
        CheckConstraint("quality_floor >= 0 AND quality_floor <= 100", name="ck_tasks_quality_floor"),
        CheckConstraint("revision >= 1", name="ck_tasks_revision_pos"),
        Index("ix_tasks_scope_state", "scope_id", "state"),
        Index("ix_tasks_scope_created", "scope_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False)
    operator_id: Mapped[str] = mapped_column(String(64), nullable=False)
    creation_key: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_task_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("tasks.id", ondelete="RESTRICT"), nullable=True)
    dataset_id: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    frozen_dataset_json: Mapped[str] = mapped_column(Text, nullable=False)
    input_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    weights_json: Mapped[str] = mapped_column(Text, nullable=False)
    quality_floor: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    policy_version: Mapped[str] = mapped_column(String(16), nullable=False, default="v1")
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="mock")
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    checkpoint: Mapped[str] = mapped_column(String(64), nullable=False, default="task.created")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    result_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model_calls_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cancelled_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cancelled_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)


class TaskParticipant(Base):
    __tablename__ = "task_participants"
    __table_args__ = (
        UniqueConstraint("task_id", "role", name="uq_task_participant_role"),
        UniqueConstraint("task_id", "agent_id", name="uq_task_participant_agent"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(String(64), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    agent_id: Mapped[str] = mapped_column(String(64), ForeignKey("agents.id", ondelete="RESTRICT"), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    agent_version_at_assign: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    assigned_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)
    contribution_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)


class Discovery(Base):
    __tablename__ = "discoveries"
    __table_args__ = (Index("ix_discoveries_task_time", "task_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str] = mapped_column(String(64), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    initiator: Mapped[str] = mapped_column(String(32), nullable=False)
    initiator_agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_role: Mapped[str] = mapped_column(String(32), nullable=False)
    request_json: Mapped[str] = mapped_column(Text, nullable=False)
    policy_version: Mapped[str] = mapped_column(String(16), nullable=False, default="v1")
    candidates_json: Mapped[str] = mapped_column(Text, nullable=False)
    chosen_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("agents.id", ondelete="RESTRICT"), nullable=True)
    tie_break: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("sender_id", "nonce", name="uq_message_sender_nonce"),
        Index("ix_messages_task_time", "task_id", "accepted_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("tasks.id", ondelete="RESTRICT"), nullable=True)
    sender_id: Mapped[str] = mapped_column(String(64), ForeignKey("agents.id", ondelete="RESTRICT"), nullable=False)
    recipient_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("agents.id", ondelete="RESTRICT"), nullable=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    canonical_payload: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    signature: Mapped[str] = mapped_column(Text, nullable=False)
    nonce: Mapped[str] = mapped_column(String(128), nullable=False)
    signed_at: Mapped[str] = mapped_column(String(40), nullable=False)
    digest: Mapped[str] = mapped_column(String(64), nullable=False)
    verification_json: Mapped[str] = mapped_column(Text, nullable=False)
    accepted_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)


class Contribution(Base):
    __tablename__ = "contributions"
    __table_args__ = (Index("ix_contributions_task", "task_id", "kind"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str] = mapped_column(String(64), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64), ForeignKey("agents.id", ondelete="RESTRICT"), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    input_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="submitted")
    source_message_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("messages.id", ondelete="RESTRICT"), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)


class Validation(Base):
    __tablename__ = "validations"
    __table_args__ = (Index("ix_validations_task", "task_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str] = mapped_column(String(64), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    contribution_id: Mapped[str] = mapped_column(String(64), ForeignKey("contributions.id", ondelete="RESTRICT"), nullable=False)
    verifier_id: Mapped[str] = mapped_column(String(64), ForeignKey("agents.id", ondelete="RESTRICT"), nullable=False)
    input_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    discrepancies_json: Mapped[str] = mapped_column(Text, nullable=False)
    approved_snapshot_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_snapshot_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_snapshot_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)


class VerifiedReview(Base):
    __tablename__ = "verified_reviews"
    __table_args__ = (
        UniqueConstraint("reviewer_id", "contribution_id", name="uq_verified_review_unique"),
        CheckConstraint("rating >= 1 AND rating <= 5", name="ck_verified_review_rating"),
        Index("ix_verified_reviews_subject_time", "subject_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str] = mapped_column(String(64), ForeignKey("tasks.id", ondelete="RESTRICT"), nullable=False)
    reviewer_id: Mapped[str] = mapped_column(String(64), ForeignKey("agents.id", ondelete="RESTRICT"), nullable=False)
    subject_id: Mapped[str] = mapped_column(String(64), ForeignKey("agents.id", ondelete="RESTRICT"), nullable=False)
    contribution_id: Mapped[str] = mapped_column(String(64), ForeignKey("contributions.id", ondelete="RESTRICT"), nullable=False)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False)
    award_applied: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    award_reason: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)


class ReviewAttempt(Base):
    __tablename__ = "review_attempts"
    __table_args__ = (Index("ix_review_attempts_scope_time", "scope_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False)
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    authenticated_actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    claimed_task_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    target_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    contribution_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    accepted_review_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)


class ReputationEvent(Base):
    __tablename__ = "reputation_events"
    __table_args__ = (
        UniqueConstraint("effect_key", name="uq_reputation_effect_key"),
        CheckConstraint("before_score >= 0 AND before_score <= 100", name="ck_rep_before_bounds"),
        CheckConstraint("after_score >= 0 AND after_score <= 100", name="ck_rep_after_bounds"),
        Index("ix_rep_events_agent_time", "agent_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False)
    agent_id: Mapped[str] = mapped_column(String(64), ForeignKey("agents.id", ondelete="RESTRICT"), nullable=False)
    before_score: Mapped[int] = mapped_column(Integer, nullable=False)
    requested_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    applied_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    after_score: Mapped[int] = mapped_column(Integer, nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    incident_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    evidence_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    policy_version: Mapped[str] = mapped_column(String(16), nullable=False, default="v1")
    effect_key: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)


class SecurityIncident(Base):
    __tablename__ = "security_incidents"
    __table_args__ = (Index("ix_incidents_scope_time", "scope_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False)
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    claimed_id_text: Mapped[str | None] = mapped_column(String(128), nullable=True)
    attributed_actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="security")
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False)
    disposition: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_scope_seq", "scope_id", "seq"),
        Index("ix_audit_task_seq", "task_id", "seq"),
        Index("ix_audit_run_seq", "run_id", "seq"),
    )

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actor_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    details_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)


class SystemState(Base):
    __tablename__ = "system_state"
    __table_args__ = (CheckConstraint("id = 1", name="ck_system_state_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    stopped: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    epoch: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    operator_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)


class LabRun(Base):
    __tablename__ = "lab_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    scenario: Mapped[str] = mapped_column(String(64), nullable=False)
    execution_state: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    actor_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    target_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    checks_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    observations_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    before_after_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    reputation_changes_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    evidence_refs_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    limitations_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    verdict: Mapped[str] = mapped_column(String(32), nullable=False, default="inconclusive")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)


class RequestReceipt(Base):
    __tablename__ = "request_receipts"
    __table_args__ = (
        UniqueConstraint("operator_id", "command", "idempotency_key", name="uq_request_receipt"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    operator_id: Mapped[str] = mapped_column(String(64), nullable=False)
    command: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    body_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_json: Mapped[str] = mapped_column(Text, nullable=False)
    linked_resource: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)
