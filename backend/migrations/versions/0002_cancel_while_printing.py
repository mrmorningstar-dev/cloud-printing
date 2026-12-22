"""cancel while printing"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "print_jobs",
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.alter_column("print_jobs", "cancel_requested", server_default=None)


def downgrade() -> None:
    op.drop_column("print_jobs", "cancel_requested")
