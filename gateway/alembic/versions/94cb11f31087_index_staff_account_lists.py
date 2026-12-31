# Copyright 2017-present, The Visdom Authors
# SPDX-License-Identifier: Apache-2.0

"""Index plan and activity filters and the newest entries in account trash."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "94cb11f31087"
down_revision: Union[str, Sequence[str], None] = "c8d4a9e2f671"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_users_tier_id", "users", ["tier", "id"])
    op.create_index(
        "ix_users_created_at_id", "users", [sa.literal_column("created_at DESC NULLS LAST"), "id"]
    )
    op.create_index(
        "ix_users_last_login_at_id", "users", [sa.literal_column("last_login_at DESC NULLS LAST"), "id"]
    )
    op.create_index(
        "ix_users_trashed_at_id",
        "users",
        [sa.literal_column("trashed_at DESC NULLS LAST"), "id"],
        postgresql_where=sa.text("trashed_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_users_trashed_at_id", table_name="users")
    op.drop_index("ix_users_last_login_at_id", table_name="users")
    op.drop_index("ix_users_created_at_id", table_name="users")
    op.drop_index("ix_users_tier_id", table_name="users")
