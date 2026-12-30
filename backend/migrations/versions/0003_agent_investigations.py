"""Add durable LangGraph investigation and approval records."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003_agent_investigations"
down_revision = "0002_failure_handling"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_investigations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("shipment_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("shipment.id"), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("exception_id", sa.String(), nullable=True),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("action", sa.String(), nullable=True),
        sa.Column("reason", sa.String(), nullable=True),
        sa.Column("evidence", postgresql.JSONB(), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("last_error", sa.String(), nullable=True),
        sa.Column("reviewed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("user.id")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_agent_investigations_event_id", "agent_investigations", ["event_id"], unique=True)
    op.create_index("ix_agent_investigations_shipment_id", "agent_investigations", ["shipment_id"])
    op.create_index("ix_agent_investigations_status", "agent_investigations", ["status"])


def downgrade() -> None:
    raise RuntimeError("Downgrade would discard investigation and approval history")
