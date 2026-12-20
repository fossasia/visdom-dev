# Copyright 2017-present, The Visdom Authors

"""Index foreign key lookup columns on existing core tables.

Revision ID: 5c022a35b48d
Revises: c8d4a9e2f671
Create Date: 2026-12-20

"""
from typing import Sequence, Union

import sqlalchemy as sa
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

_INDEX_STATE_SQL = sa.text(
    """
    SELECT t.relname, i.indisvalid, i.indisready
    FROM pg_class c
    JOIN pg_index i ON i.indexrelid = c.oid
    JOIN pg_class t ON t.oid = i.indrelid
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE c.relname = :name
      AND n.nspname = current_schema()
    """
)


def _index_state(bind, name: str):
    return bind.execute(_INDEX_STATE_SQL, {"name": name}).one_or_none()


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    context = op.get_context()
    if bind.dialect.name == "postgresql":
        # Avoid blocking writes while indexing existing tables in production.
        with context.autocommit_block():
            for name, table, columns in INDEXES:
                if not context.as_sql:
                    state = _index_state(bind, name)
                    if state is not None:
                        existing_table, is_valid, is_ready = state
                        if existing_table != table:
                            raise RuntimeError(
                                f"Index {name} already exists on {existing_table}, expected {table}"
                            )
                        if is_valid and is_ready:
                            continue
                        op.drop_index(
                            name,
                            table_name=table,
                            if_exists=True,
                            postgresql_concurrently=True,
                        )
                op.create_index(name, table, columns, postgresql_concurrently=True)
    else:
        for name, table, columns in INDEXES:
            op.create_index(name, table, columns, if_not_exists=True)


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            for name, table, _ in reversed(INDEXES):
                op.drop_index(
                    name,
                    table_name=table,
                    if_exists=True,
                    postgresql_concurrently=True,
                )
    else:
        for name, table, _ in reversed(INDEXES):
            op.drop_index(name, table_name=table, if_exists=True)
