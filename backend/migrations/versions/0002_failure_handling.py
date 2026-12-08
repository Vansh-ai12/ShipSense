"""Failure handling, agent credentials, notifications, and outbox lifecycle."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_failure_handling"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("client", sa.Column("webhook_url", sa.String(), nullable=True))
    op.add_column("client", sa.Column("webhook_secret", sa.String(), nullable=True))
    op.add_column("shipmentassignment", sa.Column("expires_at", sa.DateTime(timezone=True),
        nullable=False, server_default=sa.text("now() + interval '60 seconds'")))
    op.add_column("shipment", sa.Column("pickup_attempts", sa.Integer(), nullable=False,
        server_default="0"))
    op.add_column("shipment", sa.Column("dispatch_attempts", sa.Integer(), nullable=False,
        server_default="0"))
    op.add_column("shipment", sa.Column("next_dispatch_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("shipment", sa.Column("hold_reason", sa.String(), nullable=True))
    op.add_column("shipment", sa.Column("delivery_code_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("deliveryagent", sa.Column("password_hash", sa.String(), nullable=False,
        server_default=""))
    op.add_column("deliveryagent", sa.Column("is_active", sa.Boolean(), nullable=False,
        server_default=sa.true()))
    op.add_column("agentavailability", sa.Column("latitude", sa.Float(), nullable=True))
    op.add_column("agentavailability", sa.Column("longitude", sa.Float(), nullable=True))
    op.add_column("outboxevent", sa.Column("dead_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "shipment_exceptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("shipment_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("shipment.id"), nullable=False),
        sa.Column("type", sa.String(length=40), nullable=False),
        sa.Column("severity", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
    )
    op.create_index("ix_shipment_exceptions_shipment_id", "shipment_exceptions", ["shipment_id"])
    op.create_index("uq_open_shipment_exception_type", "shipment_exceptions", ["shipment_id", "type"],
                    unique=True, postgresql_where=sa.text("status = 'open'"))

    op.create_table(
        "notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("channel", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.String(), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("event_id", "channel", name="uq_notification_event_channel"),
    )
    op.create_index("ix_notifications_event_id", "notifications", ["event_id"])
    op.create_index("ix_notifications_status", "notifications", ["status"])


def downgrade() -> None:
    raise RuntimeError("Downgrade would discard shipment recovery and notification data")
