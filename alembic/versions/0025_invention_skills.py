"""Store per-account invention skill levels."""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "invention_skill_preferences",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("levels", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("invention_skill_preferences")
