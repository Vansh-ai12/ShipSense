"""Baseline ShipSense schema. Revision ID: 0001_baseline."""
from pathlib import Path

from alembic import op

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    sql_path = Path(__file__).parents[1] / "baseline.sql"
    for statement in sql_path.read_text(encoding="utf-8").split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade() -> None:
    raise RuntimeError("Baseline downgrade would drop application data; restore from a backup instead")
