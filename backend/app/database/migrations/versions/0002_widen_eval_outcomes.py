"""widen evaluation expected/actual columns

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("evaluation_results") as b:  # batch mode so SQLite can alter too
        b.alter_column("expected", type_=sa.String(128), existing_type=sa.String(32))
        b.alter_column("actual", type_=sa.String(128), existing_type=sa.String(32))


def downgrade() -> None:
    with op.batch_alter_table("evaluation_results") as b:
        b.alter_column("expected", type_=sa.String(32), existing_type=sa.String(128))
        b.alter_column("actual", type_=sa.String(32), existing_type=sa.String(128))
