"""Persist publication checks and bounded history retries."""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("market_history_states", sa.Column("next_check_at", sa.DateTime(timezone=True)))
    op.add_column("market_history_states", sa.Column("retry_date", sa.Date()))
    op.add_column(
        "market_history_states",
        sa.Column("retry_count", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_table(
        "history_publication_states",
        sa.Column("region_id", sa.Integer(), primary_key=True),
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("ready", sa.Boolean(), nullable=False),
        sa.Column("next_check_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("history_publication_states")
    for column in ("retry_count", "retry_date", "next_check_at"):
        op.drop_column("market_history_states", column)
