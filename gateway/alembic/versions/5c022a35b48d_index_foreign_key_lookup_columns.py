# Copyright 2017-present, The Visdom Authors

"""Index foreign key lookup columns on existing core tables.

Revision ID: 5c022a35b48d
Revises: c8d4a9e2f671
Create Date: 2026-12-20

"""
from typing import Sequence, Union

from alembic import op

revision: str = "5c022a35b48d"
down_revision: Union[str, Sequence[str], None] = "c8d4a9e2f671"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEXES = (
    ("ix_api_key_workspaces_workspace_id", "api_key_workspaces", ["workspace_id"]),
    ("ix_api_keys_user_id", "api_keys", ["user_id"]),
    ("ix_shared_links_workspace_id", "shared_links", ["workspace_id"]),
    ("ix_workspaces_created_by", "workspaces", ["created_by"]),
    ("ix_workspace_invites_invited_by", "workspace_invites", ["invited_by"]),
)


def upgrade() -> None:
    """Upgrade schema."""
    if op.get_bind().dialect.name == "postgresql":
        # Avoid blocking writes while indexing existing tables in production.
        with op.get_context().autocommit_block():
            for name, table, columns in INDEXES:
                op.create_index(name, table, columns, postgresql_concurrently=True)
    else:
        for name, table, columns in INDEXES:
            op.create_index(name, table, columns)


def downgrade() -> None:
    """Downgrade schema."""
    if op.get_bind().dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            for name, table, _ in reversed(INDEXES):
                op.drop_index(name, table_name=table, postgresql_concurrently=True)
    else:
        for name, table, _ in reversed(INDEXES):
            op.drop_index(name, table_name=table)
