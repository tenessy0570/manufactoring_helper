"""Store account production defaults and snapshot new batch estimate settings."""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "production_defaults",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("buy_broker_fee", sa.Numeric(12, 6), nullable=False),
        sa.Column("facility_tax", sa.Numeric(12, 6), nullable=False),
        sa.Column("system_cost_index", sa.Numeric(12, 6), nullable=False),
    )
    op.add_column("productions", sa.Column("estimate_settings", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("productions", "estimate_settings")
    op.drop_table("production_defaults")
