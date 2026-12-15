# Copyright 2017-present, The Visdom Authors
# SPDX-License-Identifier: Apache-2.0
"""Keep an account closed once permanent removal reaches its plot files."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f5a892e41cb7'
down_revision: Union[str, Sequence[str], None] = 'e13c74bfa962'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('plot_removal_started_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'plot_removal_started_at')
