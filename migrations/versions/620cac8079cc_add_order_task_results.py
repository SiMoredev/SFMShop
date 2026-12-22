"""Store results of order tasks.

Revision ID: 620cac8079cc
Revises: d683522857cd
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "620cac8079cc"
down_revision = "d683522857cd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "order_task_results",
        sa.Column("order_id", sa.Integer, sa.ForeignKey("orders.id", ondelete="CASCADE")),
        sa.Column("task", sa.String(32)),
        sa.Column("result", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("order_id", "task"),
    )


def downgrade() -> None:
    op.drop_table("order_task_results")
