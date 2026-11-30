"""Store account-owned production chains and estimate snapshots."""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "productions", sa.Column("stages", sa.JSON(), nullable=False, server_default="[]")
    )
    op.add_column(
        "productions", sa.Column("chain_warnings", sa.JSON(), nullable=False, server_default="[]")
    )


def downgrade() -> None:
    op.drop_column("productions", "chain_warnings")
    op.drop_column("productions", "stages")
