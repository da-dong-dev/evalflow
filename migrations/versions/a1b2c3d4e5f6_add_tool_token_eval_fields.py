"""add tool/token eval fields

Revision ID: a1b2c3d4e5f6
Revises: f0b1c2d3e4a5
Create Date: 2026-12-07
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, None] = "f0b1c2d3e4a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("dataset_items", sa.Column("expected_tools", sa.Text(), nullable=True))
    op.add_column("traces", sa.Column("tool_calls", sa.Text(), nullable=True))
    op.add_column("traces", sa.Column("target_input_tokens", sa.Integer(), nullable=True))
    op.add_column("traces", sa.Column("target_output_tokens", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("traces", "target_output_tokens")
    op.drop_column("traces", "target_input_tokens")
    op.drop_column("traces", "tool_calls")
    op.drop_column("dataset_items", "expected_tools")
