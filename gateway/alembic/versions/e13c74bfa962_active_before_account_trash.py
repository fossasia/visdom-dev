# Copyright 2017-present, The Visdom Authors
# SPDX-License-Identifier: Apache-2.0
"""Preserve an account's active status when it goes into the trash."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e13c74bfa962'
down_revision: Union[str, Sequence[str], None] = 'b7f2e4a9c613'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('active_before_trash', sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'active_before_trash')
