"""Index workspace member listing cursors.

Revision ID: a4ce2d17b860
Revises: df83b9c12a06
Create Date: 2026-10-10

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "a4ce2d17b860"
down_revision: Union[str, Sequence[str], None] = "c8d4a9e2f671"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.create_index(
                "ix_memberships_workspace_user",
                "memberships",
                ["workspace_id", "user_id"],
                postgresql_concurrently=True,
            )
            op.create_index(
                "ix_workspace_invites_workspace_id",
                "workspace_invites",
                ["workspace_id", "id"],
                postgresql_concurrently=True,
            )
            op.create_index(
                "ix_users_email_lower",
                "users",
                [sa.text('lower(email) COLLATE "C"')],
                postgresql_concurrently=True,
            )
            op.create_index(
                "ix_workspace_invites_workspace_email_lower",
                "workspace_invites",
                ["workspace_id", sa.text('lower(email) COLLATE "C"'), "id"],
                postgresql_concurrently=True,
            )
    else:
        op.create_index("ix_memberships_workspace_user", "memberships", ["workspace_id", "user_id"])
        op.create_index("ix_workspace_invites_workspace_id", "workspace_invites", ["workspace_id", "id"])
        op.create_index("ix_users_email_lower", "users", [sa.text("lower(email)")])
        op.create_index(
            "ix_workspace_invites_workspace_email_lower",
            "workspace_invites",
            ["workspace_id", sa.text("lower(email)"), "id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.drop_index(
                "ix_workspace_invites_workspace_id",
                table_name="workspace_invites",
                postgresql_concurrently=True,
            )
            op.drop_index(
                "ix_memberships_workspace_user",
                table_name="memberships",
                postgresql_concurrently=True,
            )
            op.drop_index(
                "ix_workspace_invites_workspace_email_lower",
                table_name="workspace_invites",
                postgresql_concurrently=True,
            )
            op.drop_index("ix_users_email_lower", table_name="users", postgresql_concurrently=True)
    else:
        op.drop_index("ix_workspace_invites_workspace_email_lower", table_name="workspace_invites")
        op.drop_index("ix_users_email_lower", table_name="users")
        op.drop_index("ix_workspace_invites_workspace_id", table_name="workspace_invites")
        op.drop_index("ix_memberships_workspace_user", table_name="memberships")
