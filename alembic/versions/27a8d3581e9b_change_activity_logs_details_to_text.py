"""change activity_logs.details to TEXT

Revision ID: 27a8d3581e9b
Revises: 478d6048ed56
Create Date: 2026-11-28 16:50:44.080393

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '27a8d3581e9b'
down_revision: Union[str, None] = '478d6048ed56'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('activity_logs', schema=None) as batch_op:
        batch_op.alter_column(
            'details',
            existing_type=sa.String(255),
            type_=sa.Text(),
            existing_nullable=False,
        )


def downgrade() -> None:
    with op.batch_alter_table('activity_logs', schema=None) as batch_op:
        batch_op.alter_column(
            'details',
            existing_type=sa.Text(),
            type_=sa.String(255),
            existing_nullable=False,
        )